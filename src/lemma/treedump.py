"""Stable parse-tree dump shared with the Stage-0 seed."""

from __future__ import annotations

from lemma.ast import (
    Assign,
    Binary,
    BoolLit,
    Call,
    EnumDecl,
    Expr,
    ExprStmt,
    FieldAccess,
    Func,
    If,
    Index,
    IntLit,
    Let,
    Module,
    Name,
    NotationAtom,
    NotationDecl,
    NotationInfix,
    NotationPrefix,
    Return,
    Select,
    SliceLit,
    Span,
    SpecDecl,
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
    lines: list[str] = []
    _write(
        lines,
        0,
        f"module {module.name} {module.path} {_at(module.span)} name {_at(module.name_span)}",
    )
    for used, span in module.uses:
        _write(lines, 1, f"use {used} {_at(span)}")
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


def _dump_stmt(stmt: Stmt, lines: list[str], indent: int) -> None:
    if isinstance(stmt, Let):
        _write(lines, indent, f"let {stmt.name} {_at(stmt.span)}")
        if stmt.type is not None:
            _write(lines, indent + 1, f"type {_type_text(stmt.type)} {_at(stmt.type.span)}")
        if stmt.init is not None:
            _write(lines, indent + 1, "init")
            _dump_expr(stmt.init, lines, indent + 2)
        return
    if isinstance(stmt, Assign):
        _write(lines, indent, f"assign {stmt.name} {_at(stmt.span)}")
        _dump_expr(stmt.expr, lines, indent + 1)
        return
    if isinstance(stmt, Return):
        _write(lines, indent, f"return {_at(stmt.span)}")
        _dump_expr(stmt.expr, lines, indent + 1)
        return
    if isinstance(stmt, If):
        _write(lines, indent, f"if {_at(stmt.span)}")
        _write(lines, indent + 1, "cond")
        _dump_expr(stmt.cond, lines, indent + 2)
        _write(lines, indent + 1, "then")
        for child in stmt.then_body:
            _dump_stmt(child, lines, indent + 2)
        if stmt.else_body is not None:
            _write(lines, indent + 1, "else")
            for child in stmt.else_body:
                _dump_stmt(child, lines, indent + 2)
        return
    if isinstance(stmt, While):
        _write(lines, indent, f"while {_at(stmt.span)}")
        _write(lines, indent + 1, "cond")
        _dump_expr(stmt.cond, lines, indent + 2)
        _write(lines, indent + 1, "body")
        for child in stmt.body:
            _dump_stmt(child, lines, indent + 2)
        return
    if isinstance(stmt, ExprStmt):
        _write(lines, indent, f"expr {_at(stmt.span)}")
        _dump_expr(stmt.expr, lines, indent + 1)
        return
    raise AssertionError(type(stmt))


def _dump_expr(expr: Expr, lines: list[str], indent: int) -> None:
    if isinstance(expr, IntLit):
        _write(lines, indent, f"int {_int_text(expr.value)} {_at(expr.span)}")
        return
    if isinstance(expr, BoolLit):
        _write(lines, indent, f"bool {'true' if expr.value else 'false'} {_at(expr.span)}")
        return
    if isinstance(expr, StringLit):
        _write(lines, indent, f'string "{_escape_string(expr.value)}" {_at(expr.span)}')
        return
    if isinstance(expr, Name):
        _write(lines, indent, f"name {expr.name} {_at(expr.span)}")
        return
    if isinstance(expr, Unary):
        _write(lines, indent, f"unary {expr.op} {_at(expr.span)}")
        _dump_expr(expr.expr, lines, indent + 1)
        return
    if isinstance(expr, Binary):
        _write(lines, indent, f"binary {expr.op} {_at(expr.span)}")
        _write(lines, indent + 1, "left")
        _dump_expr(expr.left, lines, indent + 2)
        _write(lines, indent + 1, "right")
        _dump_expr(expr.right, lines, indent + 2)
        return
    if isinstance(expr, Call):
        _write(lines, indent, f"call {_callee_text(expr.callee)} {_at(expr.span)}")
        for arg in expr.args:
            _write(lines, indent + 1, "arg")
            _dump_expr(arg, lines, indent + 2)
        return
    if isinstance(expr, FieldAccess):
        _write(lines, indent, f"field {expr.field} {_at(expr.span)}")
        _dump_expr(expr.target, lines, indent + 1)
        return
    if isinstance(expr, StructLit):
        name = f"{expr.module}.{expr.name}" if expr.module else expr.name
        _write(lines, indent, f"structlit {name} {_at(expr.span)}")
        for field, value, span in expr.fields:
            _write(lines, indent + 1, f"field {field} {_at(span)}")
            _dump_expr(value, lines, indent + 2)
        return
    if isinstance(expr, SliceLit):
        _write(lines, indent, f"slicelit {_at(expr.span)}")
        for elem in expr.elements:
            _write(lines, indent + 1, "elem")
            _dump_expr(elem, lines, indent + 2)
        return
    if isinstance(expr, Index):
        _write(lines, indent, f"index {_at(expr.span)}")
        _write(lines, indent + 1, "target")
        _dump_expr(expr.target, lines, indent + 2)
        _write(lines, indent + 1, "index")
        _dump_expr(expr.index, lines, indent + 2)
        return
    if isinstance(expr, NotationAtom):
        _write(lines, indent, f"notation-atom {expr.symbol} {_at(expr.span)}")
        return
    if isinstance(expr, NotationPrefix):
        _write(lines, indent, f"notation-prefix {expr.symbol} {_at(expr.span)}")
        _dump_expr(expr.expr, lines, indent + 1)
        return
    if isinstance(expr, NotationInfix):
        _write(lines, indent, f"notation-infix {expr.symbol} {_at(expr.span)}")
        _write(lines, indent + 1, "left")
        _dump_expr(expr.left, lines, indent + 2)
        _write(lines, indent + 1, "right")
        _dump_expr(expr.right, lines, indent + 2)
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


def _int_text(value: int) -> str:
    if value == 0:
        return "0"
    digits: list[str] = []
    remaining = value
    while remaining:
        remaining, digit = divmod(remaining, 10)
        digits.append(chr(48 + digit))
    digits.reverse()
    return "".join(digits)


def _at(span: Span) -> str:
    return f"@{span.line}:{span.column}"


def _write(lines: list[str], indent: int, text: str) -> None:
    lines.append(("  " * indent) + text)
