#!/usr/bin/env python3
"""Stdlib line and branch coverage collector over src/lemma using sys.monitoring.

Captures both in-process and subprocess (./lemma) execution via a temporary
sitecustomize.py hook and saves per-file and per-function metrics to
.liturgy-work/coverage.json for liturgy:crap.
"""

from __future__ import annotations

import ast
import dis
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import CodeType

ROOT = Path(__file__).resolve().parents[1]
SRC_LEMMA = (ROOT / "src" / "lemma").resolve()
CONFIG_PATH = ROOT / "config" / "liturgy-guard.json"
WORK_DIR = ROOT / ".liturgy-work"
COVERAGE_JSON = WORK_DIR / "coverage.json"

BRANCH_OPNAMES = {
    "POP_JUMP_IF_FALSE",
    "POP_JUMP_IF_TRUE",
    "POP_JUMP_IF_NONE",
    "POP_JUMP_IF_NOT_NONE",
    "FOR_ITER",
}

SITECUSTOMIZE_SRC = r"""
import atexit
import json
import os
import sys
from pathlib import Path

_COV_DIR = os.environ.get("LEMMA_COV_DIR")
_TARGET_ROOT = os.environ.get("LEMMA_COV_ROOT")

if _COV_DIR and _TARGET_ROOT and hasattr(sys, "monitoring"):
    _target_prefix = str(Path(_TARGET_ROOT).resolve()) + os.sep
    _lines: dict[str, set[int]] = {}
    _branches: dict[str, dict[tuple[int, int], set[int]]] = {}
    _mon = sys.monitoring
    _tid = _mon.COVERAGE_ID

    try:
        _mon.use_tool_id(_tid, "lemma_liturgy_cov")
    except ValueError:
        _tid = None

    if _tid is not None:
        def _on_line(code, line_number):
            fname = code.co_filename
            if not fname.startswith(_target_prefix):
                return _mon.DISABLE
            s = _lines.get(fname)
            if s is None:
                s = set()
                _lines[fname] = s
            s.add(line_number)
            return _mon.DISABLE

        def _on_branch(code, offset, dest_offset):
            fname = code.co_filename
            if not fname.startswith(_target_prefix):
                return _mon.DISABLE
            fmap = _branches.get(fname)
            if fmap is None:
                fmap = {}
                _branches[fname] = fmap
            key = (code.co_firstlineno, offset)
            dests = fmap.get(key)
            if dests is None:
                fmap[key] = {dest_offset}
                return None
            dests.add(dest_offset)
            if len(dests) >= 2:
                return _mon.DISABLE
            return None

        _mon.register_callback(_tid, _mon.events.LINE, _on_line)
        _mon.register_callback(_tid, _mon.events.BRANCH, _on_branch)
        _mon.set_events(_tid, _mon.events.LINE | _mon.events.BRANCH)

        def _dump():
            try:
                _mon.set_events(_tid, 0)
                _mon.free_tool_id(_tid)
            except Exception:
                pass
            flat_branches = {}
            for fname, fmap in _branches.items():
                edges = []
                for (first_ln, off), dests in sorted(fmap.items()):
                    for dst in sorted(dests):
                        edges.append([first_ln, off, dst])
                flat_branches[fname] = edges
            payload = {
                "lines": {k: sorted(v) for k, v in _lines.items()},
                "branches": flat_branches,
            }
            out = Path(_COV_DIR) / f"cov-{os.getpid()}.json"
            out.write_text(json.dumps(payload), encoding="utf-8")

        atexit.register(_dump)
"""

DRIVER_SRC = r"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(os.environ["LEMMA_ROOT"])
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import test_lemma as tl

# Run all Python-exercising tests from test_lemma.py (excluding the 55s C selfhost-lexer diff
# and wall-clock micro-timing test, both of which run uninstrumented in liturgy:tdd).
SKIP = {
    "test_selfhost_lexer_matches_python_tokens",
    "test_tex_chain_10k",
}

with tempfile.TemporaryDirectory(prefix="lemma-cov-tdd-") as td:
    tmp = Path(td)
    for name in sorted(dir(tl)):
        if not name.startswith("test_") or name in SKIP:
            continue
        fn = getattr(tl, name)
        if not callable(fn):
            continue
        if fn.__code__.co_argcount == 1:
            fn(tmp)
        else:
            fn()
"""


def _iter_code_objects(code: CodeType) -> list[CodeType]:
    found = [code]
    for const in code.co_consts:
        if isinstance(const, CodeType):
            found.extend(_iter_code_objects(const))
    return found


def _static_file_info(path: Path) -> tuple[set[int], set[tuple[int, int]]]:
    """Return (executable_lines, branch_sites) for a Python source file.

    Each branch site is (code.co_firstlineno, instruction.offset) representing
    two possible outcomes (branch taken vs fallthrough).
    """
    source = path.read_text(encoding="utf-8")
    code = compile(source, str(path.resolve()), "exec")
    exec_lines: set[int] = set()
    branch_sites: set[tuple[int, int]] = set()
    for co in _iter_code_objects(code):
        for _start, _end, lineno in co.co_lines():
            if lineno is not None and lineno > 0:
                exec_lines.add(lineno)
        for ins in dis.get_instructions(co):
            if ins.opname in BRANCH_OPNAMES:
                branch_sites.add((co.co_firstlineno, ins.offset))
    return exec_lines, branch_sites


def _function_ranges(path: Path) -> list[dict[str, object]]:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    funcs: list[dict[str, object]] = []

    def visit(node: ast.AST, prefix: str = "") -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = f"{prefix}{child.name}"
                start = child.lineno
                end = getattr(child, "end_lineno", start) or start
                funcs.append({"name": qual, "lineno": start, "end_lineno": end})
                visit(child, f"{qual}.")

    visit(tree)
    return funcs


def run_coverage() -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="lemma-cov-") as td:
        tmp = Path(td)
        hook_dir = tmp / "hook"
        data_dir = tmp / "data"
        hook_dir.mkdir()
        data_dir.mkdir()
        (hook_dir / "sitecustomize.py").write_text(SITECUSTOMIZE_SRC, encoding="utf-8")

        env = os.environ.copy()
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{hook_dir}{os.pathsep}{ROOT / 'src'}" + (
            f"{os.pathsep}{existing_pp}" if existing_pp else ""
        )
        env["LEMMA_COV_DIR"] = str(data_dir)
        env["LEMMA_COV_ROOT"] = str(SRC_LEMMA)
        env["LEMMA_ROOT"] = str(ROOT)

        commands = [
            [sys.executable, "-c", DRIVER_SRC],
            [sys.executable, str(ROOT / "tests" / "test_runner.py")],
            [sys.executable, str(ROOT / "tests" / "bdd" / "run_bdd.py")],
            [sys.executable, str(ROOT / "tests" / "mbt" / "run_mbt.py")],
        ]
        for cmd in commands:
            proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                raise RuntimeError(
                    f"coverage driver command failed ({' '.join(cmd[:2])}):\n"
                    f"{proc.stdout}\n{proc.stderr}"
                )

        merged_lines: dict[str, set[int]] = {}
        merged_branches: dict[str, set[tuple[int, int, int]]] = {}
        for part in data_dir.glob("cov-*.json"):
            raw = json.loads(part.read_text(encoding="utf-8"))
            for fname, lines in raw.get("lines", {}).items():
                key = str(Path(fname).resolve())
                merged_lines.setdefault(key, set()).update(int(x) for x in lines)
            for fname, edges in raw.get("branches", {}).items():
                key = str(Path(fname).resolve())
                merged_branches.setdefault(key, set()).update(
                    (int(a), int(b), int(c)) for a, b, c in edges
                )

    files_report: dict[str, dict[str, object]] = {}
    total_lines = 0
    covered_lines = 0
    total_branches = 0
    covered_branches = 0

    for pyfile in sorted(SRC_LEMMA.glob("*.py")):
        resolved = str(pyfile.resolve())
        rel = str(pyfile.relative_to(ROOT))
        exec_lines, branch_sites = _static_file_info(pyfile)
        hit_lines = merged_lines.get(resolved, set()) & exec_lines
        raw_edges = merged_branches.get(resolved, set())
        # Count distinct destinations per static branch site, capped at 2 per site.
        site_dests: dict[tuple[int, int], set[int]] = {}
        for first_ln, off, dst in raw_edges:
            if (first_ln, off) in branch_sites:
                site_dests.setdefault((first_ln, off), set()).add(dst)
        hit_branch_count = sum(min(2, len(dests)) for dests in site_dests.values())
        file_total_branches = 2 * len(branch_sites)

        total_lines += len(exec_lines)
        covered_lines += len(hit_lines)
        total_branches += file_total_branches
        covered_branches += hit_branch_count

        fn_entries: list[dict[str, object]] = []
        for fn in _function_ranges(pyfile):
            start = int(fn["lineno"])
            end = int(fn["end_lineno"])
            fn_exec = {ln for ln in exec_lines if start <= ln <= end}
            fn_hit = fn_exec & hit_lines
            fn_entries.append(
                {
                    "name": fn["name"],
                    "lineno": start,
                    "end_lineno": end,
                    "total_lines": len(fn_exec),
                    "covered_lines": len(fn_hit),
                    "line_pct": (100.0 * len(fn_hit) / len(fn_exec)) if fn_exec else 100.0,
                }
            )

        files_report[rel] = {
            "total_lines": len(exec_lines),
            "covered_lines": len(hit_lines),
            "line_pct": (100.0 * len(hit_lines) / len(exec_lines)) if exec_lines else 100.0,
            "total_branches": file_total_branches,
            "covered_branches": hit_branch_count,
            "branch_pct": (
                (100.0 * hit_branch_count / file_total_branches)
                if file_total_branches
                else 100.0
            ),
            "functions": fn_entries,
        }

    line_pct = (100.0 * covered_lines / total_lines) if total_lines else 0.0
    branch_pct = (100.0 * covered_branches / total_branches) if total_branches else 0.0

    report = {
        "totals": {
            "total_lines": total_lines,
            "covered_lines": covered_lines,
            "line_pct": round(line_pct, 2),
            "total_branches": total_branches,
            "covered_branches": covered_branches,
            "branch_pct": round(branch_pct, 2),
        },
        "files": files_report,
    }
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    COVERAGE_JSON.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["coverage"]
    min_line = float(cfg["min_line_pct"])
    min_branch = float(cfg["min_branch_pct"])

    report = run_coverage()
    totals = report["totals"]
    line_pct = float(totals["line_pct"])
    branch_pct = float(totals["branch_pct"])

    print(
        f"coverage: line={line_pct:.2f}% ({totals['covered_lines']}/{totals['total_lines']}, min={min_line:.2f}%) "
        f"branch={branch_pct:.2f}% ({totals['covered_branches']}/{totals['total_branches']}, min={min_branch:.2f}%)"
    )

    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as handle:
            handle.write(
                "## Liturgy Guard — Coverage\n\n"
                f"- Line coverage: {line_pct:.2f}% ({totals['covered_lines']}/{totals['total_lines']}, minimum {min_line:.2f}%)\n"
                f"- Branch coverage: {branch_pct:.2f}% ({totals['covered_branches']}/{totals['total_branches']}, minimum {min_branch:.2f}%)\n\n"
            )

    failed = False
    if int(totals["total_lines"]) == 0:
        print("coverage: zero executable lines found", file=sys.stderr)
        return 1
    if line_pct < min_line:
        print(f"coverage: FAIL line coverage {line_pct:.2f}% < {min_line:.2f}%", file=sys.stderr)
        failed = True
    if branch_pct < min_branch:
        print(
            f"coverage: FAIL branch coverage {branch_pct:.2f}% < {min_branch:.2f}%",
            file=sys.stderr,
        )
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
