"""Build command: check a program, then emit C and compile it."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from lemma.ast import Diagnostic, format_diagnostic
from lemma.check import verify
from lemma.emit import emit_c
from lemma.load import load_program
from lemma.prove import check_freestanding


def build_program(entry: str, output: str, freestanding: bool = False) -> int:
    loaded = load_program(entry)
    diagnostics = list(loaded.diagnostics)
    if loaded.program is not None and not diagnostics:
        diagnostics.extend(verify(loaded.program))
        if freestanding and not diagnostics:
            diagnostics.extend(_freestanding_host())
        if freestanding and not diagnostics:
            diagnostics.extend(check_freestanding(loaded.program))
    if diagnostics:
        for diagnostic in diagnostics:
            print(format_diagnostic(diagnostic, loaded.sources), file=sys.stderr)
        return 1
    if loaded.program is None:
        return 1
    return compile_c(emit_c(loaded.program, freestanding=freestanding), Path(output), freestanding)


def _freestanding_host() -> list[Diagnostic]:
    if platform.system() == "Linux" and platform.machine() in {"x86_64", "amd64"}:
        return []
    return [
        Diagnostic(
            "<build>",
            1,
            1,
            "freestanding build supports x86_64 Linux only",
        )
    ]


def compile_c(source: str, output: Path, freestanding: bool = False) -> int:
    compiler = shutil.which("cc") or shutil.which("gcc")
    if compiler is None:
        print("error: C compiler not found", file=sys.stderr)
        return 1
    tool = Path(compiler).name
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor, raw_tmp = tempfile.mkstemp(prefix=f".{output.name}-", dir=output.parent)
    os.close(descriptor)
    tmp_bin = Path(raw_tmp)
    try:
        with tempfile.TemporaryDirectory(prefix="lemma-") as directory:
            c_path = Path(directory) / "program.c"
            c_path.write_text(source, encoding="utf-8")
            command = [
                compiler,
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-Wno-unused-function",
                "-Wno-unused-variable",
                "-Wno-unused-parameter",
            ]
            if freestanding:
                command.extend(["-ffreestanding", "-nostdlib", "-static"])
            command.extend(
                [
                    "-o",
                    str(tmp_bin),
                    str(c_path),
                ]
            )
            proc = subprocess.run(command, capture_output=True, text=True)
            if proc.returncode != 0:
                print(f"error: {tool} failed", file=sys.stderr)
                err = proc.stderr.replace(str(c_path), "<generated.c>").strip()
                if err:
                    print(err, file=sys.stderr)
                return 1
        tmp_bin.replace(output)
        return 0
    finally:
        if tmp_bin.exists():
            tmp_bin.unlink()
