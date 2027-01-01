#!/usr/bin/env python3
"""Stdlib Given/When/Then BDD runner for the Lemma CLI surface."""

from __future__ import annotations

import re
import shlex
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FEATURE_DIR = Path(__file__).resolve().parent


@dataclass
class Scenario:
    name: str
    steps: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Context:
    tmp: Path
    last: subprocess.CompletedProcess[str] | None = None


def parse_feature(path: Path) -> list[Scenario]:
    scenarios: list[Scenario] = []
    current: Scenario | None = None
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("Feature:"):
            continue
        if line.startswith("Scenario:"):
            current = Scenario(name=line.split(":", 1)[1].strip())
            scenarios.append(current)
            continue
        match = re.match(r"^(Given|When|Then|And)\s+(.*)$", line)
        if match and current is not None:
            current.steps.append((match.group(1), match.group(2)))
        else:
            raise ValueError(f"{path}: unexpected line: {raw_line!r}")
    return scenarios


def _resolve_path(ctx: Context, raw: str) -> Path:
    candidate = ROOT / raw
    if candidate.exists() or "/" in raw:
        return candidate if candidate.exists() else ctx.tmp / raw
    return ctx.tmp / raw


def _unescape(text: str) -> str:
    return text.replace("\\n", "\n")


def _run_cmd(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def run_step(ctx: Context, keyword: str, text: str) -> None:
    if m := re.fullmatch(r'source file "([^"]+)"', text):
        path = ROOT / m.group(1)
        if not path.is_file():
            raise AssertionError(f"missing fixture {path}")
        return

    if m := re.fullmatch(
        r'contract "([^"]+)" with facts "([^"]+)" missing fact "([^"]+)"', text
    ):
        spec_path = ctx.tmp / m.group(1)
        facts_path = ctx.tmp / m.group(2)
        fact_name = m.group(3)
        spec_path.write_text(
            "module missing_fact\n\n"
            "domain Fn\n\n"
            f"fn {fact_name}(f: Fn) -> Nat\n\n"
            f"invariant sized: forall f: Fn. {fact_name}(f) >= 0\n",
            encoding="utf-8",
        )
        facts_path.write_text(
            '{"domains": {"Fn": ["main"]}, "facts": {}}\n',
            encoding="utf-8",
        )
        return

    if m := re.fullmatch(
        r'I run lemma build on "([^"]+)" to "([^"]+)" with emit-c "([^"]+)"', text
    ):
        src = m.group(1)
        out = ctx.tmp / m.group(2)
        c_path = ctx.tmp / m.group(3)
        ctx.last = _run_cmd(
            ["./lemma", "build", src, "-o", str(out), "--emit-c", str(c_path)]
        )
        return

    if m := re.fullmatch(r'I run lemma build on "([^"]+)" to "([^"]+)"', text):
        src = m.group(1)
        out = ctx.tmp / m.group(2)
        ctx.last = _run_cmd(["./lemma", "build", src, "-o", str(out)])
        return

    if m := re.fullmatch(r'I run the built binary "([^"]+)"', text):
        binary = ctx.tmp / m.group(1)
        ctx.last = _run_cmd([str(binary)])
        return

    if m := re.fullmatch(r'I run lemma check-contract on "([^"]+)" and "([^"]+)"', text):
        spec = _resolve_path(ctx, m.group(1))
        facts = _resolve_path(ctx, m.group(2))
        ctx.last = _run_cmd(
            ["./lemma", "check-contract", str(spec), "--facts", str(facts)]
        )
        return

    if m := re.fullmatch(r'I run lemma check-bin on "([^"]+)"', text):
        binary = ctx.tmp / m.group(1)
        ctx.last = _run_cmd(["./lemma", "check-bin", str(binary)])
        return

    if m := re.fullmatch(r'I run lemma with args "([^"]+)"', text):
        ctx.last = _run_cmd(["./lemma", *shlex.split(m.group(1))])
        return

    if text == "I run lemma with empty argv":
        ctx.last = _run_cmd(["./lemma"])
        return

    if m := re.fullmatch(r"the exit code is (\d+)", text):
        assert ctx.last is not None
        expected = int(m.group(1))
        if ctx.last.returncode != expected:
            raise AssertionError(
                f"expected exit {expected}, got {ctx.last.returncode}\n"
                f"stdout: {ctx.last.stdout}\nstderr: {ctx.last.stderr}"
            )
        return

    if text == "the exit code is nonzero":
        assert ctx.last is not None
        if ctx.last.returncode == 0:
            raise AssertionError(
                f"expected nonzero exit, got 0\nstdout: {ctx.last.stdout}\nstderr: {ctx.last.stderr}"
            )
        return

    if m := re.fullmatch(r'stdout equals "([^"]*)"', text):
        assert ctx.last is not None
        expected = _unescape(m.group(1))
        if ctx.last.stdout != expected:
            raise AssertionError(f"stdout {ctx.last.stdout!r} != {expected!r}")
        return

    if m := re.fullmatch(r'stdout contains "([^"]+)"', text):
        assert ctx.last is not None
        needle = _unescape(m.group(1))
        if needle not in ctx.last.stdout:
            raise AssertionError(f"{needle!r} not in stdout: {ctx.last.stdout!r}")
        return

    if m := re.fullmatch(r'stdout does not contain "([^"]+)"', text):
        assert ctx.last is not None
        needle = _unescape(m.group(1))
        if needle in ctx.last.stdout:
            raise AssertionError(f"{needle!r} unexpectedly in stdout: {ctx.last.stdout!r}")
        return

    if m := re.fullmatch(r'stderr contains "([^"]+)"', text):
        assert ctx.last is not None
        needle = _unescape(m.group(1))
        if needle not in ctx.last.stderr:
            raise AssertionError(f"{needle!r} not in stderr: {ctx.last.stderr!r}")
        return

    if text == "stderr contains no Python traceback":
        assert ctx.last is not None
        if "Traceback (most recent call last):" in ctx.last.stderr:
            raise AssertionError(f"Python traceback found in stderr:\n{ctx.last.stderr}")
        return

    if m := re.fullmatch(r'the (?:binary|file) "([^"]+)" exists', text):
        target = ctx.tmp / m.group(1)
        if not target.is_file():
            raise AssertionError(f"expected file {target} to exist")
        return

    if m := re.fullmatch(r'the (?:binary|file) "([^"]+)" does not exist', text):
        target = ctx.tmp / m.group(1)
        if target.exists():
            raise AssertionError(f"expected {target} not to exist")
        return

    if m := re.fullmatch(r'the file "([^"]+)" contains "([^"]+)"', text):
        target = ctx.tmp / m.group(1)
        content = target.read_text(encoding="utf-8")
        needle = _unescape(m.group(2))
        if needle not in content:
            raise AssertionError(f"{needle!r} not in {target}")
        return

    raise ValueError(f"unmatched BDD step: {keyword} {text}")


def main() -> int:
    features = sorted(FEATURE_DIR.glob("*.feature"))
    if not features:
        print("bdd: no .feature files found", file=sys.stderr)
        return 1

    total = 0
    passed = 0
    failures: list[str] = []
    with tempfile.TemporaryDirectory(prefix="lemma-bdd-") as directory:
        tmp = Path(directory)
        for feature in features:
            scenarios = parse_feature(feature)
            for idx, scenario in enumerate(scenarios):
                total += 1
                case_dir = tmp / f"case_{idx}"
                case_dir.mkdir(parents=True, exist_ok=True)
                ctx = Context(tmp=case_dir)
                try:
                    for keyword, text in scenario.steps:
                        run_step(ctx, keyword, text)
                    passed += 1
                    print(f"PASS  {scenario.name}")
                except Exception as err:
                    failures.append(f"FAIL  {scenario.name}: {err}")
                    print(f"FAIL  {scenario.name}: {err}", file=sys.stderr)

    if total == 0:
        print("bdd: zero scenarios executed", file=sys.stderr)
        return 1
    failed = len(failures)
    print(f"bdd: {total} scenarios, {passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
