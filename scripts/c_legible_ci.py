#!/usr/bin/env python3
"""Report contracts/c_legible.lmi over the emitted corpus.

The step is report-only until every emitted corpus program holds.
"""

from __future__ import annotations

import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests" / "pbt"))

from run_pbt import generate_well_typed

SPEC = ROOT / "contracts" / "c_legible.lmi"
PBT_CONFIG = ROOT / "config" / "liturgy-guard.json"
RULES = (
    "short",
    "shallow",
    "no_recursion",
    "no_goto",
    "prefixed",
    "literals",
    "layout",
    "loops",
    "stack",
    "chain",
    "no_indirect",
)


def program_paths() -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    for folder in (
        ROOT / "bench" / "corpus",
        ROOT / "examples",
        ROOT / "tests" / "wasm_traps",
    ):
        for path in sorted(folder.glob("*.lm")):
            found.append((path.relative_to(ROOT).as_posix(), path))
    return found


def pbt_sources(work: Path) -> list[tuple[str, Path]]:
    cfg = json.loads(PBT_CONFIG.read_text(encoding="utf-8"))["pbt"]
    rng = random.Random(int(cfg["seed"]))
    count = int(cfg["well_typed_count"])
    out: list[tuple[str, Path]] = []
    for index in range(count):
        case = work / f"pbt_{index}"
        case.mkdir()
        path = case / "prog.lm"
        path.write_text(generate_well_typed(rng, index), encoding="utf-8")
        out.append((f"pbt_{index}", path))
    return out


def failures_for(facts_path: Path) -> tuple[int, list[str]]:
    checked = subprocess.run(
        [str(ROOT / "lemma"), "check-contract", str(SPEC), "--facts", str(facts_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    lines = [line for line in checked.stdout.splitlines() if line.strip()]
    return checked.returncode, lines


def main() -> int:
    failed_rules = {rule: 0 for rule in RULES}
    emitted = 0
    skipped = 0
    held = 0
    print("c-legible: report-only")
    with tempfile.TemporaryDirectory(prefix="lemma-c-legible-") as directory:
        work = Path(directory)
        units = program_paths()
        units.extend(pbt_sources(work))
        for label, path in units:
            facts = work / (label.replace("/", "_") + ".json")
            extracted = subprocess.run(
                [str(ROOT / "lemma"), "c-facts", str(path), "-o", str(facts)],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            if extracted.returncode != 0:
                skipped += 1
                reason = [
                    line.strip()
                    for line in extracted.stderr.splitlines()
                    if "error:" in line
                ]
                detail = reason[-1] if reason else "emit failed"
                print(f"SKIP {label}: {detail}")
                continue
            emitted += 1
            code, lines = failures_for(facts)
            if code == 0:
                held += 1
                print(f"HOLD {label}")
                continue
            if code != 1:
                print(f"ERROR {label}: exit {code}")
                for line in lines:
                    print(f"  {line}")
                return 1
            print(f"FAIL {label}")
            for line in lines:
                print(f"  {line}")
                rule = line.split(":", 1)[0]
                if rule in failed_rules:
                    failed_rules[rule] += 1
    print(
        f"c-legible: emitted {emitted}, held {held}, skipped {skipped}"
    )
    for rule in RULES:
        print(f"c-legible: {rule} failures {failed_rules[rule]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
