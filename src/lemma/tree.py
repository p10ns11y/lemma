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
    NoneLit,
    Range,
    Fold,
    SpecQuant,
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
    done: dict[int, object] = {}
    stack: list[tuple[object, bool]] = [(value, False)]
    while stack:
        node, ready = stack.pop()
        if not ready:
            if isinstance(node, Span):
                done[id(node)] = None
                continue
            if is_dataclass(node) and not isinstance(node, type):
                stack.append((node, True))
                for field in reversed(fields(node)):
                    if field.name in SPAN_FIELDS:
                        continue
                    if field.name == "path" and isinstance(node, Module):
                        continue
                    stack.append((getattr(node, field.name), False))
                continue
            if isinstance(node, list):
                stack.append((node, True))
                for item in reversed(node):
                    stack.append((item, False))
                continue
            if isinstance(node, tuple):
                stack.append((node, True))
                for item in reversed(node):
                    if not isinstance(item, Span):
                        stack.append((item, False))
                continue
            done[id(node)] = node
            continue
        if is_dataclass(node) and not isinstance(node, type):
            kept: list[tuple[str, object]] = []
            for field in fields(node):
                if field.name in SPAN_FIELDS:
                    continue
                if field.name == "path" and isinstance(node, Module):
                    continue
                kept.append((field.name, done[id(getattr(node, field.name))]))
            done[id(node)] = (type(node).__name__, tuple(kept))
            continue
        if isinstance(node, list):
            done[id(node)] = [done[id(item)] for item in node]
            continue
        if isinstance(node, tuple):
            done[id(node)] = tuple(
                done[id(item)] for item in node if not isinstance(item, Span)
            )
            continue
        done[id(node)] = node
    return done[id(value)]


def equal_span_free(left: object, right: object) -> bool:
    """Compare two trees after span_free, without recursing on long chains."""
    stack = [(span_free(left), span_free(right))]
    while stack:
        a, b = stack.pop()
        if type(a) is not type(b):
            return False
        if isinstance(a, list):
            if len(a) != len(b):
                return False
            stack.extend(zip(a, b, strict=True))
            continue
        if isinstance(a, tuple):
            if len(a) != len(b):
                return False
            stack.extend(zip(a, b, strict=True))
            continue
        if a != b:
            return False
    return True


def module_key(module: Module) -> tuple[object, ...]:
    return (
        "module",
        module.name,
        tuple(_func_key(func) for func in module.funcs),
        tuple(_struct_key(decl) for decl in module.structs),
        tuple(_enum_key(decl) for decl in module.enums),
        tuple(_notation_key(decl) for decl in module.notations),
        tuple(_spec_key(spec) for spec in module.specs),
        tuple((decl.name, decl.may_be_empty) for decl in (module.domains or [])),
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
    return ("type", type_ref.module, type_ref.name, type_ref.is_slice, type_ref.is_option)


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
    if isinstance(expr, Range):
        return ("range", expr_key(expr.start), expr_key(expr.end))
    if isinstance(expr, Fold):
        return ("fold", expr.op, expr.name, expr_key(expr.domain), expr_key(expr.body))
    if isinstance(expr, SpecQuant):
        return (
            "specquant",
            expr.quantifier,
            tuple((param.name, _type_key(param.type)) for param in expr.params),
            expr_key(expr.body),
        )
    if isinstance(expr, NoneLit):
        return ("none",)
    raise AssertionError(type(expr))
