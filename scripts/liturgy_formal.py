#!/usr/bin/env python3
"""Formal layer runner: check-contract on contracts/examples and zerolang when present."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = ROOT / "contracts" / "examples"
ZERO_BIN = ROOT / ".zerolang-bin" / "zero"


def main() -> int:
    specs = sorted(EXAMPLES_DIR.glob("*.lmi"))
    if not specs:
        print("formal: no .lmi files in contracts/examples", file=sys.stderr)
        return 1

    checked = 0
    for spec in specs:
        facts = spec.with_suffix(".facts.json")
        if not facts.is_file():
            print(f"formal: missing facts file {facts.relative_to(ROOT)}", file=sys.stderr)
            return 1
        proc = subprocess.run(
            ["./lemma", "check-contract", str(spec), "--facts", str(facts)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0 or proc.stdout.strip() != "holds over facts":
            print(
                f"formal: check-contract failed on {spec.relative_to(ROOT)} "
                f"(exit {proc.returncode}): {proc.stdout}{proc.stderr}",
                file=sys.stderr,
            )
            return 1
        checked += 1
        print(f"PASS  check-contract {spec.relative_to(ROOT)}")

    zerolang_ran = False
    if ZERO_BIN.is_file() or shutil.which("zero") is not None:
        for subcmd in ("report", "objects", "compare"):
            proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "zerolang_ci.py"), subcmd],
                cwd=ROOT,
                check=False,
            )
            if proc.returncode != 0:
                print(f"formal: zerolang_ci.py {subcmd} failed (exit {proc.returncode})", file=sys.stderr)
                return 1
        zerolang_ran = True
        print("PASS  zerolang leaf report and compare")
    else:
        print("SKIP  zerolang leaf report (tools not installed locally)")

    print(
        f"formal: {checked} contract(s) verified, zerolang={'ran' if zerolang_ran else 'skipped'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
