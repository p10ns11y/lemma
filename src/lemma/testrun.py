"""Discover, build, and run Lemma test functions."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from lemma.ast import (
    Diagnostic,
    Func,
    IntLit,
    LocatedError,
    Program,
    Return,
    TypeRef,
    format_diagnostic,
)
from lemma.build import compile_c
from lemma.check import verify
from lemma.emit import c_ident, emit_c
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
    file_tests: dict[str, list[str]] = {}
    for path, named_file in files:
        found, status = _cases_in_file(path, named=named_file)
        if status != 0:
            failed_files += 1
            continue
        cases.extend(found)
        if found:
            file_tests[path] = [case.name for case in found]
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
    selected_by_file: dict[str, list[Case]] = {}
    for case in selected:
        selected_by_file.setdefault(case.path, []).append(case)
    with tempfile.TemporaryDirectory(prefix="lemma-test-") as directory:
        work = Path(directory)
        for index, (path, file_cases) in enumerate(selected_by_file.items()):
            binary = work / f"file-{index}"
            built, build_detail = _build_file(path, file_tests[path], binary)
            if not built:
                for case in file_cases:
                    print(f"fail  {case.label()}  0.000s")
                    if build_detail:
                        print(build_detail)
                    failed += 1
                continue
            for case in file_cases:
                ok, elapsed, detail = _run_built(binary, case.name)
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
        print(format_diagnostic(err.diagnostic, {path: _safe_text(path)}), file=sys.stderr)
        return [], 1
    except (OSError, UnicodeError):
        print(f"error: cannot read {path}", file=sys.stderr)
        return [], 1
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


def _matches(case: Case, pattern: str | None) -> bool:
    if not pattern:
        return True
    return pattern in case.label() or pattern in case.name or pattern in case.path


def _build_file(path: str, test_names: list[str], binary: Path) -> tuple[bool, str]:
    loaded = load_program(path)
    diagnostics = list(loaded.diagnostics)
    program = loaded.program
    if program is None or diagnostics:
        return False, _format_all(diagnostics, loaded.sources)
    _ensure_main(program)
    diagnostics = verify(program)
    if diagnostics:
        return False, _format_all(diagnostics, loaded.sources)
    source = _with_dispatcher(emit_c(program), program, test_names)
    built = compile_c(source, binary)
    if built != 0:
        return False, "      build failed"
    return True, ""


def _with_dispatcher(source: str, program: Program, test_names: list[str]) -> str:
    patched = source.replace("int main(void)", "static int lm_entry_main(void)")
    return "#include <string.h>\n" + patched + _dispatcher_main(program, test_names)


def _dispatcher_main(program: Program, test_names: list[str]) -> str:
    lines = [
        "int main(int argc, char **argv) {",
        "    if (argc != 2) {",
        "        return 2;",
        "    }",
    ]
    module = program.entry
    for name in test_names:
        cname = f"lm_{c_ident(module)}_{c_ident(name)}"
        lines.append(f"    if (strcmp(argv[1], {_c_string(name)}) == 0) {{")
        lines.append(f"        if ({cname}()) {{")
        lines.append("            return 0;")
        lines.append("        }")
        lines.append("        return 1;")
        lines.append("    }")
    lines.append("    return 2;")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _c_string(value: str) -> str:
    pieces = ['"']
    for char in value:
        if char == "\\":
            pieces.append("\\\\")
        elif char == '"':
            pieces.append('\\"')
        elif 32 <= ord(char) <= 126:
            pieces.append(char)
        else:
            pieces.append(f"\\x{ord(char):02x}")
    pieces.append('"')
    return "".join(pieces)


def _run_built(binary: Path, test_name: str) -> tuple[bool, float, str]:
    started = time.perf_counter()
    try:
        proc = subprocess.run(
            [str(binary), test_name],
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
    return False, elapsed, _failure_detail(proc)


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
