"""Rewrite escapes and ASCII words to the canonical Unicode stored form."""

from __future__ import annotations

import sys
from pathlib import Path

from lemma.ast import Diagnostic, LocatedError, format_diagnostic
from lemma.escape import INPUT_ESCAPES
from lemma.lex import (
    ASCII_DIGITS,
    KEYWORDS,
    ONE_CHAR,
    THREE_CHAR,
    TWO_CHAR,
    UNICODE_OPS,
    is_ident_continue,
    is_ident_start,
    is_symbol_char,
    lex,
)
from lemma.load import normalize

# Canonical stored spelling for each rewritten kind. Unicode is the stored syntax.
CANONICAL: dict[str, str] = {
    "forall": "∀",
    "exists": "∃",
    "Nat": "ℕ",
    "&&": "∧",
    "||": "∨",
    "!": "¬",
    "=>": "⇒",
    "<=>": "⇔",
    "<=": "≤",
    ">=": "≥",
    "!=": "≠",
    "->": "→",
    ":=": "≔",
    "sum": "∑",
    "prod": "∏",
    "in": "∈",
}


def emit_fmt(path: str) -> int:
    display = normalize(Path(path))
    try:
        with Path(path).open("r", encoding="utf-8", newline="") as handle:
            text = handle.read()
    except (OSError, UnicodeError):
        diagnostic = Diagnostic(display, 1, 1, f"cannot read {display}")
        print(format_diagnostic(diagnostic, {}), file=sys.stderr)
        return 1
    try:
        lex(text, display)
        formatted = format_source(text)
        lex(formatted, display)
    except LocatedError as err:
        print(format_diagnostic(err.diagnostic, {display: text}), file=sys.stderr)
        return 1
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        handle.write(formatted)
    return 0


def format_source(text: str) -> str:
    lines = text.splitlines(keepends=True)
    return "".join(_format_line(line) for line in lines)


def _format_line(line: str) -> str:
    ending = ""
    body = line
    if body.endswith("\n"):
        ending = "\n"
        body = body[:-1]
        if body.endswith("\r"):
            ending = "\r\n"
            body = body[:-1]
    elif body.endswith("\r"):
        ending = "\r"
        body = body[:-1]
    code, comment = _split_comment(body)
    return _format_code(code) + comment + ending


def _split_comment(line: str) -> tuple[str, str]:
    in_string = False
    index = 0
    while index < len(line):
        char = line[index]
        if in_string:
            if char == "\\" and index + 1 < len(line):
                index += 2
                continue
            if char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            index += 1
            continue
        if char == "#":
            return line[:index], line[index:]
        index += 1
    return line, ""


def _format_code(code: str) -> str:
    out: list[str] = []
    index = 0
    length = len(code)
    while index < length:
        char = code[index]
        if char == " ":
            out.append(char)
            index += 1
            continue
        if char == '"':
            end = _scan_string_end(code, index)
            out.append(code[index:end])
            index = end
            continue
        if char in ASCII_DIGITS:
            end = index + 1
            while end < length and code[end] in ASCII_DIGITS:
                end += 1
            out.append(code[index:end])
            index = end
            continue
        if char == "\\":
            end, kind = _scan_escape(code, index)
            spelling = CANONICAL.get(kind)
            out.append(spelling if spelling is not None else code[index:end])
            index = end
            continue
        if char in UNICODE_OPS:
            out.append(char)
            index += 1
            continue
        if is_ident_start(char):
            end = index + 1
            while end < length and is_ident_continue(code[end]):
                end += 1
            text = code[index:end]
            if text in CANONICAL and text in KEYWORDS:
                out.append(CANONICAL[text])
            else:
                out.append(text)
            index = end
            continue
        triple = code[index : index + 3]
        if triple in THREE_CHAR:
            out.append(CANONICAL.get(triple, triple))
            index += 3
            continue
        pair = code[index : index + 2]
        if pair in TWO_CHAR:
            out.append(CANONICAL.get(pair, pair))
            index += 2
            continue
        if char in ONE_CHAR:
            out.append(CANONICAL.get(char, char))
            index += 1
            continue
        if is_symbol_char(char):
            end = index + 1
            while end < length and is_symbol_char(code[end]):
                end += 1
            out.append(code[index:end])
            index = end
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _scan_escape(code: str, index: int) -> tuple[int, str]:
    rest = code[index + 1 :]
    if rest.startswith("mathbb{N}"):
        name = "mathbb{N}"
    else:
        name = _escape_name(rest)
    kind = INPUT_ESCAPES.get(name, "")
    return index + 1 + len(name), kind


def _escape_name(text: str) -> str:
    if not text or not is_ident_start(text[0]):
        return ""
    end = 1
    while end < len(text) and is_ident_continue(text[end]):
        end += 1
    return text[:end]


def _scan_string_end(code: str, index: int) -> int:
    index += 1
    while index < len(code):
        char = code[index]
        if char == '"':
            return index + 1
        if char == "\\":
            index += 2
            continue
        index += 1
    return len(code)
