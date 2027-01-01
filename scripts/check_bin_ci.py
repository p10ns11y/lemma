#!/usr/bin/env python3
"""Build every bench corpus program and run lemma check-bin.

The job fails if any corpus binary fails a check-bin rule.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "bench" / "corpus"
WORK = ROOT / ".check-bin-work"


def programs() -> list[str]:
    names: list[str] = []
    for c_path in sorted(CORPUS.glob("*.c")):
        if c_path.with_suffix(".lm").is_file():
            names.append(c_path.stem)
    if not names:
        raise SystemExit("bench/corpus has no lemma program with a C equivalent")
    return names


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    rows: list[tuple[str, str, str]] = []
    failed = 0
    for name in programs():
        binary = WORK / name
        built = subprocess.run(
            [str(ROOT / "lemma"), "build", f"bench/corpus/{name}.lm", "-o", str(binary)],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if built.returncode != 0:
            rows.append((name, "fail", "build failed"))
            failed += 1
            sys.stderr.write(built.stderr)
            continue
        checked = subprocess.run(
            [str(ROOT / "lemma"), "check-bin", str(binary)],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if checked.returncode == 0:
            rows.append((name, "pass", ""))
        else:
            failed += 1
            detail = checked.stdout.strip().replace("\n", "; ") or checked.stderr.strip()
            rows.append((name, "fail", detail))
    lines = [
        "## lemma check-bin corpus report",
        "",
        "This step is required. Each corpus binary must pass every check-bin rule.",
        "",
        "| Program | Result | Violations |",
        "| --- | --- | --- |",
    ]
    for name, result, detail in rows:
        lines.append(f"| `{name}` | {result} | {detail} |")
    passed = sum(1 for _name, result, _detail in rows if result == "pass")
    lines.extend(
        [
            "",
            f"- passed: {passed}",
            f"- failed: {failed}",
            f"- total: {len(rows)}",
            "",
        ]
    )
    summary = "\n".join(lines)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as handle:
            handle.write(summary)
            if not summary.endswith("\n"):
                handle.write("\n")
    print(summary)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
