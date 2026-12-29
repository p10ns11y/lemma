#!/usr/bin/env python3
"""Execute every shell command block in README.md."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
FENCE = re.compile(r"^```([^\n`]*)\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)
SHELL_TAGS = {"sh", "bash", "shell"}
COMMAND_HINT = re.compile(r"(^|\n)\s*(\./lemma|cd stage0|cargo )")


def main() -> int:
    text = README.read_text(encoding="utf-8")
    blocks = list(FENCE.finditer(text))
    if not blocks:
        print("README.md has no fenced blocks", file=sys.stderr)
        return 1
    ran = 0
    for match in blocks:
        tag = match.group(1).strip().split(None, 1)[0] if match.group(1).strip() else ""
        body = match.group(2)
        if tag in SHELL_TAGS:
            ran += 1
            print(f"--- README.md shell block {ran} ---", flush=True)
            proc = subprocess.run(
                ["bash", "-euo", "pipefail", "-c", body],
                cwd=ROOT,
            )
            if proc.returncode != 0:
                print(
                    f"README.md shell block {ran} failed with status {proc.returncode}",
                    file=sys.stderr,
                )
                return proc.returncode
            continue
        if tag == "mermaid":
            continue
        if COMMAND_HINT.search(body):
            print(
                f"README.md fence tagged {tag!r} looks like a command block; tag it sh",
                file=sys.stderr,
            )
            return 1
    if ran == 0:
        print("README.md has no shell command blocks", file=sys.stderr)
        return 1
    print(f"ran {ran} README.md shell blocks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
