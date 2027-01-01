#!/usr/bin/env python3
"""Build the bench corpus for wasm32 and compare stdout and exit code with native."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "bench" / "corpus"
LEMMA0 = Path(os.environ.get("LEMMA0", ROOT / "stage0" / "target" / "release" / "lemma0"))
WASI_CLANG = Path(
    os.environ.get(
        "WASI_CLANG",
        ROOT / ".wasi-bin" / "wasi-sdk-35.0-x86_64-linux" / "bin" / "clang",
    )
)
WASMTIME = Path(
    os.environ.get(
        "WASMTIME",
        ROOT / ".wasmtime-bin" / "wasmtime-v52.0.1-x86_64-linux" / "wasmtime",
    )
)
C_FLAGS = (
    "-std=c11",
    "-Wall",
    "-Wextra",
    "-Werror",
    "-Wno-unused-function",
    "-Wno-unused-variable",
    "-Wno-unused-parameter",
)
# wasi-sdk 35 names the preview 1 target wasm32-wasip1. The older
# wasm32-wasi triple no longer has a sysroot in this release.
WASM_TARGET = "wasm32-wasip1"

# Programs that cannot run under WASI yet. Each entry is name -> reason.
# An empty map means every corpus program is compared. A skip is printed.
SKIPPED: dict[str, str] = {}


def run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def corpus_programs() -> list[str]:
    names = []
    for c_path in sorted(CORPUS.glob("*.c")):
        name = c_path.stem
        if not (CORPUS / f"{name}.lm").is_file():
            raise SystemExit(f"missing Lemma source for {name}")
        names.append(name)
    return names


def emit(compiler: list[str], source: Path, binary: Path, c_path: Path) -> None:
    proc = run([*compiler, "build", str(source), "-o", str(binary), "--emit-c", str(c_path)])
    if proc.returncode != 0:
        raise SystemExit(proc.stderr or proc.stdout or f"{compiler[0]} failed to build {source.name}")


def compile_c(compiler: list[str], c_path: Path, output: Path) -> None:
    proc = run([*compiler, *C_FLAGS, str(c_path), "-o", str(output)])
    if proc.returncode != 0:
        raise SystemExit(proc.stderr or proc.stdout or f"compile failed for {c_path.name}")


def execute(cmd: list[str]) -> tuple[int, str]:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc.returncode, proc.stdout


def main() -> int:
    if not LEMMA0.is_file():
        print(f"missing lemma0 binary: {LEMMA0}", file=sys.stderr)
        return 1
    if not WASI_CLANG.is_file():
        print(f"missing wasi clang: {WASI_CLANG}", file=sys.stderr)
        return 1
    if not WASMTIME.is_file():
        print(f"missing wasmtime: {WASMTIME}", file=sys.stderr)
        return 1

    print("Wasm skip list:")
    if not SKIPPED:
        print("  (none)")
    for name, reason in SKIPPED.items():
        print(f"  skip: {name}: {reason}")

    names = corpus_programs()
    compared = 0
    failed = 0
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        for name in names:
            if name in SKIPPED:
                print(f"wasm skip {name}: {SKIPPED[name]}")
                continue
            source = CORPUS / f"{name}.lm"
            py_c = tmp / f"{name}.python.c"
            rs_c = tmp / f"{name}.lemma0.c"
            native = tmp / f"{name}.native"
            wasm = tmp / f"{name}.wasm"
            try:
                emit([str(ROOT / "lemma")], source, native, py_c)
                emit([str(LEMMA0)], source, tmp / f"{name}.lemma0", rs_c)
                if py_c.read_text(encoding="utf-8") != rs_c.read_text(encoding="utf-8"):
                    raise SystemExit(f"Python and lemma0 emitted different C for {name}")
                compile_c(["cc"], py_c, native)
                compile_c(
                    [str(WASI_CLANG), f"--target={WASM_TARGET}"],
                    py_c,
                    wasm,
                )
                native_status, native_out = execute([str(native)])
                wasm_status, wasm_out = execute([str(WASMTIME), str(wasm)])
            except SystemExit as err:
                print(str(err), file=sys.stderr)
                failed = 1
                continue
            if native_status != wasm_status or native_out != wasm_out:
                print(f"wasm mismatch for {name}", file=sys.stderr)
                print(f"native exit {native_status}, wasm exit {wasm_status}", file=sys.stderr)
                print("native stdout:", file=sys.stderr)
                print(native_out, file=sys.stderr, end="")
                print("wasm stdout:", file=sys.stderr)
                print(wasm_out, file=sys.stderr, end="")
                failed = 1
                continue
            print(f"wasm pass {name}")
            compared += 1

    if compared == 0:
        print("no corpus programs compared", file=sys.stderr)
        return 1
    if failed:
        print("wasm corpus failed", file=sys.stderr)
        return 1
    print(f"wasm compared {compared} corpus programs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
