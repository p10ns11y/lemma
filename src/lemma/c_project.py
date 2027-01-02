"""Extract C overlay facts from a project compile database.

Facts come from clang's JSON AST, the preprocessor dump, -fstack-usage,
gcov, and the ELF object reader. This module does not read C source text.
"""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

from lemma.bbox_facts import ancestor_pairs
from lemma.c_facts import RANKS, _before_pairs, _bool_rows
from lemma.check_bin import _read_elf, _sections

FIXED = {
    "int8_t",
    "int16_t",
    "int32_t",
    "int64_t",
    "uint8_t",
    "uint16_t",
    "uint32_t",
    "uint64_t",
    "size_t",
    "bool",
    "_Bool",
    "void",
    "char",
}

HOSTED = {
    "main",
    "printf",
    "fprintf",
    "fflush",
    "abort",
    "exit",
    "_exit",
    "malloc",
    "free",
    "memcpy",
    "memset",
    "strlen",
}

CONTROL = {"return", "goto", "break", "continue"}


def _rows(names: list[str], values: dict[str, object]) -> list[dict[str, object]]:
    return [{"args": [name], "value": values[name]} for name in names]


def _load_commands(project: Path) -> list[dict[str, object]]:
    path = project / "compile_commands.json"
    if not path.is_file():
        raise ValueError(f"{project} has no compile_commands.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError("compile_commands.json must be a non-empty list")
    return data


def _argv(entry: dict[str, object]) -> tuple[Path, list[str]]:
    directory = Path(str(entry["directory"]))
    if "arguments" in entry:
        raw = entry["arguments"]
        if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
            raise ValueError("compile command arguments must be strings")
        args = list(raw)
    else:
        command = entry.get("command")
        if not isinstance(command, str):
            raise ValueError("compile command needs arguments or command")
        args = shlex.split(command)
    source = Path(str(entry["file"]))
    if not source.is_absolute():
        source = directory / source
    return directory, args


def _without_output(args: list[str]) -> list[str]:
    cleaned: list[str] = []
    skip_next = False
    for arg in args:
        if skip_next:
            skip_next = False
            continue
        if arg == "-o":
            skip_next = True
            continue
        if arg.startswith("-o") and arg != "-o":
            continue
        if arg == "-c":
            continue
        cleaned.append(arg)
    if not cleaned:
        cleaned = ["clang"]
    cleaned[0] = "clang"
    return cleaned


def _run(command: list[str], directory: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=directory,
        capture_output=True,
        text=True,
        check=False,
    )


def _clang_ast(directory: Path, args: list[str], source: Path) -> dict[str, object]:
    command = _without_output(args) + ["-Xclang", "-ast-dump=json", "-fsyntax-only"]
    if str(source) not in command and source.name not in command:
        command.append(str(source))
    proc = _run(command, directory)
    if proc.returncode != 0:
        raise ValueError(proc.stderr.strip() or f"clang AST failed for {source}")
    payload, _end = json.JSONDecoder().raw_decode(proc.stdout)
    if not isinstance(payload, dict):
        raise ValueError(f"clang AST for {source} is not an object")
    return payload


def _loc_file(node: dict[str, object]) -> str | None:
    for key in ("loc", "range"):
        item = node.get(key)
        if not isinstance(item, dict):
            continue
        if key == "range":
            begin = item.get("begin")
            item = begin if isinstance(begin, dict) else None
        if isinstance(item, dict) and isinstance(item.get("file"), str):
            return str(item["file"])
    return None


def _same_file(left: Path, right: str, directory: Path) -> bool:
    candidate = Path(right)
    if not candidate.is_absolute():
        candidate = directory / candidate
    try:
        return left.resolve() == candidate.resolve()
    except OSError:
        return candidate.name == left.name


def _main_decls(ast: dict[str, object], source: Path, directory: Path) -> list[dict[str, object]]:
    current = str(source)
    found: list[dict[str, object]] = []
    for node in ast.get("inner") or []:
        if not isinstance(node, dict):
            continue
        file_name = _loc_file(node)
        if file_name is not None:
            current = file_name
        if node.get("isImplicit"):
            continue
        if _same_file(source, current, directory):
            found.append(node)
    return found


def _line(node: dict[str, object]) -> int | None:
    loc = node.get("loc")
    if isinstance(loc, dict) and isinstance(loc.get("line"), int):
        return int(loc["line"])
    range_ = node.get("range")
    if isinstance(range_, dict):
        begin = range_.get("begin")
        if isinstance(begin, dict) and isinstance(begin.get("line"), int):
            return int(begin["line"])
    return None


def _end_line(node: dict[str, object]) -> int | None:
    range_ = node.get("range")
    if isinstance(range_, dict):
        end = range_.get("end")
        if isinstance(end, dict) and isinstance(end.get("line"), int):
            return int(end["line"])
    return _line(node)


def _walk(node: object) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    if not isinstance(node, dict):
        return found
    found.append(node)
    for child in node.get("inner") or []:
        found.extend(_walk(child))
    return found


def _parents(node: object, parent: dict[str, object] | None = None) -> dict[int, dict[str, object]]:
    found: dict[int, dict[str, object]] = {}
    if not isinstance(node, dict):
        return found
    if parent is not None:
        found[id(node)] = parent
    for child in node.get("inner") or []:
        found.update(_parents(child, node))
    return found


def _qual(node: dict[str, object]) -> str:
    ty = node.get("type")
    if isinstance(ty, dict):
        return str(ty.get("qualType") or "")
    return ""


def _return_type(node: dict[str, object]) -> str:
    qual = _qual(node)
    if "(" in qual:
        return qual.split("(", 1)[0].strip()
    return qual


def _has_kind(node: object, kind: str) -> bool:
    return any(item.get("kind") == kind for item in _walk(node))


def _callee(call: dict[str, object]) -> tuple[str | None, bool]:
    for child in call.get("inner") or []:
        if not isinstance(child, dict):
            continue
        for item in _walk(child):
            if item.get("kind") == "DeclRefExpr":
                decl = item.get("referencedDecl")
                if isinstance(decl, dict) and decl.get("kind") == "FunctionDecl":
                    return str(decl.get("name")), False
                return None, True
    return None, True


def _depth(node: object, level: int = 0) -> int:
    if not isinstance(node, dict):
        return level
    kind = node.get("kind")
    nested = level + 1 if kind in {"IfStmt", "ForStmt", "WhileStmt", "DoStmt", "SwitchStmt"} else level
    best = nested
    for child in node.get("inner") or []:
        best = max(best, _depth(child, nested))
    return best


def _complexity(node: object) -> int:
    score = 1
    for item in _walk(node):
        if item.get("kind") in {"IfStmt", "ForStmt", "WhileStmt", "DoStmt", "SwitchStmt", "ConditionalOperator"}:
            score += 1
        if item.get("kind") == "BinaryOperator" and item.get("opcode") in {"&&", "||"}:
            score += 1
    return score


def _loop_bound(node: dict[str, object]) -> bool:
    if node.get("kind") == "ForStmt":
        return _has_kind(node, "IntegerLiteral") or _has_kind(node, "DeclRefExpr")
    if node.get("kind") in {"WhileStmt", "DoStmt"}:
        return _has_kind(node, "BinaryOperator")
    return False


def _deref_depth(node: object) -> int:
    if not isinstance(node, dict):
        return 0
    own = 0
    if node.get("kind") == "MemberExpr" and node.get("isArrow"):
        own = 1
    if node.get("kind") == "UnaryOperator" and node.get("opcode") == "*":
        own = 1
    child_best = 0
    for child in node.get("inner") or []:
        child_best = max(child_best, _deref_depth(child))
    return own + child_best if own else child_best


def _assign_in(node: object) -> bool:
    for item in _walk(node):
        if item.get("kind") == "BinaryOperator" and item.get("opcode") in {"=", "+=", "-=", "*=", "/="}:
            return True
        if item.get("kind") == "CompoundAssignOperator":
            return True
    return False


def _type_ok(qual: str) -> bool:
    bare = qual.replace("const ", "").replace("volatile ", "")
    bare = bare.replace("*", " ").strip()
    if bare in FIXED or bare.startswith("struct ") or bare.startswith("enum ") or bare.startswith("union "):
        return True
    return bare.endswith("_t")


def _fnptr_type(qual: str) -> bool:
    return "(*)" in qual.replace(" ", "")


class ProjectFacts:
    def __init__(self, prefix: str, allow: set[str]) -> None:
        self.prefix = prefix
        self.allow = allow
        self.funcs: dict[str, dict[str, object]] = {}
        self.calls: set[tuple[str, str]] = set()
        self.loops: list[tuple[str, bool, int]] = []
        self.symbols: list[str] = []
        self.literals: list[bool] = []
        self.sections: list[str] = []
        self.switches: list[bool] = []
        self.macros: list[tuple[str, bool]] = []
        self.headers: list[bool] = []
        self.status_calls: list[bool] = []
        self.types: list[bool] = []
        self.unions: list[bool] = []
        self.decls: list[bool] = []
        self.exprs_deref: list[bool] = []
        self.exprs_fnptr: list[bool] = []
        self.exprs_assign: list[bool] = []
        self.exprs_ternary: list[bool] = []
        self.ptrs: list[bool] = []
        self.exports: list[tuple[str, bool, bool]] = []
        self.globals: list[bool] = []
        self.enums: list[tuple[str, list[tuple[str, str]]]] = []
        self.helpers: set[str] = set()
        self.stack: dict[str, int] = {}
        self.coverage: dict[str, float] = {}

    def add_symbol(self, name: str) -> None:
        if name and name not in self.symbols:
            self.symbols.append(name)

    def section(self, name: str) -> None:
        if name not in self.sections:
            self.sections.append(name)


def _enum_values(node: dict[str, object]) -> list[tuple[str, str]]:
    values: list[tuple[str, str]] = []
    for child in node.get("inner") or []:
        if not isinstance(child, dict) or child.get("kind") != "EnumConstantDecl":
            continue
        literal = next(
            (item for item in _walk(child) if item.get("kind") == "IntegerLiteral" and "value" in item),
            None,
        )
        constant = next(
            (item for item in _walk(child) if item.get("kind") == "ConstantExpr" and "value" in item),
            None,
        )
        value = ""
        if literal is not None:
            value = str(literal.get("value"))
        elif constant is not None:
            value = str(constant.get("value"))
        values.append((str(child.get("name")), value))
    return values


def _nodiscard(node: dict[str, object]) -> bool:
    return any(item.get("kind") == "WarnUnusedResultAttr" for item in _walk(node))


def _collect_unit(
    facts: ProjectFacts,
    ast: dict[str, object],
    source: Path,
    directory: Path,
    has_include: bool,
) -> None:
    if has_include:
        facts.section("includes")
    for node in _main_decls(ast, source, directory):
        kind = node.get("kind")
        if kind == "EnumDecl":
            facts.section("constants")
            name = str(node.get("name") or f"enum_{len(facts.enums)}")
            values = _enum_values(node)
            for const_name, _value in values:
                facts.add_symbol(const_name)
            facts.enums.append((name, values))
        elif kind in {"RecordDecl", "TypedefDecl"}:
            if kind == "TypedefDecl" and str(node.get("name") or "").startswith("__"):
                continue
            facts.section("types")
            name = str(node.get("name") or "")
            if name:
                facts.add_symbol(name)
            if kind == "RecordDecl" and node.get("tagUsed") == "union":
                tagged = any(
                    isinstance(child, dict)
                    and child.get("kind") == "FieldDecl"
                    and "tag" in str(child.get("name") or "")
                    for child in node.get("inner") or []
                )
                facts.unions.append(tagged)
            for child in _walk(node):
                if child.get("kind") == "FieldDecl":
                    facts.types.append(_type_ok(_qual(child)))
                    if _fnptr_type(_qual(child)):
                        facts.exprs_fnptr.append(False)
        elif kind == "VarDecl":
            name = str(node.get("name") or "")
            facts.add_symbol(name)
            qual = _qual(node)
            facts.globals.append("const" in qual.split())
            facts.types.append(_type_ok(qual))
            if _fnptr_type(qual):
                immutable = node.get("storageClass") == "static" and "const" in qual
                facts.exprs_fnptr.append(immutable)
        elif kind == "FunctionDecl" and node.get("name"):
            _collect_function(facts, node)


def _collect_function(facts: ProjectFacts, node: dict[str, object]) -> None:
    name = str(node.get("name"))
    body = next(
        (
            child
            for child in node.get("inner") or []
            if isinstance(child, dict) and child.get("kind") == "CompoundStmt"
        ),
        None,
    )
    if body is None:
        return
    static = node.get("storageClass") == "static"
    if name == "main":
        facts.section("main")
    elif static:
        facts.section("helpers")
    else:
        facts.section("functions")
    facts.add_symbol(name)
    start = _line(node) or 1
    end = _end_line(node) or start
    params = [
        child
        for child in node.get("inner") or []
        if isinstance(child, dict) and child.get("kind") == "ParmVarDecl"
    ]
    for param in params:
        qual = _qual(param)
        facts.types.append(_type_ok(qual))
        if "*" in qual:
            written = _writes_param(body, str(param.get("name")))
            facts.ptrs.append("const" in qual or written)
        if _fnptr_type(qual):
            facts.exprs_fnptr.append(False)
    if name != "main":
        facts.types.append(_type_ok(_return_type(node)))
    parents = _parents(body)
    static_bad = False
    for item in _walk(body):
        kind = item.get("kind")
        if kind == "VarDecl":
            if item.get("storageClass") == "static" and "const" not in _qual(item):
                static_bad = True
            initialized = any(
                isinstance(child, dict) and child.get("kind") not in {"FullComment", "QualType"}
                for child in item.get("inner") or []
            )
            facts.decls.append(initialized)
            facts.types.append(_type_ok(_qual(item)))
            if _fnptr_type(_qual(item)):
                facts.exprs_fnptr.append(False)
        if kind in {"ForStmt", "WhileStmt", "DoStmt"}:
            loop_start = _line(item) or start
            loop_end = _end_line(item) or loop_start
            facts.loops.append((f"{name}_{len(facts.loops)}", _loop_bound(item), max(loop_end - loop_start - 1, 0)))
        if kind == "SwitchStmt":
            facts.switches.append(_switch_ok(item))
        if kind == "CallExpr":
            callee, indirect = _callee(item)
            if callee:
                facts.calls.add((name, callee))
                if callee not in facts.funcs and callee not in HOSTED and not callee.startswith(facts.prefix):
                    facts.helpers.add(callee)
            else:
                facts.helpers.add(f"indirect_{len(facts.helpers)}")
                facts.exprs_fnptr.append(False)
            parent = parents.get(id(item))
            bare = parent is not None and parent.get("kind") == "CompoundStmt"
            returns_void = _qual(item) in {"void", ""}
            facts.status_calls.append(returns_void or not bare)
        if kind == "IntegerLiteral":
            facts.literals.append(str(item.get("value")) in {"0", "1"})
        if kind in {"MemberExpr", "UnaryOperator"}:
            facts.exprs_deref.append(_deref_depth(item) <= 1)
        if kind == "ConditionalOperator":
            nested = any(
                isinstance(child, dict) and child.get("kind") == "ConditionalOperator"
                for child in _walk(item)[1:]
            )
            facts.exprs_ternary.append(not nested)
        if kind == "IfStmt":
            cond = (item.get("inner") or [None])[0]
            facts.exprs_assign.append(not _assign_in(cond))
    indirect = any(item.get("kind") == "CallExpr" and _callee(item)[1] for item in _walk(body))
    facts.funcs[name] = {
        "lines": max(end - start + 1, 1),
        "depth": _depth(body),
        "goto": _has_kind(body, "GotoStmt"),
        "params": len(params),
        "complexity": _complexity(body),
        "no_func_static": not static_bad,
        "indirect": indirect,
    }
    if not static and name != "main":
        returns_void = _return_type(node) == "void"
        facts.exports.append((name, name.startswith(facts.prefix), returns_void or _nodiscard(node)))


def _writes_param(body: dict[str, object], name: str) -> bool:
    for item in _walk(body):
        if item.get("kind") == "BinaryOperator" and item.get("opcode") == "=":
            left = (item.get("inner") or [None])[0]
            if isinstance(left, dict) and _mentions(left, name):
                return True
        if item.get("kind") == "UnaryOperator" and item.get("opcode") in {"++", "--"}:
            if _mentions(item, name):
                return True
    return False


def _mentions(node: object, name: str) -> bool:
    for item in _walk(node):
        decl = item.get("referencedDecl")
        if isinstance(decl, dict) and decl.get("name") == name:
            return True
    return False


def _switch_ok(node: dict[str, object]) -> bool:
    cases = [item for item in _walk(node) if item.get("kind") in {"CaseStmt", "DefaultStmt"}]
    if not any(item.get("kind") == "DefaultStmt" for item in cases):
        return False
    for case in cases:
        body = [
            child
            for child in case.get("inner") or []
            if isinstance(child, dict) and child.get("kind") not in {"IntegerLiteral", "ConstantExpr"}
        ]
        if not body:
            continue
        if not any(child.get("kind") in {"BreakStmt", "ReturnStmt", "ContinueStmt"} for child in _walk(case)):
            return False
    return True


def _project_file(name: str, project: Path) -> bool:
    path = Path(name)
    if not path.is_absolute():
        path = project / path
    try:
        path.resolve().relative_to(project.resolve())
    except ValueError:
        return False
    return path.suffix in {".c", ".h"}


def _preprocess(directory: Path, args: list[str], source: Path, project: Path) -> tuple[bool, list[tuple[str, bool]]]:
    command = _without_output(args) + ["-E", "-dD", "-H"]
    if str(source) not in command and source.name not in command:
        command.append(str(source))
    proc = _run(command, directory)
    if proc.returncode != 0:
        raise ValueError(proc.stderr.strip() or f"preprocessor failed for {source}")
    has_include = False
    for line in proc.stderr.splitlines():
        if line.startswith(". ") or line.startswith("."):
            has_include = True
            break
    macros: list[tuple[str, bool]] = []
    current = str(source)
    for line in proc.stdout.splitlines():
        if line.startswith("# ") and '"' in line:
            current = line.split('"', 2)[1]
            continue
        if not line.startswith("#define ") or not _project_file(current, project):
            continue
        rest = line[len("#define ") :]
        name = rest.split("(", 1)[0].split(" ", 1)[0]
        body = rest[len(name) :]
        words = {part.strip("();") for part in body.replace("(", " ").replace(")", " ").split()}
        ok = name.isupper() or name.endswith("_TRY")
        if words & CONTROL and not name.endswith("_TRY"):
            ok = False
        macros.append((name, ok))
    return has_include, macros


def _stack_usage(directory: Path, args: list[str], source: Path, work: Path) -> dict[str, int]:
    output = work / (source.stem + ".o")
    command = _without_output(args) + ["-fstack-usage", "-c", "-o", str(output)]
    if str(source) not in command and source.name not in command:
        command.append(str(source))
    proc = _run(command, directory)
    if proc.returncode != 0:
        raise ValueError(proc.stderr.strip() or f"stack usage failed for {source}")
    data = _read_elf(output)
    _sections(data)
    usage = output.with_suffix(".su")
    found: dict[str, int] = {}
    if usage.is_file():
        for line in usage.read_text(encoding="utf-8").splitlines():
            parts = line.split("\t")
            if len(parts) >= 2:
                name = parts[0].rsplit(":", 1)[-1]
                found[name] = int(parts[1])
    return found


def _coverage(work: Path, commands: list[dict[str, object]]) -> dict[str, float]:
    objects: list[Path] = []
    sources: list[tuple[Path, Path]] = []
    for entry in commands:
        directory, args = _argv(entry)
        source = Path(str(entry["file"]))
        if not source.is_absolute():
            source = directory / source
        output = work / (source.stem + ".o")
        command = _without_output(args)
        command[0] = "gcc"
        command += ["--coverage", "-O0", "-c", "-o", str(output)]
        if str(source) not in command and source.name not in command:
            command.append(str(source))
        proc = _run(command, directory)
        if proc.returncode != 0:
            raise ValueError(proc.stderr.strip() or f"coverage compile failed for {source}")
        objects.append(output)
        sources.append((directory, source))
    binary = work / "coverage_bin"
    link = subprocess.run(
        ["gcc", "--coverage", "-o", str(binary), *[str(path) for path in objects]],
        capture_output=True,
        text=True,
        check=False,
    )
    if link.returncode == 0:
        subprocess.run([str(binary)], cwd=work, capture_output=True, text=True, check=False)
    coverage: dict[str, float] = {}
    for _directory, source in sources:
        proc = subprocess.run(
            ["gcov", "-f", "-o", str(work), str(source)],
            cwd=work,
            capture_output=True,
            text=True,
            check=False,
        )
        current = None
        for line in proc.stdout.splitlines():
            if line.startswith("Function '") and line.endswith("'"):
                current = line[len("Function '") : -1]
                continue
            if current is not None and line.startswith("Lines executed:"):
                percent = line.split(":", 1)[1].split("%", 1)[0]
                coverage[current] = float(percent) / 100.0
                current = None
    return coverage


def _header_ast(header: Path) -> dict[str, object]:
    proc = subprocess.run(
        ["clang", "-Xclang", "-ast-dump=json", "-fsyntax-only", "-std=c11", str(header)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise ValueError(proc.stderr.strip() or f"cannot read header {header}")
    payload, _end = json.JSONDecoder().raw_decode(proc.stdout)
    if not isinstance(payload, dict):
        raise ValueError(f"header AST for {header} is not an object")
    return payload


def _header_shape(header: Path) -> dict[str, object]:
    ast = _header_ast(header)
    functions: dict[str, str] = {}
    records: dict[str, list[str]] = {}
    enums: dict[str, list[tuple[str, str]]] = {}
    for node in _main_decls(ast, header, header.parent):
        if node.get("kind") == "FunctionDecl" and node.get("name"):
            functions[str(node["name"])] = _qual(node)
        elif node.get("kind") == "RecordDecl" and node.get("name"):
            records[str(node["name"])] = [
                f"{child.get('name')}:{_qual(child)}"
                for child in node.get("inner") or []
                if isinstance(child, dict) and child.get("kind") == "FieldDecl"
            ]
        elif node.get("kind") == "EnumDecl":
            enums[str(node.get("name") or "enum")] = _enum_values(node)
    return {"functions": functions, "records": records, "enums": enums}


def _version(header: Path) -> int:
    shape = _header_shape(header)
    enums = shape["enums"]
    if not isinstance(enums, dict):
        return 0
    for values in enums.values():
        if not isinstance(values, list):
            continue
        for name, value in values:
            if str(name).endswith("ABI_VERSION") and str(value).isdigit():
                return int(value)
    return 0


def _abi(header: Path, base: Path | None) -> tuple[bool, bool]:
    if base is None:
        return False, False
    changed = _header_shape(header) != _header_shape(base)
    bumped = _version(header) > _version(base)
    return changed, bumped


def _header_ok(header: Path) -> bool:
    ast = _header_ast(header)
    for node in _main_decls(ast, header, header.parent):
        if node.get("kind") == "FunctionDecl" and any(
            isinstance(child, dict) and child.get("kind") == "CompoundStmt" for child in node.get("inner") or []
        ):
            return False
        if node.get("kind") == "VarDecl":
            return False
    return True


def _enum_append_only(current: list[tuple[str, str]], previous: list[tuple[str, str]] | None) -> bool:
    if previous is None:
        return True
    if len(current) < len(previous):
        return False
    return current[: len(previous)] == previous


def facts_from_project(
    project: Path,
    prefix: str,
    allow: set[str],
    header: Path | None,
    base_header: Path | None,
) -> dict[str, object]:
    commands = _load_commands(project)
    facts = ProjectFacts(prefix, allow)
    with tempfile.TemporaryDirectory(prefix="lemma-c-facts-") as directory:
        work = Path(directory)
        for entry in commands:
            compile_dir, args = _argv(entry)
            source = Path(str(entry["file"]))
            if not source.is_absolute():
                source = compile_dir / source
            has_include, macros = _preprocess(compile_dir, args, source, project)
            facts.macros.extend(macros)
            ast = _clang_ast(compile_dir, args, source)
            _collect_unit(facts, ast, source, compile_dir, has_include)
            facts.stack.update(_stack_usage(compile_dir, args, source, work))
        facts.coverage = _coverage(work, commands)
    if header is not None:
        facts.headers.append(_header_ok(header))
        header_ast = _header_ast(header)
        for node in _main_decls(header_ast, header, header.parent):
            if node.get("kind") == "EnumDecl":
                name = str(node.get("name") or f"enum_{len(facts.enums)}")
                if name not in {existing for existing, _values in facts.enums}:
                    facts.enums.append((name, _enum_values(node)))
    changed, bumped = _abi(header, base_header) if header is not None else (False, False)
    previous_enums: dict[str, list[tuple[str, str]]] = {}
    if base_header is not None:
        shape = _header_shape(base_header)
        raw_enums = shape["enums"]
        if isinstance(raw_enums, dict):
            previous_enums = {str(key): list(value) for key, value in raw_enums.items()}
            for name, _values in facts.enums:
                if name not in previous_enums and "enum" in previous_enums and name.startswith("enum_"):
                    previous_enums[name] = previous_enums["enum"]
    mutation_path = project / "mutation.json"
    if not mutation_path.is_file():
        raise ValueError(f"{project} has no mutation.json")
    mutation = json.loads(mutation_path.read_text(encoding="utf-8"))
    score = mutation.get("score") if isinstance(mutation, dict) else None
    minimum = mutation.get("min") if isinstance(mutation, dict) else None
    if not isinstance(score, (int, float)) or not isinstance(minimum, (int, float)):
        raise ValueError("mutation.json needs numeric score and min")
    crap_limit = 6
    if isinstance(mutation, dict) and isinstance(mutation.get("crap_limit"), int):
        crap_limit = int(mutation["crap_limit"])

    func_names = list(facts.funcs)
    if not func_names:
        raise ValueError("project has no function definitions")
    loop_names = [name for name, _bounded, _lines in facts.loops]
    lit_names = [f"lit_{index}" for index in range(len(facts.literals))]
    reach = ancestor_pairs(func_names, {(a, b) for a, b in facts.calls if a in facts.funcs and b in facts.funcs})
    sections = facts.sections or ["functions"]
    symbols = facts.symbols or func_names

    def names(prefix_name: str, count: int) -> list[str]:
        return [f"{prefix_name}_{index}" for index in range(count)]

    switches = names("sw", len(facts.switches))
    macro_names = [name for name, _ok in facts.macros]
    macro_ok = [ok for _name, ok in facts.macros]
    headers = names("header", len(facts.headers))
    calls = names("call", len(facts.status_calls))
    types = names("ty", len(facts.types))
    unions = names("un", len(facts.unions))
    decls = names("decl", len(facts.decls))
    expr_count = max(
        len(facts.exprs_deref),
        len(facts.exprs_fnptr),
        len(facts.exprs_assign),
        len(facts.exprs_ternary),
    )
    exprs = names("expr", expr_count)
    ptrs = names("ptr", len(facts.ptrs))
    exports = [name for name, _prefixed, _nodiscard_ok in facts.exports]
    globals_ = names("global", len(facts.globals))
    enums = [name for name, _values in facts.enums]
    helpers = sorted(facts.helpers)

    def pad(values: list[bool]) -> list[bool]:
        if len(values) >= len(exprs):
            return values
        return values + [True] * (len(exprs) - len(values))

    chain = _chain(func_names, facts.calls)
    crap_values = {}
    for name in func_names:
        complexity = int(facts.funcs[name]["complexity"])
        covered = facts.coverage.get(name, 0.0)
        crap_values[name] = int(complexity * complexity * ((1.0 - covered) ** 3) + complexity)

    return {
        "domains": {
            "Func": func_names,
            "Loop": loop_names,
            "Symbol": symbols,
            "Lit": lit_names,
            "Section": sections,
            "Switch": switches,
            "Macro": macro_names,
            "Header": headers,
            "Call": calls,
            "Type": types,
            "Union": unions,
            "Decl": decls,
            "Expr": exprs,
            "Ptr": ptrs,
            "Helper": helpers,
            "Export": exports,
            "Global": globals_,
            "Enum": enums,
            "Abi": ["abi"],
            "Run": ["suite"],
        },
        "facts": {
            "lines": _rows(func_names, {name: int(facts.funcs[name]["lines"]) for name in func_names}),
            "depth": _rows(func_names, {name: int(facts.funcs[name]["depth"]) for name in func_names}),
            "has_goto": _rows(func_names, {name: bool(facts.funcs[name]["goto"]) for name in func_names}),
            "calls": _bool_rows(func_names, {(a, b) for a, b in facts.calls if a in facts.funcs and b in facts.funcs}),
            "reach": _bool_rows(func_names, reach),
            "prefixed": _rows(symbols, {name: name.lower().startswith(prefix.lower()) for name in symbols}),
            "hosted": _rows(symbols, {name: name in HOSTED for name in symbols}),
            "literal_ok": _rows(lit_names, {f"lit_{index}": ok for index, ok in enumerate(facts.literals)}),
            "rank": [{"args": [name], "value": RANKS.get(name, 5)} for name in sections],
            "before": _bool_rows(sections, _before_pairs(sections)),
            "bounded": _rows(loop_names, {name: bounded for name, bounded, _lines in facts.loops}),
            "params": _rows(func_names, {name: int(facts.funcs[name]["params"]) for name in func_names}),
            "loop_lines": _rows(loop_names, {name: lines for name, _bounded, lines in facts.loops}),
            "complexity": _rows(func_names, {name: int(facts.funcs[name]["complexity"]) for name in func_names}),
            "no_func_static": _rows(func_names, {name: bool(facts.funcs[name]["no_func_static"]) for name in func_names}),
            "switch_ok": _rows(switches, {name: facts.switches[index] for index, name in enumerate(switches)}),
            "deref_ok": _rows(exprs, {name: pad(facts.exprs_deref)[index] for index, name in enumerate(exprs)}),
            "fnptr_ok": _rows(exprs, {name: pad(facts.exprs_fnptr)[index] for index, name in enumerate(exprs)}),
            "fixed_width": _rows(types, {name: facts.types[index] for index, name in enumerate(types)}),
            "const_ptr": _rows(ptrs, {name: facts.ptrs[index] for index, name in enumerate(ptrs)}),
            "union_tagged": _rows(unions, {name: facts.unions[index] for index, name in enumerate(unions)}),
            "initialized": _rows(decls, {name: facts.decls[index] for index, name in enumerate(decls)}),
            "no_assign_cond": _rows(exprs, {name: pad(facts.exprs_assign)[index] for index, name in enumerate(exprs)}),
            "no_nested_ternary": _rows(exprs, {name: pad(facts.exprs_ternary)[index] for index, name in enumerate(exprs)}),
            "macro_ok": _rows(macro_names, {name: ok for name, ok in facts.macros}),
            "header_ok": _rows(headers, {name: facts.headers[index] for index, name in enumerate(headers)}),
            "status_checked": _rows(calls, {name: facts.status_calls[index] for index, name in enumerate(calls)}),
            "stack": _rows(func_names, {name: int(facts.stack.get(name, 0)) for name in func_names}),
            "chain": _rows(func_names, chain),
            "indirect": _rows(func_names, {name: bool(facts.funcs[name]["indirect"]) for name in func_names}),
            "allowed": _rows(helpers, {name: name in allow or name in HOSTED for name in helpers}),
            "export_prefixed": _rows(exports, {name: prefixed for name, prefixed, _ok in facts.exports}),
            "nodiscard": _rows(exports, {name: ok for name, _prefixed, ok in facts.exports}),
            "immutable_global": _rows(globals_, {name: facts.globals[index] for index, name in enumerate(globals_)}),
            "enum_append_only": _rows(
                enums,
                {name: _enum_append_only(values, previous_enums.get(name)) for name, values in facts.enums},
            ),
            "abi_changed": [{"args": ["abi"], "value": changed}],
            "abi_bumped": [{"args": ["abi"], "value": bumped}],
            "crap": _rows(func_names, crap_values),
            "crap_limit": _rows(func_names, {name: crap_limit for name in func_names}),
            "mutation_score": [
                {
                    "args": ["suite"],
                    "value": int(round(float(score) * 100)) if float(score) <= 1 else int(score),
                }
            ],
            "mutation_min": [
                {
                    "args": ["suite"],
                    "value": int(round(float(minimum) * 100)) if float(minimum) <= 1 else int(minimum),
                }
            ],
        },
    }


def _chain(funcs: list[str], calls: set[tuple[str, str]]) -> dict[str, int]:
    succ = {name: [] for name in funcs}
    for caller, callee in calls:
        if caller in succ and callee in succ:
            succ[caller].append(callee)
    memo: dict[str, int] = {}
    visiting: set[str] = set()

    def depth(name: str) -> int:
        if name in visiting:
            return len(funcs) + 1
        if name in memo:
            return memo[name]
        visiting.add(name)
        best = 1
        for callee in succ[name]:
            best = max(best, 1 + depth(callee))
        visiting.remove(name)
        memo[name] = best
        return best

    return {name: depth(name) for name in funcs}


PROFILE_DOMAINS = {
    "legible": [
        "Func", "Loop", "Symbol", "Lit", "Section", "Switch", "Macro", "Header",
        "Call", "Type", "Union", "Decl", "Expr", "Ptr",
    ],
    "ebpf_style": ["Func", "Loop", "Helper"],
    "ffi": ["Export", "Call", "Global", "Enum", "Abi"],
    "quality": ["Func", "Run"],
    "c_legible": ["Func", "Loop", "Symbol", "Lit", "Section"],
}

PROFILE_FACTS = {
    "legible": [
        "lines", "depth", "has_goto", "calls", "reach", "prefixed", "hosted",
        "literal_ok", "rank", "before", "bounded", "params", "loop_lines",
        "complexity", "no_func_static", "switch_ok", "deref_ok", "fnptr_ok",
        "fixed_width", "const_ptr", "union_tagged", "initialized",
        "no_assign_cond", "no_nested_ternary", "macro_ok", "header_ok",
        "status_checked",
    ],
    "ebpf_style": ["bounded", "stack", "chain", "indirect", "reach", "allowed"],
    "ffi": [
        "export_prefixed", "nodiscard", "status_checked", "immutable_global",
        "enum_append_only", "abi_changed", "abi_bumped",
    ],
    "quality": ["crap", "crap_limit", "mutation_score", "mutation_min"],
    "c_legible": [
        "lines", "depth", "has_goto", "calls", "reach", "prefixed", "hosted",
        "literal_ok", "rank", "before", "bounded",
    ],
}


def _profile_payload(payload: dict[str, object], profile: str) -> dict[str, object]:
    domains = payload["domains"]
    facts = payload["facts"]
    if not isinstance(domains, dict) or not isinstance(facts, dict):
        raise ValueError("facts payload is incomplete")
    return {
        "domains": {name: domains[name] for name in PROFILE_DOMAINS[profile]},
        "facts": {name: facts[name] for name in PROFILE_FACTS[profile]},
    }


def write_profile_facts(payload: dict[str, object], output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    for profile in PROFILE_DOMAINS:
        text = json.dumps(_profile_payload(payload, profile), indent=2, sort_keys=True) + "\n"
        (output / f"{profile}.facts.json").write_text(text, encoding="utf-8")


def run_c_facts_project(
    project: str,
    output: str,
    prefix: str,
    allow: list[str],
    header: str | None,
    base_header: str | None,
) -> int:
    try:
        payload = facts_from_project(
            Path(project),
            prefix,
            set(allow),
            Path(header) if header else None,
            Path(base_header) if base_header else None,
        )
        write_profile_facts(payload, Path(output))
    except (OSError, ValueError, json.JSONDecodeError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    return 0
