"""Emit C legibility facts from the Python emitter."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from lemma.ast import format_diagnostic
from lemma.bbox_facts import ancestor_pairs
from lemma.check import verify
from lemma.emit import emit_c
from lemma.emit_facts import FactLog
from lemma.load import load_program, normalize

RANKS = {
    "includes": 1,
    "constants": 2,
    "types": 3,
    "helpers": 4,
    "functions": 5,
    "main": 6,
}


def _bool_rows(names: list[str], truth: set[tuple[str, str]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for left in names:
        for right in names:
            rows.append({"args": [left, right], "value": (left, right) in truth})
    return rows


def _before_pairs(events: list[str]) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for index, left in enumerate(events):
        for right in events[index + 1 :]:
            if left != right:
                found.add((left, right))
    return found


def facts_from_program(program: object) -> dict[str, object]:
    log = FactLog()
    emit_c(program, facts=log)  # type: ignore[arg-type]
    funcs = list(log.funcs)
    symbols = list(log.symbols)
    sections: list[str] = []
    for name in log.sections:
        if name not in sections:
            sections.append(name)
    loops = [name for name, _bounded in log.loops]
    lits = [f"lit_{index}" for index in range(len(log.literals))]
    reach = ancestor_pairs(funcs, log.calls)
    return {
        "domains": {
            "Func": funcs,
            "Loop": loops,
            "Symbol": symbols,
            "Lit": lits,
            "Section": sections,
        },
        "facts": {
            "lines": [
                {"args": [name], "value": int(log.funcs[name]["lines"])} for name in funcs
            ],
            "depth": [
                {"args": [name], "value": int(log.funcs[name]["depth"])} for name in funcs
            ],
            "has_goto": [
                {"args": [name], "value": bool(log.funcs[name]["goto"])} for name in funcs
            ],
            "calls": _bool_rows(funcs, log.calls),
            "reach": _bool_rows(funcs, reach),
            "prefixed": [
                {"args": [name], "value": name.startswith("lm_")} for name in symbols
            ],
            "hosted": [{"args": [name], "value": name == "main"} for name in symbols],
            "literal_ok": [
                {
                    "args": [f"lit_{index}"],
                    "value": named or value in (0, 1),
                }
                for index, (_owner, value, named) in enumerate(log.literals)
            ],
            "rank": [{"args": [name], "value": RANKS[name]} for name in sections],
            "before": _bool_rows(sections, _before_pairs(log.sections)),
            "bounded": [
                {"args": [name], "value": bounded} for name, bounded in log.loops
            ],
        },
    }


def run_c_facts(module_path: str, output_path: str) -> int:
    display = normalize(Path(module_path))
    loaded = load_program(module_path)
    diagnostics = list(loaded.diagnostics)
    if loaded.program is not None and not diagnostics:
        diagnostics.extend(verify(loaded.program))
    if diagnostics or loaded.program is None:
        for diagnostic in diagnostics:
            print(format_diagnostic(diagnostic, loaded.sources), file=sys.stderr)
        if not diagnostics:
            print(f"{display}: error: cannot emit facts", file=sys.stderr)
        return 1
    payload = facts_from_program(loaded.program)
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    try:
        Path(output_path).write_text(text, encoding="utf-8")
    except OSError as err:
        print(f"error: cannot write facts to {output_path}: {err}", file=sys.stderr)
        return 1
    return 0
