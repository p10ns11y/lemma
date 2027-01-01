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
    is_slice: bool = False
    module: str | None = None
    is_option: bool = False

    def display(self) -> str:
        base = f"{self.module}.{self.name}" if self.module else self.name
        if self.is_slice:
            return f"[]{base}"
        if self.is_option:
            return f"?{base}"
        return base


@dataclass(frozen=True)
class Param:
    name: str
    type: TypeRef
    span: Span


@dataclass(frozen=True)
class Field:
    name: str
    type: TypeRef
    span: Span


@dataclass(frozen=True)
class StructDecl:
    name: str
    fields: list[Field]
    span: Span
    name_span: Span


@dataclass(frozen=True)
class EnumVariant:
    name: str
    span: Span


@dataclass(frozen=True)
class EnumDecl:
    name: str
    variants: list[EnumVariant]
    span: Span
    name_span: Span


@dataclass
class SpecDecl:
    kind: str  # "axiom" or "invariant"
    name: str
    params: list[Param]
    body: Expr
    span: Span
    name_span: Span
    quantifier: str = ""  # "", "forall", or "exists"


@dataclass(frozen=True)
class DomainDecl:
    name: str
    span: Span
    name_span: Span
    may_be_empty: bool = False


@dataclass(frozen=True)
class NotationDecl:
    symbol: str
    target: str
    span: Span
    target_span: Span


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


@dataclass
class FieldAccess:
    target: Expr
    field: str
    span: Span
    ty: str | None = None
    enum_variant: tuple[str, str, str] | None = None


@dataclass
class StructLit:
    module: str | None
    name: str
    fields: list[tuple[str, Expr, Span]]
    span: Span
    ty: str | None = None


@dataclass
class SliceLit:
    elements: list[Expr]
    span: Span
    ty: str | None = None


@dataclass
class Index:
    target: Expr
    index: Expr
    span: Span
    ty: str | None = None


@dataclass
class NotationAtom:
    symbol: str
    span: Span
    ty: str | None = None


@dataclass
class NotationPrefix:
    symbol: str
    expr: Expr
    span: Span
    ty: str | None = None


@dataclass
class NotationInfix:
    symbol: str
    left: Expr
    right: Expr
    span: Span
    ty: str | None = None


@dataclass
class Range:
    start: Expr
    end: Expr
    span: Span
    ty: str | None = None


@dataclass
class Fold:
    op: str
    name: str
    domain: Expr
    body: Expr
    span: Span
    name_span: Span
    ty: str | None = None
    elem_ty: str | None = None


@dataclass
class SpecQuant:
    quantifier: str
    params: list[Param]
    body: Expr
    span: Span
    ty: str | None = None


@dataclass
class NoneLit:
    span: Span
    ty: str | None = None


Expr = (
    IntLit
    | BoolLit
    | StringLit
    | Name
    | Unary
    | Binary
    | Call
    | FieldAccess
    | StructLit
    | SliceLit
    | Index
    | NotationAtom
    | NotationPrefix
    | NotationInfix
    | Range
    | Fold
    | SpecQuant
    | NoneLit
)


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
class While:
    cond: Expr
    body: list[Stmt]
    span: Span


@dataclass
class Forever:
    body: list[Stmt]
    span: Span


@dataclass
class Escape:
    reason: str
    body: list[Stmt]
    span: Span


@dataclass
class ExprStmt:
    expr: Expr
    span: Span


Stmt = Let | Assign | Return | If | While | Forever | Escape | ExprStmt


@dataclass
class Func:
    name: str
    params: list[Param]
    ret: TypeRef
    body: list[Stmt] | None
    span: Span
    name_span: Span
    decreases: Expr | None = None


@dataclass
class Module:
    name: str
    name_span: Span
    uses: list[tuple[str, Span]]
    funcs: list[Func]
    span: Span
    path: str
    structs: list[StructDecl]
    enums: list[EnumDecl]
    specs: list[SpecDecl]
    notations: list[NotationDecl]
    allow_escape: bool = False
    domains: list[DomainDecl] | None = None

    def __post_init__(self) -> None:
        if self.domains is None:
            self.domains = []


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
