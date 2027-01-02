#!/usr/bin/env python3
"""Stdlib AST mutation tester over src/lemma/check.py and src/lemma/emit.py.

Mutants execute in isolated temporary module copies so the working tree is
never modified. Surviving mutants are printed and appended to GITHUB_STEP_SUMMARY.
"""

from __future__ import annotations

import ast
import concurrent.futures
import copy
import json
import os
import random
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "liturgy-guard.json"
SRC_LEMMA = ROOT / "src" / "lemma"


@dataclass(frozen=True)
class Mutant:
    mid: int
    rel_path: str
    lineno: int
    description: str
    mutated_source: str


COMPARE_SWAPS: dict[type[ast.cmpop], tuple[str, type[ast.cmpop]]] = {
    ast.Eq: ("== -> !=", ast.NotEq),
    ast.NotEq: ("!= -> ==", ast.Eq),
    ast.Lt: ("< -> <=", ast.LtE),
    ast.LtE: ("<= -> <", ast.Lt),
    ast.Gt: ("> -> >=", ast.GtE),
    ast.GtE: (">= -> >", ast.Gt),
    ast.In: ("in -> not in", ast.NotIn),
    ast.NotIn: ("not in -> in", ast.In),
    ast.Is: ("is -> is not", ast.IsNot),
    ast.IsNot: ("is not -> is", ast.Is),
}

BOOLOP_SWAPS: dict[type[ast.boolop], tuple[str, type[ast.boolop]]] = {
    ast.And: ("and -> or", ast.Or),
    ast.Or: ("or -> and", ast.And),
}


def _collect_sites(tree: ast.AST) -> list[tuple[int, int, str]]:
    """Return (node_index, lineno, description) for candidate mutation nodes."""
    sites: list[tuple[int, int, str]] = []
    for idx, node in enumerate(ast.walk(tree)):
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            op_type = type(node.ops[0])
            if op_type in COMPARE_SWAPS:
                sites.append((idx, getattr(node, "lineno", 0), f"compare {COMPARE_SWAPS[op_type][0]}"))
        elif isinstance(node, ast.BoolOp) and type(node.op) in BOOLOP_SWAPS:
            sites.append((idx, getattr(node, "lineno", 0), f"boolop {BOOLOP_SWAPS[type(node.op)][0]}"))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            sites.append((idx, getattr(node, "lineno", 0), "drop unary not"))
        elif isinstance(node, ast.If):
            sites.append((idx, getattr(node, "lineno", 0), "negate if condition"))
    return sites


def _apply_mutation(tree: ast.AST, target_idx: int) -> str | None:
    cloned = copy.deepcopy(tree)
    for idx, node in enumerate(ast.walk(cloned)):
        if idx != target_idx:
            continue
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            op_type = type(node.ops[0])
            if op_type in COMPARE_SWAPS:
                node.ops[0] = COMPARE_SWAPS[op_type][1]()
        elif isinstance(node, ast.BoolOp) and type(node.op) in BOOLOP_SWAPS:
            node.op = BOOLOP_SWAPS[type(node.op)][1]()
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            # Replace `not expr` with `(expr)` via BoolOp(And, [expr])? Easier: double-not -> invert
            # Set node.op to UAdd? No, safe bool identity: compare expr is True? Even cleaner:
            # Wrap parent or mutate by replacing `not x` with `bool(x)` using ast.Call!
            inner = node.operand
            node.__class__ = ast.Call  # type: ignore[assignment]
            node.__dict__.clear()
            node.__dict__.update(
                ast.Call(
                    func=ast.Name(id="bool", ctx=ast.Load()),
                    args=[inner],
                    keywords=[],
                ).__dict__
            )
        elif isinstance(node, ast.If):
            node.test = ast.UnaryOp(op=ast.Not(), operand=node.test)
        else:
            return None
        ast.fix_missing_locations(cloned)
        try:
            return ast.unparse(cloned) + "\n"
        except Exception:
            return None
    return None


def generate_mutants(targets: list[str], seed: int, max_per_file: int) -> list[Mutant]:
    rng = random.Random(seed)
    mutants: list[Mutant] = []
    mid = 1
    for rel_path in targets:
        full_path = ROOT / rel_path
        if not full_path.is_file():
            raise FileNotFoundError(f"mutation target missing: {rel_path}")
        source = full_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel_path)
        sites = _collect_sites(tree)
        # Keep deterministic order, then sample evenly across the file.
        sites.sort(key=lambda item: (item[1], item[0]))
        if len(sites) > max_per_file:
            chosen_indices = sorted(rng.sample(range(len(sites)), max_per_file))
            sites = [sites[i] for i in chosen_indices]
        for node_idx, lineno, desc in sites:
            mutated = _apply_mutation(tree, node_idx)
            if mutated is None or mutated == source:
                continue
            mutants.append(Mutant(mid, rel_path, lineno, desc, mutated))
            mid += 1
    return mutants


# In-process test oracle that imports mutated `lemma` directly from PYTHONPATH.
ORACLE_SCRIPT = r"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(os.environ["LEMMA_ROOT"])
os.chdir(ROOT)

from lemma.ast import Binary, Call, IntLit, Name, Span, StringLit, Unary
from lemma.build import compile_c
from lemma.check import _called_keys, verify, verify_interface
from lemma.emit import (
    _binary_range,
    _combine_expr,
    _const_name,
    _div_trunc,
    _expr_pure,
    _fits_i32,
    _folded_compare,
    _neg_range,
    _i32,
    _record_lines,
    _same_expr,
    _subst_params,
    emit_c,
)
from lemma.c_facts import facts_from_program
from lemma.emit_facts import FactLog
from lemma.load import load_program
from lemma.parse import parse

def check(cond, msg):
    if not cond:
        raise AssertionError(msg)

# 1. Golden emit checks (exercises emit.py and check.py across corpus)
for name in ("hello", "calc", "shapes", "range_sum", "mix_points"):
    loaded = load_program(f"bench/corpus/{name}.lm")
    check(loaded.program is not None and not loaded.diagnostics, f"load {name}")
    diags = verify(loaded.program)
    check(diags == [], f"verify {name}: {diags}")
    actual = emit_c(loaded.program)
    golden = (ROOT / "tests" / "golden" / "emit" / f"{name}.c").read_text(encoding="utf-8")
    check(actual == golden, f"golden mismatch {name}")

# Custom entry emit
loaded_h = load_program("examples/hello.lm")
check(loaded_h.program is not None and not verify(loaded_h.program), "load/verify hello")
custom = emit_c(loaded_h.program, entry_name="lm_entry_main")
check("int main(void)" not in custom and "static int lm_entry_main(void)" in custom, "custom entry")

# slice_strings emit + check
loaded_ss = load_program("bench/corpus/slice_strings.lm")
check(loaded_ss.program is not None and not verify(loaded_ss.program), "slice_strings verify")
ss_c = emit_c(loaded_ss.program)
check("lm_idx_" in ss_c, "slice_strings bounds helper")

# 2. Ill-typed and check refusals
bad_cases = [
    ("examples/bad.lm", "expected i32, found bool"),
    ("tests/fixtures/uninit.lm", "used before it is initialised"),
    ("tests/fixtures/half.lm", "used before it is initialised"),
    ("tests/fixtures/divzero.lm", "division by zero"),
    ("tests/fixtures/mismatch.lm", "does not match mismatch.lmi"),
    ("tests/fixtures/missing.lm", "does not define it"),
    ("tests/fixtures/peek.lm", "box.lmi does not declare hidden"),
    ("tests/fixtures/arity.lm", "expects 1 argument"),
    ("examples/math.lm", "program needs fn main() -> i32"),
]
for rel, needle in bad_cases:
    loaded = load_program(rel)
    diags = list(loaded.diagnostics)
    if loaded.program is not None and not diags:
        diags.extend(verify(loaded.program))
    check(len(diags) > 0, f"{rel} should fail")
    joined = "\n".join(d.message for d in diags)
    check(needle in joined, f"{rel}: {needle!r} not in {joined!r}")

# 3. Inline check/emit feature coverage (folds, recursion, decreases, options, escapes, structs, enums)
with tempfile.TemporaryDirectory(prefix="lemma-mut-case-") as td:
    tmp = Path(td)

    def write_lm(name, src, iface=None):
        d = tmp / name
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{name}.lm"
        p.write_text(src, encoding="utf-8")
        if iface is not None:
            (d / f"{name}.lmi").write_text(iface, encoding="utf-8")
        return p

    def must_reject(name, src, needle, iface=None):
        p = write_lm(name, src, iface)
        loaded = load_program(str(p))
        diags = list(loaded.diagnostics)
        if loaded.program is not None and not diags:
            diags.extend(verify(loaded.program))
        check(len(diags) > 0, f"{name} accepted")
        joined = "\n".join(d.message for d in diags)
        check(needle in joined, f"{name}: {needle!r} not in {joined!r}")

    must_reject("while_bad", "module while_bad\n\nfn main() -> i32\n    while true\n        return 0\n    return 0\n", "while is not allowed")
    must_reject("ret_slice", "module ret_slice\n\nfn make() -> []i32\n    return [1, 2]\n\nfn main() -> i32\n    return 0\n", "cannot return a slice")
    must_reject("bad_struct", "module bad_struct\n\nstruct Pair\n    a: i32\n    b: i32\n\nfn main() -> i32\n    let p: Pair = Pair { a: 1 }\n    return p.a\n", "missing field b")
    must_reject("missing_dec", "module missing_dec\n\nfn f(n: i32) -> i32\n    if n <= 0\n        return 0\n    return 1 + f(n - 1)\n\nfn main() -> i32\n    return f(1)\n", "decreases")
    must_reject("nested_forever", "module nested_forever\n\nfn main() -> i32\n    forever\n        forever\n            return 0\n    return 0\n", "forever cannot be nested")
    must_reject("helper_forever", "module helper_forever\n\nfn spin() -> i32\n    forever\n        return 0\n\nfn main() -> i32\n    return spin()\n", "entry point")
    must_reject("escape_denied", "module escape_denied\n\nfn main() -> i32\n    escape \"raw\"\n        return 1\n", "escapes")
    must_reject("escape_forever", "module escape_forever\nescapes\n\nfn main() -> i32\n    escape \"raw\"\n        forever\n            return 0\n    return 0\n", "escape cannot wrap forever")
    must_reject("escape_first", "module escape_first\nescapes\n\nfn main() -> i32\n    escape \"raw\"\n        let found: ?i32 = first i in 0..1, true\n        return 0\n", "escape cannot wrap first")
    must_reject("bad_spec", "module bad_spec\n\nfn main() -> i32\n    return 0\n", "expected bool, found i32", "module bad_spec\n\nfn main() -> i32\naxiom bad: forall x: i32. x + 1\n")
    must_reject("impure_spec", "module impure_spec\n\nfn main() -> i32\n    return 0\n", "print cannot be used in a specification", "module impure_spec\n\nfn main() -> i32\ninvariant bad: print(1)\n")
    must_reject("bad_lmi_struct", "module bad_lmi_struct\n\nstruct S\n    a: i32\n\nfn main() -> i32\n    return 0\n", "does not match", "module bad_lmi_struct\n\nstruct S\n    a: bool\n\nfn main() -> i32\n")
    must_reject("missing_ax", "module missing_ax\nescapes\n\nfn main() -> i32\n    escape \"sec\"\n        return 1\n", "matching axiom", "module missing_ax\n\nfn main() -> i32\n")

    # Happy fold + option + measured recursion + compile & run
    happy = write_lm(
        "happy",
        "module happy\n\n"
        "fn count(n: i32) -> i32\n"
        "    decreases n\n"
        "    if n <= 0\n"
        "        return 0\n"
        "    return 1 + count(n - 1)\n\n"
        "fn main() -> i32\n"
        "    let s: i32 = sum i in 0..4, i\n"
        "    let p: i32 = prod i in 1..4, i\n"
        "    let a: bool = forall i in 0..3, i >= 0\n"
        "    let e: bool = exists i in 0..3, i == 2\n"
        "    let hi: i32 = max i in 1..4, i\n"
        "    let lo: i32 = min i in 1..4, i\n"
        "    let found: ?i32 = first i in 0..4, i == 2\n"
        "    let xs: []i32 = [1, 2, 3]\n"
        "    print(s)\n"
        "    print(p)\n"
        "    print(a)\n"
        "    print(e)\n"
        "    print(hi)\n"
        "    print(lo)\n"
        "    print(is_some(found))\n"
        "    print(get(found))\n"
        "    print(count(3))\n"
        "    print(sum x in xs, x)\n"
        "    return 0\n",
    )
    loaded = load_program(str(happy))
    check(loaded.program is not None and not verify(loaded.program), "happy failed verify")
    c_src = emit_c(loaded.program)
    bin_path = tmp / "happy_bin"
    check(compile_c(c_src, bin_path) == 0, "happy compile_c failed")
    ran = subprocess.run([str(bin_path)], capture_output=True, text=True, check=False)
    check(ran.returncode == 0 and ran.stdout == "6\n6\ntrue\ntrue\n3\n1\ntrue\n2\n3\n6\n", repr(ran.stdout))

    edge = tmp / "edge.lm"
    edge.write_text(
        "module edge\n\nstruct Point\n    x: i32\n    y: i32\n\n"
        "fn main() -> i32\n"
        "    print(2147483646 + 1)\n"
        "    print(Point { x: 3, y: 4 }.x + 1)\n"
        "    return 0\n",
        encoding="utf-8",
    )
    loaded_edge = load_program(str(edge))
    check(loaded_edge.program is not None and not verify(loaded_edge.program), "edge verify")
    edge_c = emit_c(loaded_edge.program)
    check("(lm_c_2147483646 + INT32_C(1))" in edge_c, edge_c)
    check("lm_add_i32(lm_c_2147483646" not in edge_c, edge_c)
    check("lm_add_i32" not in edge_c.split("int main", 1)[1], edge_c)

    assigned = tmp / "assigned.lm"
    assigned.write_text(
        "module assigned\n\nfn main() -> i32\n"
        "    let xs: []i32 = [1, 2]\n"
        "    print(len(xs) * 0)\n"
        "    let s: i32 = ∑ k ∈ 0..2, k\n"
        "    let k: i32 = 3\n"
        "    print(k + 1)\n"
        "    print(s)\n"
        "    let x: i32 = 1\n"
        "    forever\n"
        "        print(x + 1)\n"
        "        x = 100\n"
        "        return 0\n",
        encoding="utf-8",
    )
    loaded_assigned = load_program(str(assigned))
    check(
        loaded_assigned.program is not None and not verify(loaded_assigned.program),
        "assigned verify",
    )
    assigned_c = emit_c(loaded_assigned.program)
    check("lm_mul_i32" not in assigned_c.split("int main", 1)[1], assigned_c)
    check("lm_add_i32(v_x, INT32_C(1))" in assigned_c, assigned_c)

    same = tmp / "same_cmp.lm"
    same.write_text(
        "module same_cmp\n\n"
        "use helper\n\n"
        "struct Point\n    x: i32\n    y: i32\n\n"
        "fn bump(n: i32) -> i32\n    return n\n\n"
        "fn pair(a: i32, b: i32) -> i32\n    return a\n\n"
        "fn main() -> i32\n"
        "    let x: i32 = 1\n"
        "    let y: i32 = 2\n"
        "    let b: bool = true\n"
        "    let p: Point = Point { x: 1, y: 2 }\n"
        "    print(x == x)\n"
        "    print(x != x)\n"
        "    print(x < x)\n"
        "    print(x <= x)\n"
        "    print(x > x)\n"
        "    print(x >= x)\n"
        "    print(b <=> b)\n"
        "    print(!b == !b)\n"
        "    print(-1 == -1)\n"
        "    print(p.x == p.x)\n"
        "    print(x == y)\n"
        "    print(bump(1) > bump(1))\n"
        "    print((x == x) == (x == x))\n"
        "    print((x == bump(1)) == (x == bump(1)))\n"
        "    print(p.x == p.y)\n"
        "    print(bump(1) == pair(1, 2))\n"
        "    print(bump(1) == helper.bump(1))\n"
        "    return 0\n",
        encoding="utf-8",
    )
    (same.parent / "helper.lm").write_text(
        "module helper\n\nfn bump(n: i32) -> i32\n    return n\n",
        encoding="utf-8",
    )
    (same.parent / "helper.lmi").write_text(
        "module helper\n\nfn bump(n: i32) -> i32\n",
        encoding="utf-8",
    )
    loaded_same = load_program(str(same))
    check(loaded_same.program is not None and not verify(loaded_same.program), "same_cmp verify")
    same_c = emit_c(loaded_same.program)
    check(
        "v_x > v_x" not in same_c
        and "v_x == v_x" not in same_c
        and "lm_frame->v_x > lm_frame->v_x" not in same_c
        and "lm_frame->v_x == lm_frame->v_x" not in same_c,
        same_c,
    )
    check(
        "v_x == v_y" in same_c or "lm_frame->v_x == lm_frame->v_y" in same_c,
        same_c,
    )
    check(same_c.count("lm_same_u5f_cmp_bump") >= 2, same_c)
    same_bin = tmp / "same_cmp_bin"
    check(compile_c(same_c, same_bin) == 0, "same_cmp compile_c failed")
    same_ran = subprocess.run([str(same_bin)], capture_output=True, text=True, check=False)
    check(
        same_ran.returncode == 0
        and same_ran.stdout
        == "true\nfalse\nfalse\ntrue\nfalse\ntrue\ntrue\ntrue\ntrue\ntrue\nfalse\nfalse\ntrue\ntrue\nfalse\ntrue\ntrue\n",
        repr(same_ran.stdout),
    )
    check("!" not in same_c, same_c)
    check(
        "(v_p).x == (v_p).x" not in same_c
        and "(lm_frame->v_p).f_x == (lm_frame->v_p).f_x" not in same_c,
        same_c,
    )

    parsed_same = loaded_same.program.modules["same_cmp"].source
    main_fn = next(fn for fn in parsed_same.funcs if fn.name == "main")
    prints = [stmt.expr for stmt in main_fn.body if type(stmt).__name__ == "ExprStmt"]
    # print is a call statement; the compared operands sit under that call.
    eq_call = prints[0]
    ne_call = prints[1]
    diff_call = prints[10]
    bump_call = prints[11]
    check(_folded_compare(eq_call.args[0]) == "true", "x == x folds")
    check(_folded_compare(ne_call.args[0]) == "false", "x != x folds")
    check(_folded_compare(diff_call.args[0]) is None, "x == y stays open")
    check(_folded_compare(bump_call.args[0]) is None, "bump compare stays open")
    check(_expr_pure(eq_call.args[0].left), "name is pure")
    check(not _expr_pure(bump_call.args[0].left), "call is not pure")
    check(_same_expr(eq_call.args[0].left, eq_call.args[0].right), "same names")
    check(not _same_expr(diff_call.args[0].left, diff_call.args[0].right), "different names")
    check(not _same_expr(eq_call.args[0].left, bump_call.args[0].left), "name differs from call")
    not_cmp = prints[7].args[0]
    check(_expr_pure(not_cmp.left), "!b is pure")
    check(_folded_compare(not_cmp) == "true", "!b == !b folds")
    bool_cmp = prints[6].args[0]
    check(_folded_compare(bool_cmp) == "true", "b <=> b folds")
    check(_same_expr(bool_cmp.left, bool_cmp.right), "same bool names")
    nested_cmp = prints[12].args[0]
    check(_expr_pure(nested_cmp.left), "x == x is pure")
    check(_folded_compare(nested_cmp) == "true", "(x == x) == (x == x) folds")
    mixed_cmp = prints[13].args[0]
    check(not _expr_pure(mixed_cmp.left), "x == bump(1) is not pure")
    check(_folded_compare(mixed_cmp) is None, "impure nested compare stays open")
    field_diff = prints[14].args[0]
    check(not _same_expr(field_diff.left, field_diff.right), "p.x differs from p.y")
    call_diff = prints[15].args[0]
    check(not _same_expr(call_diff.left, call_diff.right), "bump differs from pair")
    check(_same_expr(bump_call.args[0].left, bump_call.args[0].right), "same calls")
    check(not _same_expr(bump_call.args[0].left, call_diff.right), "arity differs")
    select_cmp = prints[16].args[0]
    check(not _same_expr(select_cmp.left, select_cmp.right), "name call differs from select call")
    neg_cmp = prints[8].args[0]
    check(_same_expr(neg_cmp.left, neg_cmp.right), "-1 matches -1")
    check(not _same_expr(neg_cmp.left, eq_call.args[0].left), "unary differs from name")

    span = Span("oracle.lm", 1, 1)
    name_x = Name("x", span, "i32")
    check(not _expr_pure(Unary("-", name_x, span, "i32")), "minus of a name is not pure")
    one = Call(Name("bump", span), [IntLit(1, span, "i32")], span, "i32")
    two = Call(Name("bump", span), [IntLit(1, span, "i32"), IntLit(2, span, "i32")], span, "i32")
    check(not _same_expr(one, two), "same callee with different arity")
    check(_fits_i32(0, 0), "zero fits in i32")
    check(not _fits_i32(-2147483649, 0), "low end outside i32")
    check(not _fits_i32(0, 2147483648), "high end outside i32")
    check(_neg_range((3, 5)) == (-5, -3), "negation of a fitting range")
    check(
        _combine_expr(loaded_same.program, "same_cmp", Unary("-", name_x, span, "i32"), ["v_x"])
        == "lm_neg_i32(v_x)",
        "unary minus without an emitter keeps the helper",
    )

    none_prog = tmp / "none_lit.lm"
    none_prog.write_text(
        "module none_lit\n\nfn main() -> i32\n"
        "    let found: ?i32 = none\n"
        "    print(is_some(found))\n"
        "    return 0\n",
        encoding="utf-8",
    )
    loaded_none = load_program(str(none_prog))
    check(loaded_none.program is not None and not verify(loaded_none.program), "none verify")
    none_c = emit_c(loaded_none.program)
    check("false" in none_c, none_c)

    uninit = load_program("tests/fixtures/uninit.lm")
    check(uninit.program is not None, "uninit loads")
    try:
        emit_c(uninit.program)
    except Exception:
        pass

    # Interface checks
    for lmi_rel in ("examples/geom.lmi", "examples/math.lmi", "contracts/examples/lines.lmi"):
        lmi_path = ROOT / lmi_rel
        mod = parse(lmi_path.read_text(encoding="utf-8"), lmi_rel, interface=True)
        check(verify_interface(mod) == [], f"verify_interface {lmi_rel}")

    hello_loaded = load_program("examples/hello.lm")
    check(hello_loaded.program is not None and not verify(hello_loaded.program), "hello loads for facts")
    hello_facts = facts_from_program(hello_loaded.program)
    hello_lines = {row["args"][0]: row["value"] for row in hello_facts["facts"]["lines"]}
    hello_depth = {row["args"][0]: row["value"] for row in hello_facts["facts"]["depth"]}
    check(hello_lines.get("main") == 4, str(hello_lines))
    check(hello_depth.get("main") == 0, str(hello_depth))
    check(hello_facts["domains"]["Section"] == ["includes", "main"], str(hello_facts["domains"]))

    shapes_loaded = load_program("examples/shapes.lm")
    check(shapes_loaded.program is not None and not verify(shapes_loaded.program), "shapes loads for facts")
    shapes_facts = facts_from_program(shapes_loaded.program)
    shape_lines = {row["args"][0]: row["value"] for row in shapes_facts["facts"]["lines"]}
    shape_depth = {row["args"][0]: row["value"] for row in shapes_facts["facts"]["depth"]}
    check(shape_lines.get("lm_trap") == 9, str(shape_lines))
    check(shape_depth.get("lm_geom_sum_u5f_manhattan") == 2, str(shape_depth))
    check(
        shapes_facts["domains"]["Section"][:3] == ["includes", "constants", "types"],
        str(shapes_facts["domains"]),
    )
    reach_rows = {
        (row["args"][0], row["args"][1]): row["value"]
        for row in shapes_facts["facts"]["reach"]
    }
    check(reach_rows.get(("main", "lm_geom_manhattan")) is True, str(reach_rows))
    neg_calls = [
        row
        for row in shapes_facts["facts"]["calls"]
        if row["args"][1] == "lm_neg_i32" and row["value"]
    ]
    check(len(neg_calls) >= 1, str(shapes_facts["facts"]["calls"]))

    check(_const_name(0) == "lm_c_0", _const_name(0))
    check(_const_name(-2) == "lm_c_m2", _const_name(-2))
    check(_const_name(2) == "lm_c_2", _const_name(2))
    neg_prog = write_lm(
        "neg_lit",
        "module neg_lit\n\nfn main() -> i32\n    print(-2)\n    return 0\n",
    )
    loaded_neg = load_program(str(neg_prog))
    check(loaded_neg.program is not None and not verify(loaded_neg.program), "neg lit verify")
    neg_c = emit_c(loaded_neg.program)
    check("lm_c_m2" in neg_c, neg_c)

    span = Span("oracle", 1, 1)
    minus = Unary("-", IntLit(1, span), span)
    check(_expr_pure(minus), "minus literal is pure")
    check(_same_expr(StringLit("a", span), StringLit("a", span)), "same string")
    check(not _same_expr(StringLit("a", span), StringLit("b", span)), "different string")
    check(_div_trunc(-6, 3) == -2, str(_div_trunc(-6, 3)))
    check(_div_trunc(6, 3) == 2, str(_div_trunc(6, 3)))
    sub = Binary("-", IntLit(5, span), IntLit(2, span), span)
    check(_binary_range(sub, (5, 5), (2, 2)) == (3, 3), "subtract range")

    blank = FactLog()
    _record_lines(blank, "blank", ["void blank(void) {", "", "    return;", "}"])
    check(blank.funcs["blank"]["lines"] == 3, str(blank.funcs))

    same_facts = facts_from_program(loaded_same.program)
    check(same_facts["domains"]["Section"].count("types") == 1, str(same_facts["domains"]))
    check("constants" in same_facts["domains"]["Section"], str(same_facts["domains"]))
    same_lines = {row["args"][0]: row["value"] for row in same_facts["facts"]["lines"]}
    check(same_lines and max(same_lines.values()) <= 40, str(same_lines))
    check("lm_main_part_0" in same_c, same_c)
    check("static void lm_main_part_0(lm_main_frame *lm_frame) {\n}" not in same_c, same_c)

    bare = write_lm(
        "bare_split",
        "module bare_split\n\nfn main() -> i32\n"
        + "".join(f"    print({i})\n" for i in range(40))
        + "    return 0\n",
    )
    loaded_bare = load_program(str(bare))
    check(loaded_bare.program is not None and not verify(loaded_bare.program), "bare split verify")
    bare_c = emit_c(loaded_bare.program)
    check("lm_main_part_" in bare_c, bare_c)
    bare_facts = facts_from_program(loaded_bare.program)
    check("types" in bare_facts["domains"]["Section"], str(bare_facts["domains"]))
    bare_lines = {row["args"][0]: row["value"] for row in bare_facts["facts"]["lines"]}
    check(max(bare_lines.values()) <= 40, str(bare_lines))
    check(
        bare_facts["domains"]["Section"][:3] == ["includes", "constants", "types"],
        str(bare_facts["domains"]),
    )

    must_reject(
        "empty_note",
        "module empty_note\n\nfn add(a: i32, b: i32) -> i32\n    return a\n\nfn main() -> i32\n    return 0\n",
        "notation symbol is empty",
        "module empty_note\n\nfn add(a: i32, b: i32) -> i32\nnotation \"\" => add\n",
    )
    must_reject(
        "bad_note",
        "module bad_note\n\nfn add(a: i32, b: i32) -> i32\n    return a\n\nfn main() -> i32\n    return 0\n",
        "notation symbol ab is not a single operator symbol",
        "module bad_note\n\nfn add(a: i32, b: i32) -> i32\nnotation \"ab\" => add\n",
    )
    must_reject(
        "dup_dom",
        "module dup_dom\n\nfn main() -> i32\n    return 0\n",
        "type Fn is already defined",
        "module dup_dom\n\ndomain Fn\ndomain Fn\n",
    )
    must_reject(
        "let_bare",
        "module let_bare\n\nfn main() -> i32\n    let x\n    return 0\n",
        "let needs a type or a value",
    )
    let_infer = write_lm(
        "let_infer",
        "module let_infer\n\nfn main() -> i32\n    let x = 1\n    return x\n",
    )
    loaded_infer = load_program(str(let_infer))
    check(loaded_infer.program is not None and not verify(loaded_infer.program), "let infer")
    must_reject(
        "none_i32",
        "module none_i32\n\nfn main() -> i32\n    let x: i32 = none\n    return 0\n",
        "none needs an option type",
    )
    must_reject(
        "neg_min",
        "module neg_min\n\nfn main() -> i32\n    return -(2147483648)\n",
        "integer does not fit in i32",
    )
    import_dir = tmp / "import_ok"
    import_dir.mkdir()
    (import_dir / "import_ok.lm").write_text(
        "module import_ok\n\nuse helper\n\nfn main() -> i32\n    return helper.bump(true)\n",
        encoding="utf-8",
    )
    (import_dir / "helper.lm").write_text(
        "module helper\n\nfn bump(n: i32) -> i32\n    return n\n",
        encoding="utf-8",
    )
    (import_dir / "helper.lmi").write_text(
        "module helper\n\nfn bump(n: i32) -> i32\n",
        encoding="utf-8",
    )
    loaded_imp = load_program(str(import_dir / "import_ok.lm"))
    imp_diags = list(loaded_imp.diagnostics)
    if loaded_imp.program is not None and not imp_diags:
        imp_diags.extend(verify(loaded_imp.program))
    check(any("expected i32, found bool" in d.message for d in imp_diags), str(imp_diags))

    hello_fn = hello_loaded.program.modules["hello"].source.funcs[0]
    hello_keys = _called_keys("hello", hello_fn)
    check(("hello", "print") in hello_keys, str(hello_keys))

    span = Span("oracle", 1, 1)
    check(_same_expr(Name("a", span), Name("a", span)), "same name")
    check(not _same_expr(Name("a", span), Name("b", span)), "different name")
    check(
        _same_expr(Call(Name("f", span), [IntLit(1, span)], span), Call(Name("f", span), [IntLit(1, span)], span)),
        "same call",
    )
    check(
        not _same_expr(Call(Name("f", span), [IntLit(1, span)], span), Call(Name("g", span), [IntLit(1, span)], span)),
        "different call",
    )
    minus_name = Unary("-", Name("n", span), span)
    check(_subst_params(minus_name, hello_fn, []) == "(-(v_n))", _subst_params(minus_name, hello_fn, []))
    check(_subst_params(Unary("-", IntLit(2, span), span), hello_fn, []) == "lm_c_m2", "neg literal subst")

    none_prog = write_lm(
        "opt_zero",
        "module opt_zero\n\nfn main() -> i32\n    let x: ?i32 = none\n    print(is_some(x))\n    return 0\n",
    )
    loaded_none_zero = load_program(str(none_prog))
    check(loaded_none_zero.program is not None and not verify(loaded_none_zero.program), "option zero")
    none_zero_c = emit_c(loaded_none_zero.program)
    check("{ false, INT32_C(0) }" in none_zero_c, none_zero_c)

    or_prog = write_lm(
        "or_short",
        "module or_short\n\nfn main() -> i32\n    print(true || false)\n    return 0\n",
    )
    loaded_or = load_program(str(or_prog))
    check(loaded_or.program is not None and not verify(loaded_or.program), "or verify")
    or_c = emit_c(loaded_or.program)
    check("if (!" in or_c, or_c)

    walk_dir = tmp / "walk_sel"
    walk_dir.mkdir()
    (walk_dir / "walk_sel.lm").write_text(
        "module walk_sel\n\nuse helper\n\nfn main() -> i32\n    return helper.walk(2)\n",
        encoding="utf-8",
    )
    (walk_dir / "helper.lm").write_text(
        "module helper\n\nfn walk(n: i32) -> i32\n    decreases n\n    if n <= 0\n        return 0\n    return walk(n - 1)\n",
        encoding="utf-8",
    )
    (walk_dir / "helper.lmi").write_text(
        "module helper\n\nfn walk(n: i32) -> i32\n",
        encoding="utf-8",
    )
    loaded_walk = load_program(str(walk_dir / "walk_sel.lm"))
    check(loaded_walk.program is not None and not verify(loaded_walk.program), "walk select verify")
    walk_c = emit_c(loaded_walk.program)
    check("decreases measure did not fall" in walk_c, walk_c)

    range_prog = write_lm(
        "lit_range",
        "module lit_range\n\nfn main() -> i32\n    print(sum k in 0..2, k)\n    return 0\n",
    )
    loaded_range = load_program(str(range_prog))
    check(loaded_range.program is not None and not verify(loaded_range.program), "literal range")
    range_c = emit_c(loaded_range.program)
    check("lm_add_i32" not in range_c.split("int main", 1)[1], range_c)
"""


def _run_one_mutant(args: tuple[Mutant, int]) -> tuple[Mutant, str]:
    mutant, timeout_s = args
    with tempfile.TemporaryDirectory(prefix=f"lemma-mut-{mutant.mid}-") as directory:
        tmp = Path(directory)
        pkg = tmp / "lemma"
        pkg.mkdir()
        target_name = Path(mutant.rel_path).name
        for pyfile in SRC_LEMMA.glob("*.py"):
            dest = pkg / pyfile.name
            if pyfile.name == target_name:
                dest.write_text(mutant.mutated_source, encoding="utf-8")
            else:
                os.symlink(pyfile, dest)
        env = os.environ.copy()
        env["PYTHONPATH"] = str(tmp)
        env["LEMMA_ROOT"] = str(ROOT)
        try:
            proc = subprocess.run(
                [sys.executable, "-c", ORACLE_SCRIPT],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
            return mutant, ("killed" if proc.returncode != 0 else "survived")
        except subprocess.TimeoutExpired:
            return mutant, "timeout"


def _verify_baseline_oracle(timeout_s: int) -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    env["LEMMA_ROOT"] = str(ROOT)
    proc = subprocess.run(
        [sys.executable, "-c", ORACLE_SCRIPT],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"unmutated oracle failed (exit {proc.returncode}):\n{proc.stderr}\n{proc.stdout}"
        )


def _write_summary(
    mutants_total: int,
    killed: int,
    timeouts: int,
    survived: list[Mutant],
    score: float,
    min_score: float,
) -> None:
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if not step_summary:
        return
    lines = [
        "## Liturgy Guard — Mutation Testing",
        "",
        f"- Total mutants: {mutants_total}",
        f"- Killed: {killed}",
        f"- Timeouts (counted killed): {timeouts}",
        f"- Survived: {len(survived)}",
        f"- Mutation score: {score * 100:.1f}% (minimum {min_score * 100:.1f}%)",
        "",
    ]
    if survived:
        lines.extend(
            [
                "### Surviving mutants",
                "",
                "| ID | File | Line | Mutation |",
                "| --- | --- | --- | --- |",
            ]
        )
        for m in survived:
            lines.append(f"| M{m.mid} | `{m.rel_path}` | {m.lineno} | {m.description} |")
        lines.append("")
    with open(step_summary, "a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def main() -> int:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["mutate"]
    targets = list(cfg["targets"])
    seed = int(cfg["seed"])
    max_per_file = int(cfg["max_mutants_per_file"])
    min_score = float(cfg["min_score"])
    timeout_s = int(cfg["timeout_seconds"])

    _verify_baseline_oracle(timeout_s)
    mutants = generate_mutants(targets, seed, max_per_file)
    if not mutants:
        print("mutate: zero mutants generated", file=sys.stderr)
        return 1

    workers = max(1, min(os.cpu_count() or 2, 8))
    results: list[tuple[Mutant, str]] = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
        for res in pool.map(_run_one_mutant, [(m, timeout_s) for m in mutants]):
            results.append(res)

    killed = sum(1 for _m, st in results if st == "killed")
    timeouts = sum(1 for _m, st in results if st == "timeout")
    survived = [m for m, st in results if st == "survived"]
    total = len(results)
    score = (killed + timeouts) / total

    if survived:
        print("Surviving mutants:")
        for m in survived:
            print(f"  M{m.mid}  {m.rel_path}:{m.lineno}  {m.description}")

    print(
        f"mutate: score={score * 100:.1f}% (min={min_score * 100:.1f}%) "
        f"killed={killed} timeout={timeouts} survived={len(survived)} total={total}"
    )
    _write_summary(total, killed, timeouts, survived, score, min_score)
    if score < min_score:
        print(
            f"mutate: FAIL score {score * 100:.1f}% is below minimum {min_score * 100:.1f}%",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
