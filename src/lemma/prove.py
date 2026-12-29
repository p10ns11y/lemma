"""Prove closed `.lmi` contracts for a freestanding build.

The type checker has already accepted the program. This pass evaluates
each closed axiom and invariant on the entry interface against the
source definitions. A contract that does not hold stops the build
before any C is emitted.
"""

from __future__ import annotations

from lemma.ast import (
    Assign,
    Binary,
    BoolLit,
    Call,
    Diagnostic,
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
    Program,
    Return,
    Select,
    SliceLit,
    SpecDecl,
    Stmt,
    StringLit,
    StructLit,
    Unary,
    While,
)

I32_MIN = -2147483648
I32_MAX = 2147483647
STEP_LIMIT = 1_000_000
CALL_LIMIT = 256


class ProofError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def check_freestanding(program: Program) -> list[Diagnostic]:
    pair = program.modules[program.entry]
    source = pair.source
    if pair.interface is None:
        return [
            Diagnostic(
                source.path,
                source.span.line,
                source.span.column,
                "freestanding build needs an interface file "
                f"{source.path[:-3]}.lmi",
            )
        ]
    iface = pair.interface
    diagnostics: list[Diagnostic] = []
    mains = [func for func in iface.funcs if func.name == "main"]
    if not mains:
        diagnostics.append(
            Diagnostic(
                iface.path,
                iface.span.line,
                iface.span.column,
                "freestanding build needs fn main() -> i32 in the interface file",
            )
        )
    if not iface.specs:
        diagnostics.append(
            Diagnostic(
                iface.path,
                iface.span.line,
                iface.span.column,
                "freestanding build needs a contract in the interface file",
            )
        )
    if _uses_print(program):
        diagnostics.append(
            Diagnostic(
                source.path,
                source.span.line,
                source.span.column,
                "freestanding build cannot use print",
            )
        )
    if diagnostics:
        return diagnostics
    prover = Prover(program)
    for spec in iface.specs:
        diagnostic = prover.prove_spec(iface, spec)
        if diagnostic is not None:
            diagnostics.append(diagnostic)
    return diagnostics


def _uses_print(program: Program) -> bool:
    def walk_expr(expr: Expr) -> bool:
        if isinstance(expr, Call):
            callee = expr.callee
            if isinstance(callee, Name) and callee.name == "print":
                return True
            return any(walk_expr(arg) for arg in expr.args)
        if isinstance(expr, Unary):
            return walk_expr(expr.expr)
        if isinstance(expr, Binary):
            return walk_expr(expr.left) or walk_expr(expr.right)
        if isinstance(expr, FieldAccess):
            return walk_expr(expr.target)
        if isinstance(expr, StructLit):
            return any(walk_expr(val) for _name, val, _span in expr.fields)
        if isinstance(expr, SliceLit):
            return any(walk_expr(elem) for elem in expr.elements)
        if isinstance(expr, Index):
            return walk_expr(expr.target) or walk_expr(expr.index)
        if isinstance(expr, (IntLit, BoolLit, StringLit, Name)):
            return False
        raise AssertionError(type(expr))

    def walk_stmts(stmts: list[Stmt]) -> bool:
        for stmt in stmts:
            if isinstance(stmt, Let):
                if stmt.init is not None and walk_expr(stmt.init):
                    return True
            elif isinstance(stmt, Assign):
                if walk_expr(stmt.expr):
                    return True
            elif isinstance(stmt, Return):
                if walk_expr(stmt.expr):
                    return True
            elif isinstance(stmt, If):
                if walk_expr(stmt.cond) or walk_stmts(stmt.then_body):
                    return True
                if stmt.else_body is not None and walk_stmts(stmt.else_body):
                    return True
            elif isinstance(stmt, While):
                if walk_expr(stmt.cond) or walk_stmts(stmt.body):
                    return True
            elif isinstance(stmt, ExprStmt):
                if walk_expr(stmt.expr):
                    return True
            else:
                raise AssertionError(type(stmt))
        return False

    for pair in program.modules.values():
        for func in pair.source.funcs:
            if walk_stmts(func.body or []):
                return True
    return False


class Prover:
    def __init__(self, program: Program) -> None:
        self.program = program
        self.steps = 0
        self.calls = 0

    def prove_spec(self, iface: Module, spec: SpecDecl) -> Diagnostic | None:
        if spec.params:
            return Diagnostic(
                spec.span.path,
                spec.span.line,
                spec.span.column,
                f"freestanding proof needs a closed contract, found {spec.kind} {spec.name}",
            )
        try:
            value = self.eval_expr(iface.name, spec.body, {})
        except ProofError as err:
            return Diagnostic(
                spec.span.path, spec.span.line, spec.span.column, err.message
            )
        if value is not True:
            return Diagnostic(
                spec.span.path,
                spec.span.line,
                spec.span.column,
                f"contract {spec.name} does not hold",
            )
        return None

    def eval_expr(self, module: str, expr: Expr, env: dict[str, object]) -> object:
        self._step()
        if isinstance(expr, IntLit):
            return expr.value
        if isinstance(expr, BoolLit):
            return expr.value
        if isinstance(expr, StringLit):
            return expr.value
        if isinstance(expr, Name):
            if expr.name not in env:
                raise ProofError(f"unknown name {expr.name}")
            return env[expr.name]
        if isinstance(expr, Unary):
            value = self.eval_expr(module, expr.expr, env)
            if expr.op == "-":
                return self._i32(-self._as_i32(value))
            if expr.op == "!":
                return not self._as_bool(value)
            raise AssertionError(expr.op)
        if isinstance(expr, Binary):
            return self._eval_binary(module, expr, env)
        if isinstance(expr, Call):
            return self._eval_call(module, expr, env)
        if isinstance(expr, FieldAccess):
            if expr.enum_variant is not None:
                return expr.enum_variant
            target = self.eval_expr(module, expr.target, env)
            if not isinstance(target, dict) or expr.field not in target:
                raise ProofError(f"cannot access field {expr.field}")
            return target[expr.field]
        if isinstance(expr, StructLit):
            fields: dict[str, object] = {}
            for name, val, _span in expr.fields:
                fields[name] = self.eval_expr(module, val, env)
            return fields
        if isinstance(expr, SliceLit):
            return [self.eval_expr(module, elem, env) for elem in expr.elements]
        if isinstance(expr, Index):
            target = self.eval_expr(module, expr.target, env)
            index = self._as_i32(self.eval_expr(module, expr.index, env))
            if not isinstance(target, list):
                raise ProofError("cannot index a non-slice")
            if index < 0 or index >= len(target):
                raise ProofError("slice index out of bounds")
            return target[index]
        raise AssertionError(type(expr))

    def _eval_binary(
        self, module: str, expr: Binary, env: dict[str, object]
    ) -> object:
        if expr.op == "&&":
            left = self._as_bool(self.eval_expr(module, expr.left, env))
            if not left:
                return False
            return self._as_bool(self.eval_expr(module, expr.right, env))
        if expr.op == "||":
            left = self._as_bool(self.eval_expr(module, expr.left, env))
            if left:
                return True
            return self._as_bool(self.eval_expr(module, expr.right, env))
        if expr.op == "=>":
            left = self._as_bool(self.eval_expr(module, expr.left, env))
            right = self._as_bool(self.eval_expr(module, expr.right, env))
            return (not left) or right
        if expr.op == "<=>":
            left = self.eval_expr(module, expr.left, env)
            right = self.eval_expr(module, expr.right, env)
            return left == right
        left = self.eval_expr(module, expr.left, env)
        right = self.eval_expr(module, expr.right, env)
        if expr.op in {"+", "-", "*", "/", "%"}:
            return self._arith(expr.op, self._as_i32(left), self._as_i32(right))
        if expr.op in {"<", ">", "<=", ">="}:
            a = self._as_i32(left)
            b = self._as_i32(right)
            if expr.op == "<":
                return a < b
            if expr.op == ">":
                return a > b
            if expr.op == "<=":
                return a <= b
            return a >= b
        if expr.op == "==":
            return left == right
        if expr.op == "!=":
            return left != right
        raise AssertionError(expr.op)

    def _eval_call(self, module: str, expr: Call, env: dict[str, object]) -> object:
        callee = expr.callee
        args = [self.eval_expr(module, arg, env) for arg in expr.args]
        if isinstance(callee, Name) and callee.name == "len":
            target = args[0]
            if not isinstance(target, list):
                raise ProofError("len expects a slice")
            return len(target)
        if isinstance(callee, Name) and callee.name == "print":
            raise ProofError("print cannot be used in a freestanding proof")
        if isinstance(callee, Name):
            return self._call_func(module, callee.name, args)
        if isinstance(callee, Select):
            return self._call_func(callee.module, callee.name, args)
        raise AssertionError(type(callee))

    def _call_func(self, module: str, name: str, args: list[object]) -> object:
        self.calls += 1
        if self.calls > CALL_LIMIT:
            raise ProofError("contract evaluation exceeded the call limit")
        try:
            func = self._find_func(module, name)
            frame: dict[str, object] = {}
            for param, value in zip(func.params, args):
                frame[param.name] = value
            result = self._eval_stmts(module, func.body or [], frame)
            if result is _NO_RETURN:
                raise ProofError(f"function {name} did not return")
            return result
        finally:
            self.calls -= 1

    def _find_func(self, module: str, name: str) -> Func:
        pair = self.program.modules.get(module)
        if pair is None:
            raise ProofError(f"unknown module {module}")
        for func in pair.source.funcs:
            if func.name == name:
                return func
        raise ProofError(f"unknown function {name}")

    def _eval_stmts(
        self, module: str, stmts: list[Stmt], env: dict[str, object]
    ) -> object:
        for stmt in stmts:
            result = self._eval_stmt(module, stmt, env)
            if result is not _NO_RETURN:
                return result
        return _NO_RETURN

    def _eval_stmt(
        self, module: str, stmt: Stmt, env: dict[str, object]
    ) -> object:
        self._step()
        if isinstance(stmt, Let):
            if stmt.init is None:
                env[stmt.name] = None
            else:
                env[stmt.name] = self.eval_expr(module, stmt.init, env)
            return _NO_RETURN
        if isinstance(stmt, Assign):
            env[stmt.name] = self.eval_expr(module, stmt.expr, env)
            return _NO_RETURN
        if isinstance(stmt, Return):
            return self.eval_expr(module, stmt.expr, env)
        if isinstance(stmt, If):
            branch = dict(env)
            result: object = _NO_RETURN
            if self._as_bool(self.eval_expr(module, stmt.cond, env)):
                result = self._eval_stmts(module, stmt.then_body, branch)
            elif stmt.else_body is not None:
                result = self._eval_stmts(module, stmt.else_body, branch)
            for name in env:
                if name in branch:
                    env[name] = branch[name]
            return result
        if isinstance(stmt, While):
            while self._as_bool(self.eval_expr(module, stmt.cond, env)):
                result = self._eval_stmts(module, stmt.body, env)
                if result is not _NO_RETURN:
                    return result
            return _NO_RETURN
        if isinstance(stmt, ExprStmt):
            self.eval_expr(module, stmt.expr, env)
            return _NO_RETURN
        raise AssertionError(type(stmt))

    def _arith(self, op: str, left: int, right: int) -> int:
        if op == "+":
            return self._i32(left + right)
        if op == "-":
            return self._i32(left - right)
        if op == "*":
            return self._i32(left * right)
        if right == 0:
            raise ProofError("division by zero" if op == "/" else "modulo by zero")
        if op == "/":
            quotient = abs(left) // abs(right)
            if (left < 0) != (right < 0):
                quotient = -quotient
            return self._i32(quotient)
        if op == "%":
            remainder = abs(left) % abs(right)
            if left < 0:
                remainder = -remainder
            return self._i32(remainder)
        raise AssertionError(op)

    def _i32(self, value: int) -> int:
        wrapped = (value - I32_MIN) % (I32_MAX - I32_MIN + 1) + I32_MIN
        return wrapped

    def _as_i32(self, value: object) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ProofError("expected i32")
        return value

    def _as_bool(self, value: object) -> bool:
        if not isinstance(value, bool):
            raise ProofError("expected bool")
        return value

    def _step(self) -> None:
        self.steps += 1
        if self.steps > STEP_LIMIT:
            raise ProofError("contract evaluation exceeded the step limit")


_NO_RETURN = object()
