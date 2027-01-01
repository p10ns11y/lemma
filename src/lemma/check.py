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
    EnumDecl,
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
    LocatedError,
    Module,
    ModulePair,
    Name,
    NoneLit,
    NotationAtom,
    NotationDecl,
    NotationInfix,
    NotationPrefix,
    Program,
    Range,
    Return,
    Select,
    SliceLit,
    Span,
    SpecDecl,
    SpecQuant,
    Stmt,
    StringLit,
    StructDecl,
    StructLit,
    TypeRef,
    Unary,
    While,
)
from lemma.lex import lex
from lemma.symbols import SYMBOL_LATEX

PRIMITIVES = {"i32", "bool", "string"}
ERROR = "error"
I32_MIN = -2147483648
I32_MAX = 2147483647


@dataclass
class Sig:
    params: list[tuple[str, str]]
    ret: str
    func: Func


@dataclass
class StructInfo:
    module: str
    name: str
    fields: list[tuple[str, str]]
    decl: StructDecl


@dataclass
class EnumInfo:
    module: str
    name: str
    variants: list[str]
    decl: EnumDecl


@dataclass
class Frame:
    types: dict[str, str]
    assigned: set[str]


def is_slice_type(ty: str) -> bool:
    return ty.startswith("[]")


def slice_elem(ty: str) -> str:
    return ty[2:]


def is_option_type(ty: str) -> bool:
    return ty.startswith("?")


def option_elem(ty: str) -> str:
    return ty[1:]


def is_struct_type(ty: str) -> bool:
    return ty.startswith("struct:")


def is_enum_type(ty: str) -> bool:
    return ty.startswith("enum:")


def parse_named_type(ty: str) -> tuple[str, str]:
    _, mod, name = ty.split(":", 2)
    return mod, name


def is_domain_type(ty: str) -> bool:
    return ty.startswith("domain:")


def format_type(ty: str, current_module: str = "") -> str:
    if is_option_type(ty):
        return f"?{format_type(option_elem(ty), current_module)}"
    if is_slice_type(ty):
        return f"[]{format_type(slice_elem(ty), current_module)}"
    if is_struct_type(ty) or is_enum_type(ty):
        mod, name = parse_named_type(ty)
        return name if mod == current_module else f"{mod}.{name}"
    if is_domain_type(ty):
        return ty.split(":", 1)[1]
    return ty


def verify(program: Program) -> list[Diagnostic]:
    checker = Checker(program)
    checker.check_structure()
    checker.check_bodies()
    checker.check_specs()
    return checker.diagnostics


def verify_interface(module: Module) -> list[Diagnostic]:
    program = Program(module.name, {module.name: ModulePair(module, module)})
    checker = Checker(program)
    checker.check_structure()
    checker.check_specs()
    return checker.diagnostics


class Checker:
    def __init__(self, program: Program) -> None:
        self.program = program
        self.diagnostics: list[Diagnostic] = []
        self.source_sigs: dict[str, dict[str, Sig]] = {}
        self.interface_sigs: dict[str, dict[str, Sig]] = {}
        self.source_structs: dict[str, dict[str, StructInfo]] = {}
        self.interface_structs: dict[str, dict[str, StructInfo]] = {}
        self.source_enums: dict[str, dict[str, EnumInfo]] = {}
        self.interface_enums: dict[str, dict[str, EnumInfo]] = {}
        self.interface_domains: dict[str, set[str]] = {}
        self.func_sigs: dict[int, Sig] = {}
        self.frames: list[Frame] = []
        self.module_name = ""
        self.module: Module | None = None
        self.func_names: set[str] = set()
        self.ret = ERROR
        self.in_spec = False
        self.in_interface_spec = False
        self.notations: dict[str, NotationDecl] = {}
        self.notation_arity: dict[str, int] = {}
        self.recursive: set[tuple[str, str]] = set()
        self.current_func = ""
        self.in_forever = False
        self.in_escape = False
        self.allow_escape = False

    def check_structure(self) -> None:
        # Pass 1a: module names, uses, and type declarations (names only)
        for name, pair in self.program.modules.items():
            self._check_module_name(name, pair.source)
            if pair.interface is not None:
                self._check_module_name(name, pair.interface)
            self._check_uses(pair.source)
            self.source_structs[name] = {}
            self.source_enums[name] = {}
            self.interface_structs[name] = {}
            self.interface_enums[name] = {}
            self.interface_domains[name] = set()
            self._register_types(
                name,
                pair.source,
                self.source_structs[name],
                self.source_enums[name],
            )
            if pair.interface is not None:
                self._register_types(
                    name,
                    pair.interface,
                    self.interface_structs[name],
                    self.interface_enums[name],
                )
                self._register_domains(name, pair.interface)

        # Pass 1b: resolve struct fields, function signatures, and match interfaces
        for name, pair in self.program.modules.items():
            self.module_name = name
            self.module = pair.source
            self._resolve_struct_fields(
                pair.source.structs, self.source_structs[name], is_interface=False
            )
            if pair.interface is not None:
                self.module = pair.interface
                self._resolve_struct_fields(
                    pair.interface.structs,
                    self.interface_structs[name],
                    is_interface=True,
                )
                self._match_interface_types(name, pair.interface)

            self.module = pair.source
            self.source_sigs[name] = {}
            func_names = [func.name for func in pair.source.funcs]
            self._collect_funcs(
                pair.source.funcs, func_names, self.source_sigs[name], is_interface=False
            )
            self.interface_sigs[name] = {}
            if pair.interface is not None:
                self.module = pair.interface
                iface_names = [func.name for func in pair.interface.funcs]
                self._collect_funcs(
                    pair.interface.funcs,
                    iface_names,
                    self.interface_sigs[name],
                    is_interface=True,
                )
                self._match_interface(name, pair.interface.funcs)
            self.module = pair.source
            self._check_main(name, pair.source)

    def check_bodies(self) -> None:
        self.in_spec = False
        self.in_interface_spec = False
        self._mark_recursive()
        for name, pair in self.program.modules.items():
            self.module_name = name
            self.module = pair.source
            self.func_names = set(self.source_sigs[name])
            self.allow_escape = pair.source.allow_escape
            self._check_forever_placement(name, pair.source)
            for func in pair.source.funcs:
                self._check_function(func)
            self._check_interface_escapes(name, pair)

    def check_specs(self) -> None:
        self.in_spec = True
        for name, pair in self.program.modules.items():
            self.module_name = name
            if pair.interface is not None:
                self.module = pair.interface
                self.in_interface_spec = True
                self.func_names = set(self.interface_sigs[name])
                self._check_module_notations(pair.interface)
                self._check_module_specs(pair.interface.specs)
            if pair.source is pair.interface:
                continue
            self.module = pair.source
            self.in_interface_spec = False
            self.func_names = set(self.source_sigs[name])
            self.notations = {}
            self.notation_arity = {}
            self._check_module_specs(pair.source.specs)
        self.in_spec = False
        self.in_interface_spec = False

    def _interface_only(self, module: Module) -> bool:
        pair = self.program.modules.get(self.module_name)
        return (
            pair is not None
            and pair.source is module
            and pair.interface is module
        )

    def _checking_interface_module(self) -> bool:
        return self.module is not None and (
            self._interface_only(self.module) or self.in_interface_spec
        )

    def _check_module_notations(self, module: Module) -> None:
        self.notations = {}
        self.notation_arity = {}
        sigs = self.interface_sigs.get(self.module_name, {})
        for decl in module.notations:
            if not decl.symbol:
                self._report(decl.span, "notation symbol is empty")
                continue
            if decl.symbol in self.notations:
                self._report(decl.span, f"notation {decl.symbol} is already defined")
                continue
            try:
                tokens = [
                    token
                    for token in lex(decl.symbol, module.path)
                    if token.kind not in {"newline", "eof", "indent", "dedent"}
                ]
            except LocatedError:
                tokens = []
            if (
                len(tokens) != 1
                or tokens[0].kind != "symbol"
                or tokens[0].value != decl.symbol
            ):
                self._report(
                    decl.span,
                    f"notation symbol {decl.symbol} is not a single operator symbol",
                )
                continue
            if decl.symbol not in SYMBOL_LATEX:
                self._report(
                    decl.span,
                    f"notation symbol {decl.symbol} is not in the LaTeX allowlist",
                )
                continue
            sig = sigs.get(decl.target)
            if sig is None:
                self._report(
                    decl.target_span,
                    f"unknown function {decl.target}",
                )
                continue
            arity = len(sig.params)
            if arity not in {0, 1, 2}:
                self._report(
                    decl.target_span,
                    f"notation {decl.symbol} needs a target with 0, 1, or 2 parameters, "
                    f"found {arity}",
                )
                continue
            self.notations[decl.symbol] = decl
            self.notation_arity[decl.symbol] = arity

    def _check_module_specs(self, specs: list[SpecDecl]) -> None:
        seen: set[str] = set()
        for spec in specs:
            if spec.name in seen:
                self._report(spec.span, f"{spec.kind} {spec.name} is already defined")
            seen.add(spec.name)
            frame = Frame({}, set())
            param_seen: set[str] = set()
            for param in spec.params:
                if param.name in param_seen:
                    self._report(param.span, f"parameter {param.name} is repeated")
                    continue
                param_seen.add(param.name)
                ty = self._resolve_type(param.type, is_interface=self.in_interface_spec)
                frame.types[param.name] = ty
                frame.assigned.add(param.name)
            self.frames = [frame]
            if (
                spec.kind == "axiom"
                and self.in_interface_spec
                and isinstance(spec.body, StringLit)
            ):
                if spec.params or spec.quantifier:
                    self._report(spec.span, "escape axiom cannot have parameters")
                if spec.body.value == "":
                    self._report(spec.body.span, "escape needs a reason string")
                spec.body.ty = "string"
                continue
            body_ty = self._check_expr(spec.body)
            self._expect(body_ty, "bool", spec.body.span)

    def _register_domains(self, module_name: str, module: Module) -> None:
        seen = (
            set(self.interface_structs[module_name])
            | set(self.interface_enums[module_name])
            | set(PRIMITIVES)
            | {"Nat", "Bool"}
        )
        dest = self.interface_domains[module_name]
        for decl in module.domains or []:
            if decl.name in seen or decl.name in dest:
                self._report(decl.span, f"type {decl.name} is already defined")
            else:
                dest.add(decl.name)

    def _register_types(
        self,
        module_name: str,
        module: Module,
        structs_dest: dict[str, StructInfo],
        enums_dest: dict[str, EnumInfo],
    ) -> None:
        seen: set[str] = set()
        for decl in module.structs:
            if decl.name in PRIMITIVES or decl.name in seen:
                self._report(decl.span, f"type {decl.name} is already defined")
            else:
                seen.add(decl.name)
                structs_dest[decl.name] = StructInfo(module_name, decl.name, [], decl)
        for decl in module.enums:
            if decl.name in PRIMITIVES or decl.name in seen:
                self._report(decl.span, f"type {decl.name} is already defined")
            else:
                seen.add(decl.name)
                variants: list[str] = []
                v_seen: set[str] = set()
                for variant in decl.variants:
                    if variant.name in v_seen:
                        self._report(
                            variant.span, f"variant {variant.name} is repeated"
                        )
                    else:
                        v_seen.add(variant.name)
                        variants.append(variant.name)
                enums_dest[decl.name] = EnumInfo(
                    module_name, decl.name, variants, decl
                )

    def _resolve_struct_fields(
        self,
        decls: list[StructDecl],
        dest: dict[str, StructInfo],
        is_interface: bool,
    ) -> None:
        for decl in decls:
            info = dest.get(decl.name)
            if info is None or info.decl is not decl:
                continue
            fields: list[tuple[str, str]] = []
            seen: set[str] = set()
            for field in decl.fields:
                if field.name in seen:
                    self._report(field.span, f"field {field.name} is repeated")
                    continue
                seen.add(field.name)
                ty = self._resolve_type(field.type, is_interface=is_interface)
                fields.append((field.name, ty))
            info.fields = fields

    def _match_interface_types(self, module_name: str, iface: Module) -> None:
        src_structs = self.source_structs[module_name]
        for decl in iface.structs:
            found = src_structs.get(decl.name)
            if found is None:
                self._report(
                    decl.span,
                    f"{module_name}.lmi declares struct {decl.name} "
                    f"but {module_name}.lm does not define it",
                )
                continue
            if not _same_struct(found.decl, decl):
                self._report(
                    found.decl.span,
                    f"struct {decl.name} does not match {module_name}.lmi",
                )
        src_enums = self.source_enums[module_name]
        for decl in iface.enums:
            found = src_enums.get(decl.name)
            if found is None:
                self._report(
                    decl.span,
                    f"{module_name}.lmi declares enum {decl.name} "
                    f"but {module_name}.lm does not define it",
                )
                continue
            if not _same_enum(found.decl, decl):
                self._report(
                    found.decl.span,
                    f"enum {decl.name} does not match {module_name}.lmi",
                )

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
        is_interface: bool,
    ) -> None:
        seen: set[str] = set()
        names = set(func_names)
        for func in funcs:
            if func.name in seen:
                self._report(func.span, f"function {func.name} is already defined")
            seen.add(func.name)
            sig = self._make_sig(func, names, is_interface=is_interface)
            self.func_sigs[id(func)] = sig
            if func.name not in dest:
                dest[func.name] = sig

    def _make_sig(
        self, func: Func, func_names: set[str], is_interface: bool
    ) -> Sig:
        params: list[tuple[str, str]] = []
        seen: set[str] = set()
        for param in func.params:
            if param.name in seen:
                self._report(param.span, f"parameter {param.name} is repeated")
            else:
                seen.add(param.name)
                if param.name in func_names:
                    self._report(param.span, f"{param.name} is already a function")
                params.append(
                    (
                        param.name,
                        self._resolve_type(param.type, is_interface=is_interface),
                    )
                )
        ret = self._resolve_type(func.ret, is_interface=is_interface)
        if is_slice_type(ret):
            self._report(func.ret.span, "cannot return a slice from a function")
            ret = ERROR
        if is_option_type(ret) and is_slice_type(option_elem(ret)):
            self._report(func.ret.span, "option of a slice is not allowed")
            ret = ERROR
        return Sig(params, ret, func)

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
        if module_name != self.program.entry or self._interface_only(module):
            if mains and module_name != self.program.entry:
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
        self.current_func = func.name
        if (self.module_name, func.name) in self.recursive and func.decreases is None:
            self._report(func.span, f"recursive function {func.name} needs a decreases measure")
        if func.decreases is not None:
            ty = self._check_expr(func.decreases)
            self._expect(ty, "i32", func.decreases.span)
            bad = _unsupported_measure(func.decreases)
            if bad is not None:
                self._report(bad.span, "decreases measure must be an integer expression")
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
        elif isinstance(stmt, While):
            self._check_while(stmt)
        elif isinstance(stmt, Forever):
            self._check_forever(stmt)
        elif isinstance(stmt, Escape):
            self._check_escape(stmt)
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
        declared = (
            self._resolve_type(stmt.type, is_interface=False)
            if stmt.type is not None
            else None
        )
        init_ty = (
            self._check_expr(stmt.init, expected=declared)
            if stmt.init is not None
            else None
        )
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
        expected = found[0] if found is not None else None
        ty = self._check_expr(stmt.expr, expected=expected)
        if found is None:
            self._report(stmt.span, f"{stmt.name} is not declared")
            return
        var_ty, frame = found
        self._expect(ty, var_ty, stmt.expr.span)
        frame.assigned.add(stmt.name)

    def _check_return(self, stmt: Return) -> None:
        ty = self._check_expr(stmt.expr, expected=self.ret)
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

    def _check_while(self, stmt: While) -> None:
        self._report(
            stmt.span,
            "while is not allowed; see docs/WHILE.md",
        )
        cond_ty = self._check_expr(stmt.cond)
        self._expect(cond_ty, "bool", stmt.cond.span)
        snap = self._snapshot()
        self.frames.append(Frame({}, set()))
        self._check_stmts(stmt.body)
        self.frames.pop()
        self._restore(snap)

    def _check_forever(self, stmt: Forever) -> None:
        if self.in_forever:
            self._report(stmt.span, "forever cannot be nested")
        if self.in_escape:
            self._report(stmt.span, "escape cannot wrap forever")
        prev = self.in_forever
        self.in_forever = True
        self.frames.append(Frame({}, set()))
        self._check_stmts(stmt.body)
        self.frames.pop()
        self.in_forever = prev

    def _check_escape(self, stmt: Escape) -> None:
        if not self.allow_escape:
            self._report(stmt.span, "escape is rejected unless the module declares escapes")
        if stmt.reason == "":
            self._report(stmt.span, "escape needs a reason string")
        if self.in_forever:
            self._report(stmt.span, "forever body must be total")
        prev = self.in_escape
        self.in_escape = True
        self.frames.append(Frame({}, set()))
        self._check_stmts(stmt.body)
        self.frames.pop()
        self.in_escape = prev

    def _check_expr_stmt(self, stmt: ExprStmt) -> None:
        if not isinstance(stmt.expr, Call):
            self._report(stmt.span, "expected a function call")
            return
        expecteds = self._call_arg_expected(stmt.expr)
        types: dict[int, str] = {}
        for index, arg in enumerate(stmt.expr.args):
            expected = expecteds[index] if index < len(expecteds) else None
            types[id(arg)] = self._check_expr(arg, expected=expected)
        self._check_call(stmt.expr, need_value=False, types=types)

    def _check_expr(self, expr: Expr, expected: str | None = None) -> str:
        if isinstance(expr, Fold):
            return self._check_fold(expr)
        if isinstance(expr, SpecQuant):
            return self._check_spec_quant(expr)
        types: dict[int, str] = {}
        expected_for: dict[int, str | None] = {id(expr): expected}
        order: list[Expr] = []
        stack = [expr]
        while stack:
            node = stack.pop()
            order.append(node)
            for child, child_expected in self._child_expected(node, expected_for[id(node)]):
                expected_for[id(child)] = child_expected
                stack.append(child)
        for node in reversed(order):
            types[id(node)] = self._check_node(node, expected_for[id(node)], types)
        return types[id(expr)]

    def _child_expected(
        self, expr: Expr, expected: str | None
    ) -> list[tuple[Expr, str | None]]:
        if isinstance(expr, Unary):
            return [(expr.expr, None)]
        if isinstance(expr, Binary):
            return [(expr.left, None), (expr.right, None)]
        if isinstance(expr, Call):
            if self.in_spec and isinstance(expr.callee, Name) and expr.callee.name == "print":
                return []
            expecteds = self._call_arg_expected(expr)
            return [
                (arg, expecteds[index] if index < len(expecteds) else None)
                for index, arg in enumerate(expr.args)
            ]
        if isinstance(expr, FieldAccess):
            if self._enum_variant_access(expr):
                return []
            return [(expr.target, None)]
        if isinstance(expr, StructLit):
            info = self._struct_info_quiet(expr.module, expr.name)
            fields = dict(info.fields) if info is not None else {}
            return [(value, fields.get(name)) for name, value, _span in expr.fields]
        if isinstance(expr, SliceLit):
            elem = slice_elem(expected) if expected is not None and is_slice_type(expected) else None
            return [(item, elem) for item in expr.elements]
        if isinstance(expr, Index):
            return [(expr.target, None), (expr.index, None)]
        if isinstance(expr, NotationPrefix):
            expecteds = self._notation_arg_expected(expr, 1)
            return [(expr.expr, expecteds[0] if expecteds else None)]
        if isinstance(expr, NotationInfix):
            expecteds = self._notation_arg_expected(expr, 2)
            left = expecteds[0] if len(expecteds) > 0 else None
            right = expecteds[1] if len(expecteds) > 1 else None
            return [(expr.left, left), (expr.right, right)]
        if isinstance(expr, Range):
            return [(expr.start, "i32"), (expr.end, "i32")]
        if isinstance(expr, Fold):
            return []
        if isinstance(expr, SpecQuant):
            return []
        return []

    def _check_node(
        self, expr: Expr, expected: str | None, types: dict[int, str]
    ) -> str:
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
            return self._check_unary(expr, types)
        if isinstance(expr, Binary):
            return self._check_binary(expr, types)
        if isinstance(expr, Call):
            return self._check_call(expr, need_value=True, types=types)
        if isinstance(expr, FieldAccess):
            return self._check_field_access(expr, types)
        if isinstance(expr, StructLit):
            return self._check_struct_lit(expr, types)
        if isinstance(expr, SliceLit):
            return self._check_slice_lit(expr, types, expected=expected)
        if isinstance(expr, Index):
            return self._check_index(expr, types)
        if isinstance(expr, NotationAtom):
            return self._check_notation(expr, [], 0, types)
        if isinstance(expr, NotationPrefix):
            return self._check_notation(expr, [expr.expr], 1, types)
        if isinstance(expr, NotationInfix):
            return self._check_notation(expr, [expr.left, expr.right], 2, types)
        if isinstance(expr, Range):
            ok = types[id(expr.start)] == "i32" and types[id(expr.end)] == "i32"
            expr.ty = "range" if ok else ERROR
            return expr.ty
        if isinstance(expr, Fold):
            return self._check_fold(expr)
        if isinstance(expr, SpecQuant):
            return self._check_spec_quant(expr)
        if isinstance(expr, NoneLit):
            if expected is None or not is_option_type(expected):
                self._report(expr.span, "none needs an option type")
                expr.ty = ERROR
                return ERROR
            expr.ty = expected
            return expected
        raise AssertionError(type(expr))

    def _check_int(self, expr: IntLit) -> str:
        if expr.value < 0 or expr.value > 2147483648:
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

    def _check_unary(self, expr: Unary, types: dict[int, str]) -> str:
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
            ty = self._expect(types[id(expr.expr)], "i32", expr.expr.span)
            expr.ty = ty
            return ty
        if expr.op == "!":
            ty = self._expect(types[id(expr.expr)], "bool", expr.expr.span)
            result = "bool" if ty == "bool" else ERROR
            expr.ty = result
            return result
        raise AssertionError(expr.op)

    def _check_binary(self, expr: Binary, types: dict[int, str]) -> str:
        left = types[id(expr.left)]
        right = types[id(expr.right)]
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
        if expr.op in {"&&", "||", "=>", "<=>"}:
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
            self._report(
                expr.span,
                f"expected {format_type(left, self.module_name)}, "
                f"found {format_type(right, self.module_name)}",
            )
            expr.ty = ERROR
            return ERROR
        if (
            left not in {"i32", "bool"}
            and not is_enum_type(left)
            and not is_option_type(left)
            and not is_domain_type(left)
        ):
            if left == "string":
                self._report(expr.span, "cannot compare strings")
            else:
                self._report(
                    expr.span,
                    f"cannot compare {format_type(left, self.module_name)}",
                )
            expr.ty = ERROR
            return ERROR
        expr.ty = "bool"
        return "bool"

    def _check_field_access(self, expr: FieldAccess, types: dict[int, str]) -> str:
        # Local enum variant: EnumName.Variant
        if isinstance(expr.target, Name) and self._lookup(expr.target.name) is None:
            enum_map = (
                self.interface_enums[self.module_name]
                if self.in_interface_spec
                else self.source_enums[self.module_name]
            )
            info = enum_map.get(expr.target.name)
            if info is not None:
                if expr.field not in info.variants:
                    self._report(
                        expr.span,
                        f"enum {info.name} has no variant {expr.field}",
                    )
                    expr.ty = ERROR
                    return ERROR
                expr.enum_variant = (info.module, info.name, expr.field)
                expr.ty = f"enum:{info.module}:{info.name}"
                return expr.ty

        # Imported enum variant: mod.EnumName.Variant
        if (
            isinstance(expr.target, FieldAccess)
            and isinstance(expr.target.target, Name)
            and self._lookup(expr.target.target.name) is None
        ):
            mod_name = expr.target.target.name
            imported = {name for name, _span in self._current_module().uses}
            if mod_name in imported:
                info = self.interface_enums.get(mod_name, {}).get(expr.target.field)
                if info is None:
                    self._report(
                        expr.target.span,
                        f"{mod_name}.lmi does not declare enum {expr.target.field}",
                    )
                    expr.ty = ERROR
                    return ERROR
                if expr.field not in info.variants:
                    self._report(
                        expr.span,
                        f"enum {mod_name}.{info.name} has no variant {expr.field}",
                    )
                    expr.ty = ERROR
                    return ERROR
                expr.enum_variant = (info.module, info.name, expr.field)
                expr.ty = f"enum:{info.module}:{info.name}"
                return expr.ty

        target_ty = types[id(expr.target)]
        if target_ty == ERROR:
            expr.ty = ERROR
            return ERROR
        if not is_struct_type(target_ty):
            self._report(
                expr.span,
                f"cannot access field {expr.field} on "
                f"{format_type(target_ty, self.module_name)}",
            )
            expr.ty = ERROR
            return ERROR
        mod, struct_name = parse_named_type(target_ty)
        info = self.source_structs.get(mod, {}).get(struct_name)
        if info is None:
            info = self.interface_structs.get(mod, {}).get(struct_name)
        if info is None:
            expr.ty = ERROR
            return ERROR
        for fname, fty in info.fields:
            if fname == expr.field:
                expr.ty = fty
                return fty
        self._report(expr.span, f"struct {struct_name} has no field {expr.field}")
        expr.ty = ERROR
        return ERROR

    def _check_struct_lit(self, expr: StructLit, types: dict[int, str]) -> str:
        info = self._lookup_struct(expr.module, expr.name, expr.span)
        if info is None:
            expr.ty = ERROR
            return ERROR
        expected_fields = dict(info.fields)
        seen: set[str] = set()
        ok = True
        for fname, val, fspan in expr.fields:
            if fname in seen:
                self._report(fspan, f"field {fname} is repeated")
                ok = False
                continue
            seen.add(fname)
            if fname not in expected_fields:
                self._report(fspan, f"struct {info.name} has no field {fname}")
                ok = False
                continue
            val_ty = types[id(val)]
            if self._expect(val_ty, expected_fields[fname], val.span) == ERROR:
                ok = False
        for fname, _fty in info.fields:
            if fname not in seen:
                self._report(
                    expr.span, f"struct {info.name} is missing field {fname}"
                )
                ok = False
        expr.ty = f"struct:{info.module}:{info.name}" if ok else ERROR
        return expr.ty

    def _check_slice_lit(
        self, expr: SliceLit, types: dict[int, str], expected: str | None = None
    ) -> str:
        expected_elem = (
            slice_elem(expected)
            if expected is not None and is_slice_type(expected)
            else None
        )
        if not expr.elements:
            if expected is not None and is_slice_type(expected):
                expr.ty = expected
                return expected
            self._report(expr.span, "empty slice needs a type")
            expr.ty = ERROR
            return ERROR
        first_ty = types[id(expr.elements[0])]
        elem_ty = expected_elem if expected_elem is not None else first_ty
        ok = self._expect(first_ty, elem_ty, expr.elements[0].span) != ERROR
        for elem in expr.elements[1:]:
            ty = types[id(elem)]
            if self._expect(ty, elem_ty, elem.span) == ERROR:
                ok = False
        if not ok or elem_ty == ERROR:
            expr.ty = ERROR
            return ERROR
        expr.ty = f"[]{elem_ty}"
        return expr.ty

    def _check_index(self, expr: Index, types: dict[int, str]) -> str:
        target_ty = types[id(expr.target)]
        idx_ty = types[id(expr.index)]
        idx_ok = self._expect(idx_ty, "i32", expr.index.span) == "i32"
        if target_ty == ERROR:
            expr.ty = ERROR
            return ERROR
        if not is_slice_type(target_ty):
            self._report(
                expr.target.span,
                f"cannot index {format_type(target_ty, self.module_name)}",
            )
            expr.ty = ERROR
            return ERROR
        if not idx_ok:
            expr.ty = ERROR
            return ERROR
        expr.ty = slice_elem(target_ty)
        return expr.ty

    def _check_call(self, expr: Call, need_value: bool, types: dict[int, str] | None) -> str:
        callee = expr.callee
        if isinstance(callee, Name) and callee.name == "print":
            if self.in_spec:
                self._report(expr.span, "print cannot be used in a specification")
                expr.ty = ERROR
                return ERROR
            return self._check_print(expr, need_value, types)
        if isinstance(callee, Name) and callee.name == "len":
            return self._check_len(expr, types)
        if isinstance(callee, Name) and callee.name in {"some", "is_some", "get"}:
            return self._check_option_builtin(expr, callee.name, types)
        if isinstance(callee, Name):
            sigs = (
                self.interface_sigs.get(self.module_name, {})
                if self.in_interface_spec
                else self.source_sigs.get(self.module_name, {})
            )
            sig = sigs.get(callee.name)
            if sig is None:
                self._report(callee.span, f"unknown function {callee.name}")
                expr.ty = ERROR
                return ERROR
            return self._check_resolved(expr, sig, callee.name, types)
        if isinstance(callee, Select):
            return self._check_select(expr, callee, types)
        raise AssertionError(type(callee))

    def _check_len(self, expr: Call, types: dict[int, str] | None) -> str:
        if len(expr.args) != 1:
            self._report(
                expr.span,
                f"len expects {_arguments(1)}, found {_arguments(len(expr.args))}",
            )
            expr.ty = ERROR
            return ERROR
        ty = types[id(expr.args[0])] if types is not None else ERROR
        if ty == ERROR:
            expr.ty = ERROR
            return ERROR
        if not is_slice_type(ty):
            self._report(
                expr.args[0].span,
                f"len expects a slice, found {format_type(ty, self.module_name)}",
            )
            expr.ty = ERROR
            return ERROR
        expr.ty = "i32"
        return "i32"

    def _check_print(self, expr: Call, need_value: bool, types: dict[int, str] | None) -> str:
        if len(expr.args) != 1:
            self._report(
                expr.span,
                f"print expects {_arguments(1)}, found {_arguments(len(expr.args))}",
            )
            expr.ty = ERROR
            return ERROR
        ty = types[id(expr.args[0])] if types is not None else ERROR
        if need_value:
            self._report(expr.span, "print does not return a value")
            expr.ty = ERROR
            return ERROR
        if ty == ERROR:
            expr.ty = ERROR
            return ERROR
        if ty not in PRIMITIVES:
            self._report(
                expr.args[0].span,
                f"print cannot take {format_type(ty, self.module_name)}",
            )
            expr.ty = ERROR
            return ERROR
        expr.ty = "unit"
        return "unit"

    def _check_select(self, expr: Call, select: Select, types: dict[int, str] | None) -> str:
        imported = {name for name, _span in self._current_module().uses}
        if select.module not in imported:
            self._report(select.span, f"unknown module {select.module}")
            expr.ty = ERROR
            return ERROR
        sig = self.interface_sigs.get(select.module, {}).get(select.name)
        if sig is None:
            self._report(
                select.span,
                f"{select.module}.lmi does not declare {select.name}",
            )
            expr.ty = ERROR
            return ERROR
        label = f"{select.module}.{select.name}"
        return self._check_resolved(expr, sig, label, types)

    def _check_resolved(
        self, expr: Call, sig: Sig, label: str, types: dict[int, str] | None
    ) -> str:
        if len(expr.args) != len(sig.params):
            self._report(
                expr.span,
                f"{label} expects {_arguments(len(sig.params))}, found {_arguments(len(expr.args))}",
            )
            expr.ty = ERROR
            return ERROR
        ok = True
        for arg, (_name, ty) in zip(expr.args, sig.params):
            found = types[id(arg)] if types is not None else ERROR
            if self._expect(found, ty, arg.span) == ERROR:
                ok = False
        expr.ty = sig.ret if ok and sig.ret != ERROR else ERROR
        return expr.ty

    def _check_notation(
        self,
        expr: NotationAtom | NotationPrefix | NotationInfix,
        args: list[Expr],
        form_arity: int,
        types: dict[int, str],
    ) -> str:
        if not self.in_spec:
            self._report(expr.span, "notation is only allowed in a specification")
            expr.ty = ERROR
            return ERROR
        decl = self.notations.get(expr.symbol)
        if decl is None:
            self._report(expr.span, f"unknown notation {expr.symbol}")
            expr.ty = ERROR
            return ERROR
        wanted = self.notation_arity[expr.symbol]
        if form_arity != wanted:
            self._report(
                expr.span,
                f"notation {expr.symbol} expects {_parameters(wanted)}, "
                f"found {_form_name(form_arity)}",
            )
            expr.ty = ERROR
            return ERROR
        sigs = self.interface_sigs.get(self.module_name, {})
        sig = sigs.get(decl.target)
        if sig is None:
            self._report(expr.span, f"unknown function {decl.target}")
            expr.ty = ERROR
            return ERROR
        call = Call(Name(decl.target, expr.span), args, expr.span)
        ty = self._check_resolved(call, sig, decl.target, types)
        expr.ty = ty
        return ty

    def _call_arg_expected(self, expr: Call) -> list[str | None]:
        callee = expr.callee
        if isinstance(callee, Name) and callee.name in {"print", "len", "some", "is_some", "get"}:
            return [None] * len(expr.args)
        sig: Sig | None = None
        if isinstance(callee, Name):
            sigs = (
                self.interface_sigs.get(self.module_name, {})
                if self.in_interface_spec
                else self.source_sigs.get(self.module_name, {})
            )
            sig = sigs.get(callee.name)
        elif isinstance(callee, Select):
            imported = {name for name, _span in self._current_module().uses}
            if callee.module in imported:
                sig = self.interface_sigs.get(callee.module, {}).get(callee.name)
        if sig is None or len(expr.args) != len(sig.params):
            return [None] * len(expr.args)
        return [ty for _name, ty in sig.params]

    def _notation_arg_expected(
        self, expr: NotationPrefix | NotationInfix, form_arity: int
    ) -> list[str | None]:
        if not self.in_spec:
            return [None] * form_arity
        decl = self.notations.get(expr.symbol)
        if decl is None or self.notation_arity.get(expr.symbol) != form_arity:
            return [None] * form_arity
        sig = self.interface_sigs.get(self.module_name, {}).get(decl.target)
        if sig is None or len(sig.params) != form_arity:
            return [None] * form_arity
        return [ty for _name, ty in sig.params]

    def _enum_variant_access(self, expr: FieldAccess) -> bool:
        if isinstance(expr.target, Name) and self._lookup(expr.target.name) is None:
            enum_map = (
                self.interface_enums[self.module_name]
                if self.in_interface_spec
                else self.source_enums[self.module_name]
            )
            return expr.target.name in enum_map
        if (
            isinstance(expr.target, FieldAccess)
            and isinstance(expr.target.target, Name)
            and self._lookup(expr.target.target.name) is None
        ):
            imported = {name for name, _span in self._current_module().uses}
            return expr.target.target.name in imported
        return False

    def _struct_info_quiet(self, module: str | None, name: str) -> StructInfo | None:
        if module is None:
            struct_map = (
                self.interface_structs[self.module_name]
                if self.in_interface_spec
                else self.source_structs[self.module_name]
            )
            return struct_map.get(name)
        imported = {mod for mod, _span in self._current_module().uses}
        if module not in imported:
            return None
        return self.interface_structs.get(module, {}).get(name)

    def _lookup_struct(
        self, module: str | None, name: str, span: Span
    ) -> StructInfo | None:
        if module is None:
            struct_map = (
                self.interface_structs[self.module_name]
                if self.in_interface_spec
                else self.source_structs[self.module_name]
            )
            info = struct_map.get(name)
            if info is None:
                self._report(span, f"unknown struct {name}")
            return info
        imported = {mod for mod, _span in self._current_module().uses}
        if module not in imported:
            self._report(span, f"unknown module {module}")
            return None
        info = self.interface_structs.get(module, {}).get(name)
        if info is None:
            self._report(span, f"{module}.lmi does not declare struct {name}")
        return info

    def _resolve_type(self, type_ref: TypeRef, is_interface: bool = False) -> str:
        base: str
        if type_ref.module is not None:
            imported = {name for name, _span in self._current_module().uses}
            if type_ref.module not in imported:
                self._report(type_ref.span, f"unknown module {type_ref.module}")
                return ERROR
            if type_ref.name in self.interface_structs.get(type_ref.module, {}):
                base = f"struct:{type_ref.module}:{type_ref.name}"
            elif type_ref.name in self.interface_enums.get(type_ref.module, {}):
                base = f"enum:{type_ref.module}:{type_ref.name}"
            else:
                self._report(
                    type_ref.span,
                    f"{type_ref.module}.lmi does not declare type {type_ref.name}",
                )
                return ERROR
        elif type_ref.name in PRIMITIVES:
            base = type_ref.name
        elif type_ref.name == "Nat" and type_ref.module is None:
            if not self.in_spec and not is_interface and not self._checking_interface_module():
                self._report(type_ref.span, "Nat is only a specification type")
                return ERROR
            base = "i32"
        elif type_ref.name == "Bool" and type_ref.module is None:
            if not self.in_spec and not is_interface and not self._checking_interface_module():
                self._report(type_ref.span, "Bool is only a specification type")
                return ERROR
            base = "bool"
        elif (
            type_ref.module is None
            and (
                is_interface
                or self.in_interface_spec
                or self._checking_interface_module()
            )
            and type_ref.name in self.interface_domains.get(self.module_name, set())
        ):
            base = f"domain:{type_ref.name}"
        else:
            structs = (
                self.interface_structs[self.module_name]
                if is_interface
                else self.source_structs[self.module_name]
            )
            enums = (
                self.interface_enums[self.module_name]
                if is_interface
                else self.source_enums[self.module_name]
            )
            if type_ref.name in structs:
                base = f"struct:{self.module_name}:{type_ref.name}"
            elif type_ref.name in enums:
                base = f"enum:{self.module_name}:{type_ref.name}"
            else:
                self._report(type_ref.span, f"unknown type {type_ref.display()}")
                return ERROR
        if type_ref.is_option:
            if type_ref.is_slice:
                self._report(type_ref.span, "option of a slice is not allowed")
                return ERROR
            return f"?{base}"
        return f"[]{base}" if type_ref.is_slice else base

    def _expect(self, found: str, wanted: str, span: Span) -> str:
        if found == ERROR or wanted == ERROR:
            return ERROR
        if found != wanted:
            self._report(
                span,
                f"expected {format_type(wanted, self.module_name)}, "
                f"found {format_type(found, self.module_name)}",
            )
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

    def _check_spec_quant(self, expr: SpecQuant) -> str:
        if not self.in_spec:
            self._report(expr.span, "a specification quantifier is only allowed in a specification")
            expr.ty = ERROR
            return ERROR
        frame = Frame({}, set())
        seen: set[str] = set()
        for param in expr.params:
            if param.name in seen:
                self._report(param.span, f"parameter {param.name} is repeated")
                continue
            seen.add(param.name)
            ty = self._resolve_type(param.type, is_interface=self.in_interface_spec)
            frame.types[param.name] = ty
            frame.assigned.add(param.name)
        self.frames.append(frame)
        body_ty = self._check_expr(expr.body)
        self.frames.pop()
        self._expect(body_ty, "bool", expr.body.span)
        expr.ty = "bool" if body_ty == "bool" else ERROR
        return expr.ty

    def _check_fold(self, expr: Fold) -> str:
        if self.in_escape and expr.op == "first":
            self._report(expr.span, "escape cannot wrap first")
        domain_ty = self._check_expr(expr.domain)
        elem = ERROR
        if isinstance(expr.domain, Range):
            elem = "i32" if domain_ty == "range" else ERROR
        elif is_slice_type(domain_ty):
            elem = slice_elem(domain_ty)
        elif domain_ty != ERROR:
            self._report(expr.domain.span, "fold domain must be a range or a slice")
        expr.elem_ty = elem
        self.frames.append(Frame({expr.name: elem}, {expr.name}))
        body_ty = self._check_expr(expr.body)
        self.frames.pop()
        if expr.op in {"sum", "prod", "max", "min"}:
            self._expect(body_ty, "i32", expr.body.span)
            expr.ty = "i32" if body_ty == "i32" and elem != ERROR else ERROR
            return expr.ty
        if expr.op in {"forall", "exists"}:
            self._expect(body_ty, "bool", expr.body.span)
            expr.ty = "bool" if body_ty == "bool" and elem != ERROR else ERROR
            return expr.ty
        if expr.op == "first":
            self._expect(body_ty, "bool", expr.body.span)
            if elem == ERROR or body_ty != "bool" or is_slice_type(elem) or is_option_type(elem):
                expr.ty = ERROR
                return ERROR
            expr.ty = f"?{elem}"
            return expr.ty
        raise AssertionError(expr.op)

    def _check_option_builtin(
        self, expr: Call, name: str, types: dict[int, str] | None
    ) -> str:
        if len(expr.args) != 1:
            self._report(expr.span, f"{name} expects 1 argument, found {len(expr.args)} arguments")
            expr.ty = ERROR
            return ERROR
        ty = types[id(expr.args[0])] if types is not None else ERROR
        if name == "some":
            if ty == ERROR or is_slice_type(ty) or is_option_type(ty):
                self._report(expr.args[0].span, "some expects a non-option value")
                expr.ty = ERROR
                return ERROR
            expr.ty = f"?{ty}"
            return expr.ty
        if not is_option_type(ty):
            self._report(expr.args[0].span, f"{name} expects an option")
            expr.ty = ERROR
            return ERROR
        expr.ty = "bool" if name == "is_some" else option_elem(ty)
        return expr.ty

    def _check_interface_escapes(self, name: str, pair: ModulePair) -> None:
        if pair.interface is None:
            return
        unused = interface_escape_reasons(pair.interface)
        self.module = pair.source
        self.module_name = name
        for stmt in source_escapes(pair.source):
            if stmt.reason in unused:
                unused.remove(stmt.reason)
            else:
                self._report(stmt.span, "escape needs a matching axiom in the interface")

    def _mark_recursive(self) -> None:
        self.recursive = set(cyclic_functions(self.program))

    def _check_forever_placement(self, module_name: str, module: Module) -> None:
        found: list[Forever] = []
        for func in module.funcs:
            found.extend(_forever_nodes(func.body or []))
        if not found:
            return
        entry = module_name == self.program.entry
        mains = [func for func in module.funcs if func.name == "main"]
        for node in found:
            if not entry or not mains:
                self._report(node.span, "forever is only allowed in the program entry point")
                continue
            owner = next((func for func in module.funcs if node in _forever_nodes(func.body or [])), None)
            if owner is None or owner.name != "main":
                self._report(node.span, "forever is only allowed in the program entry point")

    def _report(self, span: Span, message: str) -> None:
        self.diagnostics.append(
            Diagnostic(span.path, span.line, span.column, message)
        )


def _arguments(count: int) -> str:
    noun = "argument" if count == 1 else "arguments"
    return f"{count} {noun}"


def _parameters(count: int) -> str:
    noun = "parameter" if count == 1 else "parameters"
    return f"{count} {noun}"


def _form_name(arity: int) -> str:
    if arity == 0:
        return "an atom"
    if arity == 1:
        return "a prefix form"
    if arity == 2:
        return "an infix form"
    raise AssertionError(arity)


def _same_written(source: Func, interface: Func) -> bool:
    if source.ret.display() != interface.ret.display():
        return False
    if len(source.params) != len(interface.params):
        return False
    for left, right in zip(source.params, interface.params):
        if left.name != right.name or left.type.display() != right.type.display():
            return False
    return True


def _same_struct(source: StructDecl, interface: StructDecl) -> bool:
    if len(source.fields) != len(interface.fields):
        return False
    for left, right in zip(source.fields, interface.fields):
        if left.name != right.name or left.type.display() != right.type.display():
            return False
    return True


def _same_enum(source: EnumDecl, interface: EnumDecl) -> bool:
    if len(source.variants) != len(interface.variants):
        return False
    for left, right in zip(source.variants, interface.variants):
        if left.name != right.name:
            return False
    return True


def _format_func(func: Func) -> str:
    params = ", ".join(
        f"{param.name}: {param.type.display()}" for param in func.params
    )
    return f"fn {func.name}({params}) -> {func.ret.display()}"


def _const_int(expr: Expr) -> int | None:
    if isinstance(expr, IntLit):
        return expr.value
    if isinstance(expr, Unary) and expr.op == "-" and isinstance(expr.expr, IntLit):
        return -expr.expr.value
    return None


def _stmt_returns(stmt: Stmt) -> bool:
    if isinstance(stmt, Return):
        return True
    if isinstance(stmt, Forever):
        return True
    if isinstance(stmt, If) and stmt.else_body is not None:
        return _block_returns(stmt.then_body) and _block_returns(stmt.else_body)
    if isinstance(stmt, Escape):
        return _block_returns(stmt.body)
    return False


def _block_returns(stmts: list[Stmt]) -> bool:
    for stmt in stmts:
        if _stmt_returns(stmt):
            return True
    return False


def walk_stmts(stmts: list[Stmt]) -> list[Stmt]:
    out: list[Stmt] = []
    stack = list(reversed(stmts))
    while stack:
        stmt = stack.pop()
        out.append(stmt)
        if isinstance(stmt, If):
            if stmt.else_body is not None:
                stack.extend(reversed(stmt.else_body))
            stack.extend(reversed(stmt.then_body))
        elif isinstance(stmt, (While, Forever, Escape)):
            stack.extend(reversed(stmt.body))
    return out


def _forever_nodes(stmts: list[Stmt]) -> list[Forever]:
    return [stmt for stmt in walk_stmts(stmts) if isinstance(stmt, Forever)]


def source_escapes(module: Module) -> list[Escape]:
    found: list[Escape] = []
    for func in module.funcs:
        for stmt in walk_stmts(func.body or []):
            if isinstance(stmt, Escape):
                found.append(stmt)
    return found


def interface_escape_reasons(module: Module) -> list[str]:
    return [
        spec.body.value
        for spec in module.specs
        if spec.kind == "axiom" and isinstance(spec.body, StringLit)
    ]


def _unsupported_measure(expr: Expr) -> Expr | None:
    stack = [expr]
    while stack:
        node = stack.pop()
        if isinstance(node, (IntLit, Name)):
            continue
        if isinstance(node, Unary):
            stack.append(node.expr)
            continue
        if isinstance(node, Binary):
            stack.append(node.right)
            stack.append(node.left)
            continue
        return node
    return None


def cyclic_functions(program: Program) -> dict[tuple[str, str], int]:
    graph: dict[tuple[str, str], set[tuple[str, str]]] = {}
    for mod_name, pair in program.modules.items():
        for func in pair.source.funcs:
            graph[(mod_name, func.name)] = _called_keys(mod_name, func)
    index = 0
    stack: list[tuple[str, str]] = []
    on_stack: set[tuple[str, str]] = set()
    indices: dict[tuple[str, str], int] = {}
    low: dict[tuple[str, str], int] = {}
    cyclic: dict[tuple[str, str], int] = {}
    component_id = 0

    def strong(node: tuple[str, str]) -> None:
        nonlocal index, component_id
        indices[node] = index
        low[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)
        for nxt in graph.get(node, ()):
            if nxt not in graph:
                continue
            if nxt not in indices:
                strong(nxt)
                low[node] = min(low[node], low[nxt])
            elif nxt in on_stack:
                low[node] = min(low[node], indices[nxt])
        if low[node] != indices[node]:
            return
        component: list[tuple[str, str]] = []
        while True:
            item = stack.pop()
            on_stack.remove(item)
            component.append(item)
            if item == node:
                break
        self_loop = len(component) == 1 and component[0] in graph.get(component[0], ())
        if len(component) > 1 or self_loop:
            for item in component:
                cyclic[item] = component_id
            component_id += 1

    for node in graph:
        if node not in indices:
            strong(node)
    return cyclic


def _called_keys(module_name: str, func: Func) -> set[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()
    exprs: list[Expr] = []
    if func.decreases is not None:
        exprs.append(func.decreases)
    for stmt in walk_stmts(func.body or []):
        if isinstance(stmt, Let) and stmt.init is not None:
            exprs.append(stmt.init)
        elif isinstance(stmt, Assign):
            exprs.append(stmt.expr)
        elif isinstance(stmt, Return):
            exprs.append(stmt.expr)
        elif isinstance(stmt, If):
            exprs.append(stmt.cond)
        elif isinstance(stmt, While):
            exprs.append(stmt.cond)
        elif isinstance(stmt, ExprStmt):
            exprs.append(stmt.expr)
    while exprs:
        expr = exprs.pop()
        if isinstance(expr, Call):
            if isinstance(expr.callee, Name):
                keys.add((module_name, expr.callee.name))
            elif isinstance(expr.callee, Select):
                keys.add((expr.callee.module, expr.callee.name))
            exprs.extend(expr.args)
        elif isinstance(expr, Unary):
            exprs.append(expr.expr)
        elif isinstance(expr, Binary):
            exprs.append(expr.left)
            exprs.append(expr.right)
        elif isinstance(expr, FieldAccess):
            exprs.append(expr.target)
        elif isinstance(expr, StructLit):
            exprs.extend(value for _n, value, _s in expr.fields)
        elif isinstance(expr, SliceLit):
            exprs.extend(expr.elements)
        elif isinstance(expr, Index):
            exprs.append(expr.target)
            exprs.append(expr.index)
        elif isinstance(expr, Range):
            exprs.append(expr.start)
            exprs.append(expr.end)
        elif isinstance(expr, Fold):
            exprs.append(expr.domain)
            exprs.append(expr.body)
        elif isinstance(expr, SpecQuant):
            exprs.append(expr.body)
    return keys
