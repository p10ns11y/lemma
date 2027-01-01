"""Stable parse-tree dump shared with the Stage-0 seed."""

from __future__ import annotations

import sys

from lemma.ast import (
    Assign,
    Binary,
    BoolLit,
    Call,
    EnumDecl,
    Expr,
    ExprStmt,
    Escape,
    FieldAccess,
    DomainDecl,
    Fold,
    Forever,
    Func,
    If,
    Index,
    IntLit,
    Let,
    Module,
    Name,
    NoneLit,
    NotationAtom,
    NotationDecl,
    NotationInfix,
    NotationPrefix,
    Range,
    Return,
    Select,
    SliceLit,
    Span,
    SpecDecl,
    SpecQuant,
    Stmt,
    StringLit,
    StructDecl,
    StructLit,
    TypeRef,
    Unary,
    While,
)
from lemma.dump import escape_lexeme


def format_tree_dump(module: Module) -> str:
    old_limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old_limit, 20000))
    try:
        return _format_tree_dump(module)
    finally:
        sys.setrecursionlimit(old_limit)


def _format_tree_dump(module: Module) -> str:
    lines: list[str] = []
    _write(
        lines,
        0,
        f"module {module.name} {module.path} {_at(module.span)} name {_at(module.name_span)}",
    )
    if module.allow_escape:
        _write(lines, 1, "escapes")
    for used, span in module.uses:
        _write(lines, 1, f"use {used} {_at(span)}")
    for decl in module.domains or []:
        _dump_domain(decl, lines)
    for decl in module.structs:
        _dump_struct(decl, lines)
    for decl in module.enums:
        _dump_enum(decl, lines)
    for func in module.funcs:
        _dump_func(func, lines)
    for decl in module.notations:
        _dump_notation(decl, lines)
    for spec in module.specs:
        _dump_spec(spec, lines)
    return "".join(f"{line}\n" for line in lines)


def _dump_domain(decl: DomainDecl, lines: list[str]) -> None:
    marker = " may_be_empty" if decl.may_be_empty else ""
    _write(
        lines,
        1,
        f"domain {decl.name}{marker} {_at(decl.span)} name {_at(decl.name_span)}",
    )


def _dump_struct(decl: StructDecl, lines: list[str]) -> None:
    _write(lines, 1, f"struct {decl.name} {_at(decl.span)} name {_at(decl.name_span)}")
    for field in decl.fields:
        _write(
            lines,
            2,
            f"field {field.name} {_type_text(field.type)} {_at(field.span)} type {_at(field.type.span)}",
        )


def _dump_enum(decl: EnumDecl, lines: list[str]) -> None:
    _write(lines, 1, f"enum {decl.name} {_at(decl.span)} name {_at(decl.name_span)}")
    for variant in decl.variants:
        _write(lines, 2, f"variant {variant.name} {_at(variant.span)}")


def _dump_func(func: Func, lines: list[str]) -> None:
    _write(lines, 1, f"fn {func.name} {_at(func.span)} name {_at(func.name_span)}")
    for param in func.params:
        _write(
            lines,
            2,
            f"param {param.name} {_type_text(param.type)} {_at(param.span)} type {_at(param.type.span)}",
        )
    _write(lines, 2, f"ret {_type_text(func.ret)} {_at(func.ret.span)}")
    if func.decreases is not None:
        _write(lines, 2, "decreases")
        _dump_expr(func.decreases, lines, 3)
    if func.body is not None:
        _write(lines, 2, "body")
        for stmt in func.body:
            _dump_stmt(stmt, lines, 3)


def _dump_notation(decl: NotationDecl, lines: list[str]) -> None:
    _write(
        lines,
        1,
        f"notation {decl.symbol} {decl.target} {_at(decl.span)} target {_at(decl.target_span)}",
    )


def _dump_spec(spec: SpecDecl, lines: list[str]) -> None:
    _write(lines, 1, f"{spec.kind} {spec.name} {_at(spec.span)} name {_at(spec.name_span)}")
    if spec.quantifier:
        _write(lines, 2, f"quantifier {spec.quantifier}")
    for param in spec.params:
        _write(
            lines,
            2,
            f"param {param.name} {_type_text(param.type)} {_at(param.span)} type {_at(param.type.span)}",
        )
    _write(lines, 2, "body")
    _dump_expr(spec.body, lines, 3)


def _dump_stmt(stmt: Stmt, lines: list[str], depth: int) -> None:
    stack: list[tuple[str, int, object]] = [("stmt", depth, stmt)]
    while stack:
        kind, current, node = stack.pop()
        if kind == "line":
            _write(lines, current, str(node))
            continue
        if kind == "expr":
            _push_expr(stack, node, current)
            continue
        _push_stmt(stack, node, current)


def _dump_expr(expr: Expr, lines: list[str], depth: int) -> None:
    stack: list[tuple[str, int, object]] = [("expr", depth, expr)]
    while stack:
        kind, current, node = stack.pop()
        if kind == "line":
            _write(lines, current, str(node))
            continue
        _push_expr(stack, node, current)


def _push_stmt(stack: list[tuple[str, int, object]], stmt: object, depth: int) -> None:
    if isinstance(stmt, Let):
        if stmt.init is not None:
            stack.append(("expr", depth + 2, stmt.init))
            stack.append(("line", depth + 1, "init"))
        if stmt.type is not None:
            stack.append(
                ("line", depth + 1, f"type {_type_text(stmt.type)} {_at(stmt.type.span)}")
            )
        stack.append(("line", depth, f"let {stmt.name} {_at(stmt.span)}"))
        return
    if isinstance(stmt, Assign):
        stack.append(("expr", depth + 1, stmt.expr))
        stack.append(("line", depth, f"assign {stmt.name} {_at(stmt.span)}"))
        return
    if isinstance(stmt, Return):
        stack.append(("expr", depth + 1, stmt.expr))
        stack.append(("line", depth, f"return {_at(stmt.span)}"))
        return
    if isinstance(stmt, If):
        if stmt.else_body is not None:
            for child in reversed(stmt.else_body):
                stack.append(("stmt", depth + 2, child))
            stack.append(("line", depth + 1, "else"))
        for child in reversed(stmt.then_body):
            stack.append(("stmt", depth + 2, child))
        stack.append(("line", depth + 1, "then"))
        stack.append(("expr", depth + 2, stmt.cond))
        stack.append(("line", depth + 1, "cond"))
        stack.append(("line", depth, f"if {_at(stmt.span)}"))
        return
    if isinstance(stmt, While):
        for child in reversed(stmt.body):
            stack.append(("stmt", depth + 2, child))
        stack.append(("line", depth + 1, "body"))
        stack.append(("expr", depth + 2, stmt.cond))
        stack.append(("line", depth + 1, "cond"))
        stack.append(("line", depth, f"while {_at(stmt.span)}"))
        return
    if isinstance(stmt, Forever):
        for child in reversed(stmt.body):
            stack.append(("stmt", depth + 2, child))
        stack.append(("line", depth + 1, "body"))
        stack.append(("line", depth, f"forever {_at(stmt.span)}"))
        return
    if isinstance(stmt, Escape):
        for child in reversed(stmt.body):
            stack.append(("stmt", depth + 2, child))
        stack.append(("line", depth + 1, "body"))
        stack.append(("line", depth, f'escape "{_escape_string(stmt.reason)}" {_at(stmt.span)}'))
        return
    if isinstance(stmt, ExprStmt):
        stack.append(("expr", depth + 1, stmt.expr))
        stack.append(("line", depth, f"expr {_at(stmt.span)}"))
        return
    raise AssertionError(type(stmt))


def _push_expr(stack: list[tuple[str, int, object]], expr: object, depth: int) -> None:
    if isinstance(expr, IntLit):
        stack.append(("line", depth, f"int {expr.value} {_at(expr.span)}"))
        return
    if isinstance(expr, BoolLit):
        stack.append(
            ("line", depth, f"bool {'true' if expr.value else 'false'} {_at(expr.span)}")
        )
        return
    if isinstance(expr, StringLit):
        stack.append(("line", depth, f'string "{_escape_string(expr.value)}" {_at(expr.span)}'))
        return
    if isinstance(expr, Name):
        stack.append(("line", depth, f"name {expr.name} {_at(expr.span)}"))
        return
    if isinstance(expr, Unary):
        stack.append(("expr", depth + 1, expr.expr))
        stack.append(("line", depth, f"unary {expr.op} {_at(expr.span)}"))
        return
    if isinstance(expr, Binary):
        stack.append(("expr", depth + 2, expr.right))
        stack.append(("line", depth + 1, "right"))
        stack.append(("expr", depth + 2, expr.left))
        stack.append(("line", depth + 1, "left"))
        stack.append(("line", depth, f"binary {expr.op} {_at(expr.span)}"))
        return
    if isinstance(expr, Call):
        for arg in reversed(expr.args):
            stack.append(("expr", depth + 2, arg))
            stack.append(("line", depth + 1, "arg"))
        stack.append(("line", depth, f"call {_callee_text(expr.callee)} {_at(expr.span)}"))
        return
    if isinstance(expr, FieldAccess):
        stack.append(("expr", depth + 1, expr.target))
        stack.append(("line", depth, f"field {expr.field} {_at(expr.span)}"))
        return
    if isinstance(expr, StructLit):
        name = f"{expr.module}.{expr.name}" if expr.module else expr.name
        for field, value, span in reversed(expr.fields):
            stack.append(("expr", depth + 2, value))
            stack.append(("line", depth + 1, f"field {field} {_at(span)}"))
        stack.append(("line", depth, f"structlit {name} {_at(expr.span)}"))
        return
    if isinstance(expr, SliceLit):
        for elem in reversed(expr.elements):
            stack.append(("expr", depth + 2, elem))
            stack.append(("line", depth + 1, "elem"))
        stack.append(("line", depth, f"slicelit {_at(expr.span)}"))
        return
    if isinstance(expr, Index):
        stack.append(("expr", depth + 2, expr.index))
        stack.append(("line", depth + 1, "index"))
        stack.append(("expr", depth + 2, expr.target))
        stack.append(("line", depth + 1, "target"))
        stack.append(("line", depth, f"index {_at(expr.span)}"))
        return
    if isinstance(expr, NotationAtom):
        stack.append(("line", depth, f"notation-atom {expr.symbol} {_at(expr.span)}"))
        return
    if isinstance(expr, NotationPrefix):
        stack.append(("expr", depth + 1, expr.expr))
        stack.append(("line", depth, f"notation-prefix {expr.symbol} {_at(expr.span)}"))
        return
    if isinstance(expr, NotationInfix):
        stack.append(("expr", depth + 2, expr.right))
        stack.append(("line", depth + 1, "right"))
        stack.append(("expr", depth + 2, expr.left))
        stack.append(("line", depth + 1, "left"))
        stack.append(("line", depth, f"notation-infix {expr.symbol} {_at(expr.span)}"))
        return
    if isinstance(expr, Range):
        stack.append(("expr", depth + 2, expr.end))
        stack.append(("line", depth + 1, "end"))
        stack.append(("expr", depth + 2, expr.start))
        stack.append(("line", depth + 1, "start"))
        stack.append(("line", depth, f"range {_at(expr.span)}"))
        return
    if isinstance(expr, Fold):
        stack.append(("expr", depth + 2, expr.body))
        stack.append(("line", depth + 1, "body"))
        stack.append(("expr", depth + 2, expr.domain))
        stack.append(("line", depth + 1, "domain"))
        stack.append(("line", depth, f"fold {expr.op} {expr.name} {_at(expr.span)} name {_at(expr.name_span)}"))
        return
    if isinstance(expr, SpecQuant):
        stack.append(("expr", depth + 2, expr.body))
        stack.append(("line", depth + 1, "body"))
        for param in reversed(expr.params):
            stack.append(
                (
                    "line",
                    depth + 1,
                    f"param {param.name} {_type_text(param.type)} {_at(param.span)} type {_at(param.type.span)}",
                )
            )
        stack.append(("line", depth, f"specquant {expr.quantifier} {_at(expr.span)}"))
        return
    if isinstance(expr, NoneLit):
        stack.append(("line", depth, f"none {_at(expr.span)}"))
        return
    raise AssertionError(type(expr))


def _callee_text(callee: Name | Select) -> str:
    if isinstance(callee, Name):
        return callee.name
    if isinstance(callee, Select):
        return f"{callee.module}.{callee.name}"
    raise AssertionError(type(callee))


def _type_text(type_ref: TypeRef) -> str:
    return type_ref.display()


def _escape_string(value: str) -> str:
    return escape_lexeme(value).replace('"', '\\"')


def _at(span: Span) -> str:
    return f"@{span.line}:{span.column}"


def _write(lines: list[str], depth: int, text: str) -> None:
    lines.append(f"{depth}\t{text}")
