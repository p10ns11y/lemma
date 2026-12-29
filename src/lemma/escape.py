"""LaTeX-style input escapes for Lemma source and interface files."""

from __future__ import annotations

from lemma.printable import is_printable_char

# One table: escape spelling after the backslash -> canonical token kind.
INPUT_ESCAPES: dict[str, str] = {
    "forall": "forall",
    "exists": "exists",
    "land": "&&",
    "lor": "||",
    "neg": "!",
    "Rightarrow": "=>",
    "implies": "=>",
    "iff": "<=>",
    "le": "<=",
    "ge": ">=",
    "ne": "!=",
    "to": "->",
    "coloneqq": ":=",
    "Nat": "Nat",
    "mathbb{N}": "Nat",
    "sum": "sum",
    "prod": "prod",
    "max": "max",
    "min": "min",
    "in": "in",
}


def format_escape_spelling(text: str) -> str:
    """Render an unknown-escape spelling, with control and invisible chars as U+XXXX."""
    parts: list[str] = []
    for char in text:
        if is_printable_char(char):
            parts.append(char)
        else:
            parts.append(f"U+{ord(char):04X}")
    return "".join(parts)
