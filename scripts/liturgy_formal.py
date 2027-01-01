#!/usr/bin/env python3
"""Formal layer runner: check-contract on contracts/examples and zerolang checks."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "liturgy-guard.json"
EXAMPLES_DIR = ROOT / "contracts" / "examples"
ZERO_BIN = ROOT / ".zerolang-bin" / "zero"
MINIZINC_PINNED = (
    ROOT
    / ".minizinc-bin"
    / "MiniZinc-2.11.1-x86_64-linux-gnu"
    / "bin"
    / "minizinc"
)
LABEL_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):\s+(proven|tested|counterexample)\b")


def _is_ci() -> bool:
    val = os.environ.get("CI", "").strip().lower()
    return bool(val) and val not in {"0", "false"}


def _find_minizinc() -> Path | None:
    env = os.environ.get("MINIZINC")
    if env:
        path = Path(env)
        if path.is_file():
            return path
    if MINIZINC_PINNED.is_file():
        return MINIZINC_PINNED
    found = shutil.which("minizinc")
    if found:
        return Path(found)
    return None


def _find_zerolang() -> Path | None:
    if ZERO_BIN.is_file():
        return ZERO_BIN
    return None


def _parse_labels(stdout: str) -> dict[str, str]:
    labels: dict[str, str] = {}
    for line in stdout.splitlines():
        match = LABEL_RE.match(line.strip())
        if match:
            labels[match.group(1)] = match.group(2)
    return labels


def _format_label_counts(labels: dict[str, str]) -> str:
    counts: list[str] = []
    for kind in ("proven", "tested", "counterexample"):
        n = sum(1 for value in labels.values() if value == kind)
        if n:
            counts.append(f"{kind}={n}")
    return ", ".join(counts) if counts else "none"


def main() -> int:
    ci_mode = _is_ci()
    specs = sorted(EXAMPLES_DIR.glob("*.lmi"))
    if not specs:
        print("formal: no .lmi files in contracts/examples", file=sys.stderr)
        return 1

    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    formal_cfg = cfg.get("formal", {})
    program_contracts = formal_cfg.get("program_contracts", [])
    if not isinstance(program_contracts, list) or not program_contracts:
        print("formal: missing formal.program_contracts in config/liturgy-guard.json", file=sys.stderr)
        return 1

    configured_program_specs = {
        (ROOT / str(entry["spec"])).resolve(): entry for entry in program_contracts
    }

    facts_checked = 0
    for spec in specs:
        facts = spec.with_suffix(".facts.json")
        program = spec.with_suffix(".lm")
        if facts.is_file():
            proc = subprocess.run(
                ["./lemma", "check-contract", str(spec), "--facts", str(facts)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0 or proc.stdout.strip() != "holds over facts":
                print(
                    f"formal: check-contract failed on {spec.relative_to(ROOT)} "
                    f"(exit {proc.returncode}): {proc.stdout}{proc.stderr}",
                    file=sys.stderr,
                )
                return 1
            facts_checked += 1
            print(f"PASS  check-contract {spec.relative_to(ROOT)} --facts {facts.relative_to(ROOT)}")
        elif program.is_file():
            if spec.resolve() not in configured_program_specs:
                print(
                    f"formal: program contract {spec.relative_to(ROOT)} is not listed in "
                    "config/liturgy-guard.json formal.program_contracts",
                    file=sys.stderr,
                )
                return 1
        else:
            print(
                f"formal: contract {spec.relative_to(ROOT)} has neither .facts.json nor .lm",
                file=sys.stderr,
            )
            return 1

    failed = False
    program_checked = 0
    minizinc_status = "ran"
    total_labels: dict[str, int] = {"proven": 0, "tested": 0, "counterexample": 0}

    minizinc = _find_minizinc()
    if minizinc is None:
        if ci_mode:
            print(
                "formal: FAIL MiniZinc is missing while CI is set (run scripts/install_minizinc.sh)",
                file=sys.stderr,
            )
            failed = True
            minizinc_status = "missing"
        else:
            minizinc_status = "SKIPPED"
            for entry in program_contracts:
                print(
                    f"SKIPPED  check-contract {entry['spec']} --program {entry['program']} "
                    "(MiniZinc not installed locally)"
                )
    else:
        for entry in program_contracts:
            spec_rel = str(entry["spec"])
            prog_rel = str(entry["program"])
            expected_raw = entry.get("expected_labels", {})
            if not isinstance(expected_raw, dict) or not expected_raw:
                print(
                    f"formal: missing expected_labels for {spec_rel}",
                    file=sys.stderr,
                )
                return 1
            expected = {str(k): str(v) for k, v in expected_raw.items()}
            proc = subprocess.run(
                ["./lemma", "check-contract", spec_rel, "--program", prog_rel],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode not in (0, 1):
                print(
                    f"formal: check-contract --program error on {spec_rel} "
                    f"(exit {proc.returncode}): {proc.stdout}{proc.stderr}",
                    file=sys.stderr,
                )
                return 1
            actual = _parse_labels(proc.stdout)
            if actual != expected:
                print(
                    f"formal: FAIL invariant label mismatch on {spec_rel} --program {prog_rel}\n"
                    f"  expected: {expected}\n"
                    f"  actual:   {actual}\n"
                    f"--- output ---\n{proc.stdout}{proc.stderr}",
                    file=sys.stderr,
                )
                return 1
            expected_exit = 1 if "counterexample" in expected.values() else 0
            if proc.returncode != expected_exit:
                print(
                    f"formal: FAIL exit code mismatch on {spec_rel} --program {prog_rel}: "
                    f"expected {expected_exit}, got {proc.returncode}\n{proc.stdout}{proc.stderr}",
                    file=sys.stderr,
                )
                return 1
            for label in actual.values():
                if label in total_labels:
                    total_labels[label] += 1
            program_checked += 1
            print(
                f"PASS  check-contract {spec_rel} --program {prog_rel} "
                f"({_format_label_counts(actual)})"
            )

    zerolang_status = "ran"
    if _find_zerolang() is not None:
        for subcmd in ("report", "objects", "compare"):
            proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "zerolang_ci.py"), subcmd],
                cwd=ROOT,
                check=False,
            )
            if proc.returncode != 0:
                print(
                    f"formal: zerolang_ci.py {subcmd} failed (exit {proc.returncode})",
                    file=sys.stderr,
                )
                return 1
        print("PASS  zerolang leaf report and compare")
    elif ci_mode:
        print(
            "formal: FAIL zerolang is missing while CI is set (run scripts/install_zerolang.sh)",
            file=sys.stderr,
        )
        failed = True
        zerolang_status = "missing"
    else:
        zerolang_status = "SKIPPED"
        print("SKIPPED  zerolang leaf report and compare (zerolang not installed locally)")

    if failed:
        return 1

    if minizinc_status == "ran":
        prog_summary = (
            f"{program_checked} program contract(s) "
            f"(proven={total_labels['proven']}, counterexample={total_labels['counterexample']})"
        )
    else:
        prog_summary = f"program contracts {minizinc_status}"

    print(
        f"formal: {facts_checked} facts contract(s), {prog_summary}, zerolang={zerolang_status}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
