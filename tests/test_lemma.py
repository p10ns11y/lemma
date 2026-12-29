#!/usr/bin/env python3

import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT)

from lemma.check import verify
from lemma.load import load_program


class Fail(Exception):
    pass


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise Fail(message)


def compile_source(
    source: str,
    output: Path,
    env: dict[str, str] | None = None,
    freestanding: bool = False,
) -> subprocess.CompletedProcess[str]:
    command = ["./lemma", "build", source, "-o", str(output)]
    if freestanding:
        command.append("--freestanding")
    return subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
    )


def run_binary(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(path)], capture_output=True, text=True)


def test_verify_seam() -> None:
    hello = load_program("examples/hello.lm")
    expect(hello.program is not None, str(hello.diagnostics))
    expect(verify(hello.program) == [], "hello failed static checks")
    calc = load_program("examples/calc.lm")
    expect(calc.program is not None, str(calc.diagnostics))
    expect(verify(calc.program) == [], "calc failed static checks")
    bad = load_program("examples/bad.lm")
    expect(bad.program is not None, str(bad.diagnostics))
    diagnostics = verify(bad.program)
    expect(len(diagnostics) == 1, str(diagnostics))
    diagnostic = diagnostics[0]
    expect(diagnostic.path == "examples/bad.lm", diagnostic.path)
    expect(diagnostic.line == 4, str(diagnostic.line))
    expect(diagnostic.column == 18, str(diagnostic.column))
    expect(diagnostic.message == "expected i32, found bool", diagnostic.message)


def test_hello_and_calc(tmp: Path) -> None:
    hello = tmp / "hello"
    proc = compile_source("examples/hello.lm", hello)
    expect(proc.returncode == 0, proc.stderr)
    expect(proc.stdout == "", proc.stdout)
    expect(proc.stderr == "", proc.stderr)
    ran = run_binary(hello)
    expect(ran.returncode == 0, ran.stderr)
    expect(ran.stdout == "hello\n", repr(ran.stdout))

    calc = tmp / "calc"
    proc = compile_source("examples/calc.lm", calc)
    expect(proc.returncode == 0, proc.stderr)
    ran = run_binary(calc)
    expect(ran.returncode == 0, ran.stderr)
    expect(ran.stdout == "42\n40\ntrue\n", repr(ran.stdout))

    init = tmp / "init"
    proc = compile_source("tests/fixtures/init.lm", init)
    expect(proc.returncode == 0, proc.stderr)
    ran = run_binary(init)
    expect(ran.stdout == "3\n", repr(ran.stdout))

    shapes = tmp / "shapes"
    proc = compile_source("examples/shapes.lm", shapes)
    expect(proc.returncode == 0, proc.stderr)
    ran = run_binary(shapes)
    expect(ran.returncode == 0, ran.stderr)
    expect(ran.stdout == "14\ntrue\ntrue\n", repr(ran.stdout))


def test_phase1_checks_and_bounds(tmp: Path) -> None:
    def write_case(name: str, source: str, iface: str | None = None) -> Path:
        case_dir = tmp / name
        case_dir.mkdir(parents=True, exist_ok=True)
        lm = case_dir / f"{name}.lm"
        lm.write_text(source, encoding="utf-8")
        if iface is not None:
            (case_dir / f"{name}.lmi").write_text(iface, encoding="utf-8")
        return lm

    # 1. Non-bool axiom body is rejected
    bad_spec = write_case(
        "bad_spec",
        "module bad_spec\n\nfn main() -> i32\n    return 0\n",
        "module bad_spec\n\nfn main() -> i32\naxiom bad: ∀ x: i32. x + 1\n",
    )
    proc = compile_source(str(bad_spec), tmp / "bad_spec_bin")
    expect(proc.returncode == 1, "non-bool axiom compiled")
    expect("expected bool, found i32" in proc.stderr, proc.stderr)

    # 2. Impure print inside invariant is rejected
    impure_spec = write_case(
        "impure_spec",
        "module impure_spec\n\nfn main() -> i32\n    return 0\n",
        "module impure_spec\n\nfn main() -> i32\ninvariant bad: print(1)\n",
    )
    proc = compile_source(str(impure_spec), tmp / "impure_spec_bin")
    expect(proc.returncode == 1, "impure invariant compiled")
    expect("print cannot be used in a specification" in proc.stderr, proc.stderr)

    # 3. Variable assigned only inside while is still uninitialized after while
    while_uninit = write_case(
        "while_uninit",
        "module while_uninit\n\nfn main() -> i32\n    let x: i32\n    let i: i32 = 0\n    while i < 1\n        x = 5\n        i = 1\n    return x\n",
    )
    proc = compile_source(str(while_uninit), tmp / "while_uninit_bin")
    expect(proc.returncode == 1, "uninitialized after while compiled")
    expect("used before it is initialised" in proc.stderr, proc.stderr)

    # 4. Returning a slice from a function is rejected (prevents dangling pointers)
    ret_slice = write_case(
        "ret_slice",
        "module ret_slice\n\nfn make() -> []i32\n    return [1, 2]\n\nfn main() -> i32\n    return 0\n",
    )
    proc = compile_source(str(ret_slice), tmp / "ret_slice_bin")
    expect(proc.returncode == 1, "returning slice compiled")
    expect("cannot return a slice from a function" in proc.stderr, proc.stderr)

    # 5. Missing struct field is rejected
    bad_struct = write_case(
        "bad_struct",
        "module bad_struct\n\nstruct Pair\n    a: i32\n    b: i32\n\nfn main() -> i32\n    let p: Pair = Pair { a: 1 }\n    return p.a\n",
    )
    proc = compile_source(str(bad_struct), tmp / "bad_struct_bin")
    expect(proc.returncode == 1, "missing struct field compiled")
    expect("struct Pair is missing field b" in proc.stderr, proc.stderr)

    # 6. Struct mismatch with .lmi is rejected
    bad_lmi_struct = write_case(
        "bad_lmi_struct",
        "module bad_lmi_struct\n\nstruct S\n    a: i32\n\nfn main() -> i32\n    return 0\n",
        "module bad_lmi_struct\n\nstruct S\n    a: bool\n\nfn main() -> i32\n",
    )
    proc = compile_source(str(bad_lmi_struct), tmp / "bad_lmi_struct_bin")
    expect(proc.returncode == 1, "mismatched struct compiled")
    expect("struct S does not match bad_lmi_struct.lmi" in proc.stderr, proc.stderr)

    # 7. Runtime bounds check traps on out-of-bounds slice access
    oob = write_case(
        "oob",
        "module oob\n\nfn main() -> i32\n    let xs: []i32 = [10, 20]\n    let v: i32 = xs[5]\n    print(v)\n    return 0\n",
    )
    oob_bin = tmp / "oob_bin"
    proc = compile_source(str(oob), oob_bin)
    expect(proc.returncode == 0, proc.stderr)
    ran = run_binary(oob_bin)
    expect(ran.returncode != 0, "out-of-bounds slice access did not trap")
    expect("out of bounds" in ran.stderr, ran.stderr)


def test_freestanding_boot(tmp: Path) -> None:
    boot = tmp / "boot"
    proc = compile_source("examples/boot.lm", boot, freestanding=True)
    expect(proc.returncode == 0, proc.stderr)
    expect(proc.stdout == "", proc.stdout)
    expect(proc.stderr == "", proc.stderr)
    ran = run_binary(boot)
    expect(ran.returncode == 42, f"boot exit {ran.returncode}: {ran.stderr}")
    expect(ran.stdout == "", repr(ran.stdout))

    file_out = subprocess.run(
        ["file", str(boot)], capture_output=True, text=True, check=False
    )
    expect(file_out.returncode == 0, file_out.stderr)
    expect("statically linked" in file_out.stdout, file_out.stdout)

    readelf = subprocess.run(
        ["readelf", "-d", str(boot)], capture_output=True, text=True, check=False
    )
    expect("NEEDED" not in readelf.stdout, readelf.stdout)


def test_freestanding_contract_is_refused(tmp: Path) -> None:
    bindir = tmp / "fs-bin"
    bindir.mkdir()
    marker = tmp / "fs-cc-called"
    script = "#!/bin/sh\ntouch " + shlex.quote(str(marker)) + "\nexit 1\n"
    for name in ("cc", "gcc"):
        path = bindir / name
        path.write_text(script, encoding="utf-8")
        path.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    output = tmp / "boot_mismatch"
    proc = compile_source(
        "tests/fixtures/boot_mismatch.lm", output, env, freestanding=True
    )
    expect(proc.returncode != 0, "violated freestanding contract compiled")
    expect("contract exit_code does not hold" in proc.stderr, proc.stderr)
    expect(not output.exists(), "violated contract emitted a binary")
    expect(not marker.exists(), "violated contract invoked the C compiler")


def test_bad_example_is_refused(tmp: Path) -> None:
    bindir = tmp / "bin"
    bindir.mkdir()
    marker = tmp / "cc-called"
    script = "#!/bin/sh\ntouch " + shlex.quote(str(marker)) + "\nexit 1\n"
    for name in ("cc", "gcc"):
        path = bindir / name
        path.write_text(script, encoding="utf-8")
        path.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    output = tmp / "bad"
    proc = compile_source("examples/bad.lm", output, env)
    expect(proc.returncode == 1, proc.stderr)
    expect(
        "examples/bad.lm:4:18: error: expected i32, found bool" in proc.stderr,
        proc.stderr,
    )
    expect("let n: i32 = true" in proc.stderr, proc.stderr)
    expect(not output.exists(), "ill-typed program emitted a binary")
    expect(not marker.exists(), "ill-typed program invoked the C compiler")


def test_other_checks_refuse(tmp: Path) -> None:
    cases = [
        ("tests/fixtures/uninit.lm", "used before it is initialised"),
        ("tests/fixtures/half.lm", "used before it is initialised"),
        ("tests/fixtures/divzero.lm", "division by zero"),
        ("tests/fixtures/mismatch.lm", "does not match mismatch.lmi"),
        ("tests/fixtures/missing.lm", "does not define it"),
        ("tests/fixtures/peek.lm", "box.lmi does not declare hidden"),
        ("tests/fixtures/syntax.lm", "expected a function"),
        ("tests/fixtures/arity.lm", "expects 1 argument, found 2 arguments"),
        ("tests/fixtures/nolmi.lm", "needs an interface file"),
        ("tests/fixtures/loop.lm", "import cycle"),
        ("examples/math.lm", "program needs fn main() -> i32"),
    ]
    problems: list[str] = []
    for source, text in cases:
        output = tmp / Path(source).stem
        proc = compile_source(source, output)
        if proc.returncode == 0:
            problems.append(f"{source} compiled\n{proc.stderr}")
        elif text not in proc.stderr:
            problems.append(f"{source}\n{proc.stderr}")
        elif re.search(r":\d+:\d+: error:", proc.stderr) is None:
            problems.append(f"{source} missing file and line\n{proc.stderr}")
        elif output.exists():
            problems.append(f"{source} emitted a binary")
    expect(not problems, "\n\n".join(problems))


def main() -> int:
    failures: list[str] = []
    with tempfile.TemporaryDirectory(prefix="lemma-test-") as directory:
        tmp = Path(directory)
        tests = [
            lambda: test_verify_seam(),
            lambda: test_hello_and_calc(tmp),
            lambda: test_freestanding_boot(tmp),
            lambda: test_freestanding_contract_is_refused(tmp),
            lambda: test_bad_example_is_refused(tmp),
            lambda: test_other_checks_refuse(tmp),
            lambda: test_phase1_checks_and_bounds(tmp),
        ]
        for test in tests:
            try:
                test()
            except Fail as err:
                failures.append(str(err))
            except Exception as err:
                failures.append(f"{type(err).__name__}: {err}")
    if failures:
        print("\n\n".join(failures), file=sys.stderr)
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
