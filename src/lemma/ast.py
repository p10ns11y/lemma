"""Parsed programs and source locations."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Span:
    path: str
    line: int
    column: int


@dataclass(frozen=True)
class Diagnostic:
    path: str
    line: int
    column: int
    message: str


class LocatedError(Exception):
    def __init__(self, diagnostic: Diagnostic) -> None:
        super().__init__(diagnostic.message)
        self.diagnostic = diagnostic


@dataclass(frozen=True)
class TypeRef:
    name: str
    span: Span


@dataclass(frozen=True)
class Param:
    name: str
    type: TypeRef
    span: Span


@dataclass
class IntLit:
    value: int
    span: Span
    ty: str | None = None


@dataclass
class BoolLit:
    value: bool
    span: Span
    ty: str | None = None


@dataclass
class StringLit:
    value: str
    span: Span
    ty: str | None = None


@dataclass
class Name:
    name: str
    span: Span
    ty: str | None = None


@dataclass
class Select:
    module: str
    name: str
    span: Span


@dataclass
class Unary:
    op: str
    expr: Expr
    span: Span
    ty: str | None = None


@dataclass
class Binary:
    op: str
    left: Expr
    right: Expr
    span: Span
    ty: str | None = None


@dataclass
class Call:
    callee: Name | Select
    args: list[Expr]
    span: Span
    ty: str | None = None


Expr = IntLit | BoolLit | StringLit | Name | Unary | Binary | Call


@dataclass
class Let:
    name: str
    type: TypeRef | None
    init: Expr | None
    span: Span
    ty: str | None = None


@dataclass
class Assign:
    name: str
    expr: Expr
    span: Span


@dataclass
class Return:
    expr: Expr
    span: Span


@dataclass
class If:
    cond: Expr
    then_body: list[Stmt]
    else_body: list[Stmt] | None
    span: Span


@dataclass
class ExprStmt:
    expr: Expr
    span: Span


Stmt = Let | Assign | Return | If | ExprStmt


@dataclass
class Func:
    name: str
    params: list[Param]
    ret: TypeRef
    body: list[Stmt] | None
    span: Span


@dataclass
class Module:
    name: str
    name_span: Span
    uses: list[tuple[str, Span]]
    funcs: list[Func]
    span: Span
    path: str


@dataclass
class ModulePair:
    source: Module
    interface: Module | None


@dataclass
class Program:
    entry: str
    modules: dict[str, ModulePair]


def format_diagnostic(diagnostic: Diagnostic, sources: dict[str, str]) -> str:
    header = (
        f"{diagnostic.path}:{diagnostic.line}:{diagnostic.column}: "
        f"error: {diagnostic.message}"
    )
    text = sources.get(diagnostic.path)
    if text is None:
        return header
    lines = text.splitlines()
    if diagnostic.line < 1 or diagnostic.line > len(lines):
        return header
    source = lines[diagnostic.line - 1]
    column = diagnostic.column if diagnostic.column > 0 else 1
    caret = " " * (column - 1) + "^"
    return f"{header}\n{source}\n{caret}"
