#!/usr/bin/env python3
"""Model-based tests walking the Lemma compiler pipeline state machine and invariants."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from lemma.check import verify
from lemma.emit import emit_c
from lemma.load import load_program


@dataclass(frozen=True)
class Transition:
    tid: str
    src: str
    dst: str
    expected_exit: int


PIPELINE_STATES = {
    "source",
    "parsed",
    "checked",
    "emitted_c",
    "built_binary",
    "failed_read",
    "failed_lex",
    "failed_parse",
    "failed_check",
    "failed_emit_write",
    "failed_cc",
}

TRANSITIONS: dict[str, Transition] = {
    "T-source-read-fail": Transition("T-source-read-fail", "source", "failed_read", 1),
    "T-source-lex-fail": Transition("T-source-lex-fail", "source", "failed_lex", 1),
    "T-source-parse-fail": Transition("T-source-parse-fail", "source", "failed_parse", 1),
    "T-source-parsed": Transition("T-source-parsed", "source", "parsed", 0),
    "T-parsed-check-fail": Transition("T-parsed-check-fail", "parsed", "failed_check", 1),
    "T-parsed-checked": Transition("T-parsed-checked", "parsed", "checked", 0),
    "T-checked-emit-fail": Transition("T-checked-emit-fail", "checked", "failed_emit_write", 1),
    "T-checked-emitted": Transition("T-checked-emitted", "checked", "emitted_c", 0),
    "T-emitted-cc-fail": Transition("T-emitted-cc-fail", "emitted_c", "failed_cc", 1),
    "T-emitted-built": Transition("T-emitted-built", "emitted_c", "built_binary", 0),
}


def expect(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _run(args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, env=env, check=False)


def _rebuild_trap_exit(binary: Path, c_path: Path) -> None:
    compiler = shutil.which("cc") or shutil.which("gcc")
    expect(compiler is not None, "C compiler not found")
    proc = _run(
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
        ]
    )
    expect(proc.returncode == 0, proc.stderr)


def _write_lm(tmp: Path, name: str, source: str) -> Path:
    path = tmp / f"{name}.lm"
    path.write_text(source, encoding="utf-8")
    return path


def _make_sentinel_cc(tmp: Path, tag: str) -> tuple[dict[str, str], Path]:
    bindir = tmp / f"bin_{tag}"
    bindir.mkdir(exist_ok=True)
    marker = tmp / f"cc_called_{tag}"
    script = f"#!/bin/sh\ntouch {shlex.quote(str(marker))}\nexit 1\n"
    for tool in ("cc", "gcc"):
        p = bindir / tool
        p.write_text(script, encoding="utf-8")
        p.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    return env, marker


# --- Pipeline state transitions (docs/invariants.md) ---

def test_t_source_read_fail(tmp: Path) -> None:
    """Covers T-source-read-fail."""
    tr = TRANSITIONS["T-source-read-fail"]
    out = tmp / "read_fail_bin"
    missing = tmp / "missing.lm"
    proc = _run(["./lemma", "build", str(missing), "-o", str(out)])
    expect(proc.returncode == tr.expected_exit, proc.stderr)
    expect("cannot read" in proc.stderr, proc.stderr)
    expect(not out.exists(), "missing source wrote a binary")

    bad_ext = tmp / "not_lemma.txt"
    bad_ext.write_text("module x\n", encoding="utf-8")
    proc2 = _run(["./lemma", "build", str(bad_ext), "-o", str(out)])
    expect(proc2.returncode == tr.expected_exit, proc2.stderr)
    expect("expected a .lm source file" in proc2.stderr, proc2.stderr)
    expect(not out.exists(), "wrong extension wrote a binary")


def test_t_source_lex_fail(tmp: Path) -> None:
    """Covers T-source-lex-fail."""
    tr = TRANSITIONS["T-source-lex-fail"]
    src = _write_lm(tmp, "lex_fail", "module lex_fail\n\nfn main() -> i32\n    return \\nope\n")
    out = tmp / "lex_fail_bin"
    proc = _run(["./lemma", "build", str(src), "-o", str(out)])
    expect(proc.returncode == tr.expected_exit, proc.stderr)
    expect("unknown escape" in proc.stderr, proc.stderr)
    expect(not out.exists(), "lex failure wrote a binary")


def test_t_source_parse_fail(tmp: Path) -> None:
    """Covers T-source-parse-fail."""
    tr = TRANSITIONS["T-source-parse-fail"]
    out = tmp / "parse_fail_bin"
    proc = _run(["./lemma", "build", "tests/fixtures/syntax.lm", "-o", str(out)])
    expect(proc.returncode == tr.expected_exit, proc.stderr)
    expect("expected a declaration" in proc.stderr, proc.stderr)
    expect(not out.exists(), "parse failure wrote a binary")


def test_t_source_parsed(tmp: Path) -> None:
    """Covers T-source-parsed."""
    tr = TRANSITIONS["T-source-parsed"]
    loaded = load_program("examples/hello.lm")
    expect(loaded.diagnostics == [], str(loaded.diagnostics))
    expect(loaded.program is not None, "load_program returned None")
    proc = _run(["./lemma", "parse", "examples/hello.lm"])
    expect(proc.returncode == tr.expected_exit, proc.stderr)
    expect("module hello" in proc.stdout, proc.stdout)


def test_t_parsed_check_fail(tmp: Path) -> None:
    """Covers T-parsed-check-fail."""
    tr = TRANSITIONS["T-parsed-check-fail"]
    loaded = load_program("examples/bad.lm")
    expect(loaded.program is not None, "bad.lm should parse before check")
    diags = verify(loaded.program)
    expect(len(diags) > 0, "verify accepted bad.lm")
    out = tmp / "check_fail_bin"
    c_out = tmp / "check_fail.c"
    proc = _run(["./lemma", "build", "examples/bad.lm", "-o", str(out), "--emit-c", str(c_out)])
    expect(proc.returncode == tr.expected_exit, proc.stderr)
    expect(not c_out.exists(), "check failure wrote C output")
    expect(not out.exists(), "check failure wrote binary")


def test_t_parsed_checked(tmp: Path) -> None:
    """Covers T-parsed-checked."""
    tr = TRANSITIONS["T-parsed-checked"]
    loaded = load_program("examples/calc.lm")
    expect(loaded.program is not None, str(loaded.diagnostics))
    diags = verify(loaded.program)
    expect(diags == [], str(diags))
    expect(tr.expected_exit == 0, "checked exit must be 0")


def test_t_checked_emit_fail(tmp: Path) -> None:
    """Covers T-checked-emit-fail."""
    tr = TRANSITIONS["T-checked-emit-fail"]
    unwritable_dir = tmp / "is_a_directory"
    unwritable_dir.mkdir()
    out = tmp / "emit_fail_bin"
    proc = _run(
        ["./lemma", "build", "examples/hello.lm", "-o", str(out), "--emit-c", str(unwritable_dir)]
    )
    expect(proc.returncode == tr.expected_exit, proc.stderr)
    expect("cannot write C" in proc.stderr, proc.stderr)
    expect(not out.exists(), "emit-c write failure created binary")


def test_t_checked_emitted(tmp: Path) -> None:
    """Covers T-checked-emitted."""
    tr = TRANSITIONS["T-checked-emitted"]
    out = tmp / "emitted_bin"
    c_out = tmp / "emitted.c"
    proc = _run(
        ["./lemma", "build", "examples/hello.lm", "-o", str(out), "--emit-c", str(c_out)]
    )
    expect(proc.returncode == tr.expected_exit, proc.stderr)
    expect(c_out.is_file(), "emit-c file missing")
    expect("int main(void)" in c_out.read_text(encoding="utf-8"), "generated C missing main")


def test_t_emitted_cc_fail(tmp: Path) -> None:
    """Covers T-emitted-cc-fail."""
    tr = TRANSITIONS["T-emitted-cc-fail"]
    env, marker = _make_sentinel_cc(tmp, "cc_fail")
    out = tmp / "cc_fail_bin"
    proc = _run(["./lemma", "build", "examples/hello.lm", "-o", str(out)], env=env)
    expect(proc.returncode == tr.expected_exit, proc.stderr)
    expect(marker.exists(), "cc was not invoked after check passed")
    expect(not out.exists(), "failing cc left an output binary")


def test_t_emitted_built(tmp: Path) -> None:
    """Covers T-emitted-built."""
    tr = TRANSITIONS["T-emitted-built"]
    out = tmp / "built_hello"
    proc = _run(["./lemma", "build", "examples/hello.lm", "-o", str(out)])
    expect(proc.returncode == tr.expected_exit, proc.stderr)
    expect(out.is_file(), "output binary missing")
    ran = _run([str(out)])
    expect(ran.returncode == 0 and ran.stdout == "hello\n", repr(ran.stdout))
    checked = _run(["./lemma", "check-bin", str(out)])
    expect(checked.returncode == 0, checked.stdout + checked.stderr)


# --- Invariants (docs/invariants.md) ---

def test_inv_2_golden_emit_unchanged(tmp: Path) -> None:
    """Covers INV-2."""
    golden_dir = ROOT / "tests" / "golden" / "emit"
    golden_files = sorted(golden_dir.glob("*.c"))
    expect(len(golden_files) >= 5, f"expected >=5 golden files, found {len(golden_files)}")
    for gpath in golden_files:
        name = gpath.stem
        loaded = load_program(f"bench/corpus/{name}.lm")
        expect(loaded.program is not None, f"{name}: {loaded.diagnostics}")
        expect(verify(loaded.program) == [], f"{name}: verify failed")
        actual = emit_c(loaded.program)
        expected = gpath.read_text(encoding="utf-8")
        expect(actual == expected, f"INV-2 violated: emit output drifted for {name}")


def test_inv_3_slice_bounds_checked(tmp: Path) -> None:
    """Covers INV-3."""
    for label, idx_expr in (("high", "5"), ("neg", "0 - 1")):
        src = _write_lm(
            tmp,
            f"oob_{label}",
            f"module oob_{label}\n\nfn main() -> i32\n"
            f"    let xs: []i32 = [10, 20, 30]\n"
            f"    let v: i32 = xs[{idx_expr}]\n"
            f"    print(v)\n"
            f"    return 0\n",
        )
        binary = tmp / f"oob_{label}_bin"
        c_path = tmp / f"oob_{label}.c"
        built = _run(["./lemma", "build", str(src), "-o", str(binary), "--emit-c", str(c_path)])
        expect(built.returncode == 0, built.stderr)
        checked = _run(["./lemma", "check-bin", str(binary)])
        expect(checked.returncode == 0, checked.stdout + checked.stderr)
        _rebuild_trap_exit(binary, c_path)
        ran = _run([str(binary)])
        expect(ran.returncode != 0, f"INV-3 violated: {label} index did not trap")
        expect("out of bounds" in ran.stderr, ran.stderr)


def test_inv_4_recursion_requires_decreases(tmp: Path) -> None:
    """Covers INV-4."""
    direct = _write_lm(
        tmp,
        "rec_missing",
        "module rec_missing\n\n"
        "fn f(n: i32) -> i32\n"
        "    if n <= 0\n"
        "        return 0\n"
        "    return 1 + f(n - 1)\n\n"
        "fn main() -> i32\n"
        "    return f(3)\n",
    )
    out = tmp / "rec_missing_bin"
    proc = _run(["./lemma", "build", str(direct), "-o", str(out)])
    expect(proc.returncode == 1, "direct recursion without decreases compiled")
    expect("decreases" in proc.stderr, proc.stderr)
    expect(not out.exists(), "refused recursion wrote a binary")

    mutual = _write_lm(
        tmp,
        "mutual_missing",
        "module mutual_missing\n\n"
        "fn a(n: i32) -> i32\n"
        "    if n <= 0\n"
        "        return 0\n"
        "    return b(n - 1)\n\n"
        "fn b(n: i32) -> i32\n"
        "    if n <= 0\n"
        "        return 0\n"
        "    return a(n - 1)\n\n"
        "fn main() -> i32\n"
        "    return a(2)\n",
    )
    proc2 = _run(["./lemma", "build", str(mutual), "-o", str(tmp / "mutual_bin")])
    expect(proc2.returncode == 1, "mutual recursion without decreases compiled")
    expect("decreases" in proc2.stderr, proc2.stderr)

    good = _write_lm(
        tmp,
        "rec_ok",
        "module rec_ok\n\n"
        "fn f(n: i32) -> i32\n"
        "    decreases n\n"
        "    if n <= 0\n"
        "        return 0\n"
        "    return 1 + f(n - 1)\n\n"
        "fn main() -> i32\n"
        "    print(f(4))\n"
        "    return 0\n",
    )
    good_bin = tmp / "rec_ok_bin"
    proc3 = _run(["./lemma", "build", str(good), "-o", str(good_bin)])
    expect(proc3.returncode == 0, proc3.stderr)
    ran = _run([str(good_bin)])
    expect(ran.returncode == 0 and ran.stdout == "4\n", repr(ran.stdout))


def test_inv_5_check_contract_rejects_missing_or_empty(tmp: Path) -> None:
    """Covers INV-5."""
    spec = tmp / "inv5.lmi"
    spec.write_text(
        "module inv5\n\ndomain Fn\n\nfn lines(f: Fn) -> Nat\n\n"
        "invariant nonneg: forall f: Fn. lines(f) >= 0\n",
        encoding="utf-8",
    )
    missing_facts = tmp / "inv5_missing.json"
    missing_facts.write_text('{"domains": {"Fn": ["main"]}, "facts": {}}\n', encoding="utf-8")
    proc1 = _run(["./lemma", "check-contract", str(spec), "--facts", str(missing_facts)])
    expect(proc1.returncode == 2, proc1.stdout + proc1.stderr)
    expect("holds over facts" not in proc1.stdout, proc1.stdout)

    empty_domain = tmp / "inv5_empty.json"
    empty_domain.write_text('{"domains": {"Fn": []}, "facts": {"lines": []}}\n', encoding="utf-8")
    proc2 = _run(["./lemma", "check-contract", str(spec), "--facts", str(empty_domain)])
    expect(proc2.returncode == 2, proc2.stdout + proc2.stderr)
    expect("holds over facts" not in proc2.stdout, proc2.stdout)


def test_inv_6_signed_overflow(tmp: Path) -> None:
    """Covers INV-6 (runtime overflow trap and check-contract overflow exclusion)."""
    src = _write_lm(
        tmp,
        "ovf_sum",
        "module ovf_sum\n\nfn main() -> i32\n    return ∑ i ∈ 0..3, 2000000000\n",
    )
    binary = tmp / "ovf_sum_bin"
    c_path = tmp / "ovf_sum.c"
    built = _run(["./lemma", "build", str(src), "-o", str(binary), "--emit-c", str(c_path)])
    expect(built.returncode == 0, built.stderr)
    _rebuild_trap_exit(binary, c_path)
    ran = _run([str(binary)])
    expect(ran.returncode != 0, "fold signed overflow did not trap")
    expect("integer overflow" in ran.stderr, ran.stderr)

    math_proc = _run(
        [
            "./lemma",
            "check-contract",
            "contracts/examples/math.lmi",
            "--program",
            "contracts/examples/math.lm",
        ]
    )
    expect(math_proc.returncode == 0, math_proc.stdout + math_proc.stderr)
    expect("add_comm: proven" in math_proc.stdout, math_proc.stdout)
    expect("signed overflow (UB)" not in math_proc.stdout, math_proc.stdout)

    add_src = _write_lm(
        tmp,
        "ovf_add",
        "module ovf_add\n\nfn main() -> i32\n    return 2147483647 + 1\n",
    )
    add_bin = tmp / "ovf_add_bin"
    add_c = tmp / "ovf_add.c"
    add_built = _run(["./lemma", "build", str(add_src), "-o", str(add_bin), "--emit-c", str(add_c)])
    expect(add_built.returncode == 0, add_built.stderr)
    _rebuild_trap_exit(add_bin, add_c)
    add_ran = _run([str(add_bin)])
    expect(add_ran.returncode != 0, "ordinary signed overflow did not trap")
    expect("integer overflow" in add_ran.stderr, add_ran.stderr)

    # Check unary negation, multiplication, and control-flow/operator paths in --program mode.
    prog = _write_lm(
        tmp,
        "ovf_ops",
        "module ovf_ops\n\n"
        "fn helper(x: i32) -> i32\n"
        "    return x + 1\n\n"
        "fn neg_ovf(a: i32) -> i32\n"
        "    return -a\n\n"
        "fn mul_ovf(a: i32, b: i32) -> i32\n"
        "    let t: i32 = a\n"
        "    t = t * b\n"
        "    if b == 0\n"
        "        return 0\n"
        "    return t\n\n"
        "fn mix_ops(a: i32, b: i32, flag: bool) -> i32\n"
        "    let c: bool = (!flag && a < b) || (flag && a > b) || (a <= b && a >= b) || (a != b)\n"
        "    if c\n"
        "        return helper((a / 2) + (b % 3) - (-1))\n"
        "    else\n"
        "        return helper(a)\n",
    )
    spec = tmp / "ovf_ops.lmi"
    spec.write_text(
        "module ovf_ops\n\n"
        "fn neg_ovf(a: i32) -> i32\n"
        "fn mul_ovf(a: i32, b: i32) -> i32\n"
        "fn mix_ops(a: i32, b: i32, flag: bool) -> i32\n\n"
        "invariant neg_twice: forall a: i32. neg_ovf(neg_ovf(a)) == a\n"
        "invariant mul_comm: forall a: i32. forall b: i32. mul_ovf(a, b) == mul_ovf(b, a)\n"
        "invariant mix_id: forall a: i32. forall b: i32. forall flag: bool. mix_ops(a, b, flag) == a\n",
        encoding="utf-8",
    )
    ops_proc = _run(["./lemma", "check-contract", str(spec), "--program", str(prog)])
    expect(ops_proc.returncode == 1, ops_proc.stdout + ops_proc.stderr)
    expect("neg_twice: proven" in ops_proc.stdout, ops_proc.stdout)
    expect("mul_comm: tested (bounded)" in ops_proc.stdout, ops_proc.stdout)
    expect("signed overflow (UB)" not in ops_proc.stdout, ops_proc.stdout)
    expect("mix_id: counterexample" in ops_proc.stdout, ops_proc.stdout)


def test_inv_7_no_artifact_on_refusal(tmp: Path) -> None:
    """Covers INV-7."""
    env, marker = _make_sentinel_cc(tmp, "inv7")
    refusal_sources = [
        str(tmp / "nonexistent_inv7.lm"),
        "tests/fixtures/syntax.lm",
        "examples/bad.lm",
    ]
    for idx, src in enumerate(refusal_sources):
        out = tmp / f"inv7_out_{idx}"
        proc = _run(["./lemma", "build", src, "-o", str(out)], env=env)
        expect(proc.returncode == 1, f"{src} unexpectedly exited {proc.returncode}")
        expect(not out.exists(), f"{src} wrote binary {out}")
        expect(not marker.exists(), f"{src} invoked C compiler on refusal")


def main() -> int:
    for tid, tr in TRANSITIONS.items():
        expect(tr.src in PIPELINE_STATES and tr.dst in PIPELINE_STATES, f"bad state in {tid}")

    tests = [
        test_t_source_read_fail,
        test_t_source_lex_fail,
        test_t_source_parse_fail,
        test_t_source_parsed,
        test_t_parsed_check_fail,
        test_t_parsed_checked,
        test_t_checked_emit_fail,
        test_t_checked_emitted,
        test_t_emitted_cc_fail,
        test_t_emitted_built,
        test_inv_2_golden_emit_unchanged,
        test_inv_3_slice_bounds_checked,
        test_inv_4_recursion_requires_decreases,
        test_inv_5_check_contract_rejects_missing_or_empty,
        test_inv_6_signed_overflow,
        test_inv_7_no_artifact_on_refusal,
    ]
    if not tests:
        print("mbt: zero tests defined", file=sys.stderr)
        return 1

    passed = 0
    failures: list[str] = []
    with tempfile.TemporaryDirectory(prefix="lemma-mbt-") as directory:
        tmp = Path(directory)
        for idx, fn in enumerate(tests):
            case_dir = tmp / f"case_{idx}"
            case_dir.mkdir(parents=True, exist_ok=True)
            try:
                fn(case_dir)
                passed += 1
                print(f"PASS  {fn.__name__}")
            except Exception as err:
                failures.append(f"FAIL  {fn.__name__}: {err}")
                print(f"FAIL  {fn.__name__}: {err}", file=sys.stderr)

    print(
        f"mbt: {len(tests)} tests ({len(TRANSITIONS)} transitions + 6 invariants), "
        f"{passed} passed, {len(failures)} failed"
    )
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
