"""Static checks for a parsed program.

``verify`` is the verification seam. The build calls it after parsing and
before any C is emitted. A later proof pass can sit beside it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lemma.ast import (
    Assign,
    Binary,
    BoolLit,
    Call,
    Diagnostic,
    Expr,
    ExprStmt,
    Func,
    If,
    IntLit,
    Let,
    Module,
    Name,
    Program,
    Return,
    Select,
    Span,
    Stmt,
    StringLit,
    TypeRef,
    Unary,
)

TYPES = {"i32", "bool", "string"}
ERROR = "error"
I32_MIN = -2147483648
I32_MAX = 2147483647


@dataclass
class Sig:
    params: list[tuple[str, str]]
    ret: str
    func: Func


@dataclass
class Frame:
    types: dict[str, str]
    assigned: set[str]


def verify(program: Program) -> list[Diagnostic]:
    checker = Checker(program)
    checker.check_structure()
    checker.check_bodies()
    return checker.diagnostics


class Checker:
    def __init__(self, program: Program) -> None:
        self.program = program
        self.diagnostics: list[Diagnostic] = []
        self.source_sigs: dict[str, dict[str, Sig]] = {}
        self.interface_sigs: dict[str, dict[str, Sig]] = {}
        self.func_sigs: dict[int, Sig] = {}
        self.frames: list[Frame] = []
        self.module_name = ""
        self.module: Module | None = None
        self.func_names: set[str] = set()
        self.ret = ERROR

    def check_structure(self) -> None:
        for name, pair in self.program.modules.items():
            self._check_module_name(name, pair.source)
            if pair.interface is not None:
                self._check_module_name(name, pair.interface)
            self._check_uses(pair.source)
            self.source_sigs[name] = {}
            func_names = [func.name for func in pair.source.funcs]
            self._collect_funcs(pair.source.funcs, func_names, self.source_sigs[name])
            self.interface_sigs[name] = {}
            if pair.interface is not None:
                iface_names = [func.name for func in pair.interface.funcs]
                self._collect_funcs(
                    pair.interface.funcs,
                    iface_names,
                    self.interface_sigs[name],
                )
                self._match_interface(name, pair.interface.funcs)
            self._check_main(name, pair.source)

    def check_bodies(self) -> None:
        for name, pair in self.program.modules.items():
            self.module_name = name
            self.module = pair.source
            self.func_names = set(self.source_sigs[name])
            for func in pair.source.funcs:
                self._check_function(func)

    def _check_module_name(self, expected: str, module: Module) -> None:
        stem = Path(module.path).stem
        if module.name != stem or module.name != expected:
            self._report(
                module.name_span,
                f"module name {module.name} does not match the file name {stem}",
            )

    def _check_uses(self, module: Module) -> None:
        seen: set[str] = set()
        for name, span in module.uses:
            if name in seen:
                self._report(span, f"module {name} is already imported")
            seen.add(name)
            if name not in self.program.modules:
                self._report(span, f"unknown module {name}")

    def _collect_funcs(
        self,
        funcs: list[Func],
        func_names: list[str],
        dest: dict[str, Sig],
    ) -> None:
        seen: set[str] = set()
        names = set(func_names)
        for func in funcs:
            if func.name in seen:
                self._report(func.span, f"function {func.name} is already defined")
            seen.add(func.name)
            sig = self._make_sig(func, names)
            self.func_sigs[id(func)] = sig
            if func.name not in dest:
                dest[func.name] = sig

    def _make_sig(self, func: Func, func_names: set[str]) -> Sig:
        params: list[tuple[str, str]] = []
        seen: set[str] = set()
        for param in func.params:
            if param.name in seen:
                self._report(param.span, f"parameter {param.name} is repeated")
            else:
                seen.add(param.name)
                if param.name in func_names:
                    self._report(param.span, f"{param.name} is already a function")
                params.append((param.name, self._resolve_type(param.type)))
        return Sig(params, self._resolve_type(func.ret), func)

    def _match_interface(self, module_name: str, funcs: list[Func]) -> None:
        source = self.source_sigs[module_name]
        for func in funcs:
            found = source.get(func.name)
            if found is None:
                self._report(
                    func.span,
                    f"{module_name}.lmi declares {func.name} "
                    f"but {module_name}.lm does not define it",
                )
                continue
            if not _same_written(found.func, func):
                self._report(
                    found.func.span,
                    "definition does not match "
                    f"{module_name}.lmi: expected {_format_func(func)}, "
                    f"found {_format_func(found.func)}",
                )

    def _check_main(self, module_name: str, module: Module) -> None:
        mains = [func for func in module.funcs if func.name == "main"]
        if module_name != self.program.entry:
            if mains:
                self._report(mains[0].span, "only the entry module can define main")
            return
        if not mains:
            self._report(module.span, "program needs fn main() -> i32")
            return
        func = mains[0]
        sig = self.func_sigs.get(id(func))
        if sig is None or sig.params or sig.ret != "i32":
            self._report(func.span, "main must be fn main() -> i32")

    def _check_function(self, func: Func) -> None:
        sig = self.func_sigs.get(id(func))
        if sig is None:
            return
        frame = Frame({}, set())
        for name, ty in sig.params:
            if name in frame.types:
                continue
            frame.types[name] = ty
            frame.assigned.add(name)
        self.frames = [frame]
        self.ret = sig.ret
        body = func.body or []
        self._check_stmts(body)
        if not _block_returns(body):
            self._report(func.span, f"function {func.name} is missing a return")

    def _check_stmts(self, stmts: list[Stmt]) -> None:
        returned = False
        for stmt in stmts:
            if returned:
                self._report(stmt.span, "unreachable statement")
                return
            self._check_stmt(stmt)
            if _stmt_returns(stmt):
                returned = True

    def _check_stmt(self, stmt: Stmt) -> None:
        if isinstance(stmt, Let):
            self._check_let(stmt)
        elif isinstance(stmt, Assign):
            self._check_assign(stmt)
        elif isinstance(stmt, Return):
            self._check_return(stmt)
        elif isinstance(stmt, If):
            self._check_if(stmt)
        elif isinstance(stmt, ExprStmt):
            self._check_expr_stmt(stmt)
        else:
            raise AssertionError(type(stmt))

    def _check_let(self, stmt: Let) -> None:
        if stmt.name in self.func_names:
            self._report(stmt.span, f"{stmt.name} is already a function")
        existing = self._lookup(stmt.name)
        if existing is not None:
            self._report(stmt.span, f"{stmt.name} is already declared")
        declared = self._resolve_type(stmt.type) if stmt.type is not None else None
        init_ty = self._check_expr(stmt.init) if stmt.init is not None else None
        if declared is None and init_ty is None:
            self._report(stmt.span, "let needs a type or a value")
            ty = ERROR
        elif declared is None:
            ty = init_ty if init_ty is not None else ERROR
        else:
            ty = declared
            if init_ty is not None and stmt.init is not None:
                self._expect(init_ty, declared, stmt.init.span)
        if existing is None and stmt.name not in self.func_names:
            self.frames[-1].types[stmt.name] = ty
            if stmt.init is not None:
                self.frames[-1].assigned.add(stmt.name)
        stmt.ty = ty

    def _check_assign(self, stmt: Assign) -> None:
        found = self._lookup(stmt.name)
        ty = self._check_expr(stmt.expr)
        if found is None:
            self._report(stmt.span, f"{stmt.name} is not declared")
            return
        var_ty, frame = found
        self._expect(ty, var_ty, stmt.expr.span)
        frame.assigned.add(stmt.name)

    def _check_return(self, stmt: Return) -> None:
        ty = self._check_expr(stmt.expr)
        self._expect(ty, self.ret, stmt.expr.span)

    def _check_if(self, stmt: If) -> None:
        cond_ty = self._check_expr(stmt.cond)
        self._expect(cond_ty, "bool", stmt.cond.span)
        snap = self._snapshot()
        self.frames.append(Frame({}, set()))
        self._check_stmts(stmt.then_body)
        then_assigned = self._all_assigned()
        self.frames.pop()
        self._restore(snap)
        if stmt.else_body is None:
            return
        self.frames.append(Frame({}, set()))
        self._check_stmts(stmt.else_body)
        else_assigned = self._all_assigned()
        self.frames.pop()
        self._restore(snap)
        for name in then_assigned & else_assigned:
            found = self._lookup(name)
            if found is not None:
                found[1].assigned.add(name)

    def _check_expr_stmt(self, stmt: ExprStmt) -> None:
        if not isinstance(stmt.expr, Call):
            self._report(stmt.span, "expected a function call")
            return
        self._check_call(stmt.expr, need_value=False)

    def _check_expr(self, expr: Expr) -> str:
        if isinstance(expr, IntLit):
            return self._check_int(expr)
        if isinstance(expr, BoolLit):
            expr.ty = "bool"
            return "bool"
        if isinstance(expr, StringLit):
            expr.ty = "string"
            return "string"
        if isinstance(expr, Name):
            return self._check_name(expr)
        if isinstance(expr, Unary):
            return self._check_unary(expr)
        if isinstance(expr, Binary):
            return self._check_binary(expr)
        if isinstance(expr, Call):
            return self._check_call(expr, need_value=True)
        raise AssertionError(type(expr))

    def _check_int(self, expr: IntLit) -> str:
        if expr.value < I32_MIN or expr.value > I32_MAX:
            self._report(expr.span, "integer does not fit in i32")
            expr.ty = ERROR
            return ERROR
        expr.ty = "i32"
        return "i32"

    def _check_name(self, expr: Name) -> str:
        found = self._lookup(expr.name)
        if found is None:
            if expr.name in self.func_names:
                self._report(expr.span, f"{expr.name} is a function, not a value")
            else:
                self._report(expr.span, f"unknown name {expr.name}")
            expr.ty = ERROR
            return ERROR
        var_ty, frame = found
        if expr.name not in frame.assigned:
            self._report(expr.span, f"{expr.name} is used before it is initialised")
            expr.ty = ERROR
            return ERROR
        expr.ty = var_ty
        return var_ty

    def _check_unary(self, expr: Unary) -> str:
        if expr.op == "-" and isinstance(expr.expr, IntLit):
            value = -expr.expr.value
            if value < I32_MIN or value > I32_MAX:
                self._report(expr.span, "integer does not fit in i32")
                expr.expr.ty = ERROR
                expr.ty = ERROR
                return ERROR
            expr.expr.ty = "i32"
            expr.ty = "i32"
            return "i32"
        if expr.op == "-":
            ty = self._expect(self._check_expr(expr.expr), "i32", expr.expr.span)
            expr.ty = ty
            return ty
        if expr.op == "!":
            ty = self._expect(self._check_expr(expr.expr), "bool", expr.expr.span)
            result = "bool" if ty == "bool" else ERROR
            expr.ty = result
            return result
        raise AssertionError(expr.op)

    def _check_binary(self, expr: Binary) -> str:
        left = self._check_expr(expr.left)
        right = self._check_expr(expr.right)
        if expr.op in {"+", "-", "*", "/", "%"}:
            return self._check_arith(expr, left, right)
        if expr.op in {"<", ">", "<=", ">="}:
            ok = (
                self._expect(left, "i32", expr.left.span) == "i32"
                and self._expect(right, "i32", expr.right.span) == "i32"
            )
            result = "bool" if ok else ERROR
            expr.ty = result
            return result
        if expr.op in {"==", "!="}:
            return self._check_eq(expr, left, right)
        if expr.op in {"&&", "||"}:
            ok = (
                self._expect(left, "bool", expr.left.span) == "bool"
                and self._expect(right, "bool", expr.right.span) == "bool"
            )
            result = "bool" if ok else ERROR
            expr.ty = result
            return result
        raise AssertionError(expr.op)

    def _check_arith(self, expr: Binary, left: str, right: str) -> str:
        ok = (
            self._expect(left, "i32", expr.left.span) == "i32"
            and self._expect(right, "i32", expr.right.span) == "i32"
        )
        if ok and expr.op in {"/", "%"} and _const_int(expr.right) == 0:
            message = "division by zero" if expr.op == "/" else "modulo by zero"
            self._report(expr.right.span, message)
            expr.ty = ERROR
            return ERROR
        result = "i32" if ok else ERROR
        expr.ty = result
        return result

    def _check_eq(self, expr: Binary, left: str, right: str) -> str:
        if left == ERROR or right == ERROR:
            expr.ty = ERROR
            return ERROR
        if left != right:
            self._report(expr.span, f"expected {left}, found {right}")
            expr.ty = ERROR
            return ERROR
        if left not in {"i32", "bool"}:
            self._report(expr.span, "cannot compare strings")
            expr.ty = ERROR
            return ERROR
        expr.ty = "bool"
        return "bool"

    def _check_call(self, expr: Call, need_value: bool) -> str:
        callee = expr.callee
        if isinstance(callee, Name) and callee.name == "print":
            return self._check_print(expr, need_value)
        if isinstance(callee, Name):
            sig = self.source_sigs.get(self.module_name, {}).get(callee.name)
            if sig is None:
                self._report(callee.span, f"unknown function {callee.name}")
                self._check_each(expr.args)
                expr.ty = ERROR
                return ERROR
            return self._check_resolved(expr, sig, callee.name)
        if isinstance(callee, Select):
            return self._check_select(expr, callee)
        raise AssertionError(type(callee))

    def _check_print(self, expr: Call, need_value: bool) -> str:
        if len(expr.args) != 1:
            self._report(
                expr.span,
                f"print expects {_arguments(1)}, found {_arguments(len(expr.args))}",
            )
            self._check_each(expr.args)
            expr.ty = ERROR
            return ERROR
        ty = self._check_expr(expr.args[0])
        if need_value:
            self._report(expr.span, "print does not return a value")
            expr.ty = ERROR
            return ERROR
        if ty == ERROR:
            expr.ty = ERROR
            return ERROR
        if ty not in TYPES:
            self._report(expr.args[0].span, f"print cannot take {ty}")
            expr.ty = ERROR
            return ERROR
        expr.ty = "unit"
        return "unit"

    def _check_select(self, expr: Call, select: Select) -> str:
        imported = {name for name, _span in self._current_module().uses}
        if select.module not in imported:
            self._report(select.span, f"unknown module {select.module}")
            self._check_each(expr.args)
            expr.ty = ERROR
            return ERROR
        sig = self.interface_sigs.get(select.module, {}).get(select.name)
        if sig is None:
            self._report(
                select.span,
                f"{select.module}.lmi does not declare {select.name}",
            )
            self._check_each(expr.args)
            expr.ty = ERROR
            return ERROR
        label = f"{select.module}.{select.name}"
        return self._check_resolved(expr, sig, label)

    def _check_resolved(self, expr: Call, sig: Sig, label: str) -> str:
        if len(expr.args) != len(sig.params):
            self._report(
                expr.span,
                f"{label} expects {_arguments(len(sig.params))}, found {_arguments(len(expr.args))}",
            )
            self._check_each(expr.args)
            expr.ty = ERROR
            return ERROR
        ok = True
        for arg, (_name, ty) in zip(expr.args, sig.params):
            found = self._check_expr(arg)
            if self._expect(found, ty, arg.span) == ERROR:
                ok = False
        expr.ty = sig.ret if ok and sig.ret in TYPES else ERROR
        return expr.ty

    def _check_each(self, exprs: list[Expr]) -> None:
        for expr in exprs:
            self._check_expr(expr)

    def _resolve_type(self, type_ref: TypeRef) -> str:
        if type_ref.name not in TYPES:
            self._report(type_ref.span, f"unknown type {type_ref.name}")
            return ERROR
        return type_ref.name

    def _expect(self, found: str, wanted: str, span: Span) -> str:
        if found == ERROR or wanted == ERROR:
            return ERROR
        if found != wanted:
            self._report(span, f"expected {wanted}, found {found}")
            return ERROR
        return wanted

    def _lookup(self, name: str) -> tuple[str, Frame] | None:
        for frame in reversed(self.frames):
            if name in frame.types:
                return frame.types[name], frame
        return None

    def _snapshot(self) -> list[set[str]]:
        return [set(frame.assigned) for frame in self.frames]

    def _restore(self, snap: list[set[str]]) -> None:
        for frame, assigned in zip(self.frames, snap):
            frame.assigned = set(assigned)

    def _all_assigned(self) -> set[str]:
        names: set[str] = set()
        for frame in self.frames:
            names |= frame.assigned
        return names

    def _current_module(self) -> Module:
        if self.module is None:
            raise AssertionError("no module")
        return self.module

    def _report(self, span: Span, message: str) -> None:
        self.diagnostics.append(
            Diagnostic(span.path, span.line, span.column, message)
        )


def _arguments(count: int) -> str:
    noun = "argument" if count == 1 else "arguments"
    return f"{count} {noun}"


def _same_written(source: Func, interface: Func) -> bool:
    if source.ret.name != interface.ret.name:
        return False
    if len(source.params) != len(interface.params):
        return False
    for left, right in zip(source.params, interface.params):
        if left.name != right.name or left.type.name != right.type.name:
            return False
    return True


def _format_func(func: Func) -> str:
    params = ", ".join(f"{param.name}: {param.type.name}" for param in func.params)
    return f"fn {func.name}({params}) -> {func.ret.name}"


def _const_int(expr: Expr) -> int | None:
    if isinstance(expr, IntLit):
        return expr.value
    if isinstance(expr, Unary) and expr.op == "-" and isinstance(expr.expr, IntLit):
        return -expr.expr.value
    return None


def _stmt_returns(stmt: Stmt) -> bool:
    if isinstance(stmt, Return):
        return True
    if isinstance(stmt, If) and stmt.else_body is not None:
        return _block_returns(stmt.then_body) and _block_returns(stmt.else_body)
    return False


def _block_returns(stmts: list[Stmt]) -> bool:
    for stmt in stmts:
        if _stmt_returns(stmt):
            return True
    return False
