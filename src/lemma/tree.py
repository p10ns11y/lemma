"""Span-free tree keys for comparing parsed modules."""

from __future__ import annotations

from dataclasses import fields, is_dataclass

from lemma.ast import (
    Binary,
    BoolLit,
    Call,
    EnumDecl,
    Expr,
    FieldAccess,
    Func,
    Index,
    IntLit,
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
    Span,
    TypeRef,
    Unary,
)


SPAN_FIELDS = {"span", "name_span", "target_span"}


def span_free(value: object) -> object:
    """Return a tree with span fields, Span values, and Module.path removed."""
    if isinstance(value, Span):
        return None
    if is_dataclass(value) and not isinstance(value, type):
        kept: list[tuple[str, object]] = []
        for field in fields(value):
            if field.name in SPAN_FIELDS:
                continue
            if field.name == "path" and isinstance(value, Module):
                continue
            kept.append((field.name, span_free(getattr(value, field.name))))
        return (type(value).__name__, tuple(kept))
    if isinstance(value, list):
        return [span_free(item) for item in value]
    if isinstance(value, tuple):
        return tuple(span_free(item) for item in value if not isinstance(item, Span))
    return value


def module_key(module: Module) -> tuple[object, ...]:
    return (
        "module",
        module.name,
        tuple(_func_key(func) for func in module.funcs),
        tuple(_struct_key(decl) for decl in module.structs),
        tuple(_enum_key(decl) for decl in module.enums),
        tuple(_notation_key(decl) for decl in module.notations),
        tuple(_spec_key(spec) for spec in module.specs),
    )


def _func_key(func: Func) -> tuple[object, ...]:
    return (
        "fn",
        func.name,
        tuple((param.name, _type_key(param.type)) for param in func.params),
        _type_key(func.ret),
    )


def _struct_key(decl: StructDecl) -> tuple[object, ...]:
    return (
        "struct",
        decl.name,
        tuple((field.name, _type_key(field.type)) for field in decl.fields),
    )


def _enum_key(decl: EnumDecl) -> tuple[object, ...]:
    return ("enum", decl.name, tuple(variant.name for variant in decl.variants))


def _notation_key(decl: NotationDecl) -> tuple[object, ...]:
    return ("notation", decl.symbol, decl.target)


def _spec_key(spec: SpecDecl) -> tuple[object, ...]:
    return (
        spec.kind,
        spec.name,
        spec.quantifier,
        tuple((param.name, _type_key(param.type)) for param in spec.params),
        expr_key(spec.body),
    )


def _type_key(type_ref: TypeRef) -> tuple[object, ...]:
    return ("type", type_ref.module, type_ref.name, type_ref.is_slice)


def expr_key(expr: Expr) -> tuple[object, ...]:
    if isinstance(expr, IntLit):
        return ("int", expr.value)
    if isinstance(expr, BoolLit):
        return ("bool", expr.value)
    if isinstance(expr, StringLit):
        return ("string", expr.value)
    if isinstance(expr, Name):
        return ("name", expr.name)
    if isinstance(expr, Unary):
        return ("unary", expr.op, expr_key(expr.expr))
    if isinstance(expr, Binary):
        return ("binary", expr.op, expr_key(expr.left), expr_key(expr.right))
    if isinstance(expr, Call):
        callee = expr.callee
        if isinstance(callee, Name):
            head: tuple[object, ...] = ("name", callee.name)
        elif isinstance(callee, Select):
            head = ("select", callee.module, callee.name)
        else:
            raise AssertionError(type(callee))
        return ("call", head, tuple(expr_key(arg) for arg in expr.args))
    if isinstance(expr, FieldAccess):
        return ("field", expr_key(expr.target), expr.field)
    if isinstance(expr, StructLit):
        return (
            "structlit",
            expr.module,
            expr.name,
            tuple((name, expr_key(value)) for name, value, _span in expr.fields),
        )
    if isinstance(expr, SliceLit):
        return ("slicelit", tuple(expr_key(elem) for elem in expr.elements))
    if isinstance(expr, Index):
        return ("index", expr_key(expr.target), expr_key(expr.index))
    if isinstance(expr, NotationAtom):
        return ("notation-atom", expr.symbol)
    if isinstance(expr, NotationPrefix):
        return ("notation-prefix", expr.symbol, expr_key(expr.expr))
    if isinstance(expr, NotationInfix):
        return (
            "notation-infix",
            expr.symbol,
            expr_key(expr.left),
            expr_key(expr.right),
        )
    raise AssertionError(type(expr))
