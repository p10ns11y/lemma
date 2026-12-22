"""Turn Lemma source into tokens. Indentation marks blocks."""

from __future__ import annotations

from dataclasses import dataclass

from lemma.ast import Diagnostic, LocatedError

KEYWORDS = {
    "module",
    "fn",
    "let",
    "return",
    "if",
    "else",
    "while",
    "use",
    "true",
    "false",
    "struct",
    "enum",
    "axiom",
    "invariant",
    "forall",
}

THREE_CHAR = {"<=>"}
TWO_CHAR = {"->", "==", "!=", "<=", ">=", "&&", "||", "=>", ":="}
ONE_CHAR = set("():,=+-*/%!<>.[{}]")
UNICODE_OPS = {
    "→": "->",
    "∧": "&&",
    "∨": "||",
    "¬": "!",
    "≠": "!=",
    "≤": "<=",
    "≥": ">=",
    "⇒": "=>",
    "⇔": "<=>",
    "≔": ":=",
    "∀": "forall",
}
ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}


@dataclass(frozen=True)
class Tok:
    kind: str
    value: str
    line: int
    column: int


def lex(text: str, path: str) -> list[Tok]:
    tokens: list[Tok] = []
    indents = [0]
    lines = text.splitlines()
    for line_no, line in enumerate(lines, 1):
        if "\t" in line:
            column = line.index("\t") + 1
            raise LocatedError(
                Diagnostic(path, line_no, column, "tabs are not allowed")
            )
        code = _strip_comment(line).rstrip()
        if code.strip() == "":
            continue
        indent = len(code) - len(code.lstrip(" "))
        if indent > indents[-1]:
            tokens.append(Tok("indent", "", line_no, indent + 1))
            indents.append(indent)
        elif indent < indents[-1]:
            while indent < indents[-1]:
                indents.pop()
                tokens.append(Tok("dedent", "", line_no, indent + 1))
            if indent != indents[-1]:
                raise LocatedError(
                    Diagnostic(
                        path,
                        line_no,
                        indent + 1,
                        "indent does not match an outer block",
                    )
                )
        _tokenize_line(code, line_no, indent, path, tokens)
        tokens.append(Tok("newline", "", line_no, len(code) + 1))
    end_line = len(lines) if lines else 1
    while len(indents) > 1:
        indents.pop()
        tokens.append(Tok("dedent", "", end_line, 1))
    tokens.append(Tok("eof", "", end_line, 1))
    return tokens


def _strip_comment(line: str) -> str:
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
            return line[:index]
        index += 1
    return line


def _tokenize_line(
    code: str, line_no: int, start: int, path: str, tokens: list[Tok]
) -> None:
    index = start
    length = len(code)
    while index < length:
        char = code[index]
        if char == " ":
            index += 1
            continue
        column = index + 1
        if char == '"':
            index, value = _scan_string(code, index, line_no, column, path)
            tokens.append(Tok("string", value, line_no, column))
            continue
        if char.isdigit():
            end = index + 1
            while end < length and code[end].isdigit():
                end += 1
            tokens.append(Tok("int", code[index:end], line_no, column))
            index = end
            continue
        if char.isalpha() or char == "_":
            end = index + 1
            while end < length and (code[end].isalnum() or code[end] == "_"):
                end += 1
            text = code[index:end]
            kind = text if text in KEYWORDS else "ident"
            tokens.append(Tok(kind, text, line_no, column))
            index = end
            continue
        triple = code[index : index + 3]
        if triple in THREE_CHAR:
            tokens.append(Tok(triple, triple, line_no, column))
            index += 3
            continue
        pair = code[index : index + 2]
        if pair in TWO_CHAR:
            tokens.append(Tok(pair, pair, line_no, column))
            index += 2
            continue
        if char in UNICODE_OPS:
            tokens.append(Tok(UNICODE_OPS[char], char, line_no, column))
            index += 1
            continue
        if char in ONE_CHAR:
            tokens.append(Tok(char, char, line_no, column))
            index += 1
            continue
        raise LocatedError(
            Diagnostic(path, line_no, column, f"unexpected character {char!r}")
        )


def _scan_string(
    code: str, index: int, line_no: int, column: int, path: str
) -> tuple[int, str]:
    index += 1
    chars: list[str] = []
    while index < len(code):
        char = code[index]
        if char == '"':
            return index + 1, "".join(chars)
        if char == "\\":
            if index + 1 >= len(code):
                raise LocatedError(
                    Diagnostic(path, line_no, column, "unterminated string")
                )
            escape = code[index + 1]
            if escape not in ESCAPES:
                raise LocatedError(
                    Diagnostic(
                        path,
                        line_no,
                        index + 2,
                        f"unknown string escape '\\{escape}'",
                    )
                )
            chars.append(ESCAPES[escape])
            index += 2
            continue
        chars.append(char)
        index += 1
    raise LocatedError(Diagnostic(path, line_no, column, "unterminated string"))
