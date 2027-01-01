#!/usr/bin/env python3
"""Seeded property-based differential test: Python lemma vs Rust stage0/lemma0.

Proves INV-1: both compilers agree on program output for well-typed programs
and refuse the same ill-typed programs. Prints the smallest failing program
when a counterexample is found.
"""

from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "liturgy-guard.json"
LEMMA0 = ROOT / "stage0" / "target" / "release" / "lemma0"


@dataclass
class RunResult:
    ok: bool
    reason: str


def _compile_trap_exit(c_path: Path, binary: Path) -> subprocess.CompletedProcess[str]:
    compiler = shutil.which("cc") or shutil.which("gcc")
    if compiler is None:
        return subprocess.CompletedProcess([], 1, "", "C compiler not found")
    return subprocess.run(
        [
            compiler,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-function",
            "-Wno-unused-variable",
            "-Wno-unused-parameter",
            "-DLM_TRAP_EXIT=1",
            "-o",
            str(binary),
            str(c_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def ensure_lemma0() -> Path:
    if LEMMA0.is_file():
        return LEMMA0
    cargo = shutil.which("cargo")
    if cargo is None:
        raise RuntimeError("stage0/target/release/lemma0 is missing and cargo is not installed")
    print("pbt: building stage0/target/release/lemma0 with cargo build --release...")
    proc = subprocess.run(
        [cargo, "build", "--release"],
        cwd=ROOT / "stage0",
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"cargo build --release failed:\n{proc.stderr}")
    if not LEMMA0.is_file():
        raise RuntimeError("cargo build succeeded but lemma0 binary is missing")
    return LEMMA0


def _gen_i32_expr(rng: random.Random, int_vars: list[str], depth: int = 0) -> str:
    if depth >= 2 or (depth > 0 and rng.random() < 0.45):
        if int_vars and rng.random() < 0.5:
            return rng.choice(int_vars)
        return str(rng.randint(0, 12))
    choice = rng.choice(["lit", "var", "add", "sub", "mul", "div", "mod", "neg"])
    if choice == "lit" or (choice == "var" and not int_vars):
        return str(rng.randint(0, 12))
    if choice == "var":
        return rng.choice(int_vars)
    if choice == "neg":
        sub = _gen_i32_expr(rng, int_vars, depth + 1)
        return f"(-({sub}))"
    left = _gen_i32_expr(rng, int_vars, depth + 1)
    if choice in {"div", "mod"}:
        divisor = rng.randint(1, 7)
        op = "/" if choice == "div" else "%"
        return f"(({left}) {op} {divisor})"
    if choice == "mul":
        # Keep factors bounded to stay well inside signed i32 range.
        factor = rng.randint(-7, 7)
        return f"(({left}) * ({factor}))"
    right = _gen_i32_expr(rng, int_vars, depth + 1)
    op = {"add": "+", "sub": "-"}[choice]
    return f"(({left}) {op} ({right}))"


def _gen_bool_expr(rng: random.Random, int_vars: list[str], bool_vars: list[str], depth: int = 0) -> str:
    if depth >= 2:
        if bool_vars and rng.random() < 0.5:
            return rng.choice(bool_vars)
        return rng.choice(["true", "false"])
    choice = rng.choice(["cmp", "not", "logic", "lit"])
    if choice == "lit":
        if bool_vars and rng.random() < 0.5:
            return rng.choice(bool_vars)
        return rng.choice(["true", "false"])
    if choice == "cmp":
        a = _gen_i32_expr(rng, int_vars, 1)
        b = _gen_i32_expr(rng, int_vars, 1)
        op = rng.choice(["==", "!=", "<", "<=", ">", ">="])
        return f"(({a}) {op} ({b}))"
    if choice == "not":
        return f"(!({_gen_bool_expr(rng, int_vars, bool_vars, depth + 1)}))"
    a = _gen_bool_expr(rng, int_vars, bool_vars, depth + 1)
    b = _gen_bool_expr(rng, int_vars, bool_vars, depth + 1)
    op = rng.choice(["&&", "||"])
    return f"(({a}) {op} ({b}))"


def generate_well_typed(rng: random.Random, index: int) -> str:
    mod_name = "prog"
    lines: list[str] = [f"module {mod_name}", ""]
    use_struct = rng.random() < 0.75
    if use_struct:
        lines.extend(["struct Pair", "    a: i32", "    b: i32", ""])

    lines.append("fn main() -> i32")
    int_vars: list[str] = []
    bool_vars: list[str] = []

    n_ints = rng.randint(2, 4)
    for k in range(n_ints):
        v = f"x{k}"
        expr = _gen_i32_expr(rng, int_vars, 0)
        lines.append(f"    let {v}: i32 = {expr}")
        int_vars.append(v)

    n_bools = rng.randint(1, 2)
    for k in range(n_bools):
        v = f"b{k}"
        expr = _gen_bool_expr(rng, int_vars, bool_vars, 0)
        lines.append(f"    let {v}: bool = {expr}")
        bool_vars.append(v)

    if use_struct:
        e1 = _gen_i32_expr(rng, int_vars, 1)
        e2 = _gen_i32_expr(rng, int_vars, 1)
        lines.append(f"    let p: Pair = Pair {{ a: {e1}, b: {e2} }}")
        lines.append("    let psum: i32 = p.a + p.b")
        int_vars.append("psum")

    slice_len = rng.randint(2, 4)
    elems = [_gen_i32_expr(rng, int_vars, 1) for _ in range(slice_len)]
    lines.append(f"    let xs: []i32 = [{', '.join(elems)}]")
    pick = rng.randint(0, slice_len - 1)
    lines.append(f"    let picked: i32 = xs[{pick}]")
    int_vars.append("picked")

    cond = _gen_bool_expr(rng, int_vars, bool_vars, 0)
    t_expr = _gen_i32_expr(rng, int_vars, 1)
    f_expr = _gen_i32_expr(rng, int_vars, 1)
    lines.extend(
        [
            "    let chosen: i32 = 0",
            f"    if {cond}",
            f"        chosen = {t_expr}",
            "    else",
            f"        chosen = {f_expr}",
        ]
    )
    int_vars.append("chosen")

    for v in int_vars:
        lines.append(f"    print({v})")
    for v in bool_vars:
        lines.append(f"    print({v})")
    lines.append("    return 0")
    return "\n".join(lines) + "\n"


def generate_ill_typed(rng: random.Random, index: int) -> str:
    mod_name = "bad"
    kind = index % 9
    n = rng.randint(1, 30)
    if kind == 0:
        return f"module {mod_name}\n\nfn main() -> i32\n    let x: i32 = true\n    return x\n"
    if kind == 1:
        return f"module {mod_name}\n\nfn main() -> i32\n    let b: bool = {n}\n    print(b)\n    return 0\n"
    if kind == 2:
        return (
            f"module {mod_name}\n\nfn main() -> i32\n"
            f"    if {n}\n        return 1\n    return 0\n"
        )
    if kind == 3:
        return f"module {mod_name}\n\nfn main() -> i32\n    return false\n"
    if kind == 4:
        return (
            f"module {mod_name}\n\nstruct Pair\n    a: i32\n    b: i32\n\n"
            f"fn main() -> i32\n    let p: Pair = Pair {{ a: {n} }}\n    return p.a\n"
        )
    if kind == 5:
        return (
            f"module {mod_name}\n\nfn main() -> i32\n"
            f"    let xs: []i32 = [{n}, 2]\n"
            f"    let v: i32 = xs[true]\n"
            f"    return v\n"
        )
    if kind == 6:
        return (
            f"module {mod_name}\n\nfn main() -> i32\n"
            f"    let x: i32 = ghost_{n}\n"
            f"    return x\n"
        )
    if kind == 7:
        return (
            f"module {mod_name}\n\nfn main() -> i32\n"
            f"    let u: i32\n"
            f"    print(u)\n"
            f"    return 0\n"
        )
    return (
        f"module {mod_name}\n\nfn main() -> i32\n"
        f"    let x: i32 = {n} / 0\n"
        f"    return x\n"
    )


def check_well_typed_case(source: str, lemma0: Path, work: Path) -> RunResult:
    lm = work / "prog.lm"
    py_bin = work / "prog_py"
    rs_bin = work / "prog_rs"
    lm.write_text(source, encoding="utf-8")

    py_build = subprocess.run(
        ["./lemma", "build", str(lm), "-o", str(py_bin)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    rs_build = subprocess.run(
        [str(lemma0), "build", str(lm), "-o", str(rs_bin)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if py_build.returncode != 0 or rs_build.returncode != 0:
        return RunResult(
            False,
            f"build failed: python={py_build.returncode} ({py_build.stderr.strip()}) "
            f"rust={rs_build.returncode} ({rs_build.stderr.strip()})",
        )
    py_c = work / "prog_py.c"
    rs_c = work / "prog_rs.c"
    # Rebuild from the emitted C so a runtime trap exits without SIGABRT.
    for binary, c_path, builder in (
        (py_bin, py_c, ["./lemma", "build", str(lm), "-o", str(py_bin), "--emit-c", str(py_c)]),
        (rs_bin, rs_c, [str(lemma0), "build", str(lm), "-o", str(rs_bin), "--emit-c", str(rs_c)]),
    ):
        emitted = subprocess.run(builder, cwd=ROOT, capture_output=True, text=True, check=False)
        if emitted.returncode != 0:
            return RunResult(False, emitted.stderr.strip() or "emit failed")
        compiled = _compile_trap_exit(c_path, binary)
        if compiled.returncode != 0:
            return RunResult(False, compiled.stderr.strip() or "trap-exit compile failed")
    py_run = subprocess.run([str(py_bin)], capture_output=True, text=True, check=False)
    rs_run = subprocess.run([str(rs_bin)], capture_output=True, text=True, check=False)
    if (
        py_run.returncode != rs_run.returncode
        or py_run.stdout != rs_run.stdout
        or py_run.stderr != rs_run.stderr
    ):
        return RunResult(
            False,
            f"output mismatch: python=({py_run.returncode}, {py_run.stdout!r}) "
            f"rust=({rs_run.returncode}, {rs_run.stdout!r})",
        )
    return RunResult(True, "")


def check_ill_typed_case(source: str, lemma0: Path, work: Path) -> RunResult:
    lm = work / "bad.lm"
    py_bin = work / "bad_py"
    rs_bin = work / "bad_rs"
    lm.write_text(source, encoding="utf-8")

    py_build = subprocess.run(
        ["./lemma", "build", str(lm), "-o", str(py_bin)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    rs_build = subprocess.run(
        [str(lemma0), "build", str(lm), "-o", str(rs_bin)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if py_build.returncode == 0 or rs_build.returncode == 0:
        return RunResult(
            False,
            f"ill-typed program not refused by both: python={py_build.returncode} rust={rs_build.returncode}",
        )
    if py_bin.exists() or rs_bin.exists():
        return RunResult(False, "refused ill-typed program emitted a binary")
    return RunResult(True, "")


def shrink_program(source: str, check_fn, lemma0: Path, work: Path, expect_valid: bool) -> str:
    """Line-deletion shrinker that preserves the failure class."""
    sys.path.insert(0, str(ROOT / "src"))
    from lemma.check import verify
    from lemma.load import load_program

    best = source
    lines = best.splitlines()
    changed = True
    while changed:
        changed = False
        for i in range(len(lines) - 1, -1, -1):
            stripped = lines[i].strip()
            if (
                lines[i].startswith("module ")
                or lines[i].startswith("fn main")
                or stripped == "return 0"
            ):
                continue
            candidate_lines = lines[:i] + lines[i + 1 :]
            candidate = "\n".join(candidate_lines) + "\n"
            sub_dir = work / f"shrink_{len(candidate_lines)}_{i}"
            sub_dir.mkdir(parents=True, exist_ok=True)
            if expect_valid:
                probe = sub_dir / "prog.lm"
                probe.write_text(candidate, encoding="utf-8")
                loaded = load_program(str(probe))
                if loaded.program is None or loaded.diagnostics or verify(loaded.program):
                    continue
            res = check_fn(candidate, lemma0, sub_dir)
            if not res.ok:
                best = candidate
                lines = candidate_lines
                changed = True
                break
    return best


PINNED_SELF_CMP_ISSUE_40 = (
    "module self_cmp\n\n"
    "fn main() -> i32\n"
    "    let x: i32 = 1\n"
    "    if x > x\n"
    "        return 1\n"
    "    return 0\n"
)


def check_pinned_self_comparison_issue_40(lemma0: Path, work: Path) -> RunResult:
    """The #40 self-comparison must compile and both binaries must agree."""
    sys.path.insert(0, str(ROOT / "src"))
    from lemma.check import verify
    from lemma.load import load_program

    lm = work / "self_cmp.lm"
    py_bin = work / "self_cmp_py"
    rs_bin = work / "self_cmp_rs"
    lm.write_text(PINNED_SELF_CMP_ISSUE_40, encoding="utf-8")

    loaded = load_program(str(lm))
    verify_diags = verify(loaded.program) if loaded.program is not None else []
    if loaded.program is None or loaded.diagnostics or verify_diags:
        return RunResult(
            False,
            f"pinned #40 case is unexpectedly ill-typed: load={loaded.diagnostics} verify={verify_diags}",
        )

    py_build = subprocess.run(
        ["./lemma", "build", str(lm), "-o", str(py_bin)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    rs_build = subprocess.run(
        [str(lemma0), "build", str(lm), "-o", str(rs_bin)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if py_build.returncode != 0 or rs_build.returncode != 0:
        return RunResult(
            False,
            "pinned #40 self-comparison failed to compile: "
            f"python={py_build.stderr.strip()!r} rust={rs_build.stderr.strip()!r}",
        )
    py_ran = subprocess.run([str(py_bin)], capture_output=True, text=True, check=False)
    rs_ran = subprocess.run([str(rs_bin)], capture_output=True, text=True, check=False)
    if py_ran.returncode != 0 or rs_ran.returncode != 0 or py_ran.stdout != rs_ran.stdout:
        return RunResult(
            False,
            "pinned #40 self-comparison binaries disagreed: "
            f"python={py_ran.returncode}/{py_ran.stdout!r} rust={rs_ran.returncode}/{rs_ran.stdout!r}",
        )
    return RunResult(True, "")


def test_inv_1_ddc_agreement() -> int:
    """Covers INV-1."""
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["pbt"]
    seed = int(cfg["seed"])
    well_count = int(cfg["well_typed_count"])
    ill_count = int(cfg["ill_typed_count"])
    if well_count <= 0 or ill_count <= 0:
        print("pbt: counts must be > 0", file=sys.stderr)
        return 1

    lemma0 = ensure_lemma0()
    rng = random.Random(seed)
    with tempfile.TemporaryDirectory(prefix="lemma-pbt-") as directory:
        root_tmp = Path(directory)

        pin_dir = root_tmp / "pinned_issue_40"
        pin_dir.mkdir()
        pin_res = check_pinned_self_comparison_issue_40(lemma0, pin_dir)
        if not pin_res.ok:
            print(f"pbt: FAIL pinned issue #40 check: {pin_res.reason}", file=sys.stderr)
            return 1

        for i in range(well_count):
            src = generate_well_typed(rng, i)
            case_dir = root_tmp / f"ok_{i}"
            case_dir.mkdir()
            res = check_well_typed_case(src, lemma0, case_dir)
            if not res.ok:
                smallest = shrink_program(
                    src, check_well_typed_case, lemma0, root_tmp, expect_valid=True
                )
                print(f"pbt: FAIL well-typed case #{i}: {res.reason}", file=sys.stderr)
                print("--- smallest failing program ---", file=sys.stderr)
                print(smallest, file=sys.stderr)
                return 1

        for i in range(ill_count):
            src = generate_ill_typed(rng, i)
            case_dir = root_tmp / f"bad_{i}"
            case_dir.mkdir()
            res = check_ill_typed_case(src, lemma0, case_dir)
            if not res.ok:
                smallest = shrink_program(
                    src, check_ill_typed_case, lemma0, root_tmp, expect_valid=False
                )
                print(f"pbt: FAIL ill-typed case #{i}: {res.reason}", file=sys.stderr)
                print("--- smallest failing program ---", file=sys.stderr)
                print(smallest, file=sys.stderr)
                return 1

    print(
        f"pbt: seed={seed} well_typed={well_count} ill_typed={ill_count} "
        f"pinned_issue_40=1 total={well_count + ill_count + 1} passed (INV-1)"
    )
    return 0


def main() -> int:
    return test_inv_1_ddc_agreement()


if __name__ == "__main__":
    raise SystemExit(main())
