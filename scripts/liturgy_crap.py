#!/usr/bin/env python3
"""Compute CRAP score per function in src/lemma from coverage and cyclomatic complexity.

CRAP(m) = comp(m)^2 * (1 - cov(m))^3 + comp(m)
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "liturgy-guard.json"
COVERAGE_JSON = ROOT / ".liturgy-work" / "coverage.json"


def _cyclomatic_complexity(fn_node: ast.AST) -> int:
    """Standard McCabe cyclomatic complexity for a single function body (excluding nested defs)."""
    complexity = 1

    def walk_body(node: ast.AST) -> None:
        nonlocal complexity
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(
                child,
                (
                    ast.If,
                    ast.For,
                    ast.AsyncFor,
                    ast.While,
                    ast.ExceptHandler,
                    ast.With,
                    ast.AsyncWith,
                    ast.IfExp,
                    ast.Assert,
                ),
            ):
                complexity += 1
            elif isinstance(child, ast.BoolOp):
                complexity += max(0, len(child.values) - 1)
            elif isinstance(child, ast.comprehension):
                complexity += 1 + len(child.ifs)
            elif isinstance(child, ast.match_case):
                complexity += 1
            walk_body(child)

    walk_body(fn_node)
    return complexity


def _file_complexities(path: Path) -> dict[tuple[str, int], int]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    result: dict[tuple[str, int], int] = {}

    def visit(node: ast.AST, prefix: str = "") -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = f"{prefix}{child.name}"
                result[(qual, child.lineno)] = _cyclomatic_complexity(child)
                visit(child, f"{qual}.")

    visit(tree)
    return result


def main() -> int:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["crap"]
    max_crap = float(cfg["max_crap"])
    worst_count = int(cfg["worst_count"])

    if not COVERAGE_JSON.is_file():
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "liturgy_coverage.py")],
            cwd=ROOT,
            check=False,
        )
        if proc.returncode != 0 or not COVERAGE_JSON.is_file():
            print("crap: coverage data missing and coverage run failed", file=sys.stderr)
            return 1

    cov_data = json.loads(COVERAGE_JSON.read_text(encoding="utf-8"))
    rows: list[dict[str, object]] = []
    for rel, fdata in cov_data.get("files", {}).items():
        path = ROOT / rel
        if not path.is_file():
            continue
        comps = _file_complexities(path)
        for fn in fdata.get("functions", []):
            key = (str(fn["name"]), int(fn["lineno"]))
            comp = comps.get(key, 1)
            total_lines = int(fn["total_lines"])
            cov_lines = int(fn["covered_lines"])
            cov_share = (cov_lines / total_lines) if total_lines > 0 else 1.0
            uncovered = 1.0 - cov_share
            crap_score = (comp * comp) * (uncovered ** 3) + comp
            rows.append(
                {
                    "file": rel,
                    "name": fn["name"],
                    "lineno": int(fn["lineno"]),
                    "complexity": comp,
                    "cov_pct": round(cov_share * 100.0, 1),
                    "crap": round(crap_score, 2),
                }
            )

    if not rows:
        print("crap: zero functions analyzed", file=sys.stderr)
        return 1

    rows.sort(key=lambda r: (-float(r["crap"]), -int(r["complexity"]), str(r["file"])))
    worst = rows[:worst_count]
    top_crap = float(worst[0]["crap"])

    print(f"crap: analyzed {len(rows)} functions; worst={top_crap:.2f} (max={max_crap:.2f})")
    print(f"Worst {len(worst)} functions by CRAP:")
    for r in worst:
        print(
            f"  CRAP={r['crap']:7.2f}  CC={r['complexity']:3d}  cov={r['cov_pct']:5.1f}%  "
            f"{r['file']}:{r['lineno']} {r['name']}"
        )

    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        lines = [
            "## Liturgy Guard — CRAP Scores",
            "",
            f"- Functions analyzed: {len(rows)}",
            f"- Worst CRAP: {top_crap:.2f} (maximum {max_crap:.2f})",
            "",
            "| Function | File | Line | CC | Line Cov | CRAP |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for r in worst:
            lines.append(
                f"| `{r['name']}` | `{r['file']}` | {r['lineno']} | {r['complexity']} | {r['cov_pct']:.1f}% | {r['crap']:.2f} |"
            )
        lines.append("")
        with open(step_summary, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")

    if top_crap > max_crap:
        print(
            f"crap: FAIL worst CRAP {top_crap:.2f} exceeds maximum {max_crap:.2f}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
