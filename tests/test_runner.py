#!/usr/bin/env python3
"""Check lemma test exit codes on the sample files."""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_lemma_test(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["./lemma", "test", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
    )


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def real_cc() -> str:
    for candidate in ("/usr/bin/cc", "/usr/bin/gcc"):
        if Path(candidate).is_file():
            return candidate
    raise SystemExit("no system C compiler found")


def main() -> int:
    passed = run_lemma_test("tests/lm/pass.lm")
    expect(passed.returncode == 0, f"pass.lm exit {passed.returncode}: {passed.stderr}{passed.stdout}")
    expect("pass  tests/lm/pass.lm::test_add" in passed.stdout, passed.stdout)
    expect("2 tests, 2 passed, 0 failed" in passed.stdout, passed.stdout)

    failed = run_lemma_test("tests/lm/fail.lm")
    expect(failed.returncode != 0, "fail.lm exited 0")
    expect("fail  tests/lm/fail.lm::test_false" in failed.stdout, failed.stdout)
    expect("1 test, 0 passed, 1 failed" in failed.stdout, failed.stdout)

    filtered = run_lemma_test("tests/lm/pass.lm", "--filter", "test_add")
    expect(filtered.returncode == 0, f"filter exit {filtered.returncode}: {filtered.stderr}")
    expect("test_add" in filtered.stdout, filtered.stdout)
    expect("test_true" not in filtered.stdout, filtered.stdout)
    expect("1 test, 1 passed, 0 failed" in filtered.stdout, filtered.stdout)

    broken = run_lemma_test("tests/lm/broken.lm")
    expect(broken.returncode != 0, "broken.lm exited 0")
    expect("broken.lm" in broken.stderr, broken.stderr)

    with tempfile.TemporaryDirectory(prefix="lemma-broken-dir-") as directory:
        work = Path(directory)
        (work / "pass.lm").write_text((ROOT / "tests/lm/pass.lm").read_text(encoding="utf-8"), encoding="utf-8")
        (work / "broken.lm").write_text((ROOT / "tests/lm/broken.lm").read_text(encoding="utf-8"), encoding="utf-8")
        walked = run_lemma_test(str(work))
        expect(walked.returncode != 0, "directory with a broken file exited 0")
        expect("broken.lm" in walked.stderr, walked.stderr)

    with tempfile.TemporaryDirectory(prefix="lemma-cc-count-") as directory:
        work = Path(directory)
        log = work / "cc.log"
        wrapper = work / "cc"
        wrapper.write_text(
            "#!/bin/sh\n"
            f'printf "%s\\n" "$*" >> "{log}"\n'
            f'exec "{real_cc()}" "$@"\n',
            encoding="utf-8",
        )
        wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
        env = os.environ.copy()
        env["PATH"] = f"{work}{os.pathsep}{env.get('PATH', '')}"
        counted = run_lemma_test("tests/lm/pass.lm", env=env)
        expect(counted.returncode == 0, f"cc-count run exit {counted.returncode}: {counted.stderr}")
        lines = [line for line in log.read_text(encoding="utf-8").splitlines() if line]
        expect(len(lines) == 1, f"cc ran {len(lines)} times, expected 1: {lines}")

    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
