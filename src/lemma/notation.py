"""Notation declaration and form checks used by `lemma parse`."""

from __future__ import annotations

from lemma.ast import (
    Binary,
    Call,
    Diagnostic,
    Expr,
    FieldAccess,
    Index,
    LocatedError,
    Module,
    NotationAtom,
    NotationDecl,
    NotationInfix,
    NotationPrefix,
    SliceLit,
    StructLit,
    Unary,
)
from lemma.lex import lex
from lemma.symbols import SYMBOL_LATEX


def check_parse_notations(module: Module) -> Diagnostic | None:
    arities: dict[str, int] = {}
    seen: dict[str, NotationDecl] = {}
    func_arity = {func.name: len(func.params) for func in module.funcs}
    for decl in module.notations:
        diagnostic = _check_decl(module, decl, seen, func_arity, arities)
        if diagnostic is not None:
            return diagnostic
        seen[decl.symbol] = decl
    for spec in module.specs:
        diagnostic = _check_expr(spec.body, arities)
        if diagnostic is not None:
            return diagnostic
    return None


def _check_decl(
    module: Module,
    decl: NotationDecl,
    seen: dict[str, NotationDecl],
    func_arity: dict[str, int],
    arities: dict[str, int],
) -> Diagnostic | None:
    if not decl.symbol:
        return Diagnostic(decl.span.path, decl.span.line, decl.span.column, "notation symbol is empty")
    if decl.symbol in seen:
        return Diagnostic(
            decl.span.path,
            decl.span.line,
            decl.span.column,
            f"notation {decl.symbol} is already defined",
        )
    try:
        tokens = [
            token
            for token in lex(decl.symbol, module.path)
            if token.kind not in {"newline", "eof", "indent", "dedent"}
        ]
    except LocatedError:
        tokens = []
    if len(tokens) != 1 or tokens[0].kind != "symbol" or tokens[0].value != decl.symbol:
        return Diagnostic(
            decl.span.path,
            decl.span.line,
            decl.span.column,
            f"notation symbol {decl.symbol} is not a single operator symbol",
        )
    if decl.symbol not in SYMBOL_LATEX:
        return Diagnostic(
            decl.span.path,
            decl.span.line,
            decl.span.column,
            f"notation symbol {decl.symbol} is not in the LaTeX allowlist",
        )
    if decl.target not in func_arity:
        return Diagnostic(
            decl.target_span.path,
            decl.target_span.line,
            decl.target_span.column,
            f"unknown function {decl.target}",
        )
    arity = func_arity[decl.target]
    if arity not in {0, 1, 2}:
        return Diagnostic(
            decl.target_span.path,
            decl.target_span.line,
            decl.target_span.column,
            f"notation {decl.symbol} needs a target with 0, 1, or 2 parameters, found {arity}",
        )
    arities[decl.symbol] = arity
    return None


def _check_expr(expr: Expr, arities: dict[str, int]) -> Diagnostic | None:
    if isinstance(expr, Unary):
        return _check_expr(expr.expr, arities)
    if isinstance(expr, Binary):
        return _check_expr(expr.left, arities) or _check_expr(expr.right, arities)
    if isinstance(expr, Call):
        for arg in expr.args:
            diagnostic = _check_expr(arg, arities)
            if diagnostic is not None:
                return diagnostic
        return None
    if isinstance(expr, FieldAccess):
        return _check_expr(expr.target, arities)
    if isinstance(expr, StructLit):
        for _name, value, _span in expr.fields:
            diagnostic = _check_expr(value, arities)
            if diagnostic is not None:
                return diagnostic
        return None
    if isinstance(expr, SliceLit):
        for elem in expr.elements:
            diagnostic = _check_expr(elem, arities)
            if diagnostic is not None:
                return diagnostic
        return None
    if isinstance(expr, Index):
        return _check_expr(expr.target, arities) or _check_expr(expr.index, arities)
    if isinstance(expr, NotationAtom):
        return _check_form(expr, 0, arities)
    if isinstance(expr, NotationPrefix):
        return _check_form(expr, 1, arities) or _check_expr(expr.expr, arities)
    if isinstance(expr, NotationInfix):
        return (
            _check_form(expr, 2, arities)
            or _check_expr(expr.left, arities)
            or _check_expr(expr.right, arities)
        )
    return None


def _check_form(
    expr: NotationAtom | NotationPrefix | NotationInfix,
    form_arity: int,
    arities: dict[str, int],
) -> Diagnostic | None:
    wanted = arities.get(expr.symbol)
    if wanted is None:
        return Diagnostic(
            expr.span.path,
            expr.span.line,
            expr.span.column,
            f"unknown notation {expr.symbol}",
        )
    if form_arity != wanted:
        return Diagnostic(
            expr.span.path,
            expr.span.line,
            expr.span.column,
            f"notation {expr.symbol} expects {_parameters(wanted)}, found {_form_name(form_arity)}",
        )
    return None


def _parameters(count: int) -> str:
    noun = "parameter" if count == 1 else "parameters"
    return f"{count} {noun}"


def _form_name(arity: int) -> str:
    if arity == 0:
        return "an atom"
    if arity == 1:
        return "a prefix form"
    if arity == 2:
        return "an infix form"
    raise AssertionError(arity)
