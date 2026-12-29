"""List escape forms in a `.lm` file."""

from __future__ import annotations

import sys
from pathlib import Path

from lemma.ast import Diagnostic, Escape, Forever, If, LocatedError, Stmt, While, format_diagnostic
from lemma.load import normalize
from lemma.parse import parse


def emit_escapes(path: str) -> int:
    display = normalize(Path(path))
    if Path(path).suffix != ".lm":
        diagnostic = Diagnostic(display, 1, 1, "expected a .lm source file")
        print(format_diagnostic(diagnostic, {}), file=sys.stderr)
        return 1
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        diagnostic = Diagnostic(display, 1, 1, f"cannot read {display}")
        print(format_diagnostic(diagnostic, {}), file=sys.stderr)
        return 1
    try:
        module = parse(text, display, interface=False)
    except LocatedError as err:
        print(format_diagnostic(err.diagnostic, {display: text}), file=sys.stderr)
        return 1
    for func in module.funcs:
        for stmt in _walk(func.body or []):
            if isinstance(stmt, Escape):
                print(f"{stmt.span.path}:{stmt.span.line}:{stmt.span.column}: escape {stmt.reason}")
    return 0


def _walk(stmts: list[Stmt]) -> list[Stmt]:
    out: list[Stmt] = []
    stack = list(reversed(stmts))
    while stack:
        stmt = stack.pop()
        out.append(stmt)
        if isinstance(stmt, If):
            if stmt.else_body is not None:
                stack.extend(reversed(stmt.else_body))
            stack.extend(reversed(stmt.then_body))
        elif isinstance(stmt, (While, Forever, Escape)):
            stack.extend(reversed(stmt.body))
    return out
