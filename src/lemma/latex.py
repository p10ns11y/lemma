"""Print a parsed `.lmi` tree as the KaTeX-ready subset that the importer reads."""

from __future__ import annotations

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
    SpecDecl,
    StringLit,
    StructDecl,
    StructLit,
    TypeRef,
    Unary,
    format_diagnostic,
)
from lemma.check import verify_interface
from lemma.load import normalize
from lemma.parse import parse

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

# User symbols that KaTeX does not accept as raw Unicode.
SYMBOL_LATEX = {
    "⊕": r"\oplus",
    "⋆": r"\star",
    "◇": r"\diamond",
}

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


def emit_latex(path: str) -> int:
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
    if diagnostics:
        sources = {display: text}
        for diagnostic in diagnostics:
            print(format_diagnostic(diagnostic, sources), file=sys.stderr)
        return 1
    sys.stdout.write(print_module(module))
    return 0


def print_module(module: Module) -> str:
    arity = {func.name: len(func.params) for func in module.funcs}
    blocks = [_module_block(module)]
    for decl in module.structs:
        blocks.append(_struct_block(decl))
    for decl in module.enums:
        blocks.append(_enum_block(decl))
    for func in module.funcs:
        blocks.append(_func_block(func))
    for decl in module.notations:
        blocks.append(_notation_block(decl, arity.get(decl.target, 0)))
    for spec in module.specs:
        blocks.append(_spec_block(spec))
    return "\n".join(blocks) + "\n"


def _module_block(module: Module) -> str:
    name = _escape_math(module.name)
    return _environment("definition", "module", rf"\mathrm{{module}}\;\mathtt{{{name}}}")


def _struct_block(decl: StructDecl) -> str:
    fields = r",\;".join(
        rf"{_latex_ident(field.name)}: {_type_latex(field.type)}" for field in decl.fields
    )
    body = rf"\mathrm{{struct}}\;{_latex_ident(decl.name)}\;({fields})"
    return _environment("definition", decl.name, body)


def _enum_block(decl: EnumDecl) -> str:
    variants = r",\;".join(_latex_ident(variant.name) for variant in decl.variants)
    body = rf"\mathrm{{enum}}\;{_latex_ident(decl.name)}\;({variants})"
    return _environment("definition", decl.name, body)


def _func_block(func: Func) -> str:
    params = r" \times ".join(_type_latex(param.type) for param in func.params)
    if not params:
        params = r"()"
    body = rf"{_latex_ident(func.name)} : {params} \to {_type_latex(func.ret)}"
    return _environment("definition", func.name, body)


def _notation_block(decl: NotationDecl, arity: int) -> str:
    body = rf"{_symbol_latex(decl.symbol, arity)} \mapsto {_latex_ident(decl.target)}"
    return _environment("definition", f"notation:{decl.symbol}", body)


def _spec_block(spec: SpecDecl) -> str:
    env = "axiom" if spec.kind == "axiom" else "lemma"
    return _environment(env, spec.name, _spec_body(spec))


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
        return (rf"\text{{{_escape_text(expr.value)}}}", PREC_PRIMARY)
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
    body = "".join(_symbol_char(char) for char in symbol)
    if arity == 2:
        return rf"\mathbin{{{body}}}"
    if arity == 1:
        return rf"\mathop{{{body}}}"
    if arity == 0:
        return rf"\mathord{{{body}}}"
    raise AssertionError(arity)


def _symbol_char(char: str) -> str:
    mapped = SYMBOL_LATEX.get(char)
    if mapped is not None:
        return mapped
    return rf"\mathrm{{u{ord(char):x}}}"


def _escape_math(value: str) -> str:
    return "".join(_math_char(char) for char in value)


def _math_char(char: str) -> str:
    escaped = LATEX_SPECIAL.get(char)
    if escaped is not None:
        return escaped
    if char.isascii():
        return char
    return rf"\mathrm{{u{ord(char):x}}}"


def _escape_text(value: str) -> str:
    return "".join(_text_char(char) for char in value)


def _text_char(char: str) -> str:
    escaped = LATEX_SPECIAL.get(char)
    if escaped is not None:
        return escaped
    code = ord(char)
    if 0x20 <= code <= 0x7E:
        return char
    return rf"\texttt{{u{code:x}}}"
