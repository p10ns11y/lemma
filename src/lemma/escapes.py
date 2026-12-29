"""List escape forms in a `.lm` file."""

from __future__ import annotations

import sys
from pathlib import Path

from lemma.ast import Diagnostic, LocatedError, format_diagnostic
from lemma.check import interface_escape_reasons, source_escapes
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
    found = source_escapes(module)
    for stmt in found:
        print(f"{stmt.span.path}:{stmt.span.line}:{stmt.span.column}: escape {stmt.reason}")
    iface = Path(path).with_suffix(".lmi")
    if not iface.is_file():
        return 0
    iface_display = normalize(iface)
    try:
        iface_text = iface.read_text(encoding="utf-8")
        interface = parse(iface_text, iface_display, interface=True)
    except (OSError, UnicodeError):
        diagnostic = Diagnostic(iface_display, 1, 1, f"cannot read {iface_display}")
        print(format_diagnostic(diagnostic, {}), file=sys.stderr)
        return 1
    except LocatedError as err:
        print(format_diagnostic(err.diagnostic, {iface_display: iface_text}), file=sys.stderr)
        return 1
    unused = interface_escape_reasons(interface)
    failed = False
    for stmt in found:
        if stmt.reason in unused:
            unused.remove(stmt.reason)
            continue
        diagnostic = Diagnostic(
            stmt.span.path,
            stmt.span.line,
            stmt.span.column,
            "escape needs a matching axiom in the interface",
        )
        print(format_diagnostic(diagnostic, {display: text}), file=sys.stderr)
        failed = True
    return 1 if failed else 0
