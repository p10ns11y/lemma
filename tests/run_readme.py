#!/usr/bin/env python3
"""Execute every shell command block in README.md and the moved docs pages."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = [
    ROOT / "README.md",
    ROOT / "docs" / "overview.md",
    ROOT / "docs" / "usage.md",
    ROOT / "docs" / "check-bin.md",
    ROOT / "docs" / "check-contract.md",
    ROOT / "docs" / "bench.md",
    ROOT / "docs" / "ddc.md",
]
FENCE = re.compile(r"^```([^\n`]*)\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)
SHELL_TAGS = {"sh", "bash", "shell"}
COMMAND_HINT = re.compile(r"(^|\n)\s*(\./lemma|cd stage0|cargo )")


def run_file(path: Path) -> tuple[int, int]:
    rel = path.relative_to(ROOT).as_posix()
    if not path.is_file():
        print(f"{rel} is missing", file=sys.stderr)
        return 1, 0
    text = path.read_text(encoding="utf-8")
    blocks = list(FENCE.finditer(text))
    ran = 0
    for match in blocks:
        tag = match.group(1).strip().split(None, 1)[0] if match.group(1).strip() else ""
        body = match.group(2)
        if tag in SHELL_TAGS:
            ran += 1
            print(f"--- {rel} shell block {ran} ---", flush=True)
            proc = subprocess.run(
                ["bash", "-euo", "pipefail", "-c", body],
                cwd=ROOT,
            )
            if proc.returncode != 0:
                print(
                    f"{rel} shell block {ran} failed with status {proc.returncode}",
                    file=sys.stderr,
                )
                return proc.returncode, ran
            continue
        if tag == "mermaid":
            continue
        if COMMAND_HINT.search(body):
            print(
                f"{rel} fence tagged {tag!r} looks like a command block; tag it sh",
                file=sys.stderr,
            )
            return 1, ran
    return 0, ran


def main() -> int:
    readme = ROOT / "README.md"
    if not list(FENCE.finditer(readme.read_text(encoding="utf-8"))):
        print("README.md has no fenced blocks", file=sys.stderr)
        return 1
    total = 0
    for path in FILES:
        status, ran = run_file(path)
        if status != 0:
            return status
        total += ran
    if total == 0:
        print("README.md and docs have no shell command blocks", file=sys.stderr)
        return 1
    print(f"ran {total} README.md and docs shell blocks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
