#!/usr/bin/env python3
"""Compile emitted C with the strict flag set used by the CI job.

Flags are exactly:
  -std=c11 -pedantic-errors -Wall -Wextra -Werror -Wconversion -Wshadow
Each translation unit is compiled at -O0 and at -O2. gcc and clang both run
when they are installed. The shadowed-local fixture must fail those flags.
"""

from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests" / "pbt"))

from lemma.check import verify
from lemma.emit import emit_c
from lemma.load import load_program
from run_pbt import generate_well_typed

FLAGS = (
    "-std=c11",
    "-pedantic-errors",
    "-Wall",
    "-Wextra",
    "-Werror",
    "-Wconversion",
    "-Wshadow",
)
OPTS = ("-O0", "-O2")
LEMMA0 = ROOT / "stage0" / "target" / "release" / "lemma0"
FIXTURE = ROOT / "tests" / "strict_c" / "shadow.c"
PBT_CONFIG = ROOT / "config" / "liturgy-guard.json"


def compilers() -> list[str]:
    found: list[str] = []
    for name in ("gcc", "clang"):
        path = shutil.which(name)
        if path is not None:
            found.append(name)
    if not found:
        cc = shutil.which("cc")
        if cc is None:
            raise SystemExit("strict-c: no C compiler named gcc, clang, or cc")
        found.append("cc")
    return found


def program_paths() -> list[Path]:
    paths: list[Path] = []
    for folder in (
        ROOT / "bench" / "corpus",
        ROOT / "examples",
        ROOT / "tests" / "wasm_traps",
    ):
        paths.extend(sorted(folder.glob("*.lm")))
    return paths


def emit_python(source: Path) -> str | None:
    loaded = load_program(str(source))
    if loaded.program is None:
        return None
    if verify(loaded.program):
        return None
    text = emit_c(loaded.program)
    if "int main(" not in text:
        return None
    return text


def emit_lemma0(source: Path, dest: Path) -> str | None:
    if not LEMMA0.is_file():
        return None
    binary = dest.with_suffix("")
    proc = subprocess.run(
        [str(LEMMA0), "build", str(source), "-o", str(binary), "--emit-c", str(dest)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise SystemExit(f"strict-c: lemma0 failed on {source}: {proc.stderr}")
    return dest.read_text(encoding="utf-8")


def compile_c(
    compiler: str,
    source: Path,
    opt: str,
    output: Path,
    extra: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [compiler, *FLAGS, *extra, opt, "-c", str(source), "-o", str(output)],
        capture_output=True,
        text=True,
    )


def check_unit(label: str, c_text: str, work: Path, found: list[str]) -> int:
    source = work / f"{label}.c"
    source.write_text(c_text, encoding="utf-8")
    failed = 0
    for compiler in found:
        for opt in OPTS:
            for extra, tag in (((), "default"), (("-DLM_TRAP_EXIT=1",), "trap-exit")):
                output = work / f"{label}.{compiler}.{opt[1:]}.{tag}.o"
                proc = compile_c(compiler, source, opt, output, extra)
                if proc.returncode != 0:
                    failed += 1
                    print(
                        f"strict-c: {label} failed {compiler} {opt} {tag}",
                        file=sys.stderr,
                    )
                    sys.stderr.write(proc.stderr)
    return failed


def check_fixture(found: list[str], work: Path) -> int:
    failed = 0
    for compiler in found:
        for opt in OPTS:
            output = work / f"shadow.{compiler}.{opt[1:]}.o"
            proc = compile_c(compiler, FIXTURE, opt, output)
            if proc.returncode == 0:
                failed += 1
                print(
                    f"strict-c: shadowed fixture compiled with {compiler} {opt}",
                    file=sys.stderr,
                )
    return failed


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
    found = compilers()
    print("strict-c: compilers " + ", ".join(found))
    print("strict-c: flags " + " ".join(FLAGS))
    failed = 0
    compiled = 0
    skipped = 0
    with tempfile.TemporaryDirectory(prefix="lemma-strict-c-") as directory:
        work = Path(directory)
        units: list[tuple[str, Path]] = [
            (path.relative_to(ROOT).as_posix(), path) for path in program_paths()
        ]
        units.extend(pbt_sources(work))
        for label, source in units:
            text = emit_python(source)
            if text is None:
                skipped += 1
                print(f"strict-c: skip {label}")
                continue
            lemma0_c = work / f"{label.replace('/', '_')}.lemma0.c"
            other = emit_lemma0(source, lemma0_c)
            if other is not None and other != text:
                failed += 1
                print(f"strict-c: Python and lemma0 C differ for {label}", file=sys.stderr)
                continue
            failed += check_unit(label.replace("/", "_"), text, work, found)
            compiled += 1
        failed += check_fixture(found, work)
    print(f"strict-c: compiled {compiled} programs, skipped {skipped}")
    if failed:
        print(f"strict-c: {failed} failures", file=sys.stderr)
        return 1
    print("strict-c: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
