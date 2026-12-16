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
    source: str, output: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["./lemma", "build", source, "-o", str(output)],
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
            lambda: test_bad_example_is_refused(tmp),
            lambda: test_other_checks_refuse(tmp),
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
