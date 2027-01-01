"""Lower a checked program to C."""

from __future__ import annotations

from lemma.ast import (
    Assign,
    Binary,
    BoolLit,
    Call,
    Expr,
    ExprStmt,
    Escape,
    FieldAccess,
    Fold,
    Forever,
    Func,
    If,
    Index,
    IntLit,
    Let,
    Name,
    NoneLit,
    Program,
    Range,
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
    cyclic_functions,
    is_enum_type,
    is_option_type,
    is_slice_type,
    is_struct_type,
    option_elem,
    parse_named_type,
    slice_elem,
)

C_PRIMITIVE = {
    "i32": "int32_t",
    "bool": "bool",
    "string": "const char *",
}

I32_MIN = -2147483648
_OVERFLOW_LABEL = 0


def _next_overflow_label() -> str:
    global _OVERFLOW_LABEL
    _OVERFLOW_LABEL += 1
    return f"lm_ok_{_OVERFLOW_LABEL}"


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


def emit_c(program: Program, entry_name: str | None = None) -> str:
    global _OVERFLOW_LABEL
    _OVERFLOW_LABEL = 0
    writer = Writer()
    writer.line("#include <stdbool.h>")
    writer.line("#include <stdint.h>")
    writer.line("#include <inttypes.h>")
    writer.line("#include <stdio.h>")
    writer.line("#include <stdlib.h>")
    writer.line()
    writer.line("static void lm_trap(const char *msg) {")
    writer.level += 1
    writer.line('fprintf(stderr, "panic: %s\\n", msg);')
    writer.line("abort();")
    writer.level -= 1
    writer.line("}")
    writer.line()
    writer.line("static __attribute__((used, noinline)) void lm_trap_overflow(void) {")
    writer.level += 1
    writer.line('lm_trap("integer overflow");')
    writer.level -= 1
    writer.line("}")
    writer.line()

    order = _order(program)
    slice_types = _collect_slice_types(program, order)
    option_types = _collect_option_types(program, order)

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

    for ot in option_types:
        _emit_option_def(writer, ot)

    # 5. Prototypes
    for name in order:
        for func in program.modules[name].source.funcs:
            writer.line(f"{_prototype(program, name, func, entry_name)};")
    writer.line()

    # 6. Function definitions
    for name in order:
        for func in program.modules[name].source.funcs:
            _emit_function(writer, program, name, func, entry_name)
            writer.line()

    return writer.text()


def _emit_slice_def(writer: Writer, slice_ty: str) -> None:
    elem = slice_elem(slice_ty)
    c_elem = _c_type(elem)
    sname = _slice_c_name(slice_ty)
    iname = _slice_idx_name(slice_ty)
    writer.line("typedef struct {")
    writer.level += 1
    writer.line(f"{_slice_elem_storage(elem)} *data;")
    writer.line("int32_t len;")
    writer.level -= 1
    writer.line(f"}} {sname};")
    writer.line()
    writer.line(f"static {c_elem} {iname}({sname} s, int32_t i) {{")
    writer.level += 1
    writer.line("if (i < 0 || i >= s.len) {")
    writer.level += 1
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
        stack = [expr]
        while stack:
            node = stack.pop()
            add(node.ty)
            if isinstance(node, Unary):
                stack.append(node.expr)
            elif isinstance(node, Binary):
                stack.append(node.right)
                stack.append(node.left)
            elif isinstance(node, Call):
                stack.extend(reversed(node.args))
            elif isinstance(node, FieldAccess):
                stack.append(node.target)
            elif isinstance(node, StructLit):
                stack.extend(value for _fname, value, _span in reversed(node.fields))
            elif isinstance(node, SliceLit):
                stack.extend(reversed(node.elements))
            elif isinstance(node, Index):
                stack.append(node.index)
                stack.append(node.target)
            elif isinstance(node, Range):
                stack.append(node.end)
                stack.append(node.start)
            elif isinstance(node, Fold):
                stack.append(node.body)
                stack.append(node.domain)

    def walk_stmts(stmts: list[Stmt]) -> None:
        stack: list[Stmt] = list(reversed(stmts))
        while stack:
            stmt = stack.pop()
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
                if stmt.else_body is not None:
                    stack.extend(reversed(stmt.else_body))
                stack.extend(reversed(stmt.then_body))
            elif isinstance(stmt, While):
                walk_expr(stmt.cond)
                stack.extend(reversed(stmt.body))
            elif isinstance(stmt, (Forever, Escape)):
                stack.extend(reversed(stmt.body))
            elif isinstance(stmt, ExprStmt):
                walk_expr(stmt.expr)
            else:
                raise AssertionError(type(stmt))

    for name in order:
        mod = program.modules[name].source
        for struct_decl in mod.structs:
            for field in struct_decl.fields:
                add(_resolve_typeref(program, name, field.type))
        for func in mod.funcs:
            for param in func.params:
                add(_resolve_typeref(program, name, param.type))
            add(_resolve_typeref(program, name, func.ret))
            if func.decreases is not None:
                walk_expr(func.decreases)
            walk_stmts(func.body or [])
    return seen


def _collect_option_types(program: Program, order: list[str]) -> list[str]:
    seen: list[str] = []

    def add(ty: str | None) -> None:
        if ty is not None and is_option_type(ty) and ty not in seen:
            seen.append(ty)

    def walk_expr(expr: Expr) -> None:
        stack = [expr]
        while stack:
            node = stack.pop()
            add(node.ty)
            if isinstance(node, Unary):
                stack.append(node.expr)
            elif isinstance(node, Binary):
                stack.append(node.right)
                stack.append(node.left)
            elif isinstance(node, Call):
                stack.extend(reversed(node.args))
            elif isinstance(node, FieldAccess):
                stack.append(node.target)
            elif isinstance(node, StructLit):
                stack.extend(value for _fname, value, _span in reversed(node.fields))
            elif isinstance(node, SliceLit):
                stack.extend(reversed(node.elements))
            elif isinstance(node, Index):
                stack.append(node.index)
                stack.append(node.target)
            elif isinstance(node, Range):
                stack.append(node.end)
                stack.append(node.start)
            elif isinstance(node, Fold):
                stack.append(node.body)
                stack.append(node.domain)

    def walk_stmts(stmts: list[Stmt]) -> None:
        stack: list[Stmt] = list(reversed(stmts))
        while stack:
            stmt = stack.pop()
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
                if stmt.else_body is not None:
                    stack.extend(reversed(stmt.else_body))
                stack.extend(reversed(stmt.then_body))
            elif isinstance(stmt, While):
                walk_expr(stmt.cond)
                stack.extend(reversed(stmt.body))
            elif isinstance(stmt, (Forever, Escape)):
                stack.extend(reversed(stmt.body))
            elif isinstance(stmt, ExprStmt):
                walk_expr(stmt.expr)

    for name in order:
        mod = program.modules[name].source
        for func in mod.funcs:
            for param in func.params:
                add(_resolve_typeref(program, name, param.type))
            add(_resolve_typeref(program, name, func.ret))
            walk_stmts(func.body or [])
    return seen


def _emit_option_def(writer: Writer, opt_ty: str) -> None:
    elem = option_elem(opt_ty)
    writer.line("typedef struct {")
    writer.level += 1
    writer.line("bool some;")
    writer.line(f"{_c_type(elem)} value;")
    writer.level -= 1
    writer.line(f"}} {_option_c_name(opt_ty)};")
    writer.line()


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
    if ref.is_option:
        return f"?{base}"
    return f"[]{base}" if ref.is_slice else base


def _zero_value(ty: str) -> str:
    if ty == "i32":
        return "INT32_C(0)"
    if ty == "bool":
        return "false"
    if ty == "string":
        return "NULL"
    if is_option_type(ty):
        return f"({_c_type(ty)}){{ false, {_zero_value(option_elem(ty))} }}"
    return "{0}"


def _c_type(ty: str) -> str:
    if ty in C_PRIMITIVE:
        return C_PRIMITIVE[ty]
    if is_option_type(ty):
        return _option_c_name(ty)
    if is_slice_type(ty):
        return _slice_c_name(ty)
    if is_struct_type(ty) or is_enum_type(ty):
        mod, name = parse_named_type(ty)
        return _type_ident(mod, name)
    raise AssertionError(ty)


def _mangle_type(ty: str) -> str:
    if ty in C_PRIMITIVE:
        return ty
    if is_option_type(ty):
        return f"opt_{_mangle_type(option_elem(ty))}"
    if is_slice_type(ty):
        return f"slice_{_mangle_type(slice_elem(ty))}"
    if is_struct_type(ty) or is_enum_type(ty):
        mod, name = parse_named_type(ty)
        return f"{c_ident(mod)}_{c_ident(name)}"
    raise AssertionError(ty)


def _slice_elem_storage(elem: str) -> str:
    # string is already `const char *`; a second `const` is a C error.
    if elem == "string":
        return "const char *"
    return f"const {_c_type(elem)}"


def _slice_c_name(slice_ty: str) -> str:
    return f"lm_slice_{_mangle_type(slice_elem(slice_ty))}"


def _slice_idx_name(slice_ty: str) -> str:
    return f"lm_idx_{_mangle_type(slice_elem(slice_ty))}"


def _option_c_name(opt_ty: str) -> str:
    return f"lm_opt_{_mangle_type(option_elem(opt_ty))}"


def c_ident(name: str) -> str:
    """Encode a Lemma name as a C identifier.

    ASCII letters and digits stay as written. Every other character, including
    `_`, becomes `_u{hex}_` with lowercase hex. That encoding is injective, so a
    plain ASCII name cannot collide with an encoded Unicode name.
    """
    parts: list[str] = []
    for char in name:
        if ("A" <= char <= "Z") or ("a" <= char <= "z") or ("0" <= char <= "9"):
            parts.append(char)
        else:
            parts.append(f"_u{ord(char):x}_")
    return "".join(parts)


def _type_ident(module: str, name: str) -> str:
    return f"lm_t_{c_ident(module)}_{c_ident(name)}"


def _enum_variant(module: str, enum_name: str, variant: str) -> str:
    return f"lm_e_{c_ident(module)}_{c_ident(enum_name)}_{c_ident(variant)}"


def _field(name: str) -> str:
    return f"f_{c_ident(name)}"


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


def _c_entry_name(entry_name: str | None) -> str:
    if entry_name is None:
        return "main"
    return entry_name


def _prototype(
    program: Program, module: str, func: Func, entry_name: str | None = None
) -> str:
    if module == program.entry and func.name == "main":
        if entry_name is None:
            return "int main(void)"
        return f"static int {_c_entry_name(entry_name)}(void)"
    params = ", ".join(
        f"{_c_type(_resolve_typeref(program, module, param.type))} {_var(param.name)}"
        for param in func.params
    )
    if not params:
        params = "void"
    ret_c = _c_type(_resolve_typeref(program, module, func.ret))
    return f"static {ret_c} {_func(program, module, func.name, entry_name)}({params})"


class _Emitter:
    def __init__(
        self,
        writer: Writer,
        program: Program,
        module: str,
        entry_name: str | None = None,
    ) -> None:
        self.writer = writer
        self.program = program
        self.module = module
        self.entry_name = entry_name
        self.temps = 0
        self.func: Func | None = None
        self.measure_name = ""
        self.cycles = cyclic_functions(program)

    def fresh(self, ty: str | None) -> str:
        if ty is None:
            raise AssertionError("unchecked expression")
        self.temps += 1
        name = f"t_{self.temps}"
        self.writer.line(f"{_c_type(ty)} {name};")
        return name

    def emit_expr(self, expr: Expr) -> str:
        values: list[str] = []
        stack: list[tuple[object, ...]] = [("enter", expr)]
        while stack:
            item = stack.pop()
            kind = item[0]
            if kind == "enter":
                node = item[1]
                if not isinstance(
                    node,
                    (
                        IntLit,
                        BoolLit,
                        StringLit,
                        Name,
                        Unary,
                        Binary,
                        Call,
                        FieldAccess,
                        StructLit,
                        SliceLit,
                        Index,
                        Fold,
                        NoneLit,
                    ),
                ):
                    raise AssertionError(type(node))
                if isinstance(node, Fold):
                    values.append(self.emit_fold(node))
                    continue
                if isinstance(node, NoneLit):
                    if node.ty is None:
                        raise AssertionError("unchecked none")
                    values.append(
                        f"({_c_type(node.ty)}){{ false, {_zero_value(option_elem(node.ty))} }}"
                    )
                    continue
                leaf = _emit_leaf(node)
                if leaf is not None:
                    values.append(leaf)
                    continue
                if isinstance(node, Binary) and node.op in {"&&", "||", "=>"}:
                    stack.append(("sc_left", node))
                    stack.append(("enter", node.left))
                    continue
                stack.append(("combine", node))
                for child in reversed(_emit_children(node)):
                    stack.append(("enter", child))
                continue
            if kind == "sc_left":
                node = item[1]
                if not isinstance(node, Binary):
                    raise AssertionError(type(node))
                left_val = values.pop()
                result = self.fresh("bool")
                self.writer.line(f"{result} = {left_val};")
                if node.op == "&&":
                    self.writer.line(f"if ({result}) {{")
                elif node.op == "||":
                    self.writer.line(f"if (!{result}) {{")
                else:
                    self.writer.line(f"if (!{result}) {{")
                    self.writer.level += 1
                    self.writer.line(f"{result} = true;")
                    self.writer.level -= 1
                    self.writer.line("} else {")
                self.writer.level += 1
                stack.append(("sc_right", node, result))
                stack.append(("enter", node.right))
                continue
            if kind == "sc_right":
                node = item[1]
                result = item[2]
                if not isinstance(node, Binary) or not isinstance(result, str):
                    raise AssertionError("short-circuit emit")
                right_val = values.pop()
                if node.op == "=>":
                    self.writer.line(f"{result} = {right_val};")
                    self.writer.level -= 1
                    self.writer.line("}")
                else:
                    self.writer.line(f"{result} = {right_val};")
                    self.writer.level -= 1
                    self.writer.line("} else {")
                    self.writer.level += 1
                    fallback = "false" if node.op == "&&" else "true"
                    self.writer.line(f"{result} = {fallback};")
                    self.writer.level -= 1
                    self.writer.line("}")
                values.append(result)
                continue
            if kind == "combine":
                node = item[1]
                if not isinstance(
                    node,
                    (Unary, Binary, Call, FieldAccess, StructLit, SliceLit, Index),
                ):
                    raise AssertionError(type(node))
                children = _emit_children(node)
                rendered = [values.pop() for _ in children]
                rendered.reverse()
                if isinstance(node, Call):
                    self.emit_call_measure(node, rendered)
                    if isinstance(node.callee, Name) and node.callee.name == "get":
                        self.writer.line(
                            f"if (!({rendered[0]}).some) {{ lm_trap(\"get of none\"); }}"
                        )
                temp = self.fresh(node.ty)
                check = _overflow_check(node, rendered, temp)
                if check is not None:
                    for line in check:
                        self.writer.line(line)
                else:
                    combined = _combine_expr(
                        self.program, self.module, node, rendered, self.entry_name
                    )
                    self.writer.line(f"{temp} = {combined};")
                values.append(temp)
                continue
            raise AssertionError(kind)
        if len(values) != 1:
            raise AssertionError("expression emit")
        return values[0]

    def emit_fold(self, node: Fold) -> str:
        if node.ty is None or node.elem_ty is None:
            raise AssertionError("unchecked fold")
        result = self.fresh(node.ty)
        writer = self.writer
        writer.line("{")
        writer.level += 1
        if isinstance(node.domain, Range):
            start = self.emit_expr(node.domain.start)
            end = self.emit_expr(node.domain.end)
            lo = self.fresh("i32")
            hi = self.fresh("i32")
            writer.line(f"{lo} = {start};")
            writer.line(f"{hi} = {end};")
            writer.line(f"{_c_type(node.elem_ty)} {_var(node.name)} = {lo};")
            length_test = f"{_var(node.name)} < {hi}"
            step = _overflow_step(_var(node.name), "INT32_C(1)")
            empty = f"{hi} <= {lo}"
        else:
            idx = self.fresh("i32")
            writer.line(f"{idx} = INT32_C(0);")
            domain = self.emit_expr(node.domain)
            writer.line(f"{_c_type(node.elem_ty)} {_var(node.name)};")
            length_test = f"{idx} < ({domain}).len"
            step = _overflow_step(idx, "INT32_C(1)")
            empty = f"({domain}).len == INT32_C(0)"
            bind = f"{_var(node.name)} = lm_idx_{_mangle_type(node.elem_ty)}({domain}, {idx});"
        if node.op == "sum":
            writer.line(f"{result} = INT32_C(0);")
        elif node.op == "prod":
            writer.line(f"{result} = INT32_C(1);")
        elif node.op == "forall":
            writer.line(f"{result} = true;")
        elif node.op == "exists":
            writer.line(f"{result} = false;")
        elif node.op in {"max", "min"}:
            writer.line(f"if ({empty}) {{ lm_trap(\"empty max or min\"); }}")
            writer.line(f"{result} = INT32_C(0);")
            started = self.fresh("bool")
            writer.line(f"{started} = false;")
        elif node.op == "first":
            writer.line(
                f"{result} = ({_c_type(node.ty)}){{ false, {_zero_value(option_elem(node.ty))} }};"
            )
        writer.line(f"for (; {length_test}; ) {{")
        writer.level += 1
        if not isinstance(node.domain, Range):
            writer.line(bind)
        body = self.emit_expr(node.body)
        if node.op == "sum":
            for line in _overflow_inplace("+", result, body):
                writer.line(line)
        elif node.op == "prod":
            for line in _overflow_inplace("*", result, body):
                writer.line(line)
        elif node.op == "forall":
            writer.line(f"if (!({body})) {{ {result} = false; }}")
        elif node.op == "exists":
            writer.line(f"if ({body}) {{ {result} = true; }}")
        elif node.op == "max":
            writer.line(f"if (!{started}) {{ {result} = {body}; {started} = true; }}")
            writer.line(f"else if ({body} > {result}) {{ {result} = {body}; }}")
        elif node.op == "min":
            writer.line(f"if (!{started}) {{ {result} = {body}; {started} = true; }}")
            writer.line(f"else if ({body} < {result}) {{ {result} = {body}; }}")
        elif node.op == "first":
            found = _var(node.name) if isinstance(node.domain, Range) else _var(node.name)
            writer.line(
                f"if ({body}) {{ {result} = ({_c_type(node.ty)}){{ true, {found} }}; break; }}"
            )
        for line in step:
            writer.line(line)
        writer.level -= 1
        writer.line("}")
        writer.level -= 1
        writer.line("}")
        return result

    def emit_call_measure(self, node: Call, rendered: list[str]) -> None:
        callee = node.callee
        target: Func | None = None
        if isinstance(callee, Name):
            for func in self.program.modules[self.module].source.funcs:
                if func.name == callee.name:
                    target = func
                    break
        elif isinstance(callee, Select):
            pair = self.program.modules.get(callee.module)
            if pair is not None:
                for func in pair.source.funcs:
                    if func.name == callee.name:
                        target = func
                        break
        if target is None or target.decreases is None:
            return
        measure = _subst_params(target.decreases, target, rendered)
        self.writer.line(f"if (({measure}) < INT32_C(0)) {{ lm_trap(\"decreases measure is negative\"); }}")
        callee_key: tuple[str, str] | None = None
        if isinstance(callee, Name):
            callee_key = (self.module, callee.name)
        elif isinstance(callee, Select):
            callee_key = (callee.module, callee.name)
        caller = (self.module, self.func.name) if self.func is not None else None
        same_cycle = (
            caller is not None
            and callee_key is not None
            and caller in self.cycles
            and callee_key in self.cycles
            and self.cycles[caller] == self.cycles[callee_key]
        )
        if same_cycle and self.measure_name:
            self.writer.line(
                f"if (({measure}) >= {self.measure_name}) {{ lm_trap(\"decreases measure did not fall\"); }}"
            )


def _subst_params(expr: Expr, func: Func, rendered: list[str]) -> str:
    names = {param.name: rendered[i] for i, param in enumerate(func.params) if i < len(rendered)}

    def walk(node: Expr) -> str:
        if isinstance(node, IntLit):
            return _i32(node.value)
        if isinstance(node, Name):
            return names.get(node.name, _var(node.name))
        if isinstance(node, Unary) and node.op == "-" and isinstance(node.expr, IntLit):
            return _i32(-node.expr.value)
        if isinstance(node, Unary):
            return f"({node.op}({walk(node.expr)}))"
        if isinstance(node, Binary):
            return f"({walk(node.left)} {node.op} {walk(node.right)})"
        raise AssertionError("decreases measure must be an integer expression")

    return walk(expr)


def _emit_leaf(expr: Expr) -> str | None:
    if isinstance(expr, IntLit):
        return _i32(expr.value)
    if isinstance(expr, BoolLit):
        return "true" if expr.value else "false"
    if isinstance(expr, StringLit):
        return _c_string(expr.value)
    if isinstance(expr, Name):
        return _var(expr.name)
    if isinstance(expr, Unary) and expr.op == "-" and isinstance(expr.expr, IntLit):
        return _i32(-expr.expr.value)
    if isinstance(expr, FieldAccess) and expr.enum_variant is not None:
        emod, ename, variant = expr.enum_variant
        return _enum_variant(emod, ename, variant)
    if isinstance(expr, FieldAccess):
        target = _emit_leaf(expr.target)
        if target is not None:
            return f"({target}).{_field(expr.field)}"
    if isinstance(expr, SliceLit) and not expr.elements:
        if expr.ty is None:
            raise AssertionError("unchecked slice literal")
        return f"({_slice_c_name(expr.ty)}){{ NULL, INT32_C(0) }}"
    return None


def _emit_children(expr: Expr) -> list[Expr]:
    if isinstance(expr, Unary):
        return [expr.expr]
    if isinstance(expr, Binary):
        return [expr.left, expr.right]
    if isinstance(expr, Call):
        return list(expr.args)
    if isinstance(expr, FieldAccess):
        return [expr.target]
    if isinstance(expr, StructLit):
        return [value for _fname, value, _span in expr.fields]
    if isinstance(expr, SliceLit):
        return list(expr.elements)
    if isinstance(expr, Index):
        return [expr.target, expr.index]
    return []


def _overflow_check(expr: Expr, rendered: list[str], dest: str) -> list[str] | None:
    if isinstance(expr, Unary) and expr.op == "-":
        return _overflow_lines("neg", rendered[0], None, dest)
    if isinstance(expr, Binary) and expr.op in {"+", "-", "*"}:
        return _overflow_lines(expr.op, rendered[0], rendered[1], dest)
    return None


def _overflow_step(dest: str, right: str) -> list[str]:
    return _overflow_inplace("+", dest, right)


def _overflow_inplace(op: str, dest: str, right: str) -> list[str]:
    return _overflow_lines(op, dest, right, dest, assign_left=False)


def _overflow_lines(
    op: str,
    left: str,
    right: str | None,
    dest: str,
    assign_left: bool = True,
) -> list[str]:
    if op == "neg":
        builtin = f"__builtin_sub_overflow(INT32_C(0), {left}, &{dest})"
        insn = "negl %[lm_dst]"
        asm_inputs = " :"
    else:
        if right is None:
            raise AssertionError("overflow right operand")
        builtin_name = {
            "+": "__builtin_add_overflow",
            "-": "__builtin_sub_overflow",
            "*": "__builtin_mul_overflow",
        }[op]
        insn = {"+": "addl", "-": "subl", "*": "imull"}[op]
        builtin = f"{builtin_name}({left}, {right}, &{dest})"
        insn = f"{insn} %[lm_rhs], %[lm_dst]"
        asm_inputs = f' : [lm_rhs] "g" ({right})'
    lines = [
        "#if defined(__OPTIMIZE__) || !defined(__x86_64__)",
        f'if ({builtin}) {{ lm_trap("integer overflow"); }}',
        "#else",
    ]
    if assign_left:
        lines.append(f"{dest} = ({left});")
    label = _next_overflow_label()
    lines.append(
        '__asm__ volatile goto ("'
        + insn
        + '\\n\\t" "jno %l['
        + label
        + ']" : [lm_dst] "+r" ('
        + dest
        + ")"
        + asm_inputs
        + ' : "cc" : '
        + label
        + ");"
    )
    lines.append("lm_trap_overflow();")
    lines.append(f"{label}:;")
    lines.append("#endif")
    return lines


def _combine_expr(
    program: Program,
    module: str,
    expr: Expr,
    rendered: list[str],
    entry_name: str | None = None,
) -> str:
    if isinstance(expr, Unary):
        return f"({expr.op}({rendered[0]}))"
    if isinstance(expr, Binary):
        left, right = rendered
        if expr.op == "<=>":
            return f"(({left}) == ({right}))"
        return f"({left} {expr.op} {right})"
    if isinstance(expr, Call):
        callee = expr.callee
        if isinstance(callee, Name) and callee.name == "len":
            return f"({rendered[0]}).len"
        if isinstance(callee, Name) and callee.name == "some":
            if expr.ty is None:
                raise AssertionError("unchecked some")
            return f"({_c_type(expr.ty)}){{ true, {rendered[0]} }}"
        if isinstance(callee, Name) and callee.name == "is_some":
            return f"({rendered[0]}).some"
        if isinstance(callee, Name) and callee.name == "get":
            return f"({rendered[0]}).value"
        args = ", ".join(rendered)
        if isinstance(callee, Name):
            return f"{_func(program, module, callee.name, entry_name)}({args})"
        if isinstance(callee, Select):
            return f"{_func(program, callee.module, callee.name, entry_name)}({args})"
        raise AssertionError(type(callee))
    if isinstance(expr, FieldAccess):
        return f"({rendered[0]}).{_field(expr.field)}"
    if isinstance(expr, StructLit):
        if expr.ty is None:
            raise AssertionError("unchecked struct literal")
        smod, sname = parse_named_type(expr.ty)
        inits = ", ".join(
            f".{_field(fname)} = {value}"
            for (fname, _val, _span), value in zip(expr.fields, rendered)
        )
        return f"({_type_ident(smod, sname)}){{ {inits} }}"
    if isinstance(expr, SliceLit):
        if expr.ty is None:
            raise AssertionError("unchecked slice literal")
        sname = _slice_c_name(expr.ty)
        elems = ", ".join(rendered)
        return (
            f"({sname}){{ ({_slice_elem_storage(slice_elem(expr.ty))}[]){{ {elems} }}, "
            f"INT32_C({len(expr.elements)}) }}"
        )
    if isinstance(expr, Index):
        if expr.target.ty is None:
            raise AssertionError("unchecked index")
        iname = _slice_idx_name(expr.target.ty)
        return f"{iname}({rendered[0]}, {rendered[1]})"
    raise AssertionError(type(expr))


def _emit_function(
    writer: Writer,
    program: Program,
    module: str,
    func: Func,
    entry_name: str | None = None,
) -> None:
    writer.line(_prototype(program, module, func, entry_name) + " {")
    writer.level += 1
    emitter = _Emitter(writer, program, module, entry_name)
    emitter.func = func
    if func.decreases is not None:
        emitter.measure_name = "lm_measure"
        writer.line(f"int32_t {emitter.measure_name} = {emitter.emit_expr(func.decreases)};")
        writer.line(f"if ({emitter.measure_name} < INT32_C(0)) {{ lm_trap(\"decreases measure is negative\"); }}")
    for stmt in func.body or []:
        _emit_stmt(emitter, func, stmt)
    writer.level -= 1
    writer.line("}")


def _emit_stmt(emitter: _Emitter, func: Func, stmt: Stmt) -> None:
    writer = emitter.writer
    program = emitter.program
    module = emitter.module
    if isinstance(stmt, Let):
        if stmt.ty is None:
            raise AssertionError("unchecked let")
        rendered = _c_type(stmt.ty)
        name = _var(stmt.name)
        if stmt.init is None:
            writer.line(f"{rendered} {name};")
        else:
            writer.line(f"{rendered} {name} = {emitter.emit_expr(stmt.init)};")
        return
    if isinstance(stmt, Assign):
        writer.line(f"{_var(stmt.name)} = {emitter.emit_expr(stmt.expr)};")
        return
    if isinstance(stmt, Return):
        expr = emitter.emit_expr(stmt.expr)
        if module == program.entry and func.name == "main":
            writer.line(f"return (int)({expr});")
            return
        ret_c = _c_type(_resolve_typeref(program, module, func.ret))
        writer.line(f"return ({ret_c})({expr});")
        return
    if isinstance(stmt, If):
        writer.line(f"if ({emitter.emit_expr(stmt.cond)}) {{")
        writer.level += 1
        for child in stmt.then_body:
            _emit_stmt(emitter, func, child)
        writer.level -= 1
        if stmt.else_body is not None:
            writer.line("} else {")
            writer.level += 1
            for child in stmt.else_body:
                _emit_stmt(emitter, func, child)
            writer.level -= 1
        writer.line("}")
        return
    if isinstance(stmt, Forever):
        writer.line("while (true) {")
        writer.level += 1
        for child in stmt.body:
            _emit_stmt(emitter, func, child)
        writer.level -= 1
        writer.line("}")
        return
    if isinstance(stmt, Escape):
        writer.line(f"/* escape: {stmt.reason} */")
        for child in stmt.body:
            _emit_stmt(emitter, func, child)
        return
    if isinstance(stmt, While):
        writer.line("while (true) {")
        writer.level += 1
        writer.line(f"if (!({emitter.emit_expr(stmt.cond)})) {{")
        writer.level += 1
        writer.line("break;")
        writer.level -= 1
        writer.line("}")
        for child in stmt.body:
            _emit_stmt(emitter, func, child)
        writer.level -= 1
        writer.line("}")
        return
    if isinstance(stmt, ExprStmt):
        if (
            isinstance(stmt.expr, Call)
            and isinstance(stmt.expr.callee, Name)
            and stmt.expr.callee.name == "print"
        ):
            _emit_print(emitter, stmt.expr)
            return
        writer.line(f"{emitter.emit_expr(stmt.expr)};")
        return
    raise AssertionError(type(stmt))


def _emit_print(emitter: _Emitter, call: Call) -> None:
    arg = call.args[0]
    rendered = emitter.emit_expr(arg)
    if arg.ty == "string":
        emitter.writer.line(f'printf("%s\\n", {rendered});')
        return
    if arg.ty == "i32":
        emitter.writer.line(f'printf("%" PRId32 "\\n", {rendered});')
        return
    if arg.ty == "bool":
        emitter.writer.line(f'printf("%s\\n", ({rendered}) ? "true" : "false");')
        return
    raise AssertionError(arg.ty)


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
    return f"v_{c_ident(name)}"


def _func(
    program: Program, module: str, name: str, entry_name: str | None = None
) -> str:
    if module == program.entry and name == "main":
        return _c_entry_name(entry_name)
    return f"lm_{c_ident(module)}_{c_ident(name)}"
