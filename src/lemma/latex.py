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
    DomainDecl,
    Fold,
    Func,
    Index,
    IntLit,
    LocatedError,
    Module,
    Name,
    NoneLit,
    NotationAtom,
    NotationDecl,
    NotationInfix,
    NotationPrefix,
    Select,
    SliceLit,
    Span,
    Range,
    SpecDecl,
    SpecQuant,
    StringLit,
    StructDecl,
    StructLit,
    TypeRef,
    Unary,
    format_diagnostic,
)
from lemma.check import interface_escape_reasons, source_escapes, verify_interface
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
    if Path(path).suffix not in {".lmi", ".lm"}:
        diagnostic = Diagnostic(display, 1, 1, "expected a .lmi interface file or a .lm source file")
        print(format_diagnostic(diagnostic, {}), file=sys.stderr)
        return 1
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        diagnostic = Diagnostic(display, 1, 1, f"cannot read {display}")
        print(format_diagnostic(diagnostic, {}), file=sys.stderr)
        return 1
    try:
        module = parse(text, display, interface=Path(path).suffix == ".lmi")
    except LocatedError as err:
        print(format_diagnostic(err.diagnostic, {display: text}), file=sys.stderr)
        return 1
    diagnostics = verify_interface(module) if Path(path).suffix == ".lmi" else []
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
    for decl in module.domains or []:
        formulas.append(_domain_formula(decl))
    for decl in module.structs:
        formulas.append(_struct_formula(decl))
    for decl in module.enums:
        formulas.append(_enum_formula(decl))
    for func in module.funcs:
        formulas.append(_func_formula(func))
    for decl in module.notations:
        formulas.append(_notation_formula(decl, arity.get(decl.target, 0)))
    for spec in module.specs:
        if _escape_axiom(spec):
            continue
        formulas.append(_spec_body(spec))
    for index, reason in enumerate(_escape_reasons(module), 1):
        formulas.append(rf"\mathrm{{escape}}\;\text{{{_escape_chars(reason)}}}")
    return formulas


def print_module(module: Module) -> str:
    blocks = [
        _environment("definition", "module", _module_formula(module)),
    ]
    for decl in module.domains or []:
        blocks.append(_environment("definition", decl.name, _domain_formula(decl)))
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
        if _escape_axiom(spec):
            continue
        env = "axiom" if spec.kind == "axiom" else "lemma"
        blocks.append(_environment(env, spec.name, _spec_body(spec)))
    for index, reason in enumerate(_escape_reasons(module), 1):
        blocks.append(
            _environment(
                "axiom",
                f"escape:{index}",
                rf"\mathrm{{escape}}\;\text{{{_escape_chars(reason)}}}",
            )
        )
    return "\n".join(blocks) + "\n"


def _escape_axiom(spec: SpecDecl) -> bool:
    return spec.kind == "axiom" and isinstance(spec.body, StringLit)


def _escape_reasons(module: Module) -> list[str]:
    declared = interface_escape_reasons(module)
    if declared or (module.funcs and all(func.body is None for func in module.funcs)):
        return declared
    return [stmt.reason for stmt in source_escapes(module)]


def _module_formula(module: Module) -> str:
    name = _escape_math(module.name)
    return rf"\mathrm{{module}}\;\mathtt{{{name}}}"


def _struct_formula(decl: StructDecl) -> str:
    fields = r",\;".join(
        rf"{_latex_ident(field.name)}: {_type_latex(field.type)}" for field in decl.fields
    )
    return rf"\mathrm{{struct}}\;{_latex_ident(decl.name)}\;({fields})"


def _domain_formula(decl: DomainDecl) -> str:
    formula = rf"\mathrm{{domain}}\;{_latex_ident(decl.name)}"
    if decl.may_be_empty:
        return rf"{formula}\;\mathrm{{may\_be\_empty}}"
    return formula


def _enum_formula(decl: EnumDecl) -> str:
    variants = r",\;".join(_latex_ident(variant.name) for variant in decl.variants)
    return rf"\mathrm{{enum}}\;{_latex_ident(decl.name)}\;({variants})"


def _func_formula(func: Func) -> str:
    params = r",\;".join(
        rf"{_latex_ident(param.name)}: {_type_latex(param.type)}" for param in func.params
    )
    return rf"{_latex_ident(func.name)}({params}) \to {_type_latex(func.ret)}"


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
    if type_ref.is_option:
        return rf"?{base}"
    return base


def _expr(expr: Expr, parent: int) -> str:
    done: dict[int, tuple[str, int]] = {}
    stack: list[tuple[Expr, bool]] = [(expr, False)]
    while stack:
        node, ready = stack.pop()
        if not ready:
            stack.append((node, True))
            for child in reversed(_expr_children(node)):
                stack.append((child, False))
            continue
        done[id(node)] = _expr_prec(node, done)
    text, prec = done[id(expr)]
    if prec < parent:
        return rf"({text})"
    return text


def _expr_children(expr: Expr) -> list[Expr]:
    if isinstance(expr, Unary):
        return [expr.expr]
    if isinstance(expr, Binary):
        return [expr.left, expr.right]
    if isinstance(expr, Call):
        return list(expr.args)
    if isinstance(expr, FieldAccess):
        return [expr.target]
    if isinstance(expr, StructLit):
        return [value for _field, value, _span in expr.fields]
    if isinstance(expr, SliceLit):
        return list(expr.elements)
    if isinstance(expr, Index):
        return [expr.target, expr.index]
    if isinstance(expr, NotationPrefix):
        return [expr.expr]
    if isinstance(expr, NotationInfix):
        return [expr.left, expr.right]
    if isinstance(expr, Range):
        return [expr.start, expr.end]
    if isinstance(expr, Fold):
        return [expr.domain, expr.body]
    if isinstance(expr, SpecQuant):
        return [expr.body]
    return []


def _wrap(done: dict[int, tuple[str, int]], expr: Expr, parent: int) -> str:
    text, prec = done[id(expr)]
    if prec < parent:
        return rf"({text})"
    return text


def _expr_prec(expr: Expr, done: dict[int, tuple[str, int]]) -> tuple[str, int]:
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
        return (f"{op}{_wrap(done, expr.expr, PREC_UNARY)}", PREC_UNARY)
    if isinstance(expr, Binary):
        symbol, prec = BINARY_LATEX[expr.op]
        left = _wrap(done, expr.left, prec)
        right = _wrap(done, expr.right, prec + 1)
        return (f"{left} {symbol} {right}", prec)
    if isinstance(expr, Call):
        callee = expr.callee
        if isinstance(callee, Name):
            head = _latex_ident(callee.name)
        elif isinstance(callee, Select):
            head = rf"{_latex_ident(callee.module)}.{_latex_ident(callee.name)}"
        else:
            raise AssertionError(type(callee))
        args = ", ".join(_wrap(done, arg, 0) for arg in expr.args)
        return (f"{head}({args})", PREC_POSTFIX)
    if isinstance(expr, FieldAccess):
        return (
            rf"{_wrap(done, expr.target, PREC_POSTFIX)}.{_latex_ident(expr.field)}",
            PREC_POSTFIX,
        )
    if isinstance(expr, StructLit):
        name = (
            rf"{_latex_ident(expr.module)}.{_latex_ident(expr.name)}"
            if expr.module
            else _latex_ident(expr.name)
        )
        fields = ", ".join(
            rf"{_latex_ident(field)}: {_wrap(done, value, 0)}"
            for field, value, _span in expr.fields
        )
        return (rf"{name}\{{{fields}\}}", PREC_POSTFIX)
    if isinstance(expr, SliceLit):
        elems = ", ".join(_wrap(done, elem, 0) for elem in expr.elements)
        return (rf"[{elems}]", PREC_PRIMARY)
    if isinstance(expr, Index):
        return (
            rf"{_wrap(done, expr.target, PREC_POSTFIX)}[{_wrap(done, expr.index, 0)}]",
            PREC_POSTFIX,
        )
    if isinstance(expr, NotationAtom):
        return (_symbol_latex(expr.symbol, 0), PREC_PRIMARY)
    if isinstance(expr, NotationPrefix):
        return (
            rf"{_symbol_latex(expr.symbol, 1)} {_wrap(done, expr.expr, PREC_UNARY)}",
            PREC_UNARY,
        )
    if isinstance(expr, NotationInfix):
        left = _wrap(done, expr.left, PREC_MUL)
        right = _wrap(done, expr.right, PREC_MUL + 1)
        return (f"{left} {_symbol_latex(expr.symbol, 2)} {right}", PREC_MUL)
    if isinstance(expr, Range):
        return (
            rf"{_wrap(done, expr.start, 0)}..{_wrap(done, expr.end, 0)}",
            PREC_PRIMARY,
        )
    if isinstance(expr, SpecQuant):
        command = r"\forall" if expr.quantifier == "forall" else r"\exists"
        params = r",\;".join(
            rf"{_latex_ident(param.name)} : {_type_latex(param.type)}"
            for param in expr.params
        )
        body = _wrap(done, expr.body, 0)
        return (rf"{command} {params}.\; {body}", 0)
    if isinstance(expr, Fold):
        command = {
            "sum": r"\sum",
            "prod": r"\prod",
            "forall": r"\forall",
            "exists": r"\exists",
            "max": r"\max",
            "min": r"\min",
            "first": r"\mathrm{first}",
        }[expr.op]
        domain = _wrap(done, expr.domain, 0)
        body = _wrap(done, expr.body, 0)
        return (
            rf"{command} {_latex_ident(expr.name)} \in {domain},\; {body}",
            0,
        )
    if isinstance(expr, NoneLit):
        return (r"\mathrm{none}", PREC_PRIMARY)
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
    stack = [expr]
    while stack:
        node = stack.pop()
        if isinstance(node, (IntLit, BoolLit, NotationAtom)):
            continue
        if isinstance(node, StringLit):
            _check_string(node, source, diagnostics)
            continue
        if isinstance(node, Name):
            _check_name(node.name, node.span, diagnostics)
            continue
        if isinstance(node, Unary):
            stack.append(node.expr)
            continue
        if isinstance(node, Binary):
            stack.append(node.right)
            stack.append(node.left)
            continue
        if isinstance(node, Call):
            callee = node.callee
            if isinstance(callee, Name):
                _check_name(callee.name, callee.span, diagnostics)
            elif isinstance(callee, Select):
                _check_name(callee.module, node.span, diagnostics)
                _check_name(callee.name, callee.span, diagnostics)
            else:
                raise AssertionError(type(callee))
            stack.extend(reversed(node.args))
            continue
        if isinstance(node, FieldAccess):
            _check_name(node.field, node.span, diagnostics)
            stack.append(node.target)
            continue
        if isinstance(node, StructLit):
            if node.module:
                _check_name(node.module, node.span, diagnostics)
            _check_name(node.name, node.span, diagnostics)
            for field, value, span in reversed(node.fields):
                _check_name(field, span, diagnostics)
                stack.append(value)
            continue
        if isinstance(node, SliceLit):
            stack.extend(reversed(node.elements))
            continue
        if isinstance(node, Index):
            stack.append(node.index)
            stack.append(node.target)
            continue
        if isinstance(node, NotationPrefix):
            stack.append(node.expr)
            continue
        if isinstance(node, NotationInfix):
            stack.append(node.right)
            stack.append(node.left)
            continue
        if isinstance(node, Range):
            stack.append(node.end)
            stack.append(node.start)
            continue
        if isinstance(node, Fold):
            _check_name(node.name, node.name_span, diagnostics)
            stack.append(node.body)
            stack.append(node.domain)
            continue
        if isinstance(node, SpecQuant):
            for param in node.params:
                _check_name(param.name, param.span, diagnostics)
            stack.append(node.body)
            continue
        if isinstance(node, NoneLit):
            continue
        raise AssertionError(type(node))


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
