#!/usr/bin/env python3
"""CI helpers for the zerolang range_sum cross-check.

`report` records inspect-elf and verify-leaf facts and always exits 0.
`objects` runs verify-leaf on each function in unlinked corpus objects and always exits 0.
`compare` builds the three range_sum programs and fails if outputs differ.
zerolang verifies only the authored machine code in zerolang/range_sum.
Acceptance of a leaf covers only the leaf functions zerolang checks.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".zerolang-work"
REPORT_DIR = WORK / "report"
OBJECT_DIR = WORK / "objects"
ZERO = ROOT / ".zerolang-bin" / "zero"
PROJECT = ROOT / "zerolang" / "range_sum"
CORPUS = ROOT / "bench" / "corpus"
ELF_MAGIC = b"\x7fELF"
SHT_SYMTAB = 2
SHT_RELA = 4
STT_FUNC = 2
SHN_UNDEF = 0
SHF_EXECINSTR = 0x4
CALLS_OUT = "calls out (relocation)"
LEAF_PROFILE = "leaf"
LEAF_ATTR = "__attribute__((noinline, used))"


def run(command: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd or ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def load_json(text: str) -> object:
    text = text.strip()
    if not text:
        return {"ok": False, "code": "empty-output"}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"ok": False, "code": "invalid-json", "raw": text}


_BENCH_RUN: ModuleType | None = None


def load_bench_run() -> ModuleType:
    global _BENCH_RUN
    if _BENCH_RUN is not None:
        return _BENCH_RUN
    path = ROOT / "bench" / "run"
    loader = importlib.machinery.SourceFileLoader("lemma_bench_run", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    if spec is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    _BENCH_RUN = module
    return module


def bench_profiles() -> tuple[str, ...]:
    profiles = getattr(load_bench_run(), "PROFILES", None)
    if not isinstance(profiles, tuple) or not profiles:
        raise RuntimeError("bench/run has no PROFILES")
    return tuple(str(profile) for profile in profiles)


def bench_flags(profile: str) -> tuple[str, ...]:
    flags_for = getattr(load_bench_run(), "flags_for", None)
    if not callable(flags_for):
        raise RuntimeError("bench/run has no flags_for")
    flags = flags_for(profile)
    if not isinstance(flags, tuple) or not flags:
        raise RuntimeError(f"bench/run flags_for({profile!r}) returned no flags")
    return tuple(str(flag) for flag in flags)


def report_profiles() -> tuple[str, ...]:
    return (*bench_profiles(), LEAF_PROFILE)


def compiler_accepts(compiler: str, flag: str) -> bool:
    probe_c = WORK / "flag-probe.c"
    probe_o = WORK / "flag-probe.o"
    WORK.mkdir(parents=True, exist_ok=True)
    probe_c.write_text("int probe(void) { return 0; }\n", encoding="utf-8")
    probe = run([compiler, flag, "-c", str(probe_c), "-o", str(probe_o)])
    err = (probe.stderr or "") + (probe.stdout or "")
    return (
        probe.returncode == 0
        and "unknown argument" not in err
        and "unrecognized" not in err
        and "not supported" not in err
    )


def leaf_flags(compiler: str) -> tuple[str, ...]:
    flags = [*bench_flags("O2"), "-fno-inline"]
    for extra in ("-fno-inline-small-functions", "-fkeep-static-functions"):
        if compiler_accepts(compiler, extra):
            flags.append(extra)
    return tuple(flags)


def profile_flags(compiler: str, profile: str) -> tuple[str, ...]:
    if profile == LEAF_PROFILE:
        return leaf_flags(compiler)
    return bench_flags(profile)


def leaf_source(text: str) -> str:
    """Keep static helpers as separate functions in the report-only leaf object."""
    lines: list[str] = []
    for line in text.splitlines(keepends=True):
        stripped = line.lstrip()
        if stripped.startswith("static ") and "(" in stripped:
            indent = line[: len(line) - len(stripped)]
            lines.append(
                f"{indent}static {LEAF_ATTR} {stripped[len('static '):]}"
            )
        else:
            lines.append(line)
    return "".join(lines)


def ensure_cc() -> str:
    compiler = "cc" if shutil.which("cc") else "gcc" if shutil.which("gcc") else ""
    if not compiler:
        raise SystemExit("error: C compiler not found")
    return compiler


def build_lemma(output: Path) -> None:
    proc = run([str(ROOT / "lemma"), "build", "bench/corpus/range_sum.lm", "-o", str(output)])
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        raise SystemExit("error: lemma build failed")


def capture_host(binary: Path) -> dict[str, object]:
    proc = subprocess.run([str(binary)], capture_output=True, check=False)
    return {
        "stdout": proc.stdout.decode("utf-8", "replace"),
        "stderr": proc.stderr.decode("utf-8", "replace"),
        "exit": proc.returncode,
        "stdout_hex": proc.stdout.hex(),
        "stderr_hex": proc.stderr.hex(),
    }


def append_step_summary(text: str) -> None:
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if not step_summary:
        return
    with open(step_summary, "a", encoding="utf-8") as handle:
        handle.write(text)
        if not text.endswith("\n"):
            handle.write("\n")


def corpus_programs() -> list[str]:
    names: list[str] = []
    for c_path in sorted(CORPUS.glob("*.c")):
        if c_path.with_suffix(".lm").is_file():
            names.append(c_path.stem)
    if not names:
        raise RuntimeError("bench/corpus has no lemma program with a C equivalent")
    return names


def emit_corpus_c(program: str) -> Path:
    OBJECT_DIR.mkdir(parents=True, exist_ok=True)
    c_path = OBJECT_DIR / f"{program}.c"
    built = run(
        [
            str(ROOT / "lemma"),
            "build",
            f"bench/corpus/{program}.lm",
            "--emit-c",
            str(c_path),
            "-o",
            str(OBJECT_DIR / f"{program}.bin"),
        ]
    )
    if built.returncode != 0:
        raise RuntimeError(f"lemma build failed for {program}: {built.stderr.strip()}")
    return c_path


def compile_object(program: str, compiler: str, profile: str, c_path: Path) -> Path:
    OBJECT_DIR.mkdir(parents=True, exist_ok=True)
    source = c_path
    if profile == LEAF_PROFILE:
        source = OBJECT_DIR / f"{program}-leaf.c"
        source.write_text(leaf_source(c_path.read_text(encoding="utf-8")), encoding="utf-8")
    obj_path = OBJECT_DIR / f"{program}-{profile}.o"
    compiled = run(
        [compiler, *profile_flags(compiler, profile), "-c", str(source), "-o", str(obj_path)]
    )
    if compiled.returncode != 0:
        raise RuntimeError(
            f"cc -c {profile} failed for {program}: {compiled.stderr.strip()}"
        )
    return obj_path


def write_leaf_disassembly(program: str, obj_path: Path) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORT_DIR / f"{program}-leaf.objdump"
    dumped = run(["objdump", "-d", str(obj_path)])
    text = dumped.stdout if dumped.returncode == 0 else dumped.stderr
    out.write_text(text, encoding="utf-8")
    return out


def elf_functions(path: Path) -> list[dict[str, object]]:
    data = path.read_bytes()
    if data[:4] != ELF_MAGIC or data[4] != 2 or data[5] != 1:
        raise RuntimeError(f"{path} is not a little-endian ELF64 object")
    e_shoff = struct.unpack_from("<Q", data, 40)[0]
    e_shentsize = struct.unpack_from("<H", data, 58)[0]
    e_shnum = struct.unpack_from("<H", data, 60)[0]
    e_shstrndx = struct.unpack_from("<H", data, 62)[0]
    if e_shentsize < 64 or e_shnum == 0:
        raise RuntimeError(f"{path} has no section headers")

    def section(index: int) -> tuple[int, int, int, int, int, int, int, int]:
        off = e_shoff + index * e_shentsize
        sh_name, sh_type = struct.unpack_from("<II", data, off)
        sh_flags = struct.unpack_from("<Q", data, off + 8)[0]
        sh_addr = struct.unpack_from("<Q", data, off + 16)[0]
        sh_offset = struct.unpack_from("<Q", data, off + 24)[0]
        sh_size = struct.unpack_from("<Q", data, off + 32)[0]
        sh_link = struct.unpack_from("<I", data, off + 40)[0]
        sh_entsize = struct.unpack_from("<Q", data, off + 56)[0]
        return sh_name, sh_type, sh_flags, sh_addr, sh_offset, sh_size, sh_link, sh_entsize

    shstr = section(e_shstrndx)
    shstrtab = data[shstr[4] : shstr[4] + shstr[5]]

    def section_name(name_off: int) -> str:
        end = shstrtab.find(b"\x00", name_off)
        return shstrtab[name_off:end].decode("utf-8", "replace")

    sections = [section(i) for i in range(e_shnum)]
    names = [section_name(item[0]) for item in sections]
    exec_sections = {
        index
        for index, item in enumerate(sections)
        if item[2] & SHF_EXECINSTR and item[5] > 0
    }
    if not exec_sections:
        raise RuntimeError(f"{path} has no executable section")

    symtab = next((item for item in sections if item[1] == SHT_SYMTAB), None)
    if symtab is None:
        raise RuntimeError(f"{path} has no symbol table")
    strtab = sections[symtab[6]]
    strtab_bytes = data[strtab[4] : strtab[4] + strtab[5]]
    entsize = symtab[7] or 24
    functions: list[dict[str, object]] = []
    for offset in range(0, symtab[5], entsize):
        entry = symtab[4] + offset
        st_name = struct.unpack_from("<I", data, entry)[0]
        st_info = data[entry + 4]
        st_shndx = struct.unpack_from("<H", data, entry + 6)[0]
        st_value = struct.unpack_from("<Q", data, entry + 8)[0]
        st_size = struct.unpack_from("<Q", data, entry + 16)[0]
        if (st_info & 0x0F) != STT_FUNC or st_shndx == SHN_UNDEF:
            continue
        end = strtab_bytes.find(b"\x00", st_name)
        name = strtab_bytes[st_name:end].decode("utf-8", "replace")
        if not name:
            continue
        if st_shndx not in exec_sections:
            functions.append(
                {
                    "function": name,
                    "size": st_size,
                    "bytes": b"",
                    "error": f"function is in section {names[st_shndx] if st_shndx < len(names) else st_shndx}, not an executable text section",
                }
            )
            continue
        text = sections[st_shndx]
        text_bytes = data[text[4] : text[4] + text[5]]
        start = st_value - text[3]
        stop = start + st_size
        if start < 0 or stop > len(text_bytes):
            functions.append(
                {
                    "function": name,
                    "size": st_size,
                    "bytes": b"",
                    "error": f"function bytes fall outside {names[st_shndx]}",
                }
            )
            continue
        functions.append(
            {
                "function": name,
                "size": st_size,
                "section": st_shndx,
                "start": start,
                "bytes": text_bytes[start:stop],
                "error": None,
            }
        )
    functions.sort(key=lambda row: (str(row["function"]), int(row["size"])))
    return functions


def elf_text_relocs(path: Path) -> list[dict[str, object]]:
    data = path.read_bytes()
    if data[:4] != ELF_MAGIC or data[4] != 2 or data[5] != 1:
        raise RuntimeError(f"{path} is not a little-endian ELF64 object")
    e_shoff = struct.unpack_from("<Q", data, 40)[0]
    e_shentsize = struct.unpack_from("<H", data, 58)[0]
    e_shnum = struct.unpack_from("<H", data, 60)[0]
    e_shstrndx = struct.unpack_from("<H", data, 62)[0]
    if e_shentsize < 64 or e_shnum == 0:
        raise RuntimeError(f"{path} has no section headers")

    def section(index: int) -> tuple[int, int, int, int, int, int]:
        off = e_shoff + index * e_shentsize
        sh_name, sh_type = struct.unpack_from("<II", data, off)
        sh_offset = struct.unpack_from("<Q", data, off + 24)[0]
        sh_size = struct.unpack_from("<Q", data, off + 32)[0]
        sh_link = struct.unpack_from("<I", data, off + 40)[0]
        sh_info = struct.unpack_from("<I", data, off + 44)[0]
        return sh_name, sh_type, sh_offset, sh_size, sh_link, sh_info

    shstr = section(e_shstrndx)
    shstrtab = data[shstr[2] : shstr[2] + shstr[3]]

    def section_name(name_off: int) -> str:
        end = shstrtab.find(b"\x00", name_off)
        return shstrtab[name_off:end].decode("utf-8", "replace")

    sections = [section(i) for i in range(e_shnum)]
    names = [section_name(item[0]) for item in sections]
    rela_sections = [
        item
        for item in sections
        if item[1] == SHT_RELA
        and item[5] < len(names)
        and (names[item[5]] == ".text" or names[item[5]].startswith(".text."))
    ]
    if not rela_sections:
        return []
    relocs: list[dict[str, object]] = []
    for rela in rela_sections:
        symtab = sections[rela[4]]
        strtab = sections[symtab[4]]
        strtab_bytes = data[strtab[2] : strtab[2] + strtab[3]]
        symbols: list[tuple[str, int]] = []
        for offset in range(0, symtab[3], 24):
            entry = symtab[2] + offset
            st_name = struct.unpack_from("<I", data, entry)[0]
            st_shndx = struct.unpack_from("<H", data, entry + 6)[0]
            end = strtab_bytes.find(b"\x00", st_name)
            name = strtab_bytes[st_name:end].decode("utf-8", "replace")
            symbols.append((name, st_shndx))
        for offset in range(0, rela[3], 24):
            entry = rela[2] + offset
            r_offset = struct.unpack_from("<Q", data, entry)[0]
            r_info = struct.unpack_from("<Q", data, entry + 8)[0]
            sym_index = r_info >> 32
            if sym_index >= len(symbols):
                continue
            name, shndx = symbols[sym_index]
            relocs.append(
                {
                    "section": rela[5],
                    "offset": r_offset,
                    "symbol": name,
                    "undefined": shndx == SHN_UNDEF,
                }
            )
    return relocs


def control_reloc_site(blob: bytes, insn_off: int) -> int | None:
    if insn_off < 0 or insn_off >= len(blob):
        return None
    opcode = blob[insn_off]
    if opcode in {0xE8, 0xE9}:
        return insn_off + 1
    if opcode == 0x0F and insn_off + 1 < len(blob) and 0x80 <= blob[insn_off + 1] <= 0x8F:
        return insn_off + 2
    return None


def calls_out_relocation(
    function: dict[str, object],
    report: object,
    relocs: list[dict[str, object]],
) -> dict[str, object] | None:
    blob = function.get("bytes")
    start = function.get("start")
    section = function.get("section")
    if (
        not isinstance(blob, (bytes, bytearray))
        or not isinstance(start, int)
        or not isinstance(section, int)
    ):
        return None
    if not isinstance(report, dict):
        return None
    insn_off = report.get("offset")
    if not isinstance(insn_off, int):
        return None
    site = control_reloc_site(bytes(blob), insn_off)
    if site is None:
        return None
    text_off = start + site
    for reloc in relocs:
        if (
            reloc.get("section") == section
            and reloc.get("offset") == text_off
            and reloc.get("undefined")
        ):
            return reloc
    return None


def verify_object_function(
    obj_path: Path,
    function: dict[str, object],
    relocs: list[dict[str, object]],
) -> dict[str, object]:
    name = str(function["function"])
    elf_try = run(
        [
            str(ZERO),
            "verify-leaf",
            "--elf",
            str(obj_path),
            "--symbol",
            name,
            "--compact",
        ]
    )
    elf_json = load_json(elf_try.stdout)
    elf_code = elf_json.get("code") if isinstance(elf_json, dict) else None
    blob = function.get("bytes")
    if function.get("error"):
        return {
            "function": name,
            "status": "refused",
            "code": "extract-failed",
            "message": function["error"],
            "size": function["size"],
            "elf_exit": elf_try.returncode,
            "elf_code": elf_code,
            "method": "extract",
        }
    if not isinstance(blob, (bytes, bytearray)) or not blob:
        return {
            "function": name,
            "status": "refused",
            "code": "empty-function",
            "message": "function has no bytes",
            "size": function["size"],
            "elf_exit": elf_try.returncode,
            "elf_code": elf_code,
            "method": "extract",
        }
    if elf_try.returncode == 0 and isinstance(elf_json, dict) and elf_json.get("ok"):
        return {
            "function": name,
            "status": "accepted",
            "code": None,
            "message": elf_json.get("message"),
            "size": function["size"],
            "elf_exit": elf_try.returncode,
            "elf_code": elf_code,
            "method": "elf",
            "report": elf_json,
        }
    if elf_code != "elf-type":
        code = elf_code if isinstance(elf_code, str) else "verify-leaf-failed"
        message = elf_json.get("message") if isinstance(elf_json, dict) else elf_try.stdout
        return {
            "function": name,
            "status": "refused",
            "code": code,
            "message": message,
            "size": function["size"],
            "elf_exit": elf_try.returncode,
            "elf_code": elf_code,
            "method": "elf",
            "report": elf_json,
        }
    hex_try = run([str(ZERO), "verify-leaf", "--hex", bytes(blob).hex(), "--compact"])
    hex_json = load_json(hex_try.stdout)
    ok = isinstance(hex_json, dict) and bool(hex_json.get("ok"))
    code = None if ok else (hex_json.get("code") if isinstance(hex_json, dict) else "invalid-json")
    message = hex_json.get("message") if isinstance(hex_json, dict) else hex_try.stdout
    row = {
        "function": name,
        "status": "accepted" if ok else "refused",
        "label": "accepted" if ok else "refused",
        "code": code,
        "message": message,
        "size": function["size"],
        "elf_exit": elf_try.returncode,
        "elf_code": elf_code,
        "method": "hex-from-object",
        "report": hex_json,
        "relocation": None,
    }
    if not ok and code == "edge-out-of-range":
        reloc = calls_out_relocation(function, hex_json, relocs)
        if reloc is not None:
            row["label"] = CALLS_OUT
            row["relocation"] = reloc
    return row


def row_label(row: dict[str, object]) -> str:
    label = row.get("label")
    if isinstance(label, str) and label:
        return label
    return str(row.get("status") or "refused")


def objects() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    summary_lines = [
        "## zerolang verify-leaf on unlinked corpus objects",
        "",
        "This report never fails the job. Each row is one function from a `cc -c` object built with the bench O0 flags, the bench O2 flags, or the leaf flags (bench O2 plus `-fno-inline`, and a report-only copy of the emitted C that marks static helpers `noinline` and `used`). `verify-leaf --elf` refuses relocatable objects (`elf-type`), so the report checks the function bytes taken from that object. An `edge-out-of-range` row whose jump or call targets an unresolved relocation is labeled `calls out (relocation)`; the raw refusal code stays in its own column. An accepted function is the only positive claim this report makes. Lemma and `cc` output are not zerolang-verified.",
        "",
        "| Program | Profile | Function | Result | Refusal code |",
        "| --- | --- | --- | --- | --- |",
    ]
    payload: dict[str, object] = {
        "check": "verify-leaf-unlinked-object",
        "note": "An accepted function is the only positive claim this report makes. Lemma and cc output are not zerolang-verified.",
        "later": "PR B may add lemma check-bin beside this report. This file stays the per-function leaf table.",
        "profiles": [],
        "programs": [],
        "counts": {},
        "codes": {},
        "calls_out": 0,
        "errors": [],
    }
    try:
        if not ZERO.is_file():
            raise RuntimeError(f"missing {ZERO}")
        compiler = ensure_cc()
        profiles = report_profiles()
        payload["profiles"] = list(profiles)
        counts: dict[str, dict[str, int]] = {
            profile: {"accepted": 0, "refused": 0, "calls_out": 0} for profile in profiles
        }
        codes: dict[str, int] = {}
        calls_out = 0
        programs_out: list[dict[str, object]] = []
        for program in corpus_programs():
            program_row: dict[str, object] = {
                "program": program,
                "profiles": {},
                "error": None,
            }
            try:
                c_path = emit_corpus_c(program)
                for profile in profiles:
                    profile_row: dict[str, object] = {
                        "object": f"{program}-{profile}.o",
                        "flags": list(profile_flags(compiler, profile)),
                        "functions": [],
                    }
                    obj_path = compile_object(program, compiler, profile, c_path)
                    if profile == LEAF_PROFILE:
                        write_leaf_disassembly(program, obj_path)
                    functions = elf_functions(obj_path)
                    relocs = elf_text_relocs(obj_path)
                    rows: list[dict[str, object]] = []
                    for function in functions:
                        row = verify_object_function(obj_path, function, relocs)
                        row["profile"] = profile
                        rows.append(row)
                        label = row_label(row)
                        if row["status"] == "accepted":
                            counts[profile]["accepted"] += 1
                        else:
                            counts[profile]["refused"] += 1
                            code = str(row.get("code") or "unknown")
                            codes[code] = codes.get(code, 0) + 1
                            if label == CALLS_OUT:
                                counts[profile]["calls_out"] += 1
                                calls_out += 1
                        code_cell = row.get("code") or ""
                        summary_lines.append(
                            f"| `{program}` | `{profile}` | `{row['function']}` | {label} | `{code_cell}` |"
                        )
                    profile_row["functions"] = rows
                    program_row["profiles"][profile] = profile_row
            except (Exception, SystemExit) as err:
                program_row["error"] = str(err)
                payload["errors"].append(f"{program}: {err}")
                for profile in profiles:
                    summary_lines.append(
                        f"| `{program}` | `{profile}` |  | refused | `report-error` |"
                    )
                    counts[profile]["refused"] += 1
                codes["report-error"] = codes.get("report-error", 0) + 1
            programs_out.append(program_row)
        payload["programs"] = programs_out
        payload["counts"] = counts
        payload["codes"] = codes
        payload["calls_out"] = calls_out
        summary_lines.append("")
        for profile in profiles:
            profile_counts = counts[profile]
            summary_lines.append(
                f"- {profile} accepted: {profile_counts['accepted']}"
            )
            summary_lines.append(
                f"- {profile} refused: {profile_counts['refused']}"
            )
            summary_lines.append(
                f"- {profile} calls out (relocation): {profile_counts['calls_out']}"
            )
        summary_lines.extend(
            [
                f"- calls-out: {calls_out}",
                f"- refusal codes: {json.dumps(codes, sort_keys=True)}",
                "",
            ]
        )
    except (Exception, SystemExit) as err:  # report must never fail the job
        payload["errors"].append(str(err))
        summary_lines.extend(["", f"- report error: {err}", ""])
    write_json(REPORT_DIR / "objects.json", payload)
    summary = "\n".join(summary_lines)
    (REPORT_DIR / "objects.md").write_text(summary + "\n", encoding="utf-8")
    append_step_summary(summary)
    print(summary)
    return 0


def report() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    summary_lines = [
        "## zerolang inspect-elf and verify-leaf report",
        "",
        "This report never fails the job. zerolang verifies only the authored machine code in `zerolang/range_sum`. Lemma and `cc` output are not zerolang-verified.",
        "",
    ]
    payload: dict[str, object] = {
        "note": "zerolang verifies only the authored machine code. Lemma and cc binaries are inspected, not verified.",
        "inspect_elf": None,
        "verify_leaf_main": None,
        "errors": [],
    }
    try:
        if not ZERO.is_file():
            raise RuntimeError(f"missing {ZERO}")
        binary = WORK / "lemma_range_sum"
        WORK.mkdir(parents=True, exist_ok=True)
        build_lemma(binary)
        inspect = run([str(ZERO), "inspect-elf", "--elf", str(binary), "--compact"])
        inspect_json = load_json(inspect.stdout)
        payload["inspect_elf"] = {
            "exit": inspect.returncode,
            "report": inspect_json,
        }
        write_json(REPORT_DIR / "inspect-elf.json", payload["inspect_elf"])
        leaf = run(
            [
                str(ZERO),
                "verify-leaf",
                "--elf",
                str(binary),
                "--symbol",
                "main",
                "--compact",
            ]
        )
        leaf_json = load_json(leaf.stdout)
        payload["verify_leaf_main"] = {
            "exit": leaf.returncode,
            "report": leaf_json,
        }
        write_json(REPORT_DIR / "verify-leaf-main.json", payload["verify_leaf_main"])
        inspect_ok = isinstance(inspect_json, dict)
        whole = inspect_json.get("whole_image_verified") if inspect_ok else None
        binary_class = inspect_json.get("binary_class") if inspect_ok else None
        leaf_code = leaf_json.get("code") if isinstance(leaf_json, dict) else None
        leaf_ok = leaf_json.get("ok") if isinstance(leaf_json, dict) else None
        summary_lines.extend(
            [
                f"- inspect-elf exit: {inspect.returncode}",
                f"- inspect-elf whole_image_verified: {whole}",
                f"- inspect-elf binary_class: {binary_class}",
                f"- verify-leaf main exit: {leaf.returncode}",
                f"- verify-leaf main ok: {leaf_ok}",
                f"- verify-leaf main code: {leaf_code}",
                "",
            ]
        )
    except (Exception, SystemExit) as err:  # report must never fail the job
        payload["errors"].append(str(err))
        summary_lines.extend([f"- report error: {err}", ""])
    write_json(REPORT_DIR / "report.json", payload)
    summary = "\n".join(summary_lines)
    (REPORT_DIR / "summary.md").write_text(summary, encoding="utf-8")
    append_step_summary(summary)
    print(summary)
    return 0


def compare() -> int:
    ensure_cc()
    if not ZERO.is_file():
        print(f"error: missing {ZERO}", file=sys.stderr)
        return 1
    WORK.mkdir(parents=True, exist_ok=True)
    lemma_bin = WORK / "lemma_range_sum"
    c_bin = WORK / "c_range_sum"
    build_lemma(lemma_bin)
    compiler = ensure_cc()
    built = run(
        [
            compiler,
            *bench_flags("O0"),
            "-o",
            str(c_bin),
            str(ROOT / "bench/corpus/range_sum.c"),
        ]
    )
    if built.returncode != 0:
        sys.stderr.write(built.stderr)
        print("error: hand-written C build failed", file=sys.stderr)
        return 1

    verified = run([str(ZERO), "verify", "--project", str(PROJECT), "--compact"])
    if verified.returncode != 0:
        sys.stderr.write(verified.stdout)
        sys.stderr.write(verified.stderr)
        print("error: authored zerolang project failed verify", file=sys.stderr)
        return 1

    ran = run(
        [
            str(ZERO),
            "run-elf",
            "--elf",
            str(PROJECT / "app"),
            "--project",
            str(PROJECT),
            "--compact",
        ]
    )
    run_json = load_json(ran.stdout)
    if ran.returncode != 0 or not isinstance(run_json, dict) or not run_json.get("ok"):
        sys.stderr.write(ran.stdout)
        sys.stderr.write(ran.stderr)
        print("error: authored zerolang project failed to run", file=sys.stderr)
        return 1

    zerolang_out = {
        "stdout": bytes.fromhex(str(run_json.get("stdout") or "")).decode("utf-8", "replace"),
        "stderr": bytes.fromhex(str(run_json.get("stderr") or "")).decode("utf-8", "replace"),
        "exit": run_json.get("exit"),
        "stdout_hex": run_json.get("stdout") or "",
        "stderr_hex": run_json.get("stderr") or "",
        "verified": run_json.get("verified"),
    }
    lemma_out = capture_host(lemma_bin)
    c_out = capture_host(c_bin)
    outputs = {
        "lemma": lemma_out,
        "handwritten_c": c_out,
        "zerolang": zerolang_out,
        "note": "zerolang verifies only the authored machine code. Matching outputs do not verify the Lemma or cc binaries.",
    }
    write_json(WORK / "outputs.json", outputs)
    print("lemma:", repr(lemma_out["stdout"]), "exit", lemma_out["exit"])
    print("handwritten_c:", repr(c_out["stdout"]), "exit", c_out["exit"])
    print("zerolang:", repr(zerolang_out["stdout"]), "exit", zerolang_out["exit"])

    keys = ("stdout", "stderr", "exit")
    mismatch = False
    for key in keys:
        values = {name: outputs[name][key] for name in ("lemma", "handwritten_c", "zerolang")}
        if len(set(values.values())) != 1:
            mismatch = True
            print(f"error: {key} mismatch: {values}", file=sys.stderr)
    if lemma_out["stdout"] != "100000\n" or lemma_out["exit"] != 0:
        mismatch = True
        print("error: lemma range_sum output is not 100000 followed by a newline", file=sys.stderr)
    return 1 if mismatch else 0


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in {"report", "objects", "compare"}:
        print("usage: scripts/zerolang_ci.py report|objects|compare", file=sys.stderr)
        return 2
    if argv[1] == "report":
        return report()
    if argv[1] == "objects":
        return objects()
    return compare()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
