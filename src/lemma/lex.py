"""Turn Lemma source into tokens. Indentation marks blocks."""

from __future__ import annotations

from dataclasses import dataclass

from lemma.ast import Diagnostic, LocatedError
from lemma.escape import INPUT_ESCAPES, format_escape_spelling
from lemma.printable import is_printable_char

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
    "exists",
    "Nat",
    "notation",
    "sum",
    "prod",
    "max",
    "min",
    "first",
    "in",
    "forever",
    "escape",
    "decreases",
    "none",
    "escapes",
}

THREE_CHAR = {"<=>"}
TWO_CHAR = {"->", "==", "!=", "<=", ">=", "&&", "||", "=>", ":=", ".."}
ONE_CHAR = set("():,=+-*/%!<>.[{}]?")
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
    "∃": "exists",
    "ℕ": "Nat",
    "∑": "sum",
    "∏": "prod",
    "∈": "in",
}
ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}
ASCII_DIGITS = set("0123456789")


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
        code = _strip_comment(line).rstrip(" ")
        if code.strip(" ") == "":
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


def unexpected_char_repr(char: str) -> str:
    quote = '"' if char == "'" else "'"
    if char == "\\":
        body = "\\\\"
    elif char == "\t":
        body = "\\t"
    elif char == "\n":
        body = "\\n"
    elif char == "\r":
        body = "\\r"
    elif char == quote:
        body = "\\" + char
    elif is_printable_char(char):
        body = char
    else:
        code = ord(char)
        if code < 0x100:
            body = f"\\x{code:02x}"
        elif code <= 0xFFFF:
            body = f"\\u{code:04x}"
        else:
            body = f"\\U{code:08x}"
    return f"{quote}{body}{quote}"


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
        if char in ASCII_DIGITS:
            end = index + 1
            while end < length and code[end] in ASCII_DIGITS:
                end += 1
            tokens.append(Tok("int", code[index:end], line_no, column))
            index = end
            continue
        if char == "\\":
            index = _scan_input_escape(code, index, line_no, column, path, tokens)
            continue
        if char in UNICODE_OPS:
            tokens.append(Tok(UNICODE_OPS[char], char, line_no, column))
            index += 1
            continue
        if is_ident_start(char):
            end = index + 1
            while end < length and is_ident_continue(code[end]):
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
        if char in ONE_CHAR:
            tokens.append(Tok(char, char, line_no, column))
            index += 1
            continue
        if is_symbol_char(char):
            end = index + 1
            while end < length and is_symbol_char(code[end]):
                end += 1
            tokens.append(Tok("symbol", code[index:end], line_no, column))
            index = end
            continue
        raise LocatedError(
            Diagnostic(
                path,
                line_no,
                column,
                f"unexpected character {unexpected_char_repr(char)}",
            )
        )


def is_ident_start(char: str) -> bool:
    return char == "_" or char.isalpha()


def is_ident_continue(char: str) -> bool:
    return char == "_" or char.isalnum()


def is_symbol_char(char: str) -> bool:
    if (
        char.isspace()
        or char in ASCII_DIGITS
        or is_ident_start(char)
        or is_ident_continue(char)
    ):
        return False
    if char in ONE_CHAR or char in {'"', "\\", "#"}:
        return False
    if char in UNICODE_OPS:
        return False
    return is_printable_char(char)


def _escape_name(text: str) -> str:
    if not text or not is_ident_start(text[0]):
        return ""
    end = 1
    while end < len(text) and is_ident_continue(text[end]):
        end += 1
    return text[:end]


def _scan_input_escape(
    code: str,
    index: int,
    line_no: int,
    column: int,
    path: str,
    tokens: list[Tok],
) -> int:
    rest = code[index + 1 :]
    if rest.startswith("mathbb{N}"):
        name = "mathbb{N}"
    else:
        name = _escape_name(rest)
    kind = INPUT_ESCAPES.get(name) if name else None
    if kind is None:
        spelling = name if name else rest[:1]
        raise LocatedError(
            Diagnostic(
                path,
                line_no,
                column,
                f"unknown escape '\\{format_escape_spelling(spelling)}'",
            )
        )
    lexeme = "\\" + name
    tokens.append(Tok(kind, lexeme, line_no, column))
    return index + 1 + len(name)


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
