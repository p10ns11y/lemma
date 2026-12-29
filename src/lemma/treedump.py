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
    _write(lines, 0, f"module {module.name}")
    for used, _span in module.uses:
        _write(lines, 1, f"use {used}")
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
    _write(lines, 1, f"struct {decl.name}")
    for field in decl.fields:
        _write(lines, 2, f"field {field.name} {_type_text(field.type)}")


def _dump_enum(decl: EnumDecl, lines: list[str]) -> None:
    _write(lines, 1, f"enum {decl.name}")
    for variant in decl.variants:
        _write(lines, 2, f"variant {variant.name}")


def _dump_func(func: Func, lines: list[str]) -> None:
    _write(lines, 1, f"fn {func.name}")
    for param in func.params:
        _write(lines, 2, f"param {param.name} {_type_text(param.type)}")
    _write(lines, 2, f"ret {_type_text(func.ret)}")
    if func.body is not None:
        _write(lines, 2, "body")
        for stmt in func.body:
            _dump_stmt(stmt, lines, 3)


def _dump_notation(decl: NotationDecl, lines: list[str]) -> None:
    _write(lines, 1, f"notation {decl.symbol} {decl.target}")


def _dump_spec(spec: SpecDecl, lines: list[str]) -> None:
    _write(lines, 1, f"{spec.kind} {spec.name}")
    if spec.quantifier:
        _write(lines, 2, f"quantifier {spec.quantifier}")
    for param in spec.params:
        _write(lines, 2, f"param {param.name} {_type_text(param.type)}")
    _write(lines, 2, "body")
    _dump_expr(spec.body, lines, 3)


def _dump_stmt(stmt: Stmt, lines: list[str], indent: int) -> None:
    if isinstance(stmt, Let):
        _write(lines, indent, f"let {stmt.name}")
        if stmt.type is not None:
            _write(lines, indent + 1, f"type {_type_text(stmt.type)}")
        if stmt.init is not None:
            _write(lines, indent + 1, "init")
            _dump_expr(stmt.init, lines, indent + 2)
        return
    if isinstance(stmt, Assign):
        _write(lines, indent, f"assign {stmt.name}")
        _dump_expr(stmt.expr, lines, indent + 1)
        return
    if isinstance(stmt, Return):
        _write(lines, indent, "return")
        _dump_expr(stmt.expr, lines, indent + 1)
        return
    if isinstance(stmt, If):
        _write(lines, indent, "if")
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
        _write(lines, indent, "while")
        _write(lines, indent + 1, "cond")
        _dump_expr(stmt.cond, lines, indent + 2)
        _write(lines, indent + 1, "body")
        for child in stmt.body:
            _dump_stmt(child, lines, indent + 2)
        return
    if isinstance(stmt, ExprStmt):
        _write(lines, indent, "expr")
        _dump_expr(stmt.expr, lines, indent + 1)
        return
    raise AssertionError(type(stmt))


def _dump_expr(expr: Expr, lines: list[str], indent: int) -> None:
    if isinstance(expr, IntLit):
        _write(lines, indent, f"int {expr.value}")
        return
    if isinstance(expr, BoolLit):
        _write(lines, indent, f"bool {'true' if expr.value else 'false'}")
        return
    if isinstance(expr, StringLit):
        _write(lines, indent, f'string "{_escape_string(expr.value)}"')
        return
    if isinstance(expr, Name):
        _write(lines, indent, f"name {expr.name}")
        return
    if isinstance(expr, Unary):
        _write(lines, indent, f"unary {expr.op}")
        _dump_expr(expr.expr, lines, indent + 1)
        return
    if isinstance(expr, Binary):
        _write(lines, indent, f"binary {expr.op}")
        _write(lines, indent + 1, "left")
        _dump_expr(expr.left, lines, indent + 2)
        _write(lines, indent + 1, "right")
        _dump_expr(expr.right, lines, indent + 2)
        return
    if isinstance(expr, Call):
        _write(lines, indent, f"call {_callee_text(expr.callee)}")
        for arg in expr.args:
            _write(lines, indent + 1, "arg")
            _dump_expr(arg, lines, indent + 2)
        return
    if isinstance(expr, FieldAccess):
        _write(lines, indent, f"field {expr.field}")
        _dump_expr(expr.target, lines, indent + 1)
        return
    if isinstance(expr, StructLit):
        name = f"{expr.module}.{expr.name}" if expr.module else expr.name
        _write(lines, indent, f"structlit {name}")
        for field, value, _span in expr.fields:
            _write(lines, indent + 1, f"field {field}")
            _dump_expr(value, lines, indent + 2)
        return
    if isinstance(expr, SliceLit):
        _write(lines, indent, "slicelit")
        for elem in expr.elements:
            _write(lines, indent + 1, "elem")
            _dump_expr(elem, lines, indent + 2)
        return
    if isinstance(expr, Index):
        _write(lines, indent, "index")
        _write(lines, indent + 1, "target")
        _dump_expr(expr.target, lines, indent + 2)
        _write(lines, indent + 1, "index")
        _dump_expr(expr.index, lines, indent + 2)
        return
    if isinstance(expr, NotationAtom):
        _write(lines, indent, f"notation-atom {expr.symbol}")
        return
    if isinstance(expr, NotationPrefix):
        _write(lines, indent, f"notation-prefix {expr.symbol}")
        _dump_expr(expr.expr, lines, indent + 1)
        return
    if isinstance(expr, NotationInfix):
        _write(lines, indent, f"notation-infix {expr.symbol}")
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


def _write(lines: list[str], indent: int, text: str) -> None:
    lines.append(("  " * indent) + text)
