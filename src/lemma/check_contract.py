"""Evaluate .lmi invariants over a finite facts table."""

from __future__ import annotations

import json
import sys
from itertools import product
from pathlib import Path

from lemma.ast import (
    Binary,
    BoolLit,
    Call,
    Expr,
    IntLit,
    LocatedError,
    Module,
    Name,
    SpecDecl,
    SpecQuant,
    Unary,
    format_diagnostic,
)
from lemma.check import verify_interface
from lemma.load import normalize
from lemma.parse import parse

EXIT_HOLD = 0
EXIT_FAIL = 1
EXIT_FACTS = 2
EXIT_SPEC = 3


class FactsError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class SpecError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def run_check_contract(
    spec_path: str,
    facts_path: str,
    success_message: str = "holds over facts",
) -> int:
    spec_display = normalize(Path(spec_path))
    facts_display = normalize(Path(facts_path))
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
    try:
        module = parse(spec_text, spec_display, interface=True)
    except LocatedError as err:
        print(format_diagnostic(err.diagnostic, {spec_display: spec_text}), file=sys.stderr)
        return EXIT_SPEC
    diagnostics = verify_interface(module)
    if diagnostics:
        sources = {spec_display: spec_text}
        for diagnostic in diagnostics:
            print(format_diagnostic(diagnostic, sources), file=sys.stderr)
        return EXIT_SPEC
    try:
        _require_finite_domains(module)
    except SpecError as err:
        print(f"error: {err.message}", file=sys.stderr)
        return EXIT_SPEC
    try:
        facts_text = Path(facts_path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        print(f"error: cannot read {facts_display}", file=sys.stderr)
        return EXIT_FACTS
    try:
        raw = json.loads(facts_text)
    except json.JSONDecodeError as err:
        print(f"error: facts JSON is invalid: {err.msg}", file=sys.stderr)
        return EXIT_FACTS
    try:
        table = _load_facts(module, raw)
        failures = _check_invariants(module, table)
    except FactsError as err:
        print(f"error: {err.message}", file=sys.stderr)
        return EXIT_FACTS
    except SpecError as err:
        print(f"error: {err.message}", file=sys.stderr)
        return EXIT_SPEC
    if failures:
        for line in failures:
            print(line)
        return EXIT_FAIL
    print(success_message)
    return EXIT_HOLD


class FactTable:
    def __init__(
        self,
        domains: dict[str, list[str]],
        facts: dict[str, dict[tuple[object, ...], object]],
        signatures: dict[str, tuple[list[str], str]],
    ) -> None:
        self.domains = domains
        self.facts = facts
        self.signatures = signatures

    def lookup(self, name: str, args: tuple[object, ...]) -> object:
        table = self.facts.get(name)
        if table is None:
            raise FactsError(f"missing fact {name}")
        if args not in table:
            rendered = ", ".join(_show(arg) for arg in args)
            raise FactsError(f"missing fact {name}({rendered})")
        return table[args]


def _load_facts(module: Module, raw: object) -> FactTable:
    if not isinstance(raw, dict):
        raise FactsError("facts JSON must be an object")
    domains_raw = raw.get("domains")
    facts_raw = raw.get("facts")
    if not isinstance(domains_raw, dict):
        raise FactsError("facts JSON needs a domains object")
    if not isinstance(facts_raw, dict):
        raise FactsError("facts JSON needs a facts object")
    declared = {decl.name: decl for decl in module.domains or []}
    domains: dict[str, list[str]] = {}
    for name, members in domains_raw.items():
        if not isinstance(name, str):
            raise FactsError("domain names must be strings")
        if name not in declared:
            raise FactsError(f"facts JSON names unknown domain {name}")
        if not isinstance(members, list) or not all(isinstance(item, str) for item in members):
            raise FactsError(f"domain {name} members must be a list of strings")
        if len(members) != len(set(members)):
            raise FactsError(f"domain {name} repeats a member")
        if not members and not declared[name].may_be_empty:
            raise FactsError(
                f"domain {name} is empty; declare domain {name} may_be_empty if that is intended"
            )
        domains[name] = list(members)
    signatures = _fact_signatures(module)
    used_domains, used_facts = _used_names(module)
    for domain in used_domains:
        if domain not in domains:
            raise FactsError(f"missing domain {domain}")
    facts: dict[str, dict[tuple[object, ...], object]] = {}
    for name, rows in facts_raw.items():
        if not isinstance(name, str):
            raise FactsError("fact names must be strings")
        if name not in signatures:
            raise FactsError(f"facts JSON names unknown fact {name}")
        facts[name] = _load_fact_rows(name, rows, signatures[name], domains)
    for name in used_facts:
        if name not in facts:
            raise FactsError(f"missing fact {name}")
        _require_complete(name, signatures[name], facts[name], domains)
    return FactTable(domains, facts, signatures)


def _fact_signatures(module: Module) -> dict[str, tuple[list[str], str]]:
    signatures: dict[str, tuple[list[str], str]] = {}
    for func in module.funcs:
        param_types: list[str] = []
        for param in func.params:
            ty = param.type.name
            if param.type.module or param.type.is_slice or param.type.is_option:
                raise SpecError(
                    f"fact function {func.name} needs finite domain parameters"
                )
            if ty not in {decl.name for decl in module.domains or []}:
                raise SpecError(
                    f"fact function {func.name} needs finite domain parameters"
                )
            param_types.append(ty)
        ret = func.ret.name
        if func.ret.module or func.ret.is_slice or func.ret.is_option:
            raise SpecError(f"fact function {func.name} must return Nat or Bool")
        if ret == "Nat":
            ret_ty = "Nat"
        elif ret in {"Bool", "bool"}:
            ret_ty = "Bool"
        else:
            raise SpecError(f"fact function {func.name} must return Nat or Bool")
        signatures[func.name] = (param_types, ret_ty)
    return signatures


def _used_names(module: Module) -> tuple[set[str], set[str]]:
    domains: set[str] = set()
    facts: set[str] = set()
    for spec in module.specs:
        if spec.kind != "invariant":
            continue
        for param in spec.params:
            domains.add(_quant_domain(param.type.name, param.type.module, spec.name))
        _collect_expr(spec.body, domains, facts, spec.name)
    return domains, facts


def _require_finite_domains(module: Module) -> None:
    declared = {decl.name for decl in module.domains or []}
    _fact_signatures(module)
    for spec in module.specs:
        if spec.kind != "invariant":
            continue
        for param in spec.params:
            if param.type.module is not None or param.type.name not in declared:
                raise SpecError(f"invariant {spec.name} needs a finite domain type")
        _require_expr_domains(spec.body, declared, spec.name)


def _require_expr_domains(expr: Expr, declared: set[str], spec_name: str) -> None:
    if isinstance(expr, SpecQuant):
        for param in expr.params:
            if param.type.module is not None or param.type.name not in declared:
                raise SpecError(f"invariant {spec_name} needs a finite domain type")
        _require_expr_domains(expr.body, declared, spec_name)
        return
    if isinstance(expr, Unary):
        _require_expr_domains(expr.expr, declared, spec_name)
        return
    if isinstance(expr, Binary):
        _require_expr_domains(expr.left, declared, spec_name)
        _require_expr_domains(expr.right, declared, spec_name)
        return
    if isinstance(expr, Call):
        for arg in expr.args:
            _require_expr_domains(arg, declared, spec_name)


def _quant_domain(name: str, module: str | None, spec_name: str) -> str:
    if module is not None:
        raise SpecError(f"invariant {spec_name} needs a finite domain type")
    return name


def _collect_expr(expr: Expr, domains: set[str], facts: set[str], spec_name: str) -> None:
    if isinstance(expr, SpecQuant):
        for param in expr.params:
            domains.add(_quant_domain(param.type.name, param.type.module, spec_name))
        _collect_expr(expr.body, domains, facts, spec_name)
        return
    if isinstance(expr, Unary):
        _collect_expr(expr.expr, domains, facts, spec_name)
        return
    if isinstance(expr, Binary):
        _collect_expr(expr.left, domains, facts, spec_name)
        _collect_expr(expr.right, domains, facts, spec_name)
        return
    if isinstance(expr, Call) and isinstance(expr.callee, Name):
        facts.add(expr.callee.name)
        for arg in expr.args:
            _collect_expr(arg, domains, facts, spec_name)
        return
    if isinstance(expr, (IntLit, BoolLit, Name)):
        return
    raise SpecError(f"invariant {spec_name} uses a form check-contract cannot evaluate")


def _load_fact_rows(
    name: str,
    rows: object,
    signature: tuple[list[str], str],
    domains: dict[str, list[str]],
) -> dict[tuple[object, ...], object]:
    param_types, ret_ty = signature
    if not isinstance(rows, list):
        raise FactsError(f"fact {name} must be a list of rows")
    table: dict[tuple[object, ...], object] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise FactsError(f"fact {name} rows must be objects")
        args_raw = row.get("args")
        if not isinstance(args_raw, list) or len(args_raw) != len(param_types):
            raise FactsError(
                f"fact {name} needs {len(param_types)} argument"
                f"{'' if len(param_types) == 1 else 's'}"
            )
        args: list[object] = []
        for value, domain in zip(args_raw, param_types, strict=True):
            if not isinstance(value, str):
                raise FactsError(f"fact {name} arguments must be strings")
            members = domains.get(domain)
            if members is None:
                raise FactsError(f"missing domain {domain}")
            if value not in members:
                raise FactsError(f"value {value} is outside domain {domain}")
            args.append(value)
        key = tuple(args)
        if key in table:
            raise FactsError(f"fact {name} repeats arguments")
        table[key] = _load_fact_value(name, row.get("value"), ret_ty)
    return table


def _load_fact_value(name: str, value: object, ret_ty: str) -> object:
    if ret_ty == "Nat":
        if isinstance(value, bool) or not isinstance(value, int):
            raise FactsError(f"fact {name} needs a Nat value")
        if value < 0:
            raise FactsError(f"fact {name} Nat value {value} is negative")
        return value
    if not isinstance(value, bool):
        raise FactsError(f"fact {name} needs a Bool value")
    return value


def _require_complete(
    name: str,
    signature: tuple[list[str], str],
    table: dict[tuple[object, ...], object],
    domains: dict[str, list[str]],
) -> None:
    param_types, _ret = signature
    pools: list[list[str]] = []
    for domain in param_types:
        members = domains.get(domain)
        if members is None:
            raise FactsError(f"missing domain {domain}")
        pools.append(members)
    for combo in product(*pools) if pools else [()]:
        if combo not in table:
            rendered = ", ".join(combo)
            raise FactsError(f"missing fact {name}({rendered})")


def _check_invariants(module: Module, table: FactTable) -> list[str]:
    declared = {decl.name for decl in module.domains or []}
    failures: list[str] = []
    for spec in module.specs:
        if spec.kind != "invariant":
            continue
        result = _eval_spec(spec, table, declared)
        if result is not None:
            failures.append(result)
    return failures


def _eval_spec(spec: SpecDecl, table: FactTable, declared: set[str]) -> str | None:
    if not spec.quantifier:
        holds = _eval_bool(spec.body, {}, table)
        if holds:
            return None
        return f"{spec.name}: invariant does not hold"
    return _eval_quant(
        spec.name,
        spec.quantifier,
        [(param.name, param.type.name) for param in spec.params],
        spec.body,
        {},
        table,
        declared,
        outer=True,
    )


def _eval_quant(
    spec_name: str,
    quantifier: str,
    params: list[tuple[str, str]],
    body: Expr,
    env: dict[str, object],
    table: FactTable,
    declared: set[str],
    outer: bool,
) -> str | None:
    pools: list[list[str]] = []
    for _name, domain in params:
        if domain not in declared:
            raise SpecError(f"invariant {spec_name} needs a finite domain type")
        members = table.domains.get(domain)
        if members is None:
            raise FactsError(f"missing domain {domain}")
        pools.append(members)
    names = [name for name, _domain in params]
    if quantifier == "forall":
        for combo in product(*pools) if pools else [()]:
            nested = dict(env)
            nested.update(zip(names, combo, strict=True))
            if not _eval_bool(body, nested, table):
                binding = ", ".join(f"{name}={value}" for name, value in zip(names, combo, strict=True))
                if outer:
                    return f"{spec_name}: {binding}"
                return f"{spec_name}: {binding}"
        return None
    if quantifier == "exists":
        for combo in product(*pools) if pools else [()]:
            nested = dict(env)
            nested.update(zip(names, combo, strict=True))
            if _eval_bool(body, nested, table):
                return None
        if outer:
            return f"{spec_name}: no witness exists in the domain"
        return f"{spec_name}: no witness exists in the domain"
    raise SpecError(f"invariant {spec_name} has an unknown quantifier")


def _eval_bool(expr: Expr, env: dict[str, object], table: FactTable) -> bool:
    value = _eval(expr, env, table)
    if not isinstance(value, bool):
        raise SpecError("invariant body must be Bool")
    return value


def _eval(expr: Expr, env: dict[str, object], table: FactTable) -> object:
    if isinstance(expr, IntLit):
        return expr.value
    if isinstance(expr, BoolLit):
        return expr.value
    if isinstance(expr, Name):
        if expr.name in env:
            return env[expr.name]
        for members in table.domains.values():
            if expr.name in members:
                return expr.name
        raise SpecError(f"unknown name {expr.name}")
    if isinstance(expr, Unary):
        value = _eval(expr.expr, env, table)
        if expr.op == "!":
            if not isinstance(value, bool):
                raise SpecError("! needs a Bool value")
            return not value
        if expr.op == "-":
            if isinstance(value, bool) or not isinstance(value, int):
                raise SpecError("- needs a Nat value")
            return -value
        raise SpecError(f"unsupported operator {expr.op}")
    if isinstance(expr, Binary):
        return _eval_binary(expr, env, table)
    if isinstance(expr, Call) and isinstance(expr.callee, Name):
        args = tuple(_eval(arg, env, table) for arg in expr.args)
        return table.lookup(expr.callee.name, args)
    if isinstance(expr, SpecQuant):
        nested = _eval_quant(
            "nested",
            expr.quantifier,
            [(param.name, param.type.name) for param in expr.params],
            expr.body,
            env,
            table,
            {decl_name for decl_name in table.domains} | set(table.domains),
            outer=False,
        )
        return nested is None
    raise SpecError("invariant uses a form check-contract cannot evaluate")


def _eval_binary(expr: Binary, env: dict[str, object], table: FactTable) -> object:
    if expr.op == "&&":
        return _eval_bool(expr.left, env, table) and _eval_bool(expr.right, env, table)
    if expr.op == "||":
        return _eval_bool(expr.left, env, table) or _eval_bool(expr.right, env, table)
    if expr.op == "=>":
        return (not _eval_bool(expr.left, env, table)) or _eval_bool(expr.right, env, table)
    if expr.op == "<=>":
        return _eval_bool(expr.left, env, table) == _eval_bool(expr.right, env, table)
    left = _eval(expr.left, env, table)
    right = _eval(expr.right, env, table)
    if expr.op == "==":
        return left == right
    if expr.op == "!=":
        return left != right
    if expr.op in {"<", ">", "<=", ">="}:
        if (
            isinstance(left, bool)
            or isinstance(right, bool)
            or not isinstance(left, int)
            or not isinstance(right, int)
        ):
            raise SpecError("comparison needs Nat values")
        if expr.op == "<":
            return left < right
        if expr.op == ">":
            return left > right
        if expr.op == "<=":
            return left <= right
        return left >= right
    if expr.op in {"+", "-", "*", "/", "%"}:
        if (
            isinstance(left, bool)
            or isinstance(right, bool)
            or not isinstance(left, int)
            or not isinstance(right, int)
        ):
            raise SpecError("arithmetic needs Nat values")
        if expr.op == "+":
            return left + right
        if expr.op == "-":
            return left - right
        if expr.op == "*":
            return left * right
        if right == 0:
            raise SpecError("division by zero")
        if expr.op == "/":
            return int(left / right)
        return left % right
    raise SpecError(f"unsupported operator {expr.op}")


def _show(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)
