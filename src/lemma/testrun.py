"""Discover, build, and run Lemma test functions."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from lemma.ast import (
    Call,
    Diagnostic,
    Func,
    If,
    IntLit,
    LocatedError,
    Name,
    Program,
    Return,
    TypeRef,
    format_diagnostic,
)
from lemma.build import compile_c
from lemma.check import verify
from lemma.emit import emit_c
from lemma.load import load_program
from lemma.parse import parse

SKIP_DIRS = {".git", "stage0", "node_modules", "__pycache__", ".lemma-build"}


@dataclass(frozen=True)
class Case:
    path: str
    name: str

    def label(self) -> str:
        return f"{self.path}::{self.name}"


def run_tests(paths: list[str], pattern: str | None) -> int:
    roots = paths if paths else ["."]
    files, missing = _collect_files(roots, named=bool(paths))
    if missing:
        for path in missing:
            print(f"error: cannot read {path}", file=sys.stderr)
        return 1
    cases: list[Case] = []
    failed_files = 0
    for path, named_file in files:
        found, status = _cases_in_file(path, named=named_file)
        if status != 0:
            failed_files += 1
            continue
        cases.extend(found)
    selected = [case for case in cases if _matches(case, pattern)]
    if not selected:
        if failed_files:
            return 1
        if pattern:
            print(f"error: no tests match --filter {pattern}", file=sys.stderr)
        else:
            print("error: no tests found", file=sys.stderr)
        return 1
    passed = 0
    failed = failed_files
    for case in selected:
        ok, elapsed, detail = _run_case(case)
        status = "pass" if ok else "fail"
        print(f"{status}  {case.label()}  {elapsed:.3f}s")
        if detail:
            print(detail)
        if ok:
            passed += 1
        else:
            failed += 1
    total = passed + failed
    noun = "test" if total == 1 else "tests"
    print(f"{total} {noun}, {passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


def _collect_files(roots: list[str], named: bool) -> tuple[list[tuple[str, bool]], list[str]]:
    files: list[tuple[str, bool]] = []
    missing: list[str] = []
    seen: set[str] = set()
    for root in roots:
        path = Path(root)
        if path.is_file():
            if path.suffix != ".lm":
                if named:
                    missing.append(root)
                continue
            _add_file(path, files, seen, named_file=True)
            continue
        if path.is_dir():
            for child in sorted(path.rglob("*.lm")):
                if any(part in SKIP_DIRS for part in child.parts):
                    continue
                _add_file(child, files, seen, named_file=False)
            continue
        if named:
            missing.append(root)
    return files, missing


def _add_file(
    path: Path, files: list[tuple[str, bool]], seen: set[str], named_file: bool
) -> None:
    if path.suffix != ".lm":
        return
    key = path.as_posix()
    if key in seen:
        return
    seen.add(key)
    files.append((key, named_file))


def _cases_in_file(path: str, named: bool) -> tuple[list[Case], int]:
    try:
        text = Path(path).read_text(encoding="utf-8")
        module = parse(text, path, interface=False)
    except LocatedError as err:
        if named:
            print(format_diagnostic(err.diagnostic, {path: _safe_text(path)}), file=sys.stderr)
            return [], 1
        return [], 0
    except (OSError, UnicodeError):
        if named:
            print(f"error: cannot read {path}", file=sys.stderr)
            return [], 1
        return [], 0
    tests = [func for func in module.funcs if func.name.startswith("test_")]
    if not tests:
        if named and Path(path).is_file():
            print(f"error: {path} has no test_* functions", file=sys.stderr)
            return [], 1
        return [], 0
    loaded = load_program(path)
    diagnostics = list(loaded.diagnostics)
    program = loaded.program
    if program is not None and not diagnostics:
        _ensure_main(program)
        diagnostics.extend(verify(program))
    if diagnostics or program is None:
        for diagnostic in diagnostics:
            print(format_diagnostic(diagnostic, loaded.sources), file=sys.stderr)
        if not diagnostics:
            print(f"error: cannot load {path}", file=sys.stderr)
        return [], 1
    cases: list[Case] = []
    bad = False
    entry = program.modules[program.entry].source
    for func in entry.funcs:
        if not func.name.startswith("test_"):
            continue
        problem = _test_shape_error(func)
        if problem is not None:
            print(
                format_diagnostic(
                    Diagnostic(func.span.path, func.span.line, func.span.column, problem),
                    loaded.sources,
                ),
                file=sys.stderr,
            )
            bad = True
            continue
        cases.append(Case(path, func.name))
    if bad:
        return [], 1
    return cases, 0


def _safe_text(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""


def _test_shape_error(func: Func) -> str | None:
    if func.params:
        return f"{func.name} must be fn {func.name}() -> bool"
    if func.ret.is_slice or func.ret.is_option or func.ret.module or func.ret.name != "bool":
        return f"{func.name} must be fn {func.name}() -> bool"
    return None


def _ensure_main(program: Program) -> None:
    module = program.modules[program.entry].source
    if any(func.name == "main" for func in module.funcs):
        return
    span = module.span
    module.funcs.append(
        Func(
            name="main",
            params=[],
            ret=TypeRef("i32", span),
            body=[Return(IntLit(0, span), span)],
            span=span,
            name_span=span,
        )
    )


def _install_harness(program: Program, test_name: str) -> None:
    module = program.modules[program.entry].source
    main = next(func for func in module.funcs if func.name == "main")
    span = main.span
    main.body = [
        If(
            cond=Call(Name(test_name, span), [], span),
            then_body=[Return(IntLit(0, span), span)],
            else_body=[Return(IntLit(1, span), span)],
            span=span,
        )
    ]


def _matches(case: Case, pattern: str | None) -> bool:
    if not pattern:
        return True
    return pattern in case.label() or pattern in case.name or pattern in case.path


def _run_case(case: Case) -> tuple[bool, float, str]:
    started = time.perf_counter()
    loaded = load_program(case.path)
    diagnostics = list(loaded.diagnostics)
    program = loaded.program
    if program is None or diagnostics:
        elapsed = time.perf_counter() - started
        return False, elapsed, _format_all(diagnostics, loaded.sources)
    _ensure_main(program)
    _install_harness(program, case.name)
    diagnostics = verify(program)
    if diagnostics:
        elapsed = time.perf_counter() - started
        return False, elapsed, _format_all(diagnostics, loaded.sources)
    with tempfile.TemporaryDirectory(prefix="lemma-test-") as directory:
        binary = Path(directory) / "test"
        built = compile_c(emit_c(program), binary)
        if built != 0:
            elapsed = time.perf_counter() - started
            return False, elapsed, "      build failed"
        try:
            proc = subprocess.run(
                [str(binary)],
                capture_output=True,
                text=True,
                timeout=30,
            )
        except subprocess.TimeoutExpired:
            elapsed = time.perf_counter() - started
            return False, elapsed, "      timed out"
        elapsed = time.perf_counter() - started
        if proc.returncode == 0:
            return True, elapsed, ""
        detail = _failure_detail(proc)
        return False, elapsed, detail


def _format_all(diagnostics: list[Diagnostic], sources: dict[str, str]) -> str:
    return "\n".join(format_diagnostic(item, sources) for item in diagnostics)


def _failure_detail(proc: subprocess.CompletedProcess[str]) -> str:
    lines = ["      returned false" if proc.returncode == 1 else f"      exit {proc.returncode}"]
    out = proc.stdout.strip()
    err = proc.stderr.strip()
    if out:
        lines.append(_indent(out))
    if err:
        lines.append(_indent(err))
    return "\n".join(lines)


def _indent(text: str) -> str:
    return "\n".join(f"      {line}" for line in text.splitlines())
