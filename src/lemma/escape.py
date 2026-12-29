"""LaTeX-style input escapes for Lemma source and interface files."""

from __future__ import annotations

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
}

ESCAPE_NAMES: tuple[str, ...] = tuple(
    sorted(INPUT_ESCAPES, key=len, reverse=True)
)


def _ascii_alpha(char: str) -> bool:
    return ("A" <= char <= "Z") or ("a" <= char <= "z")


def match_input_escape(text: str) -> str | None:
    """Return the longest table spelling that matches the start of text."""
    for name in ESCAPE_NAMES:
        if text.startswith(name):
            rest = text[len(name) :]
            if _ascii_alpha(name[-1]) and rest[:1] and _ascii_alpha(rest[0]):
                continue
            return name
    return None


def unknown_escape_spelling(text: str) -> str:
    """Return the spelling reported for an unknown escape, without the backslash."""
    index = 0
    while index < len(text) and _ascii_alpha(text[index]):
        index += 1
    if index < len(text) and text[index] == "{":
        close = text.find("}", index + 1)
        if close != -1:
            return text[: close + 1]
        return text
    if index == 0 and text:
        return text[0]
    return text[:index]
