#!/usr/bin/env python3
"""Check lemma test exit codes on the sample files."""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_lemma_test(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["./lemma", "test", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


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

    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
