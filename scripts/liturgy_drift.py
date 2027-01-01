#!/usr/bin/env python3
"""Drift check: verify every invariant and transition id in docs/invariants.md has a test in tests/mbt/ or tests/pbt/."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INVARIANTS_DOC = ROOT / "docs" / "invariants.md"
ID_PATTERN = re.compile(r"\|\s*`((?:INV-\d+|T-[a-z0-9-]+))`\s*\|")


def declared_ids(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    seen: list[str] = []
    for match in ID_PATTERN.finditer(text):
        item = match.group(1)
        if item not in seen:
            seen.append(item)
    return seen


def test_corpus_text() -> tuple[str, int]:
    chunks: list[str] = []
    file_count = 0
    for folder in (ROOT / "tests" / "mbt", ROOT / "tests" / "pbt"):
        if not folder.is_dir():
            continue
        for pyfile in sorted(folder.rglob("*.py")):
            file_count += 1
            chunks.append(pyfile.read_text(encoding="utf-8"))
    return "\n".join(chunks), file_count


def main() -> int:
    if not INVARIANTS_DOC.is_file():
        print("drift: missing docs/invariants.md", file=sys.stderr)
        return 1

    ids = declared_ids(INVARIANTS_DOC)
    if not ids:
        print("drift: zero invariant or transition IDs declared in docs/invariants.md", file=sys.stderr)
        return 1

    corpus, file_count = test_corpus_text()
    if file_count == 0:
        print("drift: no test files in tests/mbt/ or tests/pbt/", file=sys.stderr)
        return 1

    missing = [item for item in ids if item not in corpus]
    inv_count = sum(1 for x in ids if x.startswith("INV-"))
    tr_count = sum(1 for x in ids if x.startswith("T-"))

    if missing:
        print(
            f"drift: FAIL {len(missing)} declared id(s) have no test in tests/mbt/ or tests/pbt/:",
            file=sys.stderr,
        )
        for item in missing:
            print(f"  - {item}", file=sys.stderr)
        return 1

    print(
        f"drift: 0 missing ({inv_count} invariants + {tr_count} transitions = {len(ids)} ids checked across {file_count} test files)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
