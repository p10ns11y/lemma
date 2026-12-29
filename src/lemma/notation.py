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
    stack = [expr]
    while stack:
        node = stack.pop()
        if isinstance(node, Unary):
            stack.append(node.expr)
            continue
        if isinstance(node, Binary):
            stack.append(node.right)
            stack.append(node.left)
            continue
        if isinstance(node, Call):
            stack.extend(reversed(node.args))
            continue
        if isinstance(node, FieldAccess):
            stack.append(node.target)
            continue
        if isinstance(node, StructLit):
            stack.extend(value for _name, value, _span in reversed(node.fields))
            continue
        if isinstance(node, SliceLit):
            stack.extend(reversed(node.elements))
            continue
        if isinstance(node, Index):
            stack.append(node.index)
            stack.append(node.target)
            continue
        if isinstance(node, NotationAtom):
            diagnostic = _check_form(node, 0, arities)
            if diagnostic is not None:
                return diagnostic
            continue
        if isinstance(node, NotationPrefix):
            diagnostic = _check_form(node, 1, arities)
            if diagnostic is not None:
                return diagnostic
            stack.append(node.expr)
            continue
        if isinstance(node, NotationInfix):
            diagnostic = _check_form(node, 2, arities)
            if diagnostic is not None:
                return diagnostic
            stack.append(node.right)
            stack.append(node.left)
            continue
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
