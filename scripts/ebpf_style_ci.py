#!/usr/bin/env python3
"""Check contracts/ebpf_style.lmi over the emitted corpus.

Emitter facts come from lemma c-facts. Helper facts come from check-bin
imports on the linked binary. The checker does not parse C text.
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

from lemma.check import verify
from lemma.ebpf_facts import ebpf_facts_from
from lemma.load import load_program
from run_pbt import generate_well_typed

SPEC = ROOT / "contracts" / "ebpf_style.lmi"
PBT_CONFIG = ROOT / "config" / "liturgy-guard.json"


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


def main() -> int:
    failed = 0
    checked = 0
    skipped = 0
    with tempfile.TemporaryDirectory(prefix="lemma-ebpf-style-") as directory:
        work = Path(directory)
        units = program_paths()
        units.extend(pbt_sources(work))
        for label, path in units:
            loaded = load_program(str(path))
            if loaded.program is None or loaded.diagnostics or verify(loaded.program):
                skipped += 1
                print(f"SKIP {label}: load failed")
                continue
            binary = work / (label.replace("/", "_") + ".bin")
            built = subprocess.run(
                [str(ROOT / "lemma"), "build", str(path), "-o", str(binary)],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            if built.returncode != 0:
                skipped += 1
                print(f"SKIP {label}: build failed")
                continue
            facts_path = work / (label.replace("/", "_") + ".json")
            payload = ebpf_facts_from(loaded.program, binary)
            facts_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            result = subprocess.run(
                [str(ROOT / "lemma"), "check-contract", str(SPEC), "--facts", str(facts_path)],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            checked += 1
            if result.returncode == 0:
                print(f"HOLD {label}")
                continue
            failed += 1
            print(f"FAIL {label}")
            for line in result.stdout.splitlines():
                if line.strip():
                    print(f"  {line}")
            if result.returncode != 1:
                print(result.stderr)
                return 1
    print(f"ebpf-style: checked {checked}, failed {failed}, skipped {skipped}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
