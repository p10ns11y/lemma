"""Parse one source or interface file and dump the tree."""

from __future__ import annotations

import sys
from pathlib import Path

from lemma.ast import Diagnostic, LocatedError
from lemma.dump import format_lex_error
from lemma.load import normalize
from lemma.notation import check_parse_notations
from lemma.parse import parse
from lemma.treedump import format_tree_dump


def dump_parse(path: str) -> int:
    display = normalize(Path(path))
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        diagnostic = Diagnostic(display, 1, 1, f"cannot read {display}")
        print(format_lex_error(diagnostic), file=sys.stderr)
        return 1
    interface = Path(path).suffix == ".lmi"
    try:
        module = parse(text, display, interface=interface)
    except LocatedError as err:
        print(format_lex_error(err.diagnostic), file=sys.stderr)
        return 1
    if interface:
        diagnostic = check_parse_notations(module)
        if diagnostic is not None:
            print(format_lex_error(diagnostic), file=sys.stderr)
            return 1
    sys.stdout.write(format_tree_dump(module))
    return 0
