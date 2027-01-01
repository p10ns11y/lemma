#!/usr/bin/env python3
"""Strip C comments and collapse whitespace for DDC comparison."""

from __future__ import annotations

import sys
from pathlib import Path


def normalize_c(source: str) -> str:
    out: list[str] = []
    i = 0
    n = len(source)
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            i += 2
            while i < n and source[i] != "\n":
                i += 1
            continue
        if ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (source[i] == "*" and source[i + 1] == "/"):
                i += 1
            i = min(n, i + 2)
            out.append(" ")
            continue
        if ch in {'"', "'"}:
            quote = ch
            out.append(ch)
            i += 1
            while i < n:
                cur = source[i]
                out.append(cur)
                if cur == "\\" and i + 1 < n:
                    out.append(source[i + 1])
                    i += 2
                    continue
                i += 1
                if cur == quote:
                    break
            continue
        out.append(ch)
        i += 1
    collapsed: list[str] = []
    prev_space = False
    for ch in "".join(out):
        if ch.isspace():
            if not prev_space:
                collapsed.append(" ")
                prev_space = True
            continue
        collapsed.append(ch)
        prev_space = False
    return "".join(collapsed).strip()


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: normalize_c.py PATH", file=sys.stderr)
        return 1
    text = Path(argv[1]).read_text(encoding="utf-8")
    sys.stdout.write(normalize_c(text))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
