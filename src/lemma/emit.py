"""Lower a checked program to C."""

from __future__ import annotations

from lemma.ast import (
    Assign,
    Binary,
    BoolLit,
    Call,
    Expr,
    ExprStmt,
    FieldAccess,
    Func,
    If,
    Index,
    IntLit,
    Let,
    Name,
    Program,
    Return,
    Select,
    SliceLit,
    Stmt,
    StringLit,
    StructLit,
    TypeRef,
    Unary,
    While,
)
from lemma.check import (
    is_enum_type,
    is_slice_type,
    is_struct_type,
    parse_named_type,
    slice_elem,
)

C_PRIMITIVE = {
    "i32": "int32_t",
    "bool": "bool",
    "string": "const char *",
}

I32_MIN = -2147483648


class Writer:
    def __init__(self, freestanding: bool = False) -> None:
        self.lines: list[str] = []
        self.level = 0
        self.freestanding = freestanding

    def line(self, text: str = "") -> None:
        if text:
            self.lines.append("    " * self.level + text)
        else:
            self.lines.append("")

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


def emit_c(program: Program, freestanding: bool = False) -> str:
    writer = Writer(freestanding)
    if freestanding:
        writer.line("typedef int int32_t;")
        writer.line("typedef _Bool bool;")
        writer.line("enum { false = 0, true = 1 };")
        writer.line("#define NULL ((void *)0)")
        writer.line("#define INT32_C(c) c")
        writer.line()
        writer.line("static void lm_exit(int32_t code) {")
        writer.level += 1
        writer.line("__asm__ volatile(")
        writer.level += 1
        writer.line('"syscall"')
        writer.line(":")
        writer.line(': "a"(60), "D"((long)code)')
        writer.line(': "rcx", "r11", "memory");')
        writer.level -= 1
        writer.line("__builtin_unreachable();")
        writer.level -= 1
        writer.line("}")
        writer.line()
    else:
        writer.line("#include <stdbool.h>")
        writer.line("#include <stdint.h>")
        writer.line("#include <inttypes.h>")
        writer.line("#include <stdio.h>")
        writer.line("#include <stdlib.h>")
        writer.line()

    order = _order(program)
    slice_types = _collect_slice_types(program, order)

    # 1. Enums
    for name in order:
        for enum_decl in program.modules[name].source.enums:
            writer.line("typedef enum {")
            writer.level += 1
            for idx, variant in enumerate(enum_decl.variants):
                comma = "," if idx + 1 < len(enum_decl.variants) else ""
                writer.line(f"{_enum_variant(name, enum_decl.name, variant.name)}{comma}")
            writer.level -= 1
            writer.line(f"}} {_type_ident(name, enum_decl.name)};")
            writer.line()

    # 2. Slice typedefs for primitives & enums (may appear inside struct fields)
    non_struct_slices = [t for t in slice_types if not is_struct_type(slice_elem(t))]
    for st in non_struct_slices:
        _emit_slice_def(writer, st)

    # 3. Structs
    for name in order:
        for struct_decl in program.modules[name].source.structs:
            writer.line("typedef struct {")
            writer.level += 1
            for field in struct_decl.fields:
                ty = _resolve_typeref(program, name, field.type)
                writer.line(f"{_c_type(ty)} {_field(field.name)};")
            writer.level -= 1
            writer.line(f"}} {_type_ident(name, struct_decl.name)};")
            writer.line()

    # 4. Slice typedefs for structs
    struct_slices = [t for t in slice_types if is_struct_type(slice_elem(t))]
    for st in struct_slices:
        _emit_slice_def(writer, st)

    # 5. Prototypes
    for name in order:
        for func in program.modules[name].source.funcs:
            writer.line(f"{_prototype(writer, program, name, func)};")
    writer.line()

    # 6. Function definitions
    for name in order:
        for func in program.modules[name].source.funcs:
            _emit_function(writer, program, name, func)
            writer.line()

    if freestanding:
        writer.line("void _start(void) {")
        writer.level += 1
        writer.line("lm_exit(lm_entry());")
        writer.level -= 1
        writer.line("}")
        writer.line()

    return writer.text()


def _emit_slice_def(writer: Writer, slice_ty: str) -> None:
    elem = slice_elem(slice_ty)
    c_elem = _c_type(elem)
    sname = _slice_c_name(slice_ty)
    iname = _slice_idx_name(slice_ty)
    writer.line("typedef struct {")
    writer.level += 1
    writer.line(f"const {c_elem} *data;")
    writer.line("int32_t len;")
    writer.level -= 1
    writer.line(f"}} {sname};")
    writer.line()
    writer.line(f"static {c_elem} {iname}({sname} s, int32_t i) {{")
    writer.level += 1
    writer.line("if (i < 0 || i >= s.len) {")
    writer.level += 1
    if writer.freestanding:
        writer.line("lm_exit(1);")
    else:
        writer.line(
            'fprintf(stderr, "panic: slice index %" PRId32 '
            '" out of bounds (len %" PRId32 ")\\n", i, s.len);'
        )
        writer.line("abort();")
    writer.level -= 1
    writer.line("}")
    writer.line("return s.data[i];")
    writer.level -= 1
    writer.line("}")
    writer.line()


def _collect_slice_types(program: Program, order: list[str]) -> list[str]:
    seen: list[str] = []

    def add(ty: str | None) -> None:
        if ty is not None and is_slice_type(ty) and ty not in seen:
            seen.append(ty)

    def walk_expr(expr: Expr) -> None:
        add(expr.ty)
        if isinstance(expr, Unary):
            walk_expr(expr.expr)
        elif isinstance(expr, Binary):
            walk_expr(expr.left)
            walk_expr(expr.right)
        elif isinstance(expr, Call):
            for arg in expr.args:
                walk_expr(arg)
        elif isinstance(expr, FieldAccess):
            walk_expr(expr.target)
        elif isinstance(expr, StructLit):
            for _fname, val, _span in expr.fields:
                walk_expr(val)
        elif isinstance(expr, SliceLit):
            for elem in expr.elements:
                walk_expr(elem)
        elif isinstance(expr, Index):
            walk_expr(expr.target)
            walk_expr(expr.index)

    def walk_stmts(stmts: list[Stmt]) -> None:
        for stmt in stmts:
            if isinstance(stmt, Let):
                add(stmt.ty)
                if stmt.init is not None:
                    walk_expr(stmt.init)
            elif isinstance(stmt, Assign):
                walk_expr(stmt.expr)
            elif isinstance(stmt, Return):
                walk_expr(stmt.expr)
            elif isinstance(stmt, If):
                walk_expr(stmt.cond)
                walk_stmts(stmt.then_body)
                if stmt.else_body is not None:
                    walk_stmts(stmt.else_body)
            elif isinstance(stmt, While):
                walk_expr(stmt.cond)
                walk_stmts(stmt.body)
            elif isinstance(stmt, ExprStmt):
                walk_expr(stmt.expr)

    for name in order:
        mod = program.modules[name].source
        for struct_decl in mod.structs:
            for field in struct_decl.fields:
                add(_resolve_typeref(program, name, field.type))
        for func in mod.funcs:
            for param in func.params:
                add(_resolve_typeref(program, name, param.type))
            add(_resolve_typeref(program, name, func.ret))
            walk_stmts(func.body or [])
    return seen


def _resolve_typeref(program: Program, current_mod: str, ref: TypeRef) -> str:
    target_mod = ref.module if ref.module is not None else current_mod
    if ref.module is None and ref.name in C_PRIMITIVE:
        base = ref.name
    else:
        mod = program.modules[target_mod].source
        struct_names = {s.name for s in mod.structs}
        if ref.name in struct_names:
            base = f"struct:{target_mod}:{ref.name}"
        else:
            base = f"enum:{target_mod}:{ref.name}"
    return f"[]{base}" if ref.is_slice else base


def _c_type(ty: str) -> str:
    if ty in C_PRIMITIVE:
        return C_PRIMITIVE[ty]
    if is_slice_type(ty):
        return _slice_c_name(ty)
    if is_struct_type(ty) or is_enum_type(ty):
        mod, name = parse_named_type(ty)
        return _type_ident(mod, name)
    raise AssertionError(ty)


def _mangle_type(ty: str) -> str:
    if ty in C_PRIMITIVE:
        return ty
    if is_slice_type(ty):
        return f"slice_{_mangle_type(slice_elem(ty))}"
    if is_struct_type(ty) or is_enum_type(ty):
        mod, name = parse_named_type(ty)
        return f"{mod}_{name}"
    raise AssertionError(ty)


def _slice_c_name(slice_ty: str) -> str:
    return f"lm_slice_{_mangle_type(slice_elem(slice_ty))}"


def _slice_idx_name(slice_ty: str) -> str:
    return f"lm_idx_{_mangle_type(slice_elem(slice_ty))}"


def _type_ident(module: str, name: str) -> str:
    return f"lm_t_{module}_{name}"


def _enum_variant(module: str, enum_name: str, variant: str) -> str:
    return f"lm_e_{module}_{enum_name}_{variant}"


def _field(name: str) -> str:
    return f"f_{name}"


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


def _prototype(writer: Writer, program: Program, module: str, func: Func) -> str:
    if module == program.entry and func.name == "main":
        if writer.freestanding:
            return "static int32_t lm_entry(void)"
        return "int main(void)"
    params = ", ".join(
        f"{_c_type(_resolve_typeref(program, module, param.type))} {_var(param.name)}"
        for param in func.params
    )
    if not params:
        params = "void"
    ret_c = _c_type(_resolve_typeref(program, module, func.ret))
    return f"static {ret_c} {_func(writer, program, module, func.name)}({params})"


def _emit_function(writer: Writer, program: Program, module: str, func: Func) -> None:
    writer.line(_prototype(writer, program, module, func) + " {")
    writer.level += 1
    for stmt in func.body or []:
        _emit_stmt(writer, program, module, func, stmt)
    writer.level -= 1
    writer.line("}")


def _emit_stmt(
    writer: Writer, program: Program, module: str, func: Func, stmt: Stmt
) -> None:
    if isinstance(stmt, Let):
        if stmt.ty is None:
            raise AssertionError("unchecked let")
        rendered = _c_type(stmt.ty)
        name = _var(stmt.name)
        if stmt.init is None:
            writer.line(f"{rendered} {name};")
        else:
            writer.line(
                f"{rendered} {name} = {_emit_expr(writer, program, module, stmt.init)};"
            )
        return
    if isinstance(stmt, Assign):
        writer.line(
            f"{_var(stmt.name)} = {_emit_expr(writer, program, module, stmt.expr)};"
        )
        return
    if isinstance(stmt, Return):
        expr = _emit_expr(writer, program, module, stmt.expr)
        if module == program.entry and func.name == "main":
            if writer.freestanding:
                writer.line(f"return (int32_t)({expr});")
            else:
                writer.line(f"return (int)({expr});")
            return
        ret_c = _c_type(_resolve_typeref(program, module, func.ret))
        writer.line(f"return ({ret_c})({expr});")
        return
    if isinstance(stmt, If):
        writer.line(f"if ({_emit_expr(writer, program, module, stmt.cond)}) {{")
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
    if isinstance(stmt, While):
        writer.line(f"while ({_emit_expr(writer, program, module, stmt.cond)}) {{")
        writer.level += 1
        for child in stmt.body:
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
        writer.line(f"{_emit_expr(writer, program, module, stmt.expr)};")
        return
    raise AssertionError(type(stmt))


def _emit_print(writer: Writer, program: Program, module: str, call: Call) -> None:
    arg = call.args[0]
    rendered = _emit_expr(writer, program, module, arg)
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


def _emit_expr(writer: Writer, program: Program, module: str, expr: Expr) -> str:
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
        inner = _emit_expr(writer, program, module, expr.expr)
        return f"({expr.op}({inner}))"
    if isinstance(expr, Binary):
        left = _emit_expr(writer, program, module, expr.left)
        right = _emit_expr(writer, program, module, expr.right)
        if expr.op == "=>":
            return f"((!({left})) || ({right}))"
        if expr.op == "<=>":
            return f"(({left}) == ({right}))"
        return f"({left} {expr.op} {right})"
    if isinstance(expr, Call):
        callee = expr.callee
        if isinstance(callee, Name) and callee.name == "len":
            arg = _emit_expr(writer, program, module, expr.args[0])
            return f"({arg}).len"
        args = ", ".join(_emit_expr(writer, program, module, arg) for arg in expr.args)
        if isinstance(callee, Name):
            return f"{_func(writer, program, module, callee.name)}({args})"
        if isinstance(callee, Select):
            return f"{_func(writer, program, callee.module, callee.name)}({args})"
        raise AssertionError(type(callee))
    if isinstance(expr, FieldAccess):
        if expr.enum_variant is not None:
            emod, ename, variant = expr.enum_variant
            return _enum_variant(emod, ename, variant)
        target = _emit_expr(writer, program, module, expr.target)
        return f"({target}).{_field(expr.field)}"
    if isinstance(expr, StructLit):
        if expr.ty is None:
            raise AssertionError("unchecked struct literal")
        smod, sname = parse_named_type(expr.ty)
        inits = ", ".join(
            f".{_field(fname)} = {_emit_expr(writer, program, module, val)}"
            for fname, val, _span in expr.fields
        )
        return f"({_type_ident(smod, sname)}){{ {inits} }}"
    if isinstance(expr, SliceLit):
        if expr.ty is None:
            raise AssertionError("unchecked slice literal")
        sname = _slice_c_name(expr.ty)
        c_elem = _c_type(slice_elem(expr.ty))
        if not expr.elements:
            return f"({sname}){{ NULL, INT32_C(0) }}"
        elems = ", ".join(
            _emit_expr(writer, program, module, elem) for elem in expr.elements
        )
        return (
            f"({sname}){{ (const {c_elem}[]){{ {elems} }}, "
            f"INT32_C({len(expr.elements)}) }}"
        )
    if isinstance(expr, Index):
        if expr.target.ty is None:
            raise AssertionError("unchecked index")
        iname = _slice_idx_name(expr.target.ty)
        target = _emit_expr(writer, program, module, expr.target)
        idx = _emit_expr(writer, program, module, expr.index)
        return f"{iname}({target}, {idx})"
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


def _func(writer: Writer, program: Program, module: str, name: str) -> str:
    if module == program.entry and name == "main":
        if writer.freestanding:
            return "lm_entry"
        return "main"
    return f"lm_{module}_{name}"
