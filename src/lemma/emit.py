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
import re

from lemma.emit_facts import FactLog

C_PRIMITIVE = {
    "i32": "int32_t",
    "bool": "bool",
    "string": "const char *",
}

I32_MIN = -2147483648
I32_MAX = 2147483647

_CONSTS: list[int] = []
_CONST_SEEN: set[int] = set()


def _reset_consts() -> None:
    _CONSTS.clear()
    _CONST_SEEN.clear()


def _const_name(value: int) -> str:
    if value < 0:
        return f"lm_c_m{-value}"
    return f"lm_c_{value}"


def _remember_const(value: int) -> None:
    if value in (0, 1) or value in _CONST_SEEN:
        return
    _CONST_SEEN.add(value)
    _CONSTS.append(value)


class Writer:
    def __init__(self, facts: FactLog | None = None) -> None:
        self.lines: list[str] = []
        self.level = 0
        self.facts = facts

    def line(self, text: str = "") -> None:
        if text:
            self.lines.append("    " * self.level + text)
        else:
            self.lines.append("")

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


class FactWriter(Writer):
    def line(self, text: str = "") -> None:
        Writer.line(self, text)
        if text and self.facts is not None:
            self.facts.note_line(max(self.level - 1, 0))


_ARITH_HELPERS = (
    "lm_add_i32",
    "lm_sub_i32",
    "lm_mul_i32",
    "lm_neg_i32",
    "lm_div_i32",
    "lm_mod_i32",
)


def _emit_constants(writer: Writer) -> None:
    if not _CONSTS:
        return
    if writer.facts is not None:
        writer.facts.section("constants")
    writer.line("enum {")
    writer.level += 1
    for index, value in enumerate(_CONSTS):
        comma = "," if index + 1 < len(_CONSTS) else ""
        if writer.facts is not None:
            writer.facts.symbol(_const_name(value))
            writer.facts.literal(value, named=True)
        if value == I32_MIN:
            writer.line(f"{_const_name(value)} = (-2147483647 - 1){comma}")
        else:
            writer.line(f"{_const_name(value)} = {value}{comma}")
    writer.level -= 1
    writer.line("};")
    writer.line()


def emit_c(
    program: Program, entry_name: str | None = None, facts: FactLog | None = None
) -> str:
    _reset_consts()
    types: Writer = FactWriter(facts) if facts is not None else Writer()
    funcs: Writer = FactWriter(facts) if facts is not None else Writer()
    order = _order(program)
    slice_types = _collect_slice_types(program, order)
    option_types = _collect_option_types(program, order)

    # 1. Enums
    for name in order:
        for enum_decl in program.modules[name].source.enums:
            if facts is not None:
                facts.section("types")
                facts.symbol(_type_ident(name, enum_decl.name))
            types.line("typedef enum {")
            types.level += 1
            for idx, variant in enumerate(enum_decl.variants):
                comma = "," if idx + 1 < len(enum_decl.variants) else ""
                variant_name = _enum_variant(name, enum_decl.name, variant.name)
                if facts is not None:
                    facts.symbol(variant_name)
                types.line(f"{variant_name}{comma}")
            types.level -= 1
            types.line(f"}} {_type_ident(name, enum_decl.name)};")
            types.line()

    # 2. Slice typedefs for primitives & enums (may appear inside struct fields)
    non_struct_slices = [t for t in slice_types if not is_struct_type(slice_elem(t))]
    for st in non_struct_slices:
        if facts is not None:
            facts.section("types")
        _emit_slice_typedef(types, st)

    # 3. Structs
    for name in order:
        for struct_decl in program.modules[name].source.structs:
            if facts is not None:
                facts.section("types")
                facts.symbol(_type_ident(name, struct_decl.name))
            types.line("typedef struct {")
            types.level += 1
            for field in struct_decl.fields:
                ty = _resolve_typeref(program, name, field.type)
                types.line(f"{_c_type(ty)} {_field(field.name)};")
            types.level -= 1
            types.line(f"}} {_type_ident(name, struct_decl.name)};")
            types.line()

    # 4. Slice typedefs for structs
    struct_slices = [t for t in slice_types if is_struct_type(slice_elem(t))]
    for st in struct_slices:
        if facts is not None:
            facts.section("types")
        _emit_slice_typedef(types, st)

    for ot in option_types:
        if facts is not None:
            facts.section("types")
            facts.symbol(_option_c_name(ot))
        _emit_option_def(types, ot)

    # 5. Prototypes
    for name in order:
        for func in program.modules[name].source.funcs:
            funcs.line(f"{_prototype(program, name, func, entry_name)};")
    funcs.line()

    # 6. Function definitions
    for name in order:
        for func in program.modules[name].source.funcs:
            emitted = _func(program, name, func.name, entry_name)
            if facts is not None:
                facts.section("main" if emitted == "main" else "functions")
            _emit_function(funcs, program, name, func, entry_name)
            funcs.line()

    types_text = types.text()
    funcs_text = funcs.text()
    used = tuple(
        name for name in _ARITH_HELPERS if f"{name}(" in types_text or f"{name}(" in funcs_text
    )
    helpers: Writer = FactWriter(facts) if facts is not None else Writer()
    if "lm_trap(" in types_text or "lm_trap(" in funcs_text or used:
        _emit_trap(helpers)
    _emit_arith_helpers(helpers, used)
    for st in slice_types:
        _emit_slice_def(helpers, st)

    writer: Writer = FactWriter(facts) if facts is not None else Writer()
    if facts is not None:
        facts.sections = []
        facts.section("includes")
    writer.line("#include <stdbool.h>")
    writer.line("#include <stdint.h>")
    writer.line("#include <inttypes.h>")
    writer.line("#include <stdio.h>")
    writer.line("#include <stdlib.h>")
    writer.line("#if defined(LM_TRAP_EXIT) && LM_TRAP_EXIT")
    writer.line("#include <unistd.h>")
    writer.line("#endif")
    writer.line()
    _emit_constants(writer)
    if facts is not None:
        ordered = ["includes"]
        if _CONSTS:
            ordered.append("constants")
        if types_text.strip():
            ordered.append("types")
        if helpers.text().strip():
            ordered.append("helpers")
        for name in order:
            for func in program.modules[name].source.funcs:
                emitted = _func(program, name, func.name, entry_name)
                ordered.append("main" if emitted == "main" else "functions")
        facts.sections = ordered
    funcs_text, frame_types = _split_long_functions(funcs_text, facts)
    if frame_types:
        types_text += frame_types
        if facts is not None and "types" not in facts.sections:
            # Frame layouts are types, and they sit with the other types.
            insert_at = 1
            if "constants" in facts.sections:
                insert_at = facts.sections.index("constants") + 1
            facts.sections.insert(insert_at, "types")
    parts = [writer.text()]
    for chunk in (types_text, helpers.text(), funcs_text):
        if chunk.strip():
            parts.append(chunk)
    return "".join(parts)


_DECL = re.compile(
    r"^(\s+)([A-Za-z_][\w ]*\*?)\s+([A-Za-z_]\w*)(?: = (.*))?;$"
)
_RETURN = re.compile(r"^(\s*)return (.+);$")


def _return_type(signature: str) -> str:
    head = signature.split("(")[0]
    name = head.split()[-1]
    ty = head[: head.rfind(name)].strip()
    if ty.startswith("static "):
        ty = ty[len("static ") :]
    return ty


def _rewrite_returns(lines: list[str]) -> tuple[list[str], bool]:
    out: list[str] = []
    found = False
    for line in lines:
        match = _RETURN.match(line)
        if match is None:
            out.append(line)
            continue
        found = True
        indent, expr = match.group(1), match.group(2)
        out.append(f"{indent}lm_frame->ret = {expr};")
        out.append(f"{indent}lm_frame->returned = true;")
        out.append(f"{indent}return;")
    return out, found


def _hoist_prefix(func: str) -> str:
    if func == "main":
        return "lm_main"
    if func.startswith("lm_"):
        return func
    return f"lm_{func}"


def _split_top_commas(text: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    for char in text:
        if char in "{([":
            depth += 1
        elif char in "})]":
            depth -= 1
        if char == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


def _hoist_slice_literals(lines: list[str], fields: list[tuple[str, str]]) -> list[str]:
    out: list[str] = []
    counter = 0
    needle = "[]){"
    for line in lines:
        assigns: list[str] = []
        rewritten = line
        search_from = 0
        while True:
            marker = rewritten.find(needle, search_from)
            if marker < 0:
                break
            start = rewritten.rfind("(", search_from, marker)
            if start < 0:
                break
            storage = rewritten[start + 1 : marker]
            if "(" in storage or "{" in storage or not storage.strip():
                search_from = marker + len(needle)
                continue
            body_start = marker + len(needle)
            depth = 1
            index = body_start
            while index < len(rewritten) and depth:
                if rewritten[index] == "{":
                    depth += 1
                elif rewritten[index] == "}":
                    depth -= 1
                index += 1
            if depth != 0:
                break
            elements = _split_top_commas(rewritten[body_start : index - 1])
            elem_ty = storage.replace("const ", "").replace("[]", "").strip()
            name = f"lm_lit_{counter}"
            counter += 1
            fields.append((f"{elem_ty}", f"{name}[{len(elements)}]"))
            indent = line[: len(line) - len(line.lstrip(" "))]
            for elem_index, element in enumerate(elements):
                assigns.append(f"{indent}lm_frame->{name}[{elem_index}] = {element};")
            rewritten = rewritten[:start] + f"lm_frame->{name}" + rewritten[index:]
            search_from = start + len(f"lm_frame->{name}")
        out.extend(assigns)
        out.append(rewritten)
    return out


def _rename_scoped(text: str, names: dict[str, str], shadowed: set[str]) -> str:
    active = {key: value for key, value in names.items() if key not in shadowed}
    return _rename_locals(text, active)


def _rename_body(lines: list[str], names: dict[str, str], depth1: set[str]) -> list[str]:
    out: list[str] = []
    scopes: list[set[str]] = [set()]
    depth = 0
    for line in lines:
        shadowed = set().union(*scopes) if scopes else set()
        match = _DECL.match(line)
        if match is not None:
            indent, ty, local, init = match.group(1), match.group(2).strip(), match.group(3), match.group(4)
            renamed_init = None if init is None else _rename_scoped(init, names, shadowed)
            if indent == "    " and local in depth1:
                if renamed_init is not None:
                    out.append(f"    lm_frame->{local} = {renamed_init};")
            else:
                if renamed_init is None:
                    out.append(f"{indent}{ty} {local};")
                else:
                    out.append(f"{indent}{ty} {local} = {renamed_init};")
                scopes[-1].add(local)
        else:
            out.append(_rename_scoped(line, names, shadowed))
        depth += line.count("{") - line.count("}")
        while len(scopes) - 1 < depth:
            scopes.append(set())
        while len(scopes) - 1 > depth and len(scopes) > 1:
            scopes.pop()
    return out


def _rename_locals(text: str, names: dict[str, str]) -> str:
    if not names:
        return text
    pattern = re.compile(r"\b(" + "|".join(re.escape(name) for name in names) + r")\b")
    return pattern.sub(lambda match: names[match.group(1)], text)


def _signature_params(signature: str) -> list[tuple[str, str]]:
    inside = signature[signature.find("(") + 1 : signature.rfind(")")].strip()
    if inside in ("", "void"):
        return []
    params: list[tuple[str, str]] = []
    for part in inside.split(","):
        piece = part.strip()
        local = piece.split()[-1]
        ty = piece[: piece.rfind(local)].strip()
        params.append((ty, local))
    return params


def _record_lines(facts: FactLog, name: str, lines: list[str]) -> None:
    previous = facts.funcs.get(name, {})
    facts.begin_func(name)
    facts.funcs[name]["goto"] = bool(previous.get("goto", False))
    facts.funcs[name]["stack"] = int(previous.get("stack", 0))
    facts.funcs[name]["indirect"] = bool(previous.get("indirect", False))
    for line in lines:
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        depth = 0 if indent == 0 else max(indent // 4 - 1, 0)
        facts.note_line(depth)
    facts.end_func()


def _split_long_functions(text: str, facts: FactLog | None) -> tuple[str, str]:
    lines = text.splitlines()
    frames: list[str] = []
    rewritten_funcs: list[str] = []
    prefix: list[str] = []
    index = 0
    seen_func = False
    while index < len(lines):
        line = lines[index]
        if line.endswith(" {") and not line.startswith((" ", "#")):
            seen_func = True
            end = index + 1
            while end < len(lines) and lines[end] != "}":
                end += 1
            block = lines[index : end + 1]
            rewritten, frame = _maybe_split_function(block, facts)
            if frame:
                frames.append(frame)
            rewritten_funcs.extend(rewritten)
            index = end + 1
            continue
        if seen_func:
            rewritten_funcs.append(line)
        else:
            prefix.append(line)
        index += 1
    out = prefix
    out.extend(rewritten_funcs)
    return "\n".join(out) + "\n", "".join(frames)


def _maybe_split_function(
    block: list[str], facts: FactLog | None
) -> tuple[list[str], list[str]]:
    if sum(1 for line in block if line.strip()) <= 40:
        return block, []
    signature = block[0]
    name = signature.split("(")[0].split()[-1]
    prefix = _hoist_prefix(name)
    frame_ty = f"{prefix}_frame"
    body = block[1:-1]
    fields: list[tuple[str, str]] = []
    part_names: dict[str, str] = {}
    caller_names: dict[str, str] = {}
    assigns: list[str] = []
    for ty, local in _signature_params(signature):
        fields.append((ty, local))
        part_names[local] = f"lm_frame->{local}"
        assigns.append(f"    lm_frame.{local} = {local};")
    depth1: set[str] = set()
    for line in body:
        match = _DECL.match(line)
        if match is None or match.group(1) != "    ":
            continue
        ty, local = match.group(2).strip(), match.group(3)
        if local not in depth1:
            fields.append((ty, local))
            depth1.add(local)
            part_names[local] = f"lm_frame->{local}"
            caller_names[local] = f"lm_frame.{local}"
    statements = _top_statements(body)
    ret: list[str] = []
    if statements and statements[-1] and statements[-1][0].strip().startswith("return "):
        ret = statements.pop()
        ret = [_rename_scoped(line, caller_names, set()) for line in ret]
    kept = [line for stmt in statements for line in stmt]
    kept = _rename_body(kept, part_names, depth1)
    kept = _hoist_slice_literals(kept, fields)
    statements = _top_statements(kept)
    parts: list[list[str]] = []
    current: list[str] = []
    current_lines = 0
    for stmt in statements:
        stmt_lines = sum(1 for line in stmt if line.strip())
        if current and current_lines + stmt_lines > 38:
            parts.append(current)
            current = []
            current_lines = 0
        current.extend(stmt)
        current_lines += stmt_lines
    if current:
        parts.append(current)
    early = False
    rewritten_parts: list[list[str]] = []
    for part in parts:
        rewritten_part, found = _rewrite_returns(part)
        early = early or found
        rewritten_parts.append(rewritten_part)
    parts = rewritten_parts
    if early:
        fields.append((_return_type(signature), "ret"))
        fields.append(("bool", "returned"))
    frame_lines = ["typedef struct {"]
    for ty, local in fields:
        frame_lines.append(f"    {ty} {local};")
    frame_lines.append(f"}} {frame_ty};")
    frame_lines.append("")
    rewritten: list[str] = []
    for part_index, part in enumerate(parts):
        part_name = f"{prefix}_part_{part_index}"
        rewritten.append(f"static void {part_name}({frame_ty} *lm_frame);")
    rewritten.append("")
    for part_index, part in enumerate(parts):
        part_name = f"{prefix}_part_{part_index}"
        part_lines = [f"static void {part_name}({frame_ty} *lm_frame) {{", *part, "}"]
        rewritten.extend(part_lines)
        rewritten.append("")
        if facts is not None:
            saved_stack = int(facts.funcs.get(name, {}).get("stack", 0))
            _record_lines(facts, part_name, part_lines)
            facts.funcs[part_name]["stack"] = saved_stack
    rewritten.append(signature)
    rewritten.append(f"    {frame_ty} lm_frame;")
    rewritten.extend(assigns)
    if early:
        rewritten.append("    lm_frame.returned = false;")
    for part_index in range(len(parts)):
        rewritten.append(f"    {prefix}_part_{part_index}(&lm_frame);")
        if early:
            rewritten.append("    if (lm_frame.returned) {")
            rewritten.append("        return lm_frame.ret;")
            rewritten.append("    }")
    if early and not ret:
        rewritten.append("    return lm_frame.ret;")
    rewritten.extend(ret)
    rewritten.append("}")
    if facts is not None:
        facts.symbol(frame_ty)
        facts.symbol("lm_frame")
        start = rewritten.index(signature)
        _record_lines(facts, name, rewritten[start:])
    return rewritten, "\n".join(frame_lines) + "\n"


def _top_statements(lines: list[str]) -> list[list[str]]:
    statements: list[list[str]] = []
    current: list[str] = []
    depth = 0
    for line in lines:
        current.append(line)
        depth += line.count("{") - line.count("}")
        if depth == 0:
            statements.append(current)
            current = []
    if current:
        statements.append(current)
    return statements

def _begin(writer: Writer, name: str) -> None:
    if writer.facts is not None:
        writer.facts.begin_func(name)


def _end(writer: Writer) -> None:
    if writer.facts is not None:
        writer.facts.end_func()


def _note_lit(writer: Writer, value: int, named: bool = False) -> None:
    facts = writer.facts
    if facts is not None:
        facts.literal(value, named)


def _note_call(writer: Writer, callee: str) -> None:
    facts = writer.facts
    if facts is not None:
        facts.call(callee)


def _align_up(size: int, align: int) -> int:
    if align <= 1:
        return size
    return (size + align - 1) // align * align


def _stack_layout(program: Program, ty: str) -> tuple[int, int]:
    if ty == "i32" or is_enum_type(ty):
        return 4, 4
    if ty == "bool":
        return 1, 1
    if ty == "string":
        return 8, 8
    if is_slice_type(ty):
        return 16, 8
    if is_option_type(ty):
        elem_size, elem_align = _stack_layout(program, option_elem(ty))
        align = max(elem_align, 1)
        size = _align_up(_align_up(1, align) + elem_size, align)
        return size, align
    if is_struct_type(ty):
        mod, name = parse_named_type(ty)
        decl = next(item for item in program.modules[mod].source.structs if item.name == name)
        size = 0
        align = 1
        for field in decl.fields:
            field_ty = _resolve_typeref(program, mod, field.type)
            field_size, field_align = _stack_layout(program, field_ty)
            align = max(align, field_align)
            size = _align_up(size, field_align) + field_size
        return _align_up(size, align), align
    raise AssertionError(ty)


def _note_stack(writer: Writer, nbytes: int) -> None:
    facts = writer.facts
    if facts is not None:
        facts.add_stack(nbytes)


def _note_ty_stack(writer: Writer, program: Program, ty: str) -> None:
    if writer.facts is None:
        return
    size, _align = _stack_layout(program, ty)
    _note_stack(writer, size)


def _note_indirect(writer: Writer) -> None:
    facts = writer.facts
    if facts is not None:
        facts.mark_indirect()


def _emit_trap_exit(writer: Writer) -> None:
    writer.line("#if defined(LM_TRAP_EXIT) && LM_TRAP_EXIT && !defined(__wasi__)")
    writer.line("_exit(134);")
    writer.line("#else")
    writer.line("abort();")
    writer.line("#endif")


def _emit_trap(writer: Writer) -> None:
    _begin(writer, "lm_trap")
    _note_stack(writer, 8)
    writer.line("static void lm_trap(const char *msg) {")
    writer.level += 1
    writer.line('fprintf(stderr, "panic: %s\\n", msg);')
    writer.line("fflush(stderr);")
    _emit_trap_exit(writer)
    writer.level -= 1
    writer.line("}")
    writer.line()
    _end(writer)


def _emit_arith_helpers(writer: Writer, used: tuple[str, ...]) -> None:
    if "lm_add_i32" in used:
        _begin(writer, "lm_add_i32")
        _note_stack(writer, 12)
        writer.line(
            "static inline __attribute__((always_inline)) int32_t lm_add_i32(int32_t a, int32_t b) {"
        )
        writer.level += 1
        writer.line("int32_t r;")
        writer.line("if (__builtin_add_overflow(a, b, &r)) {")
        writer.level += 1
        _note_call(writer, "lm_trap")
        writer.line('lm_trap("integer overflow");')
        writer.level -= 1
        writer.line("}")
        writer.line("return r;")
        writer.level -= 1
        writer.line("}")
        writer.line()
        _end(writer)
    if "lm_sub_i32" in used:
        _begin(writer, "lm_sub_i32")
        _note_stack(writer, 12)
        writer.line(
            "static inline __attribute__((always_inline)) int32_t lm_sub_i32(int32_t a, int32_t b) {"
        )
        writer.level += 1
        writer.line("int32_t r;")
        writer.line("if (__builtin_sub_overflow(a, b, &r)) {")
        writer.level += 1
        _note_call(writer, "lm_trap")
        writer.line('lm_trap("integer overflow");')
        writer.level -= 1
        writer.line("}")
        writer.line("return r;")
        writer.level -= 1
        writer.line("}")
        writer.line()
        _end(writer)
    if "lm_mul_i32" in used:
        _begin(writer, "lm_mul_i32")
        _note_stack(writer, 12)
        writer.line(
            "static inline __attribute__((always_inline)) int32_t lm_mul_i32(int32_t a, int32_t b) {"
        )
        writer.level += 1
        writer.line("int32_t r;")
        writer.line("if (__builtin_mul_overflow(a, b, &r)) {")
        writer.level += 1
        _note_call(writer, "lm_trap")
        writer.line('lm_trap("integer overflow");')
        writer.level -= 1
        writer.line("}")
        writer.line("return r;")
        writer.level -= 1
        writer.line("}")
        writer.line()
        _end(writer)
    if "lm_neg_i32" in used:
        _begin(writer, "lm_neg_i32")
        _note_stack(writer, 8)
        writer.line(
            "static inline __attribute__((always_inline)) int32_t lm_neg_i32(int32_t x) {"
        )
        writer.level += 1
        writer.line("int32_t r;")
        _note_lit(writer, 0)
        writer.line("if (__builtin_sub_overflow(INT32_C(0), x, &r)) {")
        writer.level += 1
        _note_call(writer, "lm_trap")
        writer.line('lm_trap("integer overflow");')
        writer.level -= 1
        writer.line("}")
        writer.line("return r;")
        writer.level -= 1
        writer.line("}")
        writer.line()
        _end(writer)
    if "lm_div_i32" in used:
        _begin(writer, "lm_div_i32")
        _note_stack(writer, 8)
        writer.line(
            "static inline __attribute__((always_inline)) int32_t lm_div_i32(int32_t a, int32_t b) {"
        )
        writer.level += 1
        _note_lit(writer, 0)
        writer.line("if (b == 0) {")
        writer.level += 1
        _note_call(writer, "lm_trap")
        writer.line('lm_trap("division by zero");')
        writer.level -= 1
        writer.line("}")
        _note_lit(writer, -1, named=True)
        writer.line(f"if (a == INT32_MIN && b == {_i32(-1)}) {{")
        writer.level += 1
        _note_call(writer, "lm_trap")
        writer.line('lm_trap("integer overflow");')
        writer.level -= 1
        writer.line("}")
        writer.line("return a / b;")
        writer.level -= 1
        writer.line("}")
        writer.line()
        _end(writer)
    if "lm_mod_i32" in used:
        _begin(writer, "lm_mod_i32")
        _note_stack(writer, 8)
        writer.line(
            "static inline __attribute__((always_inline)) int32_t lm_mod_i32(int32_t a, int32_t b) {"
        )
        writer.level += 1
        _note_lit(writer, 0)
        writer.line("if (b == 0) {")
        writer.level += 1
        _note_call(writer, "lm_trap")
        writer.line('lm_trap("modulo by zero");')
        writer.level -= 1
        writer.line("}")
        _note_lit(writer, -1, named=True)
        writer.line(f"if (a == INT32_MIN && b == {_i32(-1)}) {{")
        writer.level += 1
        _note_call(writer, "lm_trap")
        writer.line('lm_trap("integer overflow");')
        writer.level -= 1
        writer.line("}")
        writer.line("return a % b;")
        writer.level -= 1
        writer.line("}")
        writer.line()
        _end(writer)


def _emit_slice_typedef(writer: Writer, slice_ty: str) -> None:
    elem = slice_elem(slice_ty)
    sname = _slice_c_name(slice_ty)
    if writer.facts is not None:
        writer.facts.symbol(sname)
    writer.line("typedef struct {")
    writer.level += 1
    writer.line(f"{_slice_elem_storage(elem)} *data;")
    writer.line("int32_t len;")
    writer.level -= 1
    writer.line(f"}} {sname};")
    writer.line()


def _emit_slice_def(writer: Writer, slice_ty: str) -> None:
    elem = slice_elem(slice_ty)
    c_elem = _c_type(elem)
    sname = _slice_c_name(slice_ty)
    iname = _slice_idx_name(slice_ty)
    if writer.facts is not None:
        writer.facts.section("helpers")
    _begin(writer, iname)
    _note_stack(writer, 20)
    writer.line(f"static {c_elem} {iname}({sname} s, int32_t i) {{")
    writer.level += 1
    _note_lit(writer, 0)
    writer.line("if (i < 0 || i >= s.len) {")
    writer.level += 1
    writer.line(
        'fprintf(stderr, "panic: slice index %" PRId32 '
        '" out of bounds (len %" PRId32 ")\\n", i, s.len);'
    )
    writer.line("fflush(stderr);")
    _emit_trap_exit(writer)
    writer.level -= 1
    writer.line("}")
    writer.line("return s.data[i];")
    writer.level -= 1
    writer.line("}")
    writer.line()
    _end(writer)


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


def _zero_value(ty: str, writer: Writer | None = None) -> str:
    if ty == "i32":
        if writer is not None:
            _note_lit(writer, 0)
        return "INT32_C(0)"
    if ty == "bool":
        return "false"
    if ty == "string":
        return "NULL"
    if is_option_type(ty):
        return f"({_c_type(ty)}){{ false, {_zero_value(option_elem(ty), writer)} }}"
    if writer is not None:
        _note_lit(writer, 0)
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


def _fits_i32(lo: int, hi: int) -> bool:
    return lo >= I32_MIN and hi <= I32_MAX


def _literal_value(expr: Expr) -> int | None:
    if isinstance(expr, IntLit):
        return expr.value
    if isinstance(expr, Unary) and expr.op == "-" and isinstance(expr.expr, IntLit):
        return -expr.expr.value
    return None


def _div_trunc(left: int, right: int) -> int:
    quotient = abs(left) // abs(right)
    if (left < 0) != (right < 0):
        return -quotient
    return quotient


def _assigned_names(stmts: list[Stmt]) -> set[str]:
    # Walk every statement kind. Block kinds recurse into their bodies.
    # Leaf kinds hold expressions, not nested statements.
    names: set[str] = set()

    def walk(stmt: Stmt) -> None:
        if isinstance(stmt, Assign):
            names.add(stmt.name)
            return
        if isinstance(stmt, If):
            for child in stmt.then_body:
                walk(child)
            for child in stmt.else_body or []:
                walk(child)
            return
        if isinstance(stmt, (While, Forever, Escape)):
            for child in stmt.body:
                walk(child)
            return
        if isinstance(stmt, (Let, Return, ExprStmt)):
            return
        raise AssertionError(type(stmt))

    for stmt in stmts:
        walk(stmt)
    return names


def _expr_pure(expr: Expr) -> bool:
    if isinstance(expr, (IntLit, BoolLit, StringLit, Name, NoneLit)):
        return True
    if isinstance(expr, FieldAccess):
        return _expr_pure(expr.target)
    if isinstance(expr, Unary):
        if expr.op == "-" and isinstance(expr.expr, IntLit):
            return True
        return expr.op == "!" and _expr_pure(expr.expr)
    if isinstance(expr, Binary):
        if expr.op in {"==", "!=", "<", "<=", ">", ">=", "<=>", "&&", "||", "=>"}:
            return _expr_pure(expr.left) and _expr_pure(expr.right)
        return False
    return False


def _same_expr(left: Expr, right: Expr) -> bool:
    if type(left) is not type(right):
        return False
    if isinstance(left, IntLit) and isinstance(right, IntLit):
        return left.value == right.value
    if isinstance(left, BoolLit) and isinstance(right, BoolLit):
        return left.value == right.value
    if isinstance(left, StringLit) and isinstance(right, StringLit):
        return left.value == right.value
    if isinstance(left, Name) and isinstance(right, Name):
        return left.name == right.name
    if isinstance(left, NoneLit):
        return True
    if isinstance(left, Unary) and isinstance(right, Unary):
        return left.op == right.op and _same_expr(left.expr, right.expr)
    if isinstance(left, Binary) and isinstance(right, Binary):
        return (
            left.op == right.op
            and _same_expr(left.left, right.left)
            and _same_expr(left.right, right.right)
        )
    if isinstance(left, FieldAccess) and isinstance(right, FieldAccess):
        return left.field == right.field and _same_expr(left.target, right.target)
    if isinstance(left, Call) and isinstance(right, Call):
        if type(left.callee) is not type(right.callee):
            return False
        if isinstance(left.callee, Name):
            if left.callee.name != right.callee.name:
                return False
        elif isinstance(left.callee, Select):
            if (left.callee.module, left.callee.name) != (
                right.callee.module,
                right.callee.name,
            ):
                return False
        else:
            return False
        return len(left.args) == len(right.args) and all(
            _same_expr(a, b) for a, b in zip(left.args, right.args)
        )
    return False


def _folded_compare(expr: Binary) -> str | None:
    if expr.op not in {"==", "!=", "<", "<=", ">", ">=", "<=>"}:
        return None
    if not _same_expr(expr.left, expr.right):
        return None
    if not _expr_pure(expr.left) or not _expr_pure(expr.right):
        return None
    if expr.op in {"==", "<=", ">=", "<=>"}:
        return "true"
    return "false"


def _neg_range(inner: tuple[int, int] | None) -> tuple[int, int] | None:
    if inner is None or inner[0] == I32_MIN:
        return None
    lo, hi = -inner[1], -inner[0]
    if not _fits_i32(lo, hi):
        return None
    return (lo, hi)


def _field_range(expr: FieldAccess, emitter: _Emitter) -> tuple[int, int] | None:
    if expr.enum_variant is not None or not isinstance(expr.target, Name):
        return None
    if expr.target.name in emitter.assigned:
        return None
    return emitter.fields.get((expr.target.name, expr.field))


def _struct_field(expr: FieldAccess) -> Expr | None:
    if expr.enum_variant is not None or not isinstance(expr.target, StructLit):
        return None
    for name, value, _span in expr.target.fields:
        if name == expr.field:
            return value
    return None


def _binary_range(
    expr: Binary, left: tuple[int, int] | None, right: tuple[int, int] | None
) -> tuple[int, int] | None:
    if expr.op in {"/", "%"}:
        return _div_range(expr, left)
    if left is None or right is None:
        return None
    if expr.op == "+":
        lo, hi = left[0] + right[0], left[1] + right[1]
    elif expr.op == "-":
        lo, hi = left[0] - right[1], left[1] - right[0]
    elif expr.op == "*":
        corners = (
            left[0] * right[0],
            left[0] * right[1],
            left[1] * right[0],
            left[1] * right[1],
        )
        lo, hi = min(corners), max(corners)
    else:
        return None
    if not _fits_i32(lo, hi):
        return None
    return (lo, hi)


def _div_range(expr: Binary, dividend: tuple[int, int] | None) -> tuple[int, int] | None:
    divisor = _literal_value(expr.right)
    if divisor is None or divisor == 0:
        return None
    if dividend is None:
        dividend = (I32_MIN, I32_MAX)
    if divisor == -1 and dividend[0] <= I32_MIN <= dividend[1]:
        return None
    if expr.op == "%":
        bound = abs(divisor) - 1
        return (-bound, bound)
    ends = (_div_trunc(dividend[0], divisor), _div_trunc(dividend[1], divisor))
    return (min(ends), max(ends))


def _range_of(expr: Expr, emitter: _Emitter) -> tuple[int, int] | None:
    cached = emitter.range_cache.get(id(expr))
    if id(expr) in emitter.range_cache:
        return cached
    values: list[tuple[int, int] | None] = []
    stack: list[tuple[str, Expr]] = [("enter", expr)]
    while stack:
        kind, node = stack.pop()
        if kind == "enter":
            if id(node) in emitter.range_cache:
                values.append(emitter.range_cache[id(node)])
                continue
            literal = _literal_value(node)
            if literal is not None and _fits_i32(literal, literal):
                emitter.range_cache[id(node)] = (literal, literal)
                values.append((literal, literal))
                continue
            if isinstance(node, Name):
                if node.name in emitter.assigned:
                    found = None
                else:
                    found = emitter.ranges.get(node.name)
                emitter.range_cache[id(node)] = found
                values.append(found)
                continue
            if isinstance(node, FieldAccess):
                field_expr = _struct_field(node)
                if field_expr is not None:
                    stack.append(("field", node))
                    stack.append(("enter", field_expr))
                else:
                    found = _field_range(node, emitter)
                    emitter.range_cache[id(node)] = found
                    values.append(found)
                continue
            if isinstance(node, Unary) and node.op == "-":
                stack.append(("neg", node))
                stack.append(("enter", node.expr))
                continue
            if isinstance(node, Binary):
                stack.append(("bin", node))
                stack.append(("enter", node.right))
                stack.append(("enter", node.left))
                continue
            if isinstance(node, Call) and isinstance(node.callee, Name) and node.callee.name == "len":
                emitter.range_cache[id(node)] = (0, I32_MAX)
                values.append((0, I32_MAX))
                continue
            emitter.range_cache[id(node)] = None
            values.append(None)
            continue
        if kind == "field":
            emitter.range_cache[id(node)] = values[-1]
            continue
        if kind == "neg":
            found = _neg_range(values.pop())
            emitter.range_cache[id(node)] = found
            values.append(found)
            continue
        if kind == "bin" and isinstance(node, Binary):
            right = values.pop()
            left = values.pop()
            found = _binary_range(node, left, right)
            emitter.range_cache[id(node)] = found
            values.append(found)
            continue
        raise AssertionError(kind)
    if len(values) != 1:
        raise AssertionError("range walk")
    return values[0]


def _op_fits(expr: Expr, emitter: _Emitter) -> bool:
    return _range_of(expr, emitter) is not None


def _record_let(emitter: _Emitter, name: str, init: Expr | None) -> None:
    emitter.fields = {key: value for key, value in emitter.fields.items() if key[0] != name}
    if init is None or name in emitter.assigned:
        emitter.ranges[name] = None
        emitter.range_cache.clear()
        return
    emitter.range_cache.clear()
    emitter.ranges[name] = _range_of(init, emitter)
    if isinstance(init, StructLit):
        for field, value, _span in init.fields:
            emitter.fields[(name, field)] = _range_of(value, emitter)


def _induction_range(domain: Range) -> tuple[int, int] | None:
    start = _literal_value(domain.start)
    end = _literal_value(domain.end)
    if start is None or end is None or start >= end:
        return None
    if not _fits_i32(start, end):
        return None
    return (start, end - 1)


def _range_step(name: str, domain: Expr) -> str:
    var = _var(name)
    if isinstance(domain, Range) and _literal_value(domain.end) is not None:
        return f"{var} = ({var} + INT32_C(1));"
    return f"{var} = lm_add_i32({var}, INT32_C(1));"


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
        self.ranges: dict[str, tuple[int, int] | None] = {}
        self.fields: dict[tuple[str, str], tuple[int, int] | None] = {}
        self.assigned: set[str] = set()
        self.range_cache: dict[int, tuple[int, int] | None] = {}

    def fresh(self, ty: str | None) -> str:
        if ty is None:
            raise AssertionError("unchecked expression")
        self.temps += 1
        name = f"t_{self.temps}"
        self.writer.line(f"{_c_type(ty)} {name};")
        _note_ty_stack(self.writer, self.program, ty)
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
                        f"({_c_type(node.ty)}){{ false, {_zero_value(option_elem(node.ty), self.writer)} }}"
                    )
                    continue
                leaf = _emit_leaf(node)
                if leaf is not None:
                    if self.writer.facts is not None:
                        _note_leaf_literals(self.writer, node)
                    values.append(leaf)
                    continue
                if isinstance(node, Binary):
                    folded = _folded_compare(node)
                    if folded is not None:
                        values.append(folded)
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
                        _note_call(self.writer, "lm_trap")
                        self.writer.line(
                            f"if (!({rendered[0]}).some) {{ lm_trap(\"get of none\"); }}"
                        )
                combined = _combine_expr(
                    self.program, self.module, node, rendered, self.entry_name, self
                )
                if self.writer.facts is not None:
                    _note_combined_facts(self, node)
                temp = self.fresh(node.ty)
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
            _note_ty_stack(writer, self.program, node.elem_ty)
            length_test = f"{_var(node.name)} < {hi}"
            step = _range_step(node.name, node.domain)
            _note_lit(writer, 1)
            if not (
                isinstance(node.domain, Range)
                and _literal_value(node.domain.end) is not None
            ):
                _note_call(writer, "lm_add_i32")
            empty = f"{hi} <= {lo}"
            bounded = _literal_bound(node.domain.start) and _literal_bound(node.domain.end)
        else:
            idx = self.fresh("i32")
            _note_lit(writer, 0)
            writer.line(f"{idx} = INT32_C(0);")
            domain = self.emit_expr(node.domain)
            writer.line(f"{_c_type(node.elem_ty)} {_var(node.name)};")
            _note_ty_stack(writer, self.program, node.elem_ty)
            _note_ty_stack(writer, self.program, "i32")
            length_test = f"{idx} < ({domain}).len"
            _note_lit(writer, 1)
            step = f"{idx} = ({idx} + INT32_C(1));"
            _note_lit(writer, 0)
            empty = f"({domain}).len == INT32_C(0)"
            _note_call(writer, f"lm_idx_{_mangle_type(node.elem_ty)}")
            bind = f"{_var(node.name)} = lm_idx_{_mangle_type(node.elem_ty)}({domain}, {idx});"
            bounded = True
        if self.func is not None and self.func.decreases is not None:
            bounded = True
        if writer.facts is not None:
            writer.facts.loop(bounded)
        if node.op == "sum":
            _note_lit(writer, 0)
            writer.line(f"{result} = INT32_C(0);")
        elif node.op == "prod":
            _note_lit(writer, 1)
            writer.line(f"{result} = INT32_C(1);")
        elif node.op == "forall":
            writer.line(f"{result} = true;")
        elif node.op == "exists":
            writer.line(f"{result} = false;")
        elif node.op in {"max", "min"}:
            _note_call(writer, "lm_trap")
            writer.line(f"if ({empty}) {{ lm_trap(\"empty max or min\"); }}")
            _note_lit(writer, 0)
            writer.line(f"{result} = INT32_C(0);")
            started = self.fresh("bool")
            writer.line(f"{started} = false;")
        elif node.op == "first":
            writer.line(
                f"{result} = ({_c_type(node.ty)}){{ false, {_zero_value(option_elem(node.ty), writer)} }};"
            )
        writer.line(f"for (; {length_test}; ) {{")
        writer.level += 1
        if not isinstance(node.domain, Range):
            writer.line(bind)
        saved_ranges = dict(self.ranges)
        if isinstance(node.domain, Range):
            self.ranges[node.name] = _induction_range(node.domain)
        self.range_cache.clear()
        body = self.emit_expr(node.body)
        self.ranges = saved_ranges
        self.range_cache.clear()
        if node.op == "sum":
            writer.line(
                f"if (__builtin_add_overflow({result}, {body}, &{result})) {{ lm_trap(\"integer overflow\"); }}"
            )
        elif node.op == "prod":
            writer.line(
                f"if (__builtin_mul_overflow({result}, {body}, &{result})) {{ lm_trap(\"integer overflow\"); }}"
            )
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
        writer.line(step)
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
        _note_lit(self.writer, 0)
        _note_call(self.writer, "lm_trap")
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


def _literal_bound(expr: Expr) -> bool:
    if isinstance(expr, IntLit):
        return True
    return isinstance(expr, Unary) and expr.op == "-" and isinstance(expr.expr, IntLit)


def _note_i32(writer: Writer, value: int) -> None:
    if value == I32_MIN:
        _note_lit(writer, 2147483647, named=True)
        _note_lit(writer, 1)
        return
    _note_lit(writer, value, named=value not in (0, 1))


def _note_leaf_literals(writer: Writer, expr: Expr) -> None:
    if isinstance(expr, IntLit):
        _note_i32(writer, expr.value)
        return
    if isinstance(expr, Unary) and expr.op == "-" and isinstance(expr.expr, IntLit):
        _note_i32(writer, -expr.expr.value)
        return
    if isinstance(expr, FieldAccess) and expr.enum_variant is None:
        _note_leaf_literals(writer, expr.target)
        return
    if isinstance(expr, SliceLit) and not expr.elements:
        _note_lit(writer, 0)


def _note_combined_facts(emitter: _Emitter, node: Expr) -> None:
    writer = emitter.writer
    if isinstance(node, Call):
        callee = node.callee
        if isinstance(callee, Name) and callee.name in {
            "len",
            "some",
            "is_some",
            "get",
            "print",
        }:
            return
        if isinstance(callee, Name):
            _note_call(
                writer, _func(emitter.program, emitter.module, callee.name, emitter.entry_name)
            )
            return
        if isinstance(callee, Select):
            _note_call(
                writer,
                _func(emitter.program, callee.module, callee.name, emitter.entry_name),
            )
            return
        _note_indirect(writer)
        return
    if isinstance(node, Binary) and node.op in {"+", "-", "*", "/", "%"}:
        if _folded_compare(node) is not None:
            return
        if _op_fits(node, emitter):
            return
        helper = {
            "+": "lm_add_i32",
            "-": "lm_sub_i32",
            "*": "lm_mul_i32",
            "/": "lm_div_i32",
            "%": "lm_mod_i32",
        }[node.op]
        _note_call(writer, helper)
        return
    if isinstance(node, Unary) and node.op == "-":
        if not _op_fits(node, emitter):
            _note_call(writer, "lm_neg_i32")
        return
    if isinstance(node, SliceLit) and node.elements:
        _note_lit(writer, len(node.elements), named=len(node.elements) not in (0, 1))
        if node.ty is not None:
            elem_size, _align = _stack_layout(emitter.program, slice_elem(node.ty))
            _note_stack(writer, elem_size * len(node.elements))
        return
    if isinstance(node, Index) and node.target.ty is not None:
        _note_call(writer, _slice_idx_name(node.target.ty))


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


def _combine_expr(
    program: Program,
    module: str,
    expr: Expr,
    rendered: list[str],
    entry_name: str | None = None,
    emitter: _Emitter | None = None,
) -> str:
    if isinstance(expr, Unary):
        if expr.op == "-":
            if emitter is not None and _op_fits(expr, emitter):
                return f"(-{rendered[0]})"
            return f"lm_neg_i32({rendered[0]})"
        return f"({expr.op}({rendered[0]}))"
    if isinstance(expr, Binary):
        left, right = rendered
        folded = _folded_compare(expr)
        if folded is not None:
            return folded
        if expr.op == "<=>":
            return f"(({left}) == ({right}))"
        proven = emitter is not None and _op_fits(expr, emitter)
        if expr.op == "+":
            if proven:
                return f"({left} + {right})"
            return f"lm_add_i32({left}, {right})"
        if expr.op == "-":
            if proven:
                return f"({left} - {right})"
            return f"lm_sub_i32({left}, {right})"
        if expr.op == "*":
            if proven:
                return f"({left} * {right})"
            return f"lm_mul_i32({left}, {right})"
        if expr.op == "/":
            if proven:
                return f"({left} / {right})"
            return f"lm_div_i32({left}, {right})"
        if expr.op == "%":
            if proven:
                return f"({left} % {right})"
            return f"lm_mod_i32({left}, {right})"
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
            f"{_i32(len(expr.elements))} }}"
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
    _begin(writer, _func(program, module, func.name, entry_name))
    writer.line(_prototype(program, module, func, entry_name) + " {")
    writer.level += 1
    emitter = _Emitter(writer, program, module, entry_name)
    emitter.func = func
    emitter.assigned = _assigned_names(func.body or [])
    emitter.ranges = {param.name: None for param in func.params}
    for param in func.params:
        _note_ty_stack(writer, program, _resolve_typeref(program, module, param.type))
    if func.decreases is not None:
        emitter.measure_name = "lm_measure"
        writer.line(f"int32_t {emitter.measure_name} = {emitter.emit_expr(func.decreases)};")
        _note_ty_stack(writer, program, "i32")
        _note_lit(writer, 0)
        _note_call(writer, "lm_trap")
        writer.line(f"if ({emitter.measure_name} < INT32_C(0)) {{ lm_trap(\"decreases measure is negative\"); }}")
    for stmt in func.body or []:
        _emit_stmt(emitter, func, stmt)
    writer.level -= 1
    writer.line("}")
    _end(writer)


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
            _note_ty_stack(writer, program, stmt.ty)
            _record_let(emitter, stmt.name, None)
        else:
            writer.line(f"{rendered} {name} = {emitter.emit_expr(stmt.init)};")
            _note_ty_stack(writer, program, stmt.ty)
            _record_let(emitter, stmt.name, stmt.init)
        return
    if isinstance(stmt, Assign):
        writer.line(f"{_var(stmt.name)} = {emitter.emit_expr(stmt.expr)};")
        emitter.ranges[stmt.name] = None
        emitter.range_cache.clear()
        emitter.fields = {
            key: value for key, value in emitter.fields.items() if key[0] != stmt.name
        }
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
        if writer.facts is not None:
            writer.facts.loop(func.decreases is not None)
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
        if writer.facts is not None:
            writer.facts.loop(func.decreases is not None)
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
    if value in (0, 1):
        return f"INT32_C({value})"
    _remember_const(value)
    return _const_name(value)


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
