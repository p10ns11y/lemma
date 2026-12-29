"""Print a parsed `.lmi` tree as the KaTeX-ready subset that the importer reads."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from lemma.ast import (
    Binary,
    BoolLit,
    Call,
    Diagnostic,
    EnumDecl,
    Expr,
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
from lemma.lex import ESCAPES
from lemma.load import normalize
from lemma.parse import parse
from lemma.symbols import SYMBOL_LATEX

# Binding power of each printed form. Higher binds tighter.
PREC_IFF = 1
PREC_IMPLIES = 2
PREC_OR = 3
PREC_AND = 4
PREC_CMP = 5
PREC_ADD = 6
PREC_MUL = 7
PREC_UNARY = 8
PREC_POSTFIX = 9
PREC_PRIMARY = 10

LATEX_SPECIAL = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "%": r"\%",
    "&": r"\&",
    "#": r"\#",
    "_": r"\_",
    "^": r"\^{}",
    "~": r"\textasciitilde{}",
}

BINARY_LATEX = {
    "<=>": (r"\iff", PREC_IFF),
    "=>": (r"\Rightarrow", PREC_IMPLIES),
    "||": (r"\lor", PREC_OR),
    "&&": (r"\land", PREC_AND),
    "==": ("=", PREC_CMP),
    "!=": (r"\ne", PREC_CMP),
    "<": ("<", PREC_CMP),
    ">": (">", PREC_CMP),
    "<=": (r"\le", PREC_CMP),
    ">=": (r"\ge", PREC_CMP),
    "+": ("+", PREC_ADD),
    "-": ("-", PREC_ADD),
    "*": (r"\cdot", PREC_MUL),
    "/": ("/", PREC_MUL),
    "%": (r"\bmod", PREC_MUL),
}


def emit_latex(path: str, as_json: bool = False) -> int:
    display = normalize(Path(path))
    if Path(path).suffix != ".lmi":
        diagnostic = Diagnostic(display, 1, 1, "expected a .lmi interface file")
        print(format_diagnostic(diagnostic, {}), file=sys.stderr)
        return 1
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        diagnostic = Diagnostic(display, 1, 1, f"cannot read {display}")
        print(format_diagnostic(diagnostic, {}), file=sys.stderr)
        return 1
    try:
        module = parse(text, display, interface=True)
    except LocatedError as err:
        print(format_diagnostic(err.diagnostic, {display: text}), file=sys.stderr)
        return 1
    diagnostics = verify_interface(module)
    diagnostics.extend(check_latex(module, text))
    if diagnostics:
        sources = {display: text}
        for diagnostic in diagnostics:
            print(format_diagnostic(diagnostic, sources), file=sys.stderr)
        return 1
    if as_json:
        sys.stdout.write(json.dumps(formula_list(module), ensure_ascii=False))
        sys.stdout.write("\n")
        return 0
    sys.stdout.write(print_module(module))
    return 0


def formula_list(module: Module) -> list[str]:
    arity = {func.name: len(func.params) for func in module.funcs}
    formulas = [_module_formula(module)]
    for decl in module.structs:
        formulas.append(_struct_formula(decl))
    for decl in module.enums:
        formulas.append(_enum_formula(decl))
    for func in module.funcs:
        formulas.append(_func_formula(func))
    for decl in module.notations:
        formulas.append(_notation_formula(decl, arity.get(decl.target, 0)))
    for spec in module.specs:
        formulas.append(_spec_body(spec))
    return formulas


def print_module(module: Module) -> str:
    blocks = [
        _environment("definition", "module", _module_formula(module)),
    ]
    for decl in module.structs:
        blocks.append(_environment("definition", decl.name, _struct_formula(decl)))
    for decl in module.enums:
        blocks.append(_environment("definition", decl.name, _enum_formula(decl)))
    for func in module.funcs:
        blocks.append(_environment("definition", func.name, _func_formula(func)))
    arity = {func.name: len(func.params) for func in module.funcs}
    for decl in module.notations:
        blocks.append(
            _environment(
                "definition",
                f"notation:{decl.symbol}",
                _notation_formula(decl, arity.get(decl.target, 0)),
            )
        )
    for spec in module.specs:
        env = "axiom" if spec.kind == "axiom" else "lemma"
        blocks.append(_environment(env, spec.name, _spec_body(spec)))
    return "\n".join(blocks) + "\n"


def _module_formula(module: Module) -> str:
    name = _escape_math(module.name)
    return rf"\mathrm{{module}}\;\mathtt{{{name}}}"


def _struct_formula(decl: StructDecl) -> str:
    fields = r",\;".join(
        rf"{_latex_ident(field.name)}: {_type_latex(field.type)}" for field in decl.fields
    )
    return rf"\mathrm{{struct}}\;{_latex_ident(decl.name)}\;({fields})"


def _enum_formula(decl: EnumDecl) -> str:
    variants = r",\;".join(_latex_ident(variant.name) for variant in decl.variants)
    return rf"\mathrm{{enum}}\;{_latex_ident(decl.name)}\;({variants})"


def _func_formula(func: Func) -> str:
    params = r" \times ".join(_type_latex(param.type) for param in func.params)
    if not params:
        params = r"()"
    return rf"{_latex_ident(func.name)} : {params} \to {_type_latex(func.ret)}"


def _notation_formula(decl: NotationDecl, arity: int) -> str:
    return rf"{_symbol_latex(decl.symbol, arity)} \mapsto {_latex_ident(decl.target)}"


def _spec_body(spec: SpecDecl) -> str:
    body = _expr(spec.body, 0)
    if not spec.quantifier:
        return body
    command = r"\forall" if spec.quantifier == "forall" else r"\exists"
    params = r",\;".join(
        rf"{_latex_ident(param.name)} : {_type_latex(param.type)}" for param in spec.params
    )
    return rf"{command} {params}.\; {body}"


def _environment(kind: str, label: str, body: str) -> str:
    return (
        f"\\begin{{{kind}}}\n"
        f"\\label{{{_label_latex(label)}}}\n"
        f"${body}$\n"
        f"\\end{{{kind}}}"
    )


def _type_latex(type_ref: TypeRef) -> str:
    if type_ref.name == "Nat" and type_ref.module is None:
        base = r"\mathbb{N}"
    elif type_ref.module:
        base = rf"{_latex_ident(type_ref.module)}.{_latex_ident(type_ref.name)}"
    elif type_ref.name in {"i32", "bool", "string"}:
        base = rf"\mathtt{{{type_ref.name}}}"
    else:
        base = _latex_ident(type_ref.name)
    if type_ref.is_slice:
        return rf"[{base}]"
    return base


def _expr(expr: Expr, parent: int) -> str:
    text, prec = _expr_prec(expr)
    if prec < parent:
        return rf"({text})"
    return text


def _expr_prec(expr: Expr) -> tuple[str, int]:
    if isinstance(expr, IntLit):
        return (str(expr.value), PREC_PRIMARY)
    if isinstance(expr, BoolLit):
        name = "true" if expr.value else "false"
        return (rf"\mathrm{{{name}}}", PREC_PRIMARY)
    if isinstance(expr, StringLit):
        return (rf"\text{{{_escape_chars(expr.value)}}}", PREC_PRIMARY)
    if isinstance(expr, Name):
        return (_latex_ident(expr.name), PREC_PRIMARY)
    if isinstance(expr, Unary):
        op = r"\neg " if expr.op == "!" else "-"
        return (f"{op}{_expr(expr.expr, PREC_UNARY)}", PREC_UNARY)
    if isinstance(expr, Binary):
        symbol, prec = BINARY_LATEX[expr.op]
        left = _expr(expr.left, prec)
        right = _expr(expr.right, prec + 1)
        return (f"{left} {symbol} {right}", prec)
    if isinstance(expr, Call):
        callee = expr.callee
        if isinstance(callee, Name):
            head = _latex_ident(callee.name)
        elif isinstance(callee, Select):
            head = rf"{_latex_ident(callee.module)}.{_latex_ident(callee.name)}"
        else:
            raise AssertionError(type(callee))
        args = ", ".join(_expr(arg, 0) for arg in expr.args)
        return (f"{head}({args})", PREC_POSTFIX)
    if isinstance(expr, FieldAccess):
        return (
            rf"{_expr(expr.target, PREC_POSTFIX)}.{_latex_ident(expr.field)}",
            PREC_POSTFIX,
        )
    if isinstance(expr, StructLit):
        name = (
            rf"{_latex_ident(expr.module)}.{_latex_ident(expr.name)}"
            if expr.module
            else _latex_ident(expr.name)
        )
        fields = ", ".join(
            rf"{_latex_ident(field)}: {_expr(value, 0)}"
            for field, value, _span in expr.fields
        )
        return (rf"{name}\{{{fields}\}}", PREC_POSTFIX)
    if isinstance(expr, SliceLit):
        elems = ", ".join(_expr(elem, 0) for elem in expr.elements)
        return (rf"[{elems}]", PREC_PRIMARY)
    if isinstance(expr, Index):
        return (
            rf"{_expr(expr.target, PREC_POSTFIX)}[{_expr(expr.index, 0)}]",
            PREC_POSTFIX,
        )
    if isinstance(expr, NotationAtom):
        return (_symbol_latex(expr.symbol, 0), PREC_PRIMARY)
    if isinstance(expr, NotationPrefix):
        return (
            rf"{_symbol_latex(expr.symbol, 1)} {_expr(expr.expr, PREC_UNARY)}",
            PREC_UNARY,
        )
    if isinstance(expr, NotationInfix):
        left = _expr(expr.left, PREC_MUL)
        right = _expr(expr.right, PREC_MUL + 1)
        return (f"{left} {_symbol_latex(expr.symbol, 2)} {right}", PREC_MUL)
    raise AssertionError(type(expr))


def _latex_ident(name: str) -> str:
    return rf"\mathit{{{_escape_math(name)}}}"


def _label_latex(label: str) -> str:
    return "".join(
        char if char == "_" else LATEX_SPECIAL.get(char, char) for char in label
    )


def _symbol_latex(symbol: str, arity: int) -> str:
    body = SYMBOL_LATEX[symbol]
    if arity == 2:
        return rf"\mathbin{{{body}}}"
    if arity == 1:
        return rf"\mathop{{{body}}}"
    if arity == 0:
        return rf"\mathord{{{body}}}"
    raise AssertionError(arity)


def _escape_math(value: str) -> str:
    return "".join(LATEX_SPECIAL.get(char, char) for char in value)


def _escape_chars(value: str) -> str:
    return "".join(LATEX_SPECIAL.get(char, char) for char in value)


def check_latex(module: Module, source: str) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    _check_name(module.name, module.name_span, diagnostics)
    for decl in module.structs:
        _check_name(decl.name, decl.name_span, diagnostics)
        for field in decl.fields:
            _check_name(field.name, field.span, diagnostics)
            _check_type(field.type, diagnostics)
    for decl in module.enums:
        _check_name(decl.name, decl.name_span, diagnostics)
        for variant in decl.variants:
            _check_name(variant.name, variant.span, diagnostics)
    for func in module.funcs:
        _check_name(func.name, func.name_span, diagnostics)
        for param in func.params:
            _check_name(param.name, param.span, diagnostics)
            _check_type(param.type, diagnostics)
        _check_type(func.ret, diagnostics)
    for decl in module.notations:
        _check_name(decl.target, decl.target_span, diagnostics)
    for spec in module.specs:
        _check_name(spec.name, spec.name_span, diagnostics)
        for param in spec.params:
            _check_name(param.name, param.span, diagnostics)
            _check_type(param.type, diagnostics)
        _check_expr(spec.body, source, diagnostics)
    return diagnostics


def _check_type(type_ref: TypeRef, diagnostics: list[Diagnostic]) -> None:
    if type_ref.module:
        column = type_ref.span.column - len(type_ref.module) - 1
        module_span = Span(type_ref.span.path, type_ref.span.line, column)
        _check_name(type_ref.module, module_span, diagnostics)
    _check_name(type_ref.name, type_ref.span, diagnostics)


def _check_name(name: str, span: Span, diagnostics: list[Diagnostic]) -> None:
    for index, char in enumerate(name):
        if math_name_char(char):
            continue
        diagnostics.append(
            Diagnostic(
                span.path,
                span.line,
                span.column + index,
                f"cannot render U+{ord(char):04X}",
            )
        )
        return


def _check_expr(expr: Expr, source: str, diagnostics: list[Diagnostic]) -> None:
    if isinstance(expr, (IntLit, BoolLit)):
        return
    if isinstance(expr, StringLit):
        _check_string(expr, source, diagnostics)
        return
    if isinstance(expr, Name):
        _check_name(expr.name, expr.span, diagnostics)
        return
    if isinstance(expr, Unary):
        _check_expr(expr.expr, source, diagnostics)
        return
    if isinstance(expr, Binary):
        _check_expr(expr.left, source, diagnostics)
        _check_expr(expr.right, source, diagnostics)
        return
    if isinstance(expr, Call):
        callee = expr.callee
        if isinstance(callee, Name):
            _check_name(callee.name, callee.span, diagnostics)
        elif isinstance(callee, Select):
            _check_name(callee.module, expr.span, diagnostics)
            _check_name(callee.name, callee.span, diagnostics)
        else:
            raise AssertionError(type(callee))
        for arg in expr.args:
            _check_expr(arg, source, diagnostics)
        return
    if isinstance(expr, FieldAccess):
        _check_expr(expr.target, source, diagnostics)
        _check_name(expr.field, expr.span, diagnostics)
        return
    if isinstance(expr, StructLit):
        if expr.module:
            _check_name(expr.module, expr.span, diagnostics)
        _check_name(expr.name, expr.span, diagnostics)
        for field, value, span in expr.fields:
            _check_name(field, span, diagnostics)
            _check_expr(value, source, diagnostics)
        return
    if isinstance(expr, SliceLit):
        for elem in expr.elements:
            _check_expr(elem, source, diagnostics)
        return
    if isinstance(expr, Index):
        _check_expr(expr.target, source, diagnostics)
        _check_expr(expr.index, source, diagnostics)
        return
    if isinstance(expr, NotationAtom):
        return
    if isinstance(expr, NotationPrefix):
        _check_expr(expr.expr, source, diagnostics)
        return
    if isinstance(expr, NotationInfix):
        _check_expr(expr.left, source, diagnostics)
        _check_expr(expr.right, source, diagnostics)
        return
    raise AssertionError(type(expr))


def _check_string(expr: StringLit, source: str, diagnostics: list[Diagnostic]) -> None:
    columns = _string_columns(source, expr)
    for index, char in enumerate(expr.value):
        if char in LATEX_SPECIAL or text_char(char):
            continue
        column = columns[index] if index < len(columns) else expr.span.column
        diagnostics.append(
            Diagnostic(
                expr.span.path,
                expr.span.line,
                column,
                f"cannot render U+{ord(char):04X}",
            )
        )
        return


def _string_columns(source: str, expr: StringLit) -> list[int]:
    lines = source.splitlines()
    if expr.span.line < 1 or expr.span.line > len(lines):
        return []
    line = lines[expr.span.line - 1]
    index = expr.span.column
    columns: list[int] = []
    while index < len(line):
        char = line[index]
        if char == '"':
            break
        columns.append(index + 1)
        if char == "\\" and index + 1 < len(line) and line[index + 1] in ESCAPES:
            index += 2
            continue
        index += 1
    return columns
