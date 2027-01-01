"""Check .lmi invariants against program functions."""

from __future__ import annotations

import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from lemma.ast import (
    Assign,
    Binary,
    BoolLit,
    Call,
    Expr,
    Fold,
    Func,
    If,
    IntLit,
    Let,
    LocatedError,
    Module,
    Name,
    Program,
    Return,
    Select,
    SpecDecl,
    SpecQuant,
    Unary,
    While,
    Forever,
    Escape,
    ExprStmt,
    format_diagnostic,
)
from lemma.build import C_FLAGS
from lemma.check import I32_MAX, I32_MIN, verify, verify_interface
from lemma.emit import c_ident, emit_c
from lemma.load import load_program, normalize
from lemma.parse import parse

EXIT_HOLD = 0
EXIT_FAIL = 1
EXIT_PROGRAM = 2
EXIT_SPEC = 3

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "contracts" / "check-contract.json"
PINNED_TREE = "MiniZinc-2.11.1-x86_64-linux-gnu"
NAT_MAX = 2147483647


class ProgramError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class SpecError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class Unsupported(Exception):
    pass


class Trap(Exception):
    pass


class Overflow(Exception):
    def __init__(self, op: str) -> None:
        super().__init__(op)
        self.op = op


class Config:
    def __init__(
        self,
        minizinc_timeout_ms: int,
        minizinc_solver: str,
        bounded_range: int,
        bounded_seed: int,
        bounded_count: int,
    ) -> None:
        self.minizinc_timeout_ms = minizinc_timeout_ms
        self.minizinc_solver = minizinc_solver
        self.bounded_range = bounded_range
        self.bounded_seed = bounded_seed
        self.bounded_count = bounded_count


def run_check_contract_program(
    spec_path: str, program_path: str, config_path: str | None = None
) -> int:
    spec_display = normalize(Path(spec_path))
    program_display = normalize(Path(program_path))
    try:
        spec_text = Path(spec_path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        print(f"{spec_display}:1:1: error: cannot read {spec_display}", file=sys.stderr)
        return EXIT_SPEC
    if Path(spec_path).suffix != ".lmi":
        print(
            f"{spec_display}:1:1: error: check-contract needs an interface file",
            file=sys.stderr,
        )
        return EXIT_SPEC
    if Path(program_path).suffix != ".lm":
        print(
            f"{program_display}:1:1: error: --program needs a .lm source file",
            file=sys.stderr,
        )
        return EXIT_PROGRAM
    try:
        spec = parse(spec_text, spec_display, interface=True)
    except LocatedError as err:
        print(format_diagnostic(err.diagnostic, {spec_display: spec_text}), file=sys.stderr)
        return EXIT_SPEC
    diagnostics = verify_interface(spec)
    if diagnostics:
        sources = {spec_display: spec_text}
        for diagnostic in diagnostics:
            print(format_diagnostic(diagnostic, sources), file=sys.stderr)
        return EXIT_SPEC
    try:
        config = _load_config(config_path)
    except ProgramError as err:
        print(f"error: {err.message}", file=sys.stderr)
        return EXIT_PROGRAM
    loaded = load_program(program_path)
    if loaded.diagnostics or loaded.program is None:
        for diagnostic in loaded.diagnostics:
            print(format_diagnostic(diagnostic, loaded.sources), file=sys.stderr)
        return EXIT_PROGRAM
    program = loaded.program
    body_diagnostics = [
        diagnostic
        for diagnostic in verify(program)
        if diagnostic.message != "program needs fn main() -> i32"
    ]
    if body_diagnostics:
        for diagnostic in body_diagnostics:
            print(format_diagnostic(diagnostic, loaded.sources), file=sys.stderr)
        return EXIT_PROGRAM
    try:
        _match_spec_to_program(spec, program)
        runtime = _Runtime(program)
        results = _check_invariants(spec, program, runtime, config)
    except SpecError as err:
        print(f"error: {err.message}", file=sys.stderr)
        return EXIT_SPEC
    except ProgramError as err:
        print(f"error: {err.message}", file=sys.stderr)
        return EXIT_PROGRAM
    failed = False
    for line in results:
        print(line)
        if ": counterexample" in line:
            failed = True
    return EXIT_FAIL if failed else EXIT_HOLD


def _load_config(config_path: str | None) -> Config:
    path = Path(config_path) if config_path else DEFAULT_CONFIG
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as err:
        raise ProgramError(f"cannot read config {path}: {err}") from err
    if not isinstance(raw, dict):
        raise ProgramError("config must be a JSON object")
    try:
        timeout = int(raw["minizinc_timeout_ms"])
        solver = str(raw["minizinc_solver"])
        bounded_range = int(raw["bounded_range"])
        seed = int(raw["bounded_seed"])
        count = int(raw["bounded_count"])
    except (KeyError, TypeError, ValueError) as err:
        raise ProgramError(f"config is missing a required field: {err}") from err
    if timeout < 1 or bounded_range < 0 or count < 0:
        raise ProgramError("config values are out of range")
    return Config(timeout, solver, bounded_range, seed, count)


def _match_spec_to_program(spec: Module, program: Program) -> None:
    pair = program.modules.get(spec.name)
    if pair is None:
        raise SpecError(f"program has no module {spec.name}")
    source_funcs = {func.name: func for func in pair.source.funcs}
    for func in spec.funcs:
        found = source_funcs.get(func.name)
        if found is None:
            raise SpecError(f"program does not define {func.name}")
        if _sig(func) != _sig(found):
            raise SpecError(f"program signature for {func.name} does not match the spec")
    for inv in spec.specs:
        if inv.kind != "invariant":
            continue
        _require_program_quantifiers(inv)


def _sig(func: Func) -> tuple[tuple[str, ...], str]:
    return tuple(param.type.display() for param in func.params), func.ret.display()


def _require_program_quantifiers(spec: SpecDecl) -> None:
    allowed = {"i32", "Nat", "Bool", "bool"}
    params = list(spec.params)
    _collect_quant_params(spec.body, params)
    for param in params:
        if param.type.module is not None or param.type.is_slice or param.type.is_option:
            raise SpecError(f"invariant {spec.name} needs i32, Nat, or Bool")
        if param.type.name not in allowed:
            raise SpecError(f"invariant {spec.name} needs i32, Nat, or Bool")


def _collect_quant_params(expr: Expr, params: list) -> None:
    if isinstance(expr, SpecQuant):
        params.extend(expr.params)
        _collect_quant_params(expr.body, params)
        return
    if isinstance(expr, Unary):
        _collect_quant_params(expr.expr, params)
        return
    if isinstance(expr, Binary):
        _collect_quant_params(expr.left, params)
        _collect_quant_params(expr.right, params)
        return
    if isinstance(expr, Call):
        for arg in expr.args:
            _collect_quant_params(arg, params)


def _check_invariants(
    spec: Module, program: Program, runtime: _Runtime, config: Config
) -> list[str]:
    lines: list[str] = []
    translator = _Translator(program)
    minizinc = _find_minizinc()
    version = _minizinc_version(minizinc) if minizinc is not None else None
    for inv in spec.specs:
        if inv.kind != "invariant":
            continue
        lines.extend(
            _check_one(inv, translator, runtime, config, minizinc, version)
        )
    runtime.close()
    return lines


def _check_one(
    inv: SpecDecl,
    translator: _Translator,
    runtime: _Runtime,
    config: Config,
    minizinc: Path | None,
    version: str | None,
) -> list[str]:
    proved = None
    if minizinc is not None and version is not None:
        try:
            proved = _try_minizinc(inv, translator, runtime, minizinc, version, config)
        except Unsupported:
            proved = None
        except ProgramError:
            proved = None
    if proved is not None:
        return proved
    return _bounded(inv, runtime, config)


def _try_minizinc(
    inv: SpecDecl,
    translator: _Translator,
    runtime: _Runtime,
    minizinc: Path,
    version: str,
    config: Config,
) -> list[str] | None:
    model, names = translator.model_for(inv)
    with tempfile.TemporaryDirectory(prefix="lemma-mzn-") as directory:
        path = Path(directory) / "model.mzn"
        path.write_text(model, encoding="utf-8")
        proc = subprocess.run(
            [
                str(minizinc),
                "--solver",
                config.minizinc_solver,
                "--time-limit",
                str(config.minizinc_timeout_ms),
                "--output-mode",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    text = proc.stdout + proc.stderr
    if "=====UNSATISFIABLE=====" in text:
        return [f"{inv.name}: proven (bounded domain, MiniZinc {version})"]
    if "=====UNKNOWN=====" in text or "=====UNSATISFIABLE=====" not in text and "{" not in proc.stdout:
        if proc.returncode != 0 and "=====ERROR=====" in text:
            return None
        if "=====UNKNOWN=====" in text or proc.returncode != 0:
            return None
    values = _parse_minizinc_json(proc.stdout)
    if values is None:
        return None
    params, _body = _flatten_forall(inv)
    env: dict[str, object] = {}
    for (orig, _ty), ident in zip(params, names, strict=True):
        if ident not in values:
            return None
        env[orig] = values[ident]
    if inv.quantifier != "exists" and not _fails(inv, env, runtime):
        return None
    env["_overflow"] = runtime.last_overflow
    env["_trap"] = runtime.last_trap
    if inv.quantifier != "exists":
        env = _shrink(inv, params, env, runtime)
    binding = ", ".join(f"{name}={_show(env[name])}" for name, _ty in params)
    lines = [f"{inv.name}: counterexample"]
    if binding:
        lines.append(binding)
    overflow = env.get("_overflow")
    if isinstance(overflow, str):
        lines.append(f"signed overflow (UB): {overflow}")
    return lines


def _parse_minizinc_json(text: str) -> dict[str, object] | None:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        raw = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(raw, dict):
        return None
    values: dict[str, object] = {}
    for key, value in raw.items():
        if isinstance(value, bool) or isinstance(value, int):
            values[key] = value
        else:
            return None
    return values


def _bounded(inv: SpecDecl, runtime: _Runtime, config: Config) -> list[str]:
    try:
        params = _invariant_params(inv)
    except Unsupported:
        raise SpecError(f"invariant {inv.name} uses a nested quantifier check-contract cannot test")
    if inv.quantifier == "exists":
        witness = _search_exists(inv, params, runtime, config)
        if witness is not None:
            return [f"{inv.name}: tested (bounded)"]
        return [f"{inv.name}: counterexample", "no witness exists in the bounded search"]
    failure = _search_bounded(inv, params, runtime, config)
    if failure is None:
        return [f"{inv.name}: tested (bounded)"]
    shrunk = _shrink(inv, params, failure, runtime)
    binding = ", ".join(f"{name}={_show(shrunk[name])}" for name, _ty in params)
    lines = [f"{inv.name}: counterexample"]
    if binding:
        lines.append(binding)
    if shrunk.get("_trap"):
        lines.append("trap")
    overflow = shrunk.get("_overflow")
    if isinstance(overflow, str):
        lines.append(f"signed overflow (UB): {overflow}")
    return lines


def _search_exists(
    inv: SpecDecl,
    params: list[tuple[str, str]],
    runtime: _Runtime,
    config: Config,
) -> dict[str, object] | None:
    for combo in _small_combos(params, config.bounded_range):
        env = {name: value for (name, _ty), value in zip(params, combo, strict=True)}
        runtime.last_trap = False
        try:
            if _eval_invariant(inv, env, runtime):
                return env
        except (Trap, Overflow):
            continue
    rng = random.Random(config.bounded_seed)
    for _ in range(config.bounded_count):
        env = {name: _random_value(ty, rng) for name, ty in params}
        try:
            if _eval_invariant(inv, env, runtime):
                return env
        except (Trap, Overflow):
            continue
    return None


def _flatten_forall(inv: SpecDecl) -> tuple[list[tuple[str, str]], Expr]:
    params = [(param.name, _norm_ty(param.type.name)) for param in inv.params]
    body = inv.body
    if inv.quantifier == "exists":
        if _has_quant(body):
            raise Unsupported()
        return params, body
    while isinstance(body, SpecQuant):
        if body.quantifier != "forall":
            raise Unsupported()
        params.extend((param.name, _norm_ty(param.type.name)) for param in body.params)
        body = body.body
    return params, body


def _has_quant(expr: Expr) -> bool:
    if isinstance(expr, SpecQuant):
        return True
    if isinstance(expr, Unary):
        return _has_quant(expr.expr)
    if isinstance(expr, Binary):
        return _has_quant(expr.left) or _has_quant(expr.right)
    if isinstance(expr, Call):
        return any(_has_quant(arg) for arg in expr.args)
    return False


def _invariant_params(inv: SpecDecl) -> list[tuple[str, str]]:
    params, _body = _flatten_forall(inv)
    return params


def _norm_ty(name: str) -> str:
    if name == "Bool":
        return "bool"
    return name


def _search_bounded(
    inv: SpecDecl,
    params: list[tuple[str, str]],
    runtime: _Runtime,
    config: Config,
) -> dict[str, object] | None:
    for combo in _small_combos(params, config.bounded_range):
        env = {name: value for (name, _ty), value in zip(params, combo, strict=True)}
        if _fails(inv, env, runtime):
            env["_trap"] = runtime.last_trap
            env["_overflow"] = runtime.last_overflow
            return env
    rng = random.Random(config.bounded_seed)
    for _ in range(config.bounded_count):
        env = {name: _random_value(ty, rng) for name, ty in params}
        if _fails(inv, env, runtime):
            env["_trap"] = runtime.last_trap
            env["_overflow"] = runtime.last_overflow
            return env
    return None


def _small_combos(params: list[tuple[str, str]], radius: int) -> list[tuple[object, ...]]:
    pools: list[list[object]] = []
    for _name, ty in params:
        if ty == "bool":
            pools.append([False, True])
        elif ty == "Nat":
            pools.append(list(range(0, radius + 1)))
        else:
            pools.append(list(range(-radius, radius + 1)))
    if not pools:
        return [()]
    combos: list[tuple[object, ...]] = [()]
    for pool in pools:
        combos = [prefix + (item,) for prefix in combos for item in pool]
    return combos


def _random_value(ty: str, rng: random.Random) -> object:
    if ty == "bool":
        return bool(rng.randrange(2))
    if ty == "Nat":
        return rng.randrange(0, NAT_MAX + 1)
    return rng.randrange(I32_MIN, I32_MAX + 1)


def _fails(inv: SpecDecl, env: dict[str, object], runtime: _Runtime) -> bool:
    runtime.last_trap = False
    runtime.last_overflow = None
    try:
        holds = _eval_invariant(inv, env, runtime)
    except Overflow as err:
        runtime.last_overflow = err.op
        return True
    except Trap:
        runtime.last_trap = True
        return True
    return not holds


def _eval_invariant(inv: SpecDecl, env: dict[str, object], runtime: _Runtime) -> bool:
    _params, body = _flatten_forall(inv)
    return _eval_bool(body, env, runtime)


def _eval_bool(expr: Expr, env: dict[str, object], runtime: _Runtime) -> bool:
    value = _eval_spec(expr, env, runtime)
    if not isinstance(value, bool):
        raise SpecError("invariant body must be Bool")
    return value


def _eval_spec(expr: Expr, env: dict[str, object], runtime: _Runtime) -> object:
    if isinstance(expr, IntLit):
        return expr.value
    if isinstance(expr, BoolLit):
        return expr.value
    if isinstance(expr, Name):
        if expr.name not in env:
            raise SpecError(f"unknown name {expr.name}")
        return env[expr.name]
    if isinstance(expr, Unary):
        value = _eval_spec(expr.expr, env, runtime)
        if expr.op == "!":
            if not isinstance(value, bool):
                raise SpecError("! needs a Bool value")
            return not value
        if expr.op == "-":
            if isinstance(value, bool) or not isinstance(value, int):
                raise SpecError("- needs an integer value")
            return _checked("-", -value)
        raise SpecError(f"unsupported operator {expr.op}")
    if isinstance(expr, Binary):
        return _eval_spec_binary(expr, env, runtime)
    if isinstance(expr, Call):
        args = [_eval_spec(arg, env, runtime) for arg in expr.args]
        return runtime.call(expr, args)
    raise SpecError("invariant uses a form check-contract cannot evaluate")


def _eval_spec_binary(expr: Binary, env: dict[str, object], runtime: _Runtime) -> object:
    if expr.op == "&&":
        return _eval_bool(expr.left, env, runtime) and _eval_bool(expr.right, env, runtime)
    if expr.op == "||":
        return _eval_bool(expr.left, env, runtime) or _eval_bool(expr.right, env, runtime)
    if expr.op == "=>":
        return (not _eval_bool(expr.left, env, runtime)) or _eval_bool(expr.right, env, runtime)
    if expr.op == "<=>":
        return _eval_bool(expr.left, env, runtime) == _eval_bool(expr.right, env, runtime)
    left = _eval_spec(expr.left, env, runtime)
    right = _eval_spec(expr.right, env, runtime)
    if expr.op == "==":
        return left == right
    if expr.op == "!=":
        return left != right
    if expr.op in {"<", ">", "<=", ">="}:
        if isinstance(left, bool) or isinstance(right, bool) or not isinstance(left, int) or not isinstance(right, int):
            raise SpecError("comparison needs integer values")
        if expr.op == "<":
            return left < right
        if expr.op == ">":
            return left > right
        if expr.op == "<=":
            return left <= right
        return left >= right
    if expr.op in {"+", "-", "*", "/", "%"}:
        if isinstance(left, bool) or isinstance(right, bool) or not isinstance(left, int) or not isinstance(right, int):
            raise SpecError("arithmetic needs integer values")
        return _arith(expr.op, left, right)
    raise SpecError(f"unsupported operator {expr.op}")


def _arith(op: str, left: int, right: int) -> int:
    if op == "+":
        return _checked("+", left + right)
    if op == "-":
        return _checked("-", left - right)
    if op == "*":
        return _checked("*", left * right)
    if right == 0 or (left == I32_MIN and right == -1):
        raise Trap()
    if op == "/":
        return _checked("/", int(left / right))
    return _checked("%", left - int(left / right) * right)


def _checked(op: str, value: int) -> int:
    if value < I32_MIN or value > I32_MAX:
        raise Overflow(op)
    return value


def _shrink(
    inv: SpecDecl,
    params: list[tuple[str, str]],
    failure: dict[str, object],
    runtime: _Runtime,
) -> dict[str, object]:
    current = dict(failure)
    changed = True
    while changed:
        changed = False
        for name, ty in params:
            if ty == "bool":
                continue
            value = current[name]
            if not isinstance(value, int):
                continue
            for candidate in _shrink_candidates(value, ty):
                trial = dict(current)
                trial[name] = candidate
                if _fails(inv, trial, runtime):
                    current = trial
                    current["_trap"] = runtime.last_trap
                    current["_overflow"] = runtime.last_overflow
                    changed = True
                    break
    return current


def _shrink_candidates(value: int, ty: str) -> list[int]:
    target = abs(value)
    if target == 0:
        return []
    magnitudes = [0, 1, 2, 3, 4]
    step = 8
    while step < target:
        magnitudes.append(step)
        step *= 2
    found: list[int] = []
    for magnitude in magnitudes:
        if magnitude >= target:
            continue
        if ty == "Nat":
            found.append(magnitude)
        elif magnitude == 0:
            found.append(0)
        else:
            found.append(magnitude)
            found.append(-magnitude)
    return found


class _Runtime:
    def __init__(self, program: Program) -> None:
        self.program = program
        self.last_trap = False
        self.last_overflow: str | None = None
        self._pure = _Translator(program)
        self._tmpdir = tempfile.TemporaryDirectory(prefix="lemma-contract-")
        self._bin = Path(self._tmpdir.name) / "harness"
        self._build()

    def close(self) -> None:
        self._tmpdir.cleanup()

    def call(self, expr: Call, args: list[object]) -> object:
        module, name = _callee_name(expr, self.program.entry)
        if self._pure._is_pure(module, name, set()):
            return _interp_func(self.program, module, name, args)
        rendered = " ".join(_show_arg(arg) for arg in args)
        line = f"{module} {name} {rendered}".rstrip() + "\n"
        proc = subprocess.run(
            [str(self._bin)],
            input=line,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise Trap()
        text = proc.stdout.strip()
        if text == "true":
            return True
        if text == "false":
            return False
        try:
            return int(text)
        except ValueError as err:
            raise ProgramError(f"harness returned {text!r}") from err

    def _build(self) -> None:
        source = emit_c(self.program, entry_name="lm_entry_main")
        harness = source + "\n" + _harness_source(self.program)
        c_path = Path(self._tmpdir.name) / "harness.c"
        c_path.write_text(harness, encoding="utf-8")
        compiler = shutil.which("cc") or shutil.which("gcc")
        if compiler is None:
            raise ProgramError("cc is required to compile the program")
        proc = subprocess.run(
            [compiler, *C_FLAGS, str(c_path), "-o", str(self._bin)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise ProgramError(proc.stderr.strip() or "cc failed")


def _show_arg(value: object) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value)


def _callee_name(expr: Call, entry: str) -> tuple[str, str]:
    callee = expr.callee
    if isinstance(callee, Name):
        return entry, callee.name
    if isinstance(callee, Select):
        return callee.module, callee.name
    raise SpecError("invariant call is not a function name")


def _harness_source(program: Program) -> str:
    lines = [
        "#include <string.h>",
        "int main(void) {",
        "    char module[128];",
        "    char name[128];",
        "    if (scanf(\"%127s %127s\", module, name) != 2) { return 2; }",
    ]
    for module_name, pair in program.modules.items():
        for func in pair.source.funcs:
            if func.name == "main":
                continue
            if not _harness_supported(func):
                continue
            c_name = f"lm_{c_ident(module_name)}_{c_ident(func.name)}"
            lines.append(
                f'    if (strcmp(module, "{module_name}") == 0 && strcmp(name, "{func.name}") == 0) {{'
            )
            reads: list[str] = []
            args: list[str] = []
            for index, param in enumerate(func.params):
                ty = param.type.display()
                if ty == "bool":
                    lines.append(f"        int a{index};")
                    reads.append(f"scanf(\"%d\", &a{index}) != 1")
                    args.append(f"(a{index} != 0)")
                elif ty == "i32":
                    lines.append(f"        int32_t a{index};")
                    reads.append(f"scanf(\"%\" SCNd32, &a{index}) != 1")
                    args.append(f"a{index}")
                else:
                    lines.append("        return 2;")
                    args = []
                    break
            if args or not func.params:
                if reads:
                    lines.append(f"        if ({' || '.join(reads)}) {{ return 2; }}")
                call = f"{c_name}({', '.join(args)})"
                ret = func.ret.display()
                if ret == "bool":
                    lines.append(f'        printf("%s\\n", {call} ? "true" : "false");')
                elif ret == "i32":
                    lines.append(f'        printf("%" PRId32 "\\n", {call});')
                else:
                    lines.append("        return 2;")
                lines.append("        return 0;")
            lines.append("    }")
    lines.append("    return 2;")
    lines.append("}")
    lines.append("")
    return "\n".join(lines)


def _harness_supported(func: Func) -> bool:
    if func.ret.display() not in {"i32", "bool"}:
        return False
    for param in func.params:
        if param.type.display() not in {"i32", "bool"}:
            return False
        if param.type.is_slice or param.type.is_option:
            return False
    return True


class _Translator:
    def __init__(self, program: Program) -> None:
        self.program = program
        self.funcs: dict[tuple[str, str], Func] = {}
        for module_name, pair in program.modules.items():
            for func in pair.source.funcs:
                self.funcs[(module_name, func.name)] = func
        self._pure: dict[tuple[str, str], bool] = {}

    def model_for(self, inv: SpecDecl) -> tuple[str, list[str]]:
        _params, inner = _flatten_forall(inv)
        self._ensure_pure_calls(inner)
        params, inner = _flatten_forall(inv)
        lines = [
            "int: LM_I32_MIN = -2147483648;",
            "int: LM_I32_MAX = 2147483647;",
            "predicate lm_out(var int: x) = x < LM_I32_MIN \\/ x > LM_I32_MAX;",
            "predicate lm_div_ok(var int: a, var int: b) = b != 0 /\\ (a != LM_I32_MIN \\/ b != -1);",
        ]
        emitted: set[tuple[str, str]] = set()
        self._emit_needed_funcs(inner, lines, emitted)
        names: list[str] = []
        for name, ty in params:
            ident = _mzn_var(name)
            names.append(ident)
            if ty == "bool":
                lines.append(f"var bool: {ident};")
            elif ty == "Nat":
                lines.append(f"var 0..{NAT_MAX}: {ident};")
            else:
                lines.append(f"var LM_I32_MIN..LM_I32_MAX: {ident};")
        env = {name: _mzn_var(name) for name, _ty in params}
        body, defined, overflow = self._mzn_spec(inner, env, self.program.entry)
        if inv.quantifier == "exists":
            lines.append(f"constraint {defined} /\\ not ({overflow}) /\\ ({body});")
        else:
            lines.append(f"constraint {defined} /\\ (({overflow}) \\/ not ({body}));")
        lines.append("solve satisfy;")
        lines.append("")
        return "\n".join(lines), names

    def _ensure_pure_calls(self, expr: Expr) -> None:
        for module_name, func_name in _called_funcs(expr, self.program.entry):
            if not self._is_pure(module_name, func_name, set()):
                raise Unsupported()

    def _is_pure(self, module: str, name: str, stack: set[tuple[str, str]]) -> bool:
        key = (module, name)
        if key in self._pure:
            return self._pure[key]
        if key in stack:
            self._pure[key] = False
            return False
        func = self.funcs.get(key)
        if func is None or func.body is None:
            self._pure[key] = False
            return False
        if func.ret.display() not in {"i32", "bool"}:
            self._pure[key] = False
            return False
        for param in func.params:
            if param.type.display() not in {"i32", "bool"} or param.type.is_slice or param.type.is_option:
                self._pure[key] = False
                return False
        stack.add(key)
        ok = _body_pure(func.body, module, self, stack)
        stack.remove(key)
        self._pure[key] = ok
        return ok

    def _emit_needed_funcs(
        self, expr: Expr, lines: list[str], emitted: set[tuple[str, str]]
    ) -> None:
        for module_name, func_name in _called_funcs(expr, self.program.entry):
            self._emit_func(module_name, func_name, lines, emitted)

    def _emit_func(
        self,
        module: str,
        name: str,
        lines: list[str],
        emitted: set[tuple[str, str]],
    ) -> None:
        key = (module, name)
        if key in emitted:
            return
        emitted.add(key)
        func = self.funcs[key]
        if func.body is None:
            raise Unsupported()
        for stmt_call in _body_calls(func.body, module):
            self._emit_func(stmt_call[0], stmt_call[1], lines, emitted)
        ret = "var int" if func.ret.display() == "i32" else "var bool"
        params = []
        env: dict[str, str] = {}
        for param in func.params:
            ident = _mzn_var(param.name)
            env[param.name] = ident
            pty = "var int" if param.type.display() == "i32" else "var bool"
            params.append(f"{pty}: {ident}")
        body, defined, overflow = self._mzn_block(func.body, env, module)
        ident = _mzn_func(module, name)
        param_text = ", ".join(params) if params else ""
        lines.append(f"function {ret}: {ident}({param_text}) =")
        lines.append(f"  if {defined} then {body} else {body} endif;")
        pred = _mzn_pred(module, name)
        lines.append(f"predicate {pred}({param_text}) = {defined};")
        ov = _mzn_ov(module, name)
        lines.append(f"predicate {ov}({param_text}) = {overflow};")

    def _mzn_block(
        self, stmts: list, env: dict[str, str], module: str
    ) -> tuple[str, str, str]:
        return self._mzn_stmts(stmts, dict(env), module)

    def _mzn_stmts(
        self, stmts: list, env: dict[str, str], module: str
    ) -> tuple[str, str, str]:
        if not stmts:
            raise Unsupported()
        stmt = stmts[0]
        rest = stmts[1:]
        if isinstance(stmt, Let):
            if stmt.init is None:
                raise Unsupported()
            init, defined, overflow = self._mzn_prog(stmt.init, env, module)
            ident = _mzn_var(stmt.name)
            nested_env = dict(env)
            nested_env[stmt.name] = ident
            ty = "var int" if (stmt.ty or stmt.init.ty) == "i32" else "var bool"
            if rest:
                body, rest_def, rest_ov = self._mzn_stmts(rest, nested_env, module)
                return (
                    f"let {{ {ty}: {ident} = {init}; }} in {body}",
                    f"({defined} /\\ {rest_def})",
                    f"({overflow} \\/ {rest_ov})",
                )
            raise Unsupported()
        if isinstance(stmt, Assign):
            value, defined, overflow = self._mzn_prog(stmt.expr, env, module)
            ident = _mzn_var(stmt.name + "_next")
            nested_env = dict(env)
            nested_env[stmt.name] = ident
            ty = "var int" if stmt.expr.ty == "i32" else "var bool"
            if rest:
                body, rest_def, rest_ov = self._mzn_stmts(rest, nested_env, module)
                return (
                    f"let {{ {ty}: {ident} = {value}; }} in {body}",
                    f"({defined} /\\ {rest_def})",
                    f"({overflow} \\/ {rest_ov})",
                )
            raise Unsupported()
        if isinstance(stmt, Return):
            return self._mzn_prog(stmt.expr, env, module)
        if isinstance(stmt, If):
            cond, cond_def, cond_ov = self._mzn_prog(stmt.cond, env, module)
            then_body, then_def, then_ov = self._mzn_stmts(stmt.then_body, dict(env), module)
            if stmt.else_body is None:
                if not rest:
                    raise Unsupported()
                else_body, else_def, else_ov = self._mzn_stmts(rest, dict(env), module)
            else:
                else_body, else_def, else_ov = self._mzn_stmts(stmt.else_body, dict(env), module)
                if rest:
                    raise Unsupported()
            return (
                f"if {cond} then {then_body} else {else_body} endif",
                f"({cond_def} /\\ (if {cond} then {then_def} else {else_def} endif))",
                f"({cond_ov} \\/ (if {cond} then {then_ov} else {else_ov} endif))",
            )
        if isinstance(stmt, (While, Forever, Escape, ExprStmt, Fold)):
            raise Unsupported()
        raise Unsupported()

    def _mzn_spec(
        self, expr: Expr, env: dict[str, str], module: str
    ) -> tuple[str, str, str]:
        if isinstance(expr, SpecQuant):
            raise Unsupported()
        return self._mzn_prog(expr, env, module)

    def _mzn_prog(
        self, expr: Expr, env: dict[str, str], module: str
    ) -> tuple[str, str, str]:
        if isinstance(expr, IntLit):
            return str(expr.value), "true", "false"
        if isinstance(expr, BoolLit):
            return ("true" if expr.value else "false"), "true", "false"
        if isinstance(expr, Name):
            if expr.name not in env:
                raise Unsupported()
            return env[expr.name], "true", "false"
        if isinstance(expr, Unary):
            inner, defined, overflow = self._mzn_prog(expr.expr, env, module)
            if expr.op == "!":
                return f"(not {inner})", defined, overflow
            if expr.op == "-":
                return f"(-{inner})", defined, f"({overflow} \\/ lm_out(-{inner}))"
            raise Unsupported()
        if isinstance(expr, Binary):
            return self._mzn_binary(expr, env, module)
        if isinstance(expr, Call):
            callee_mod, callee_name = _callee_name(expr, module)
            if callee_name in {"len", "some", "is_some", "get", "print"}:
                raise Unsupported()
            args = []
            defined_parts = []
            overflow_parts = []
            for arg in expr.args:
                rendered, defined, overflow = self._mzn_prog(arg, env, module)
                args.append(rendered)
                defined_parts.append(defined)
                overflow_parts.append(overflow)
            call_args = ", ".join(args)
            defined_parts.append(f"{_mzn_pred(callee_mod, callee_name)}({call_args})")
            overflow_parts.append(f"{_mzn_ov(callee_mod, callee_name)}({call_args})")
            return (
                f"{_mzn_func(callee_mod, callee_name)}({call_args})",
                " /\\ ".join(f"({part})" for part in defined_parts),
                " \\/ ".join(f"({part})" for part in overflow_parts),
            )
        raise Unsupported()

    def _mzn_binary(
        self, expr: Binary, env: dict[str, str], module: str
    ) -> tuple[str, str, str]:
        if expr.op in {"&&", "||", "=>"}:
            left, left_def, left_ov = self._mzn_prog(expr.left, env, module)
            right, right_def, right_ov = self._mzn_prog(expr.right, env, module)
            if expr.op == "&&":
                return (
                    f"(if {left} then {right} else false endif)",
                    f"({left_def} /\\ (if {left} then {right_def} else true endif))",
                    f"({left_ov} \\/ (if {left} then {right_ov} else false endif))",
                )
            if expr.op == "||":
                return (
                    f"(if {left} then true else {right} endif)",
                    f"({left_def} /\\ (if {left} then true else {right_def} endif))",
                    f"({left_ov} \\/ (if {left} then false else {right_ov} endif))",
                )
            return (
                f"(if {left} then {right} else true endif)",
                f"({left_def} /\\ (if {left} then {right_def} else true endif))",
                f"({left_ov} \\/ (if {left} then {right_ov} else false endif))",
            )
        left, left_def, left_ov = self._mzn_prog(expr.left, env, module)
        right, right_def, right_ov = self._mzn_prog(expr.right, env, module)
        defined = f"({left_def} /\\ {right_def})"
        overflow = f"({left_ov} \\/ {right_ov})"
        if expr.op == "+":
            return f"({left} + {right})", defined, f"({overflow} \\/ lm_out({left} + {right}))"
        if expr.op == "-":
            return f"({left} - {right})", defined, f"({overflow} \\/ lm_out({left} - {right}))"
        if expr.op == "*":
            return f"({left} * {right})", defined, f"({overflow} \\/ lm_out({left} * {right}))"
        if expr.op == "/":
            return (
                f"({left} div {right})",
                f"({defined} /\\ lm_div_ok({left}, {right}))",
                overflow,
            )
        if expr.op == "%":
            return (
                f"({left} - ({left} div {right}) * {right})",
                f"({defined} /\\ lm_div_ok({left}, {right}))",
                overflow,
            )
        if expr.op in {"==", "!=", "<", ">", "<=", ">=", "<=>"}:
            op = "=" if expr.op in {"==", "<=>"} else expr.op
            if expr.op == "!=":
                op = "!="
            return f"({left} {op} {right})", defined, overflow
        raise Unsupported()


def _body_pure(stmts: list, module: str, translator: _Translator, stack: set[tuple[str, str]]) -> bool:
    for stmt in stmts:
        if isinstance(stmt, Let):
            if stmt.init is None or not _expr_pure(stmt.init, module, translator, stack):
                return False
        elif isinstance(stmt, Assign):
            if not _expr_pure(stmt.expr, module, translator, stack):
                return False
        elif isinstance(stmt, Return):
            if not _expr_pure(stmt.expr, module, translator, stack):
                return False
        elif isinstance(stmt, If):
            if not _expr_pure(stmt.cond, module, translator, stack):
                return False
            if not _body_pure(stmt.then_body, module, translator, stack):
                return False
            if stmt.else_body is not None and not _body_pure(stmt.else_body, module, translator, stack):
                return False
        elif isinstance(stmt, ExprStmt):
            if not _expr_pure(stmt.expr, module, translator, stack):
                return False
        else:
            return False
    return True


def _expr_pure(expr: Expr, module: str, translator: _Translator, stack: set[tuple[str, str]]) -> bool:
    if isinstance(expr, (IntLit, BoolLit, Name)):
        return True
    if isinstance(expr, Unary):
        return _expr_pure(expr.expr, module, translator, stack)
    if isinstance(expr, Binary):
        return _expr_pure(expr.left, module, translator, stack) and _expr_pure(
            expr.right, module, translator, stack
        )
    if isinstance(expr, Call):
        callee = expr.callee
        if isinstance(callee, Name):
            if callee.name in {"len", "some", "is_some", "get", "print"}:
                return False
            key = (module, callee.name)
        elif isinstance(callee, Select):
            key = (callee.module, callee.name)
        else:
            return False
        if not translator._is_pure(key[0], key[1], stack):
            return False
        return all(_expr_pure(arg, module, translator, stack) for arg in expr.args)
    return False


def _called_funcs(expr: Expr, module: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    _collect_calls(expr, module, found)
    return found


def _collect_calls(expr: Expr, module: str, found: list[tuple[str, str]]) -> None:
    if isinstance(expr, Call):
        callee = expr.callee
        if isinstance(callee, Name) and callee.name not in {"len", "some", "is_some", "get", "print"}:
            found.append((module, callee.name))
        elif isinstance(callee, Select):
            found.append((callee.module, callee.name))
        for arg in expr.args:
            _collect_calls(arg, module, found)
        return
    if isinstance(expr, Unary):
        _collect_calls(expr.expr, module, found)
        return
    if isinstance(expr, Binary):
        _collect_calls(expr.left, module, found)
        _collect_calls(expr.right, module, found)
        return
    if isinstance(expr, SpecQuant):
        _collect_calls(expr.body, module, found)


def _body_calls(stmts: list, module: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for stmt in stmts:
        if isinstance(stmt, Let) and stmt.init is not None:
            _collect_calls(stmt.init, module, found)
        elif isinstance(stmt, Assign):
            _collect_calls(stmt.expr, module, found)
        elif isinstance(stmt, Return):
            _collect_calls(stmt.expr, module, found)
        elif isinstance(stmt, If):
            _collect_calls(stmt.cond, module, found)
            found.extend(_body_calls(stmt.then_body, module))
            if stmt.else_body is not None:
                found.extend(_body_calls(stmt.else_body, module))
        elif isinstance(stmt, ExprStmt):
            _collect_calls(stmt.expr, module, found)
    return found


def _mzn_var(name: str) -> str:
    return "v_" + c_ident(name)


def _mzn_func(module: str, name: str) -> str:
    return f"lm_fn_{c_ident(module)}_{c_ident(name)}"


def _mzn_pred(module: str, name: str) -> str:
    return f"lm_ok_{c_ident(module)}_{c_ident(name)}"


def _mzn_ov(module: str, name: str) -> str:
    return f"lm_ov_{c_ident(module)}_{c_ident(name)}"


def _interp_func(
    program: Program, module: str, name: str, args: list[object]
) -> object:
    pair = program.modules.get(module)
    if pair is None:
        raise SpecError(f"unknown module {module}")
    func = next((item for item in pair.source.funcs if item.name == name), None)
    if func is None or func.body is None:
        raise SpecError(f"unknown function {name}")
    env: dict[str, object] = {}
    for param, value in zip(func.params, args, strict=True):
        env[param.name] = value
    result = _interp_stmts(program, module, func.body, env)
    if result is None:
        raise SpecError(f"function {name} did not return")
    return result


def _interp_stmts(
    program: Program, module: str, stmts: list, env: dict[str, object]
) -> object | None:
    for stmt in stmts:
        if isinstance(stmt, Let):
            if stmt.init is None:
                raise SpecError("let needs a value")
            env[stmt.name] = _interp_expr(program, module, stmt.init, env)
        elif isinstance(stmt, Assign):
            env[stmt.name] = _interp_expr(program, module, stmt.expr, env)
        elif isinstance(stmt, Return):
            return _interp_expr(program, module, stmt.expr, env)
        elif isinstance(stmt, If):
            cond = _interp_expr(program, module, stmt.cond, env)
            if cond is True:
                returned = _interp_stmts(program, module, stmt.then_body, env)
                if returned is not None:
                    return returned
            elif stmt.else_body is not None:
                returned = _interp_stmts(program, module, stmt.else_body, env)
                if returned is not None:
                    return returned
        else:
            raise Unsupported()
    return None


def _interp_expr(
    program: Program, module: str, expr: Expr, env: dict[str, object]
) -> object:
    if isinstance(expr, IntLit):
        return expr.value
    if isinstance(expr, BoolLit):
        return expr.value
    if isinstance(expr, Name):
        if expr.name not in env:
            raise SpecError(f"unknown name {expr.name}")
        return env[expr.name]
    if isinstance(expr, Unary):
        value = _interp_expr(program, module, expr.expr, env)
        if expr.op == "!":
            return not value
        if expr.op == "-":
            if isinstance(value, bool) or not isinstance(value, int):
                raise SpecError("- needs an integer value")
            return _checked("-", -value)
        raise SpecError(f"unsupported operator {expr.op}")
    if isinstance(expr, Binary):
        if expr.op == "&&":
            return bool(_interp_expr(program, module, expr.left, env)) and bool(
                _interp_expr(program, module, expr.right, env)
            )
        if expr.op == "||":
            return bool(_interp_expr(program, module, expr.left, env)) or bool(
                _interp_expr(program, module, expr.right, env)
            )
        left = _interp_expr(program, module, expr.left, env)
        right = _interp_expr(program, module, expr.right, env)
        if expr.op == "==":
            return left == right
        if expr.op == "!=":
            return left != right
        if expr.op in {"<", ">", "<=", ">="}:
            if not isinstance(left, int) or not isinstance(right, int):
                raise SpecError("comparison needs integer values")
            if expr.op == "<":
                return left < right
            if expr.op == ">":
                return left > right
            if expr.op == "<=":
                return left <= right
            return left >= right
        if expr.op in {"+", "-", "*", "/", "%"}:
            if not isinstance(left, int) or not isinstance(right, int):
                raise SpecError("arithmetic needs integer values")
            return _arith(expr.op, left, right)
        raise SpecError(f"unsupported operator {expr.op}")
    if isinstance(expr, Call):
        args = [_interp_expr(program, module, arg, env) for arg in expr.args]
        callee_mod, callee_name = _callee_name(expr, module)
        return _interp_func(program, callee_mod, callee_name, args)
    raise SpecError("function body uses a form check-contract cannot evaluate")


def _find_minizinc() -> Path | None:
    env = os.environ.get("MINIZINC")
    if env:
        path = Path(env)
        if path.is_file():
            return path
    pinned = ROOT / ".minizinc-bin" / PINNED_TREE / "bin" / "minizinc"
    if pinned.is_file():
        return pinned
    found = shutil.which("minizinc")
    if found:
        return Path(found)
    return None


def _minizinc_version(path: Path) -> str | None:
    proc = subprocess.run(
        [str(path), "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    text = proc.stdout + proc.stderr
    for token in text.replace(",", " ").split():
        if token[0].isdigit() and token.count(".") >= 1:
            return token
    return None


def _show(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)
