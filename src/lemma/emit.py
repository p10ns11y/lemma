"""Lower a checked program to C."""

from __future__ import annotations

from lemma.ast import (
    Assign,
    Binary,
    BoolLit,
    Call,
    Expr,
    ExprStmt,
    Func,
    If,
    IntLit,
    Let,
    Name,
    Program,
    Return,
    Select,
    Stmt,
    StringLit,
    Unary,
)

C_TYPE = {
    "i32": "int32_t",
    "bool": "bool",
    "string": "const char *",
}

I32_MIN = -2147483648


class Writer:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.level = 0

    def line(self, text: str = "") -> None:
        if text:
            self.lines.append("    " * self.level + text)
        else:
            self.lines.append("")

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


def emit_c(program: Program) -> str:
    writer = Writer()
    writer.line("#include <stdbool.h>")
    writer.line("#include <stdint.h>")
    writer.line("#include <inttypes.h>")
    writer.line("#include <stdio.h>")
    writer.line()
    order = _order(program)
    for name in order:
        for func in program.modules[name].source.funcs:
            writer.line(f"{_prototype(program, name, func)};")
    writer.line()
    for name in order:
        for func in program.modules[name].source.funcs:
            _emit_function(writer, program, name, func)
            writer.line()
    return writer.text()


def _order(program: Program) -> list[str]:
    seen: set[str] = set()
    stack: set[str] = set()
    ordered: list[str] = []

    def visit(name: str) -> None:
        if name in seen:
            return
        if name in stack:
            raise AssertionError(f"import cycle on {name}")
        stack.add(name)
        for used, _span in program.modules[name].source.uses:
            visit(used)
        stack.remove(name)
        seen.add(name)
        ordered.append(name)

    visit(program.entry)
    return ordered


def _prototype(program: Program, module: str, func: Func) -> str:
    if module == program.entry and func.name == "main":
        return "int main(void)"
    params = ", ".join(
        f"{C_TYPE[param.type.name]} {_var(param.name)}" for param in func.params
    )
    if not params:
        params = "void"
    return f"static {C_TYPE[func.ret.name]} {_func(program, module, func.name)}({params})"


def _emit_function(writer: Writer, program: Program, module: str, func: Func) -> None:
    writer.line(_prototype(program, module, func) + " {")
    writer.level += 1
    for stmt in func.body or []:
        _emit_stmt(writer, program, module, func, stmt)
    writer.level -= 1
    writer.line("}")


def _emit_stmt(
    writer: Writer, program: Program, module: str, func: Func, stmt: Stmt
) -> None:
    if isinstance(stmt, Let):
        if stmt.ty not in C_TYPE:
            raise AssertionError(stmt.ty)
        rendered = C_TYPE[stmt.ty]
        name = _var(stmt.name)
        if stmt.init is None:
            writer.line(f"{rendered} {name};")
        else:
            writer.line(
                f"{rendered} {name} = {_emit_expr(program, module, stmt.init)};"
            )
        return
    if isinstance(stmt, Assign):
        writer.line(f"{_var(stmt.name)} = {_emit_expr(program, module, stmt.expr)};")
        return
    if isinstance(stmt, Return):
        expr = _emit_expr(program, module, stmt.expr)
        if module == program.entry and func.name == "main":
            writer.line(f"return (int)({expr});")
            return
        writer.line(f"return ({C_TYPE[func.ret.name]})({expr});")
        return
    if isinstance(stmt, If):
        writer.line(f"if ({_emit_expr(program, module, stmt.cond)}) {{")
        writer.level += 1
        for child in stmt.then_body:
            _emit_stmt(writer, program, module, func, child)
        writer.level -= 1
        if stmt.else_body is not None:
            writer.line("} else {")
            writer.level += 1
            for child in stmt.else_body:
                _emit_stmt(writer, program, module, func, child)
            writer.level -= 1
        writer.line("}")
        return
    if isinstance(stmt, ExprStmt):
        if (
            isinstance(stmt.expr, Call)
            and isinstance(stmt.expr.callee, Name)
            and stmt.expr.callee.name == "print"
        ):
            _emit_print(writer, program, module, stmt.expr)
            return
        writer.line(f"{_emit_expr(program, module, stmt.expr)};")
        return
    raise AssertionError(type(stmt))


def _emit_print(writer: Writer, program: Program, module: str, call: Call) -> None:
    arg = call.args[0]
    rendered = _emit_expr(program, module, arg)
    if arg.ty == "string":
        writer.line(f'printf("%s\\n", {rendered});')
        return
    if arg.ty == "i32":
        writer.line(f'printf("%" PRId32 "\\n", {rendered});')
        return
    if arg.ty == "bool":
        writer.line(f'printf("%s\\n", ({rendered}) ? "true" : "false");')
        return
    raise AssertionError(arg.ty)


def _emit_expr(program: Program, module: str, expr: Expr) -> str:
    if isinstance(expr, IntLit):
        return _i32(expr.value)
    if isinstance(expr, BoolLit):
        return "true" if expr.value else "false"
    if isinstance(expr, StringLit):
        return _c_string(expr.value)
    if isinstance(expr, Name):
        return _var(expr.name)
    if isinstance(expr, Unary):
        if expr.op == "-" and isinstance(expr.expr, IntLit):
            return _i32(-expr.expr.value)
        inner = _emit_expr(program, module, expr.expr)
        return f"({expr.op}({inner}))"
    if isinstance(expr, Binary):
        left = _emit_expr(program, module, expr.left)
        right = _emit_expr(program, module, expr.right)
        return f"({left} {expr.op} {right})"
    if isinstance(expr, Call):
        args = ", ".join(_emit_expr(program, module, arg) for arg in expr.args)
        callee = expr.callee
        if isinstance(callee, Name):
            return f"{_func(program, module, callee.name)}({args})"
        if isinstance(callee, Select):
            return f"{_func(program, callee.module, callee.name)}({args})"
        raise AssertionError(type(callee))
    raise AssertionError(type(expr))


def _i32(value: int) -> str:
    if value == I32_MIN:
        return "(-2147483647 - 1)"
    return f"INT32_C({value})"


def _c_string(value: str) -> str:
    pieces = ['"']
    for char in value:
        if char == "\\":
            pieces.append("\\\\")
        elif char == '"':
            pieces.append('\\"')
        elif char == "\n":
            pieces.append("\\n")
        elif char == "\t":
            pieces.append("\\t")
        elif 32 <= ord(char) <= 126:
            pieces.append(char)
        else:
            pieces.append(f'\\x{ord(char):02x}" "')
    pieces.append('"')
    return "".join(pieces)


def _var(name: str) -> str:
    return f"v_{name}"


def _func(program: Program, module: str, name: str) -> str:
    if module == program.entry and name == "main":
        return "main"
    return f"lm_{module}_{name}"
