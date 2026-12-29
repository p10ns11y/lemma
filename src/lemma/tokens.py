"""Dump tokens for one source file."""

from __future__ import annotations

import sys
from pathlib import Path

from lemma.ast import Diagnostic, LocatedError
from lemma.dump import format_lex_error, format_token_dump
from lemma.lex import lex
from lemma.load import normalize


def dump_tokens(path: str) -> int:
    display = normalize(Path(path))
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        diagnostic = Diagnostic(display, 1, 1, f"cannot read {display}")
        print(format_lex_error(diagnostic), file=sys.stderr)
        return 1
    try:
        tokens = lex(text, display)
    except LocatedError as err:
        print(format_lex_error(err.diagnostic), file=sys.stderr)
        return 1
    sys.stdout.write(format_token_dump(tokens))
    return 0
