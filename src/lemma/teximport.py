"""Import a `.tex` file as the same interface tree that `lemma latex` prints."""

from __future__ import annotations

import sys
from pathlib import Path

from lemma.ast import (
    Binary,
    BoolLit,
    Call,
    Diagnostic,
    EnumDecl,
    EnumVariant,
    Expr,
    Field,
    FieldAccess,
    Func,
    Index,
    IntLit,
    LocatedError,
    Module,
    Name,
    NotationAtom,
    NotationDecl,
    NotationInfix,
    NotationPrefix,
    NoneLit,
    Param,
    Range,
    Fold,
    Select,
    SliceLit,
    Span,
    SpecDecl,
    StringLit,
    StructDecl,
    StructLit,
    TypeRef,
    Unary,
    format_diagnostic,
)
from lemma.check import verify_interface
from lemma.latex_chars import math_name_char, text_char
from lemma.lex import (
    ASCII_DIGITS,
    KEYWORDS,
    is_ident_continue,
    is_ident_start,
    unexpected_char_repr,
)
from lemma.load import normalize
from lemma.parse import (
    DEPTH_ERROR,
    I32_MAX_DIGITS,
    I32_MIN_MAGNITUDE_DIGITS,
    INT_RANGE_ERROR,
    MAX_PARSE_DEPTH,
)
from lemma.symbols import SYMBOL_LATEX

ENVIRONMENTS = {
    "definition": "definition",
    "axiom": "axiom",
    "lemma": "invariant",
    "theorem": "invariant",
}
SPACING = {",", ";", "quad"}
ARITY_TAG = {"mathord": 0, "mathop": 1, "mathbin": 2}
BINARY_COMMANDS = {
    "iff": ("<=>", 1),
    "Rightarrow": ("=>", 2),
    "implies": ("=>", 2),
    "lor": ("||", 3),
    "land": ("&&", 4),
    "ne": ("!=", 5),
    "le": ("<=", 5),
    "ge": (">=", 5),
    "cdot": ("*", 7),
    "bmod": ("%", 7),
}
BINARY_CHARS = {
    "=": ("==", 5),
    "<": ("<", 5),
    ">": (">", 5),
    "+": ("+", 6),
    "-": ("-", 6),
    "/": ("/", 7),
}
PRIMARY_COMMANDS = {
    "mathit",
    "mathtt",
    "mathrm",
    "text",
    "mathbb",
    "Nat",
    "mathord",
    "mathop",
}


class Cursor:
    def __init__(self, text: str, path: str) -> None:
        self.text = text
        self.path = path
        self.index = 0
        self.line = 1
        self.column = 1

    def span(self) -> Span:
        return Span(self.path, self.line, self.column)

    def peek(self) -> str:
        if self.index >= len(self.text):
            return ""
        return self.text[self.index]

    def startswith(self, text: str) -> bool:
        return self.text.startswith(text, self.index)

    def advance(self, count: int = 1) -> str:
        taken = self.text[self.index : self.index + count]
        for char in taken:
            if char == "\n":
                self.line += 1
                self.column = 1
            else:
                self.column += 1
        self.index += len(taken)
        return taken

    def fail(self, message: str, span: Span | None = None) -> None:
        where = span if span is not None else self.span()
        raise LocatedError(Diagnostic(where.path, where.line, where.column, message))


def emit_load(path: str) -> int:
    display = normalize(Path(path))
    if Path(path).suffix != ".tex":
        diagnostic = Diagnostic(display, 1, 1, "expected a .tex file")
        print(format_diagnostic(diagnostic, {}), file=sys.stderr)
        return 1
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        diagnostic = Diagnostic(display, 1, 1, f"cannot read {display}")
        print(format_diagnostic(diagnostic, {}), file=sys.stderr)
        return 1
    try:
        module = parse_tex(text, display)
    except LocatedError as err:
        print(format_diagnostic(err.diagnostic, {display: text}), file=sys.stderr)
        return 1
    diagnostics = verify_interface(module)
    if diagnostics:
        sources = {display: text}
        for diagnostic in diagnostics:
            print(format_diagnostic(diagnostic, sources), file=sys.stderr)
        return 1
    return 0


def parse_tex(text: str, path: str) -> Module:
    old_limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old_limit, 20000))
    try:
        return _build_module(_read_blocks(Cursor(_blank_comments(text), path)), path)
    finally:
        sys.setrecursionlimit(old_limit)


def _blank_comments(text: str) -> str:
    chars: list[str] = []
    index = 0
    while index < len(text):
        if _starts_text_group(text, index):
            index = _copy_text_group(text, index, chars)
            continue
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            chars.append(char)
            chars.append(text[index + 1])
            index += 2
            continue
        if char == "%":
            while index < len(text) and text[index] != "\n":
                chars.append(" ")
                index += 1
            continue
        chars.append(char)
        index += 1
    return "".join(chars)


def _starts_text_group(text: str, index: int) -> bool:
    if not text.startswith("\\text", index):
        return False
    end = index + len("\\text")
    if end < len(text) and text[end].isalpha():
        return False
    while end < len(text) and text[end] in " \t\r\n":
        end += 1
    return end < len(text) and text[end] == "{"


def _copy_text_group(text: str, index: int, chars: list[str]) -> int:
    chars.append("\\")
    chars.append("t")
    chars.append("e")
    chars.append("x")
    chars.append("t")
    index += len("\\text")
    while index < len(text) and text[index] in " \t\r\n":
        chars.append(text[index])
        index += 1
    chars.append(text[index])
    index += 1
    while index < len(text) and text[index] != "}":
        if text[index] == "\\":
            index = _copy_text_escape(text, index, chars)
            continue
        chars.append(text[index])
        index += 1
    if index < len(text) and text[index] == "}":
        chars.append("}")
        index += 1
    return index


def _copy_text_escape(text: str, index: int, chars: list[str]) -> int:
    chars.append("\\")
    index += 1
    if text.startswith("textbackslash{}", index):
        chars.extend("textbackslash{}")
        return index + len("textbackslash{}")
    if text.startswith("textasciitilde{}", index):
        chars.extend("textasciitilde{}")
        return index + len("textasciitilde{}")
    if text.startswith("^{}", index):
        chars.extend("^{}")
        return index + 3
    if index < len(text):
        chars.append(text[index])
        return index + 1
    return index


def _skip_source_comment(cursor: Cursor) -> None:
    while cursor.peek() and cursor.peek() != "\n":
        cursor.advance()


def _locate_environments(cursor: Cursor) -> list[tuple[int, int]]:
    saved = (cursor.index, cursor.line, cursor.column)
    ranges: list[tuple[int, int]] = []
    try:
        while cursor.peek():
            if cursor.peek() == "%":
                _skip_source_comment(cursor)
                continue
            if cursor.peek() == "\\" and cursor.index + 1 < len(cursor.text):
                if cursor.startswith("\\begin{"):
                    start = cursor.index
                    begin_span = cursor.span()
                    cursor.advance(len("\\begin{"))
                    name = _read_until(cursor, "}", "unterminated environment name")
                    if cursor.peek() != "}":
                        cursor.fail("unterminated environment name", begin_span)
                    cursor.advance()
                    if name in ENVIRONMENTS:
                        end = _find_environment_end(cursor, name, begin_span)
                        ranges.append((start, end))
                        continue
                    continue
                cursor.advance(2)
                continue
            cursor.advance()
    finally:
        cursor.index, cursor.line, cursor.column = saved
    return ranges


def _find_environment_end(cursor: Cursor, name: str, begin_span: Span) -> int:
    while cursor.peek():
        if cursor.peek() == "%":
            _skip_source_comment(cursor)
            continue
        if cursor.startswith("\\end{"):
            end_span = cursor.span()
            cursor.advance(len("\\end{"))
            end_name = _read_until(cursor, "}", "unterminated environment name")
            if cursor.peek() != "}":
                cursor.fail("unterminated environment name", end_span)
            cursor.advance()
            if end_name == name:
                return cursor.index
            cursor.fail(f"expected \\end{{{name}}}, found \\end{{{end_name}}}", end_span)
        if cursor.peek() == "\\" and cursor.index + 1 < len(cursor.text):
            cursor.advance(2)
            continue
        cursor.advance()
    cursor.fail(f"unterminated environment {name}", begin_span)
    raise AssertionError("unreachable")


def _read_blocks(
    cursor: Cursor,
) -> list[tuple[str, str | None, str, Span, Span, Span | None]]:
    ranges = _locate_environments(cursor)
    blocks: list[tuple[str, str | None, str, Span, Span, Span | None]] = []
    next_env = 0
    while cursor.peek() or next_env < len(ranges):
        if next_env < len(ranges) and cursor.index == ranges[next_env][0]:
            blocks.append(_read_environment(cursor))
            next_env += 1
            continue
        limit = ranges[next_env][0] if next_env < len(ranges) else len(cursor.text)
        if cursor.index >= limit:
            if next_env < len(ranges) and cursor.index > ranges[next_env][0]:
                cursor.fail("prose math crossed an environment boundary")
            break
        _read_prose(cursor, limit)
    return blocks


def _read_prose(cursor: Cursor, limit: int) -> None:
    while cursor.index < limit and cursor.peek():
        if cursor.peek() in " \t\r\n":
            cursor.advance()
            continue
        if cursor.peek() == "%":
            _skip_source_comment(cursor)
            continue
        if cursor.startswith("\\begin{"):
            cursor.advance(len("\\begin{"))
            name = _read_until(cursor, "}", "unterminated environment name")
            if cursor.peek() == "}":
                cursor.advance()
            if name in ENVIRONMENTS:
                cursor.fail(f"prose math contains \\begin{{{name}}}")
            cursor.fail(f"unknown environment {name}")
        if cursor.peek() == "$" or cursor.startswith("\\["):
            math_span = cursor.span()
            body, _body_span = _read_math(cursor, limit)
            _reject_declaration_markup(body, math_span, cursor)
            continue
        if cursor.peek() == "\\":
            span = cursor.span()
            name = _read_command_name(cursor)
            cursor.fail(f"unsupported macro \\{name}", span)
        cursor.advance()


def _reject_declaration_markup(body: str, span: Span, cursor: Cursor) -> None:
    for name in ENVIRONMENTS:
        if f"\\begin{{{name}}}" in body:
            cursor.fail(f"prose math contains \\begin{{{name}}}", span)
        if f"\\end{{{name}}}" in body:
            cursor.fail(f"prose math contains \\end{{{name}}}", span)


def _read_environment(
    cursor: Cursor,
) -> tuple[str, str | None, str, Span, Span, Span | None]:
    span = cursor.span()
    cursor.advance(len("\\begin{"))
    name = _read_until(cursor, "}", "unterminated environment name")
    if cursor.peek() != "}":
        cursor.fail("unterminated environment name", span)
    cursor.advance()
    if name not in ENVIRONMENTS:
        cursor.fail(f"unknown environment {name}", span)
    label = None
    label_span = None
    formula = None
    body_span = span
    while True:
        _skip_layout(cursor)
        if cursor.peek() == "%":
            _skip_source_comment(cursor)
            continue
        if cursor.startswith("\\end{"):
            end_span = cursor.span()
            cursor.advance(len("\\end{"))
            end_name = _read_until(cursor, "}", "unterminated environment name")
            if cursor.peek() != "}":
                cursor.fail("unterminated environment name", end_span)
            cursor.advance()
            if end_name != name:
                cursor.fail(
                    f"expected \\end{{{name}}}, found \\end{{{end_name}}}", end_span
                )
            break
        if cursor.startswith("\\label{"):
            if label is not None:
                cursor.fail("duplicate \\label")
            label_span = cursor.span()
            cursor.advance(len("\\label{"))
            label = _read_label(cursor)
            if cursor.peek() != "}":
                cursor.fail("unterminated \\label", label_span)
            cursor.advance()
            continue
        if cursor.peek() == "$" or cursor.startswith("\\["):
            if formula is not None:
                cursor.fail("environment has more than one formula")
            formula, body_span = _read_math(cursor)
            continue
        if not cursor.peek():
            cursor.fail(f"unterminated environment {name}", span)
        if cursor.peek() == "\\":
            cmd_span = cursor.span()
            command = _peek_command_name(cursor)
            cursor.fail(f"unsupported macro \\{command}", cmd_span)
        cursor.fail("unexpected text inside environment")
    if formula is None:
        cursor.fail(f"environment {name} needs a formula", span)
    return ENVIRONMENTS[name], label, formula, span, body_span, label_span


def _read_math(cursor: Cursor, limit: int | None = None) -> tuple[str, Span]:
    span = cursor.span()
    if cursor.peek() == "$":
        cursor.advance()
        closer = "$"
    else:
        cursor.advance(2)
        closer = "\\]"
    body_span = cursor.span()
    start = cursor.index
    while cursor.peek() and (limit is None or cursor.index < limit):
        if cursor.peek() == "%":
            _skip_source_comment(cursor)
            continue
        if closer == "$" and cursor.peek() == "$" and not _escaped(cursor):
            body = cursor.text[start : cursor.index]
            cursor.advance()
            return body, body_span
        if closer == "\\]" and cursor.startswith("\\]") and not _escaped(cursor):
            body = cursor.text[start : cursor.index]
            cursor.advance(2)
            return body, body_span
        if cursor.startswith("\\text") and _command_ends(cursor, "text"):
            _skip_text_group(cursor)
            continue
        if cursor.peek() == "\\" and cursor.index + 1 < len(cursor.text):
            cursor.advance(2)
            continue
        cursor.advance()
    cursor.fail("unbalanced math delimiter", span)
    raise AssertionError("unreachable")


def _command_ends(cursor: Cursor, name: str) -> bool:
    end = cursor.index + 1 + len(name)
    return end == len(cursor.text) or not cursor.text[end].isalpha()


def _skip_text_group(cursor: Cursor) -> None:
    cursor.advance(len("\\text"))
    while cursor.peek() and cursor.peek() in " \t\r\n":
        cursor.advance()
    if cursor.peek() != "{":
        return
    cursor.advance()
    while cursor.peek() and cursor.peek() != "}":
        if cursor.peek() == "%":
            _skip_text_comment(cursor)
            continue
        if cursor.peek() == "\\":
            _skip_text_escape(cursor)
            continue
        cursor.advance()
    if cursor.peek() == "}":
        cursor.advance()


def _skip_text_comment(cursor: Cursor) -> None:
    while cursor.peek() and cursor.peek() != "\n":
        cursor.advance()
    if cursor.peek() == "\n":
        cursor.advance()
    while cursor.peek() and cursor.peek() in " \t":
        cursor.advance()


def _skip_text_escape(cursor: Cursor) -> None:
    cursor.advance()
    if cursor.startswith("textbackslash{}"):
        cursor.advance(len("textbackslash{}"))
        return
    if cursor.startswith("textasciitilde{}"):
        cursor.advance(len("textasciitilde{}"))
        return
    if cursor.startswith("^{}"):
        cursor.advance(3)
        return
    if cursor.peek():
        cursor.advance()


def _escaped(cursor: Cursor) -> bool:
    slashes = 0
    index = cursor.index - 1
    while index >= 0 and cursor.text[index] == "\\":
        slashes += 1
        index -= 1
    return slashes % 2 == 1


def _read_label(cursor: Cursor) -> str:
    chars: list[str] = []
    while cursor.peek() and cursor.peek() != "}":
        if cursor.peek() == "\n":
            cursor.fail("unterminated \\label")
        if cursor.peek() == "\\":
            chars.append(_read_label_escape(cursor))
            continue
        chars.append(cursor.advance())
    return "".join(chars)


def _read_label_escape(cursor: Cursor) -> str:
    span = cursor.span()
    cursor.advance()
    if cursor.startswith("textbackslash{}"):
        cursor.advance(len("textbackslash{}"))
        return "\\"
    if cursor.startswith("textasciitilde{}"):
        cursor.advance(len("textasciitilde{}"))
        return "~"
    if cursor.startswith("^{}"):
        cursor.advance(3)
        return "^"
    char = cursor.peek()
    if char in {"{", "}", "$", "%", "&", "#", "_"}:
        cursor.advance()
        return char
    cursor.fail(f"unsupported macro \\{char}", span)
    raise AssertionError("unreachable")


def _read_until(cursor: Cursor, stop: str, message: str) -> str:
    start = cursor.index
    while cursor.peek() and cursor.peek() != stop:
        if cursor.peek() == "\n":
            cursor.fail(message)
        cursor.advance()
    if cursor.peek() != stop:
        cursor.fail(message)
    return cursor.text[start : cursor.index]


def _skip_layout(cursor: Cursor) -> None:
    while cursor.peek() and cursor.peek() in " \t\r\n":
        cursor.advance()


def _peek_command_name(cursor: Cursor) -> str:
    index = cursor.index + 1
    if index >= len(cursor.text):
        return ""
    if not cursor.text[index].isalpha():
        return cursor.text[index]
    end = index
    while end < len(cursor.text) and cursor.text[end].isalpha():
        end += 1
    return cursor.text[index:end]


def _read_command_name(cursor: Cursor) -> str:
    cursor.advance()
    if not cursor.peek():
        return ""
    if not cursor.peek().isalpha():
        return cursor.advance()
    start = cursor.index
    while cursor.peek().isalpha():
        cursor.advance()
    return cursor.text[start : cursor.index]


def _build_module(
    blocks: list[tuple[str, str | None, str, Span, Span, Span | None]], path: str
) -> Module:
    module_name = None
    module_span = Span(path, 1, 1)
    name_span = module_span
    structs: list[StructDecl] = []
    enums: list[EnumDecl] = []
    funcs: list[Func] = []
    notations: list[NotationDecl] = []
    specs: list[tuple[str, str | None, str, Span, Span, Span | None]] = []
    pending_notations: list[tuple[str | None, str, Span, Span]] = []

    for kind, label, formula, span, body_span, label_span in blocks:
        if kind != "definition":
            specs.append((kind, label, formula, span, body_span, label_span))
            continue
        parsed = _parse_definition(formula, path, body_span, label)
        tag = parsed[0]
        if tag == "module":
            if module_name is not None:
                raise LocatedError(
                    Diagnostic(span.path, span.line, span.column, "duplicate module")
                )
            module_name = parsed[1]
            module_span = span
            name_span = parsed[2]
        elif tag == "struct":
            structs.append(parsed[1])
        elif tag == "enum":
            enums.append(parsed[1])
        elif tag == "fn":
            funcs.append(parsed[1])
        elif tag == "notation":
            pending_notations.append((label, formula, span, body_span))
        else:
            raise AssertionError(tag)

    if module_name is None:
        raise LocatedError(Diagnostic(path, 1, 1, "missing module definition"))

    for label, formula, span, body_span in pending_notations:
        notations.append(_parse_notation(formula, path, body_span, label))

    spec_decls = [
        _parse_spec(kind, label, formula, path, body_span, span, label_span)
        for kind, label, formula, span, body_span, label_span in specs
    ]
    return Module(
        module_name,
        name_span,
        [],
        funcs,
        module_span,
        path,
        structs,
        enums,
        spec_decls,
        notations,
    )


def _parse_definition(
    formula: str, path: str, span: Span, label: str | None
) -> tuple[object, ...]:
    parser = FormulaParser(formula, path, span)
    parser.skip()
    if parser.startswith_command("mathrm"):
        head = parser.read_mathrm()
        if head == "module":
            parser.skip()
            name, name_span = parser.read_mathtt_name()
            parser.expect_end()
            _check_label(label, "module", span)
            return ("module", name, name_span)
        if head == "struct":
            decl = parser.read_struct(span)
            parser.expect_end()
            _check_label(label, decl.name, span)
            return ("struct", decl)
        if head == "enum":
            decl = parser.read_enum(span)
            parser.expect_end()
            _check_label(label, decl.name, span)
            return ("enum", decl)
        parser.fail(f"unsupported definition {head}")
    if parser.peek_command() in {"mathbin", "mathop", "mathord"}:
        return ("notation",)
    func = parser.read_func(span)
    parser.expect_end()
    _check_label(label, func.name, span)
    return ("fn", func)


def _parse_notation(
    formula: str,
    path: str,
    span: Span,
    label: str | None,
) -> NotationDecl:
    parser = FormulaParser(formula, path, span)
    parser.skip()
    command = parser.peek_command()
    if command not in ARITY_TAG:
        parser.fail("expected a notation declaration")
    symbol = parser.read_arity_symbol()
    parser.skip()
    if not parser.startswith_command("mapsto"):
        parser.fail("expected \\mapsto")
    parser.read_command()
    parser.skip()
    target, target_span = parser.read_mathit_name()
    parser.expect_end()
    if label is not None and label != f"notation:{symbol}":
        parser.fail(f"label {label} does not match notation:{symbol}", span)
    return NotationDecl(symbol, target, span, target_span)


def _parse_spec(
    kind: str,
    label: str | None,
    formula: str,
    path: str,
    body_span: Span,
    span: Span,
    label_span: Span | None,
) -> SpecDecl:
    if label is None:
        raise LocatedError(
            Diagnostic(span.path, span.line, span.column, f"{kind} needs a \\label")
        )
    _check_spec_label(label, label_span if label_span is not None else span)
    parser = FormulaParser(formula, path, body_span)
    parser.skip()
    quantifier = ""
    params: list[Param] = []
    quant_span = None
    if parser.startswith_command("forall") or parser.startswith_command("exists"):
        saved = (parser.cursor.index, parser.cursor.line, parser.cursor.column)
        quant_span = parser.span()
        command = parser.read_command()
        parser.skip()
        if parser.startswith_command("mathit"):
            parser.read_mathit_name()
            parser.skip()
            if parser.peek() == ":":
                parser.cursor.index, parser.cursor.line, parser.cursor.column = saved
                quantifier = command
                parser.read_command()
                params = parser.read_quantified_params()
            else:
                parser.cursor.index, parser.cursor.line, parser.cursor.column = saved
                quant_span = None
        else:
            parser.cursor.index, parser.cursor.line, parser.cursor.column = saved
            quant_span = None
    if quant_span is not None:
        parser.enter_nest(quant_span)
        try:
            body = parser.parse_expr(0)
        finally:
            parser.leave_nest()
    else:
        body = parser.parse_expr(0)
    parser.expect_end()
    return SpecDecl(kind, label, params, body, span, span, quantifier)


def _check_spec_label(label: str, span: Span) -> None:
    if (
        not label
        or not is_ident_start(label[0])
        or not all(is_ident_continue(char) for char in label)
        or label in KEYWORDS
    ):
        raise LocatedError(
            Diagnostic(span.path, span.line, span.column, f"invalid name {label}")
        )


def _check_label(label: str | None, expected: str, span: Span) -> None:
    if label is not None and label != expected:
        raise LocatedError(
            Diagnostic(
                span.path,
                span.line,
                span.column,
                f"label {label} does not match {expected}",
            )
        )


class FormulaParser:
    def __init__(
        self,
        formula: str,
        path: str,
        origin: Span,
    ) -> None:
        self.cursor = Cursor(formula, path)
        self.origin = origin
        self.depth = 0

    def enter_nest(self, span: Span) -> None:
        self.depth += 1
        if self.depth > MAX_PARSE_DEPTH:
            self.fail(DEPTH_ERROR, span)

    def leave_nest(self) -> None:
        self.depth -= 1

    def span(self) -> Span:
        if self.cursor.line == 1:
            return Span(
                self.origin.path,
                self.origin.line,
                self.origin.column + self.cursor.column - 1,
            )
        return Span(
            self.origin.path,
            self.origin.line + self.cursor.line - 1,
            self.cursor.column,
        )

    def fail(self, message: str, span: Span | None = None) -> None:
        self.cursor.fail(message, span if span is not None else self.span())

    def peek(self) -> str:
        return self.cursor.peek()

    def skip(self) -> None:
        while True:
            if self.cursor.peek() and self.cursor.peek() in " \t\r\n~":
                self.cursor.advance()
                continue
            if self.cursor.peek() == "\\" and self._spacing_command():
                continue
            break

    def _spacing_command(self) -> bool:
        saved = (self.cursor.index, self.cursor.line, self.cursor.column)
        name = _read_command_name(self.cursor)
        if name in SPACING:
            return True
        self.cursor.index, self.cursor.line, self.cursor.column = saved
        return False

    def startswith_command(self, name: str) -> bool:
        prefix = "\\" + name
        if not self.cursor.startswith(prefix):
            return False
        end = self.cursor.index + len(prefix)
        return end == len(self.cursor.text) or not self.cursor.text[end].isalpha()

    def peek_command(self) -> str:
        if self.cursor.peek() != "\\":
            return ""
        return _peek_command_name(self.cursor)

    def read_command(self) -> str:
        if self.cursor.peek() != "\\":
            self.fail("expected a command")
        return _read_command_name(self.cursor)

    def expect_end(self) -> None:
        self.skip()
        if self.cursor.peek():
            if self._starts_primary():
                self.fail("ambiguous juxtaposition")
            self.fail("unexpected input in formula")

    def parse_expr(self, level: int) -> Expr:
        if level >= 8:
            return self.parse_unary()
        left = self.parse_expr(level + 1)
        while True:
            self.skip()
            op = self._peek_binary(level)
            if op is None:
                break
            op_span = self.span()
            self._consume_binary(op)
            right = self.parse_expr(level + 1)
            kind, _prec = op
            if kind.startswith("notation:"):
                left = NotationInfix(kind.split(":", 1)[1], left, right, op_span)
            else:
                left = Binary(kind, left, right, op_span)
        return left

    def parse_unary(self) -> Expr:
        self.skip()
        if self.startswith_command("neg") or self.peek() == "-":
            span = self.span()
            if self.peek() == "-":
                self.cursor.advance()
                op = "-"
            else:
                self.read_command()
                op = "!"
            self.enter_nest(span)
            try:
                if op == "-" and self._is_i32_min_literal():
                    expr: Expr = self._parse_int_literal(allow_min_magnitude=True)
                else:
                    expr = self.parse_unary()
                return Unary(op, expr, span)
            finally:
                self.leave_nest()
        if self.peek_command() in {"mathop", "mathord", "mathbin"}:
            return self._parse_notation_unary()
        if self.peek_command() in {"sum", "prod", "forall", "exists", "max", "min"}:
            return self._parse_fold()
        if self.startswith_command("mathrm"):
            span = self.span()
            saved = (self.cursor.index, self.cursor.line, self.cursor.column)
            value = self.read_mathrm()
            if value == "first":
                self.enter_nest(span)
                try:
                    return self._parse_fold_after("first", span)
                finally:
                    self.leave_nest()
            self.cursor.index, self.cursor.line, self.cursor.column = saved
        return self.parse_postfix()

    def _parse_fold(self) -> Expr:
        span = self.span()
        op = self.read_command()
        self.enter_nest(span)
        try:
            return self._parse_fold_after(op, span)
        finally:
            self.leave_nest()

    def _parse_fold_after(self, op: str, span: Span) -> Expr:
        self.skip()
        name, name_span = self.read_mathit_name()
        self.skip()
        if not self.startswith_command("in"):
            self.fail("expected \\in")
        self.read_command()
        domain = self.parse_expr(0)
        self.skip()
        if self.cursor.startswith(".."):
            dots = self.span()
            self.cursor.advance(2)
            end = self.parse_expr(0)
            domain = Range(domain, end, dots)
        self.skip()
        if self.peek() != ",":
            self.fail("expected ','")
        self.cursor.advance()
        body = self.parse_expr(0)
        return Fold(op, name, domain, body, span, name_span)

    def _parse_notation_unary(self) -> Expr:
        span = self.span()
        command = self.peek_command()
        symbol = self.read_arity_symbol()
        if ARITY_TAG[command] == 0:
            return NotationAtom(symbol, span)
        if ARITY_TAG[command] == 1:
            self.enter_nest(span)
            try:
                return NotationPrefix(symbol, self.parse_unary(), span)
            finally:
                self.leave_nest()
        self.fail(f"infix notation {symbol} needs a left operand", span)
        raise AssertionError("unreachable")

    def parse_postfix(self) -> Expr:
        expr = self.parse_primary()
        while True:
            self.skip()
            if self.cursor.startswith(".."):
                break
            if self.peek() == ".":
                dot = self.span()
                self.cursor.advance()
                self.skip()
                field, field_span = self.read_mathit_name()
                self.skip()
                if self.peek() == "(" and isinstance(expr, Name):
                    call_span = self.span()
                    self.cursor.advance()
                    self.enter_nest(call_span)
                    try:
                        args = self._parse_args()
                    finally:
                        self.leave_nest()
                    expr = Call(Select(expr.name, field, field_span), args, expr.span)
                    continue
                if self.cursor.startswith("\\{") and isinstance(expr, Name):
                    brace = self.span()
                    self.cursor.advance(2)
                    self.enter_nest(brace)
                    try:
                        fields = self._parse_struct_fields()
                    finally:
                        self.leave_nest()
                    expr = StructLit(expr.name, field, fields, expr.span)
                    continue
                expr = FieldAccess(expr, field, dot)
                continue
            if self.peek() == "(":
                if not isinstance(expr, Name):
                    self.fail("expected a function name")
                call_span = self.span()
                self.cursor.advance()
                self.enter_nest(call_span)
                try:
                    args = self._parse_args()
                finally:
                    self.leave_nest()
                expr = Call(expr, args, expr.span)
                continue
            if self.cursor.startswith("\\{"):
                if not isinstance(expr, Name):
                    self.fail("expected a struct name")
                brace = self.span()
                self.cursor.advance(2)
                self.enter_nest(brace)
                try:
                    fields = self._parse_struct_fields()
                finally:
                    self.leave_nest()
                expr = StructLit(None, expr.name, fields, expr.span)
                continue
            if self.peek() == "[":
                bracket = self.span()
                self.cursor.advance()
                self.enter_nest(bracket)
                try:
                    index = self.parse_expr(0)
                    self.skip()
                    if self.peek() != "]":
                        self.fail("unbalanced delimiter")
                    self.cursor.advance()
                finally:
                    self.leave_nest()
                expr = Index(expr, index, bracket)
                continue
            break
        self.skip()
        if self._starts_primary():
            self.fail("ambiguous juxtaposition")
        return expr

    def parse_primary(self) -> Expr:
        self.skip()
        span = self.span()
        if self.peek() in ASCII_DIGITS:
            return self._parse_int_literal()
        if self.peek().isdigit():
            self.fail(f"unexpected character {unexpected_char_repr(self.peek())}", span)
        if self.startswith_command("mathrm"):
            value = self.read_mathrm()
            if value == "true":
                return BoolLit(True, span)
            if value == "none":
                return NoneLit(span)
            if value == "false":
                return BoolLit(False, span)
            self.fail(f"unsupported macro \\mathrm{{{value}}}", span)
        if self.startswith_command("mathit"):
            name, name_span = self.read_mathit_name()
            self.skip()
            if self.peek() == "(":
                call_span = self.span()
                self.cursor.advance()
                self.enter_nest(call_span)
                try:
                    args = self._parse_args()
                finally:
                    self.leave_nest()
                return Call(Name(name, name_span), args, name_span)
            return Name(name, name_span)
        if self.startswith_command("text"):
            return StringLit(self.read_text(), span)
        if self.peek() == "(" or self.cursor.startswith("\\left"):
            self._consume_open_paren()
            self.enter_nest(span)
            try:
                expr = self.parse_expr(0)
                self.skip()
                if not self._consume_close_paren():
                    self.fail("unbalanced delimiter")
                return expr
            finally:
                self.leave_nest()
        if self.peek() == "[":
            self.cursor.advance()
            self.enter_nest(span)
            try:
                elements: list[Expr] = []
                self.skip()
                if self.peek() != "]":
                    elements.append(self.parse_expr(0))
                    self.skip()
                    while self.peek() == ",":
                        self.cursor.advance()
                        self.skip()
                        if self.peek() == "]":
                            self.fail("expected an expression")
                        elements.append(self.parse_expr(0))
                        self.skip()
                if self.peek() != "]":
                    self.fail("unbalanced delimiter")
                self.cursor.advance()
                return SliceLit(elements, span)
            finally:
                self.leave_nest()
        if self.peek() == "\\":
            self.fail(f"unsupported macro \\{self.peek_command()}")
        if not self.peek():
            self.fail("expected an expression")
        self.fail(f"unexpected character {self.peek()}")
        raise AssertionError("unreachable")

    def _is_i32_min_literal(self) -> bool:
        saved = (self.cursor.index, self.cursor.line, self.cursor.column)
        self.skip()
        if self.peek() not in ASCII_DIGITS:
            self.cursor.index, self.cursor.line, self.cursor.column = saved
            return False
        start = self.cursor.index
        while self.peek() in ASCII_DIGITS:
            self.cursor.advance()
        digits = self.cursor.text[start : self.cursor.index].lstrip("0") or "0"
        self.cursor.index, self.cursor.line, self.cursor.column = saved
        return digits == I32_MIN_MAGNITUDE_DIGITS

    def _parse_int_literal(self, allow_min_magnitude: bool = False) -> IntLit:
        self.skip()
        span = self.span()
        start = self.cursor.index
        while self.peek() in ASCII_DIGITS:
            self.cursor.advance()
        digits = self.cursor.text[start : self.cursor.index].lstrip("0") or "0"
        if allow_min_magnitude and digits == I32_MIN_MAGNITUDE_DIGITS:
            return IntLit(2147483648, span)
        if len(digits) > len(I32_MAX_DIGITS) or (
            len(digits) == len(I32_MAX_DIGITS) and digits > I32_MAX_DIGITS
        ):
            self.fail(INT_RANGE_ERROR, span)
        return IntLit(int(digits), span)

    def _parse_args(self) -> list[Expr]:
        args: list[Expr] = []
        self.skip()
        if self.peek() != ")":
            args.append(self.parse_expr(0))
            self.skip()
            while self.peek() == ",":
                self.cursor.advance()
                self.skip()
                if self.peek() == ")":
                    self.fail("expected an expression")
                args.append(self.parse_expr(0))
                self.skip()
        if self.peek() != ")":
            self.fail("unbalanced delimiter")
        self.cursor.advance()
        return args

    def _parse_struct_fields(self) -> list[tuple[str, Expr, Span]]:
        fields: list[tuple[str, Expr, Span]] = []
        self.skip()
        if not self.cursor.startswith("\\}"):
            fields.append(self._parse_struct_field())
            self.skip()
            while self.peek() == ",":
                self.cursor.advance()
                self.skip()
                if self.cursor.startswith("\\}"):
                    self.fail("expected a field")
                fields.append(self._parse_struct_field())
                self.skip()
        if not self.cursor.startswith("\\}"):
            self.fail("unbalanced delimiter")
        self.cursor.advance(2)
        return fields

    def _parse_struct_field(self) -> tuple[str, Expr, Span]:
        name, span = self.read_mathit_name()
        self.skip()
        if self.peek() != ":":
            self.fail("expected ':'")
        self.cursor.advance()
        value = self.parse_expr(0)
        return name, value, span

    def read_func(self, span: Span) -> Func:
        name, name_span = self.read_mathit_name()
        self.skip()
        if self.peek() != "(":
            self.fail("expected '('")
        self.cursor.advance()
        params: list[Param] = []
        self.skip()
        if self.peek() != ")":
            params.append(self._read_param())
            self.skip()
            while self.peek() == ",":
                self.cursor.advance()
                params.append(self._read_param())
                self.skip()
        if self.peek() != ")":
            self.fail("unbalanced delimiter")
        self.cursor.advance()
        self.skip()
        if not self.startswith_command("to"):
            self.fail("expected \\to")
        self.read_command()
        ret = self.read_type()
        return Func(name, params, ret, None, span, name_span)

    def _read_param(self) -> Param:
        self.skip()
        name, span = self.read_mathit_name()
        self.skip()
        if self.peek() != ":":
            self.fail("expected ':'")
        self.cursor.advance()
        return Param(name, self.read_type(), span)

    def read_quantified_params(self) -> list[Param]:
        params = [self._read_param()]
        self.skip()
        while self.peek() == ",":
            self.cursor.advance()
            params.append(self._read_param())
            self.skip()
        if self.peek() != ".":
            self.fail("expected '.'")
        self.cursor.advance()
        return params

    def read_type(self) -> TypeRef:
        self.skip()
        is_option = False
        if self.peek() == "?":
            self.cursor.advance()
            is_option = True
            self.skip()
        opens: list[Span] = []
        entered = 0
        try:
            while self.peek() == "[":
                span = self.span()
                self.enter_nest(span)
                entered += 1
                opens.append(span)
                self.cursor.advance()
                self.skip()
            inner = self._read_base_type()
            for _span in opens:
                self.skip()
                if self.peek() != "]":
                    self.fail("unbalanced delimiter")
                self.cursor.advance()
                self.leave_nest()
                entered -= 1
                self.skip()
        finally:
            while entered:
                self.leave_nest()
                entered -= 1
        if len(opens) > 1:
            self.fail("expected ']', found '['", opens[1])
        if len(opens) == 1:
            return TypeRef(
                inner.name, inner.span, is_slice=True, module=inner.module
            )
        if is_option:
            return TypeRef(
                inner.name, inner.span, module=inner.module, is_option=True
            )
        return inner

    def _read_base_type(self) -> TypeRef:
        self.skip()
        span = self.span()
        if self.startswith_command("Nat"):
            self.read_command()
            return TypeRef("Nat", span)
        if self.startswith_command("mathbb"):
            self.read_command()
            if not self.cursor.startswith("{N}"):
                self.fail("expected \\mathbb{N}")
            self.cursor.advance(3)
            return TypeRef("Nat", span)
        if self.startswith_command("mathtt"):
            name, name_span = self.read_mathtt_name()
            if name not in {"i32", "bool", "string"}:
                self.fail(f"unknown type {name}", name_span)
            return TypeRef(name, name_span)
        module = None
        name, name_span = self.read_mathit_name()
        if self.cursor.startswith(".\\mathit"):
            self.cursor.advance()
            module = name
            name, name_span = self.read_mathit_name()
        return TypeRef(name, name_span, module=module)

    def read_struct(self, span: Span) -> StructDecl:
        self.skip()
        name, name_span = self.read_mathit_name()
        self.skip()
        if self.peek() != "(":
            self.fail("expected '('")
        self.cursor.advance()
        fields: list[Field] = []
        self.skip()
        if self.peek() == ")":
            self.fail(f"struct {name} needs at least one field")
        fields.append(self._read_field())
        self.skip()
        while self.peek() == ",":
            self.cursor.advance()
            fields.append(self._read_field())
            self.skip()
        if self.peek() != ")":
            self.fail("unbalanced delimiter")
        self.cursor.advance()
        return StructDecl(name, fields, span, name_span)

    def _read_field(self) -> Field:
        self.skip()
        name, span = self.read_mathit_name()
        self.skip()
        if self.peek() != ":":
            self.fail("expected ':'")
        self.cursor.advance()
        return Field(name, self.read_type(), span)

    def read_enum(self, span: Span) -> EnumDecl:
        self.skip()
        name, name_span = self.read_mathit_name()
        self.skip()
        if self.peek() != "(":
            self.fail("expected '('")
        self.cursor.advance()
        variants: list[EnumVariant] = []
        self.skip()
        if self.peek() == ")":
            self.fail(f"enum {name} needs at least one variant")
        variant, variant_span = self.read_mathit_name()
        variants.append(EnumVariant(variant, variant_span))
        self.skip()
        while self.peek() == ",":
            self.cursor.advance()
            self.skip()
            variant, variant_span = self.read_mathit_name()
            variants.append(EnumVariant(variant, variant_span))
            self.skip()
        if self.peek() != ")":
            self.fail("unbalanced delimiter")
        self.cursor.advance()
        return EnumDecl(name, variants, span, name_span)

    def read_mathrm(self) -> str:
        self.read_command()
        return self._read_braced_raw("mathrm")

    def read_mathit_name(self) -> tuple[str, Span]:
        span = self.span()
        if not self.startswith_command("mathit"):
            self.fail("expected \\mathit")
        self.read_command()
        name = self._read_braced_escaped("mathit")
        _check_rendered_name(name, span, self)
        return name, span

    def read_mathtt_name(self) -> tuple[str, Span]:
        span = self.span()
        if not self.startswith_command("mathtt"):
            self.fail("expected \\mathtt")
        self.read_command()
        name = self._read_braced_escaped("mathtt")
        _check_rendered_name(name, span, self)
        return name, span

    def read_text(self) -> str:
        self.read_command()
        value = self._read_braced_escaped("text", comments=True)
        span = self.span()
        for char in value:
            if char not in {
                "\\",
                "{",
                "}",
                "$",
                "%",
                "&",
                "#",
                "_",
                "^",
                "~",
            } and not text_char(char):
                self.fail(f"cannot render U+{ord(char):04X}", span)
        return value

    def read_arity_symbol(self) -> str:
        command = self.read_command()
        if command not in {"mathbin", "mathop", "mathord"}:
            self.fail("expected a notation symbol")
        self.skip()
        if self.peek() != "{":
            self.fail("expected '{'")
        self.cursor.advance()
        self.skip()
        if self.peek() != "\\":
            self.fail("expected a notation command")
        symbol_command = self.read_command()
        symbol = _symbol_for_command(symbol_command)
        if symbol is None:
            self.fail(f"unsupported macro \\{symbol_command}")
        self.skip()
        if self.peek() != "}":
            self.fail("unbalanced delimiter")
        self.cursor.advance()
        return symbol

    def _read_braced_raw(self, command: str) -> str:
        self.skip()
        if self.peek() != "{":
            self.fail(f"expected '{{' after \\{command}")
        self.cursor.advance()
        start = self.cursor.index
        while self.peek() and self.peek() != "}":
            if self.peek() == "\\":
                self.fail(f"unsupported macro in \\{command}")
            self.cursor.advance()
        if self.peek() != "}":
            self.fail("unbalanced delimiter")
        value = self.cursor.text[start : self.cursor.index]
        self.cursor.advance()
        return value

    def _read_braced_escaped(self, command: str, comments: bool = False) -> str:
        self.skip()
        if self.peek() != "{":
            self.fail(f"expected '{{' after \\{command}")
        self.cursor.advance()
        chars: list[str] = []
        while self.peek() and self.peek() != "}":
            if comments and self.peek() == "%":
                self._skip_text_comment()
                continue
            if self.peek() == "\\":
                chars.append(self._read_kept_escape())
                continue
            chars.append(self.cursor.advance())
        if self.peek() != "}":
            self.fail("unbalanced delimiter")
        self.cursor.advance()
        return "".join(chars)

    def _skip_text_comment(self) -> None:
        while self.peek() and self.peek() != "\n":
            self.cursor.advance()
        if self.peek() == "\n":
            self.cursor.advance()
        while self.peek() and self.peek() in " \t":
            self.cursor.advance()

    def _read_kept_escape(self) -> str:
        span = self.span()
        self.cursor.advance()
        if self.cursor.startswith("textbackslash{}"):
            self.cursor.advance(len("textbackslash{}"))
            return "\\"
        if self.cursor.startswith("textasciitilde{}"):
            self.cursor.advance(len("textasciitilde{}"))
            return "~"
        if self.cursor.startswith("^{}"):
            self.cursor.advance(3)
            return "^"
        char = self.cursor.peek()
        if char in {"{", "}", "$", "%", "&", "#", "_"}:
            self.cursor.advance()
            return char
        self.fail(f"unsupported macro \\{char}", span)
        raise AssertionError("unreachable")

    def _peek_binary(self, level: int) -> tuple[str, int] | None:
        if self.peek_command() == "mathbin" and level == 7:
            saved = (self.cursor.index, self.cursor.line, self.cursor.column)
            symbol = self.read_arity_symbol()
            self.cursor.index, self.cursor.line, self.cursor.column = saved
            return (f"notation:{symbol}", 7)
        command = self.peek_command()
        if command in BINARY_COMMANDS and BINARY_COMMANDS[command][1] == level:
            return BINARY_COMMANDS[command]
        if self.peek() in BINARY_CHARS and BINARY_CHARS[self.peek()][1] == level:
            return BINARY_CHARS[self.peek()]
        return None

    def _consume_binary(self, op: tuple[str, int]) -> None:
        kind, _prec = op
        if kind.startswith("notation:"):
            self.read_arity_symbol()
            return
        if self.peek() == "\\":
            self.read_command()
            return
        self.cursor.advance()

    def _starts_primary(self) -> bool:
        if self.peek() in ASCII_DIGITS or self.peek() in {"(", "["}:
            return True
        if self.cursor.startswith("\\left"):
            return True
        return self.peek_command() in PRIMARY_COMMANDS

    def _consume_open_paren(self) -> None:
        if self.cursor.startswith("\\left("):
            self.cursor.advance(len("\\left("))
            return
        if self.peek() == "(":
            self.cursor.advance()
            return
        self.fail("unsupported macro \\left")

    def _consume_close_paren(self) -> bool:
        if self.cursor.startswith("\\right)"):
            self.cursor.advance(len("\\right)"))
            return True
        if self.peek() == ")":
            self.cursor.advance()
            return True
        return False


def _symbol_for_command(command: str) -> str | None:
    spelled = "\\" + command
    for symbol, latex in SYMBOL_LATEX.items():
        if latex == spelled:
            return symbol
    return None


def _check_rendered_name(name: str, span: Span, parser: FormulaParser) -> None:
    if not name or not is_ident_start(name[0]) or not all(
        is_ident_continue(char) for char in name
    ):
        parser.fail(f"invalid name {name}", span)
    for char in name:
        if not math_name_char(char):
            parser.fail(f"cannot render U+{ord(char):04X}", span)
