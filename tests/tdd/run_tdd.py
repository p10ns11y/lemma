#!/usr/bin/env python3
"""TDD layer runner: executes tests/test_lemma.py and tests/test_runner.py."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _count_test_functions(path: Path) -> int:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return sum(
        1
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    )


def main() -> int:
    test_lemma = ROOT / "tests" / "test_lemma.py"
    test_runner = ROOT / "tests" / "test_runner.py"
    if not test_lemma.is_file():
        print("tdd: missing tests/test_lemma.py", file=sys.stderr)
        return 1

    count = _count_test_functions(test_lemma)
    if count == 0:
        print("tdd: zero test functions in tests/test_lemma.py", file=sys.stderr)
        return 1

    for script in (test_lemma, test_runner):
        if not script.is_file():
            continue
        proc = subprocess.run(
            [sys.executable, str(script)],
            cwd=ROOT,
            check=False,
        )
        if proc.returncode != 0:
            print(f"tdd: {script.relative_to(ROOT)} failed with exit {proc.returncode}", file=sys.stderr)
            return proc.returncode

    print(f"tdd: {count} test functions in tests/test_lemma.py + tests/test_runner.py passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
