#!/usr/bin/env python3
"""Check contracts/c_legible.lmi over the emitted corpus.

The step fails when any emitted corpus program breaks a rule.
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
SKIP_LIST = ROOT / "contracts" / "c_legible_skips.txt"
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


def load_skips(path: Path) -> dict[str, str]:
    skips: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "\t" not in line:
            raise ValueError(f"{path}: skip entry needs a tab between label and reason: {line}")
        label, reason = line.split("\t", 1)
        label = label.strip()
        reason = reason.strip()
        if not label or not reason:
            raise ValueError(f"{path}: skip entry needs a label and a reason: {line}")
        if label in skips:
            raise ValueError(f"{path}: duplicate skip label {label}")
        skips[label] = reason
    return skips


def skip_reason(stderr: str) -> str:
    for line in stderr.splitlines():
        if "error:" in line:
            return line.split("error:", 1)[1].strip()
    return "emit failed"


def failures_for(facts_path: Path) -> tuple[int, list[str]]:
    checked = subprocess.run(
        [str(ROOT / "lemma"), "check-contract", str(SPEC), "--facts", str(facts_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    lines = [line for line in checked.stdout.splitlines() if line.strip()]
    return checked.returncode, lines


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    skip_path = Path(args[0]) if args else SKIP_LIST
    try:
        expected = load_skips(skip_path)
    except (OSError, ValueError) as err:
        print(f"error: {err}")
        return 1
    failed_rules = {rule: 0 for rule in RULES}
    emitted = 0
    skipped = 0
    held = 0
    seen_skips: set[str] = set()
    unexpected = False
    print("c-legible: required")
    with tempfile.TemporaryDirectory(prefix="lemma-c-legible-") as directory:
        work = Path(directory)
        units = program_paths()
        units.extend(pbt_sources(work))
        labels = {label for label, _path in units}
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
                detail = skip_reason(extracted.stderr)
                print(f"SKIP {label}: {detail}")
                seen_skips.add(label)
                if expected.get(label) != detail:
                    print(f"unexpected skip {label}: {detail}")
                    unexpected = True
                continue
            if label in expected:
                print(
                    f"{label} now emits successfully; update {skip_path} so the skip list stays current"
                )
                unexpected = True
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
    for label, reason in expected.items():
        if label not in labels:
            print(f"listed skip {label} is not in the corpus; update {skip_path} so the skip list stays current")
            unexpected = True
        elif label not in seen_skips:
            print(
                f"{label} now emits successfully; update {skip_path} so the skip list stays current"
            )
            unexpected = True
        elif expected[label] != reason:
            unexpected = True
    if held != emitted or unexpected:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
