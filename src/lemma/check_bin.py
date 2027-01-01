"""Inspect a linked ELF x86-64 binary for a small set of machine-code rules."""

from __future__ import annotations

import re
import shutil
import struct
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALLOWLIST_PATH = ROOT / "config" / "check-bin-allowlist.toml"

ELF_MAGIC = b"\x7fELF"
ELFCLASS64 = 2
ELFDATA2LSB = 1
EM_X86_64 = 62
PT_LOAD = 1
PF_X = 1
PF_W = 2
SHT_DYNSYM = 11
SHF_EXECINSTR = 0x4
SHN_UNDEF = 0

OBJDUMP_LINE = re.compile(
    r"^\s*([0-9a-f]+):\s+(?:[0-9a-f]{2}(?:\s+[0-9a-f]{2})*)\s+(.*)$"
)


def load_allowlist(path: Path = ALLOWLIST_PATH) -> set[str]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    symbols = data.get("symbols")
    if not isinstance(symbols, list) or not all(isinstance(item, str) for item in symbols):
        raise ValueError(f"{path} must list string symbols")
    return set(symbols)


def _u16(data: bytes, offset: int) -> int:
    return struct.unpack_from("<H", data, offset)[0]


def _u32(data: bytes, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def _u64(data: bytes, offset: int) -> int:
    return struct.unpack_from("<Q", data, offset)[0]


def _read_elf(path: Path) -> bytes:
    data = path.read_bytes()
    if len(data) < 64 or data[:4] != ELF_MAGIC:
        raise ValueError(f"{path} is not an ELF file")
    if data[4] != ELFCLASS64 or data[5] != ELFDATA2LSB:
        raise ValueError(f"{path} is not a little-endian ELF64 file")
    if _u16(data, 18) != EM_X86_64:
        raise ValueError(f"{path} is not an x86-64 ELF file")
    return data


def _sections(data: bytes) -> list[dict[str, int | str]]:
    e_shoff = _u64(data, 40)
    e_shentsize = _u16(data, 58)
    e_shnum = _u16(data, 60)
    e_shstrndx = _u16(data, 62)
    if e_shentsize < 64 or e_shnum == 0 or e_shstrndx >= e_shnum:
        raise ValueError("ELF file has no section headers")

    def raw(index: int) -> dict[str, int]:
        off = e_shoff + index * e_shentsize
        return {
            "name_off": _u32(data, off),
            "type": _u32(data, off + 4),
            "flags": _u64(data, off + 8),
            "offset": _u64(data, off + 24),
            "size": _u64(data, off + 32),
            "link": _u32(data, off + 40),
            "entsize": _u64(data, off + 56),
        }

    shstr = raw(e_shstrndx)
    shstrtab = data[shstr["offset"] : shstr["offset"] + shstr["size"]]
    sections: list[dict[str, int | str]] = []
    for index in range(e_shnum):
        item = raw(index)
        name_off = item["name_off"]
        end = shstrtab.find(b"\x00", name_off)
        name = shstrtab[name_off:end].decode("utf-8", "replace")
        sections.append({**item, "name": name, "index": index})
    return sections


def check_wx(data: bytes) -> list[str]:
    e_phoff = _u64(data, 32)
    e_phentsize = _u16(data, 54)
    e_phnum = _u16(data, 56)
    if e_phentsize < 56:
        raise ValueError("ELF file has no program headers")
    violations: list[str] = []
    for index in range(e_phnum):
        off = e_phoff + index * e_phentsize
        p_type = _u32(data, off)
        p_flags = _u32(data, off + 4)
        if p_type == PT_LOAD and (p_flags & PF_W) and (p_flags & PF_X):
            violations.append(
                f"wx: PT_LOAD segment {index} is writable and executable"
            )
    return violations


def _dyn_symbol_name(strtab: bytes, name_off: int) -> str:
    end = strtab.find(b"\x00", name_off)
    raw = strtab[name_off:end].decode("utf-8", "replace")
    return raw.split("@", 1)[0]


def imported_symbols(data: bytes) -> list[str]:
    sections = _sections(data)
    dynsym = next((item for item in sections if item["type"] == SHT_DYNSYM), None)
    if dynsym is None:
        return []
    link = int(dynsym["link"])
    if link >= len(sections):
        raise ValueError("dynamic symbol table has no string table")
    strtab_sec = sections[link]
    strtab = data[int(strtab_sec["offset"]) : int(strtab_sec["offset"]) + int(strtab_sec["size"])]
    entsize = int(dynsym["entsize"]) or 24
    names: list[str] = []
    base = int(dynsym["offset"])
    size = int(dynsym["size"])
    for offset in range(0, size, entsize):
        entry = base + offset
        st_name = _u32(data, entry)
        st_shndx = _u16(data, entry + 6)
        if st_shndx != SHN_UNDEF or st_name == 0:
            continue
        name = _dyn_symbol_name(strtab, st_name)
        if name:
            names.append(name)
    return names


def check_imports(data: bytes, allowlist: set[str]) -> list[str]:
    violations: list[str] = []
    seen: set[str] = set()
    for name in imported_symbols(data):
        if name in seen:
            continue
        seen.add(name)
        if name not in allowlist:
            violations.append(f"import: {name} is not on the allowlist")
    return violations


def _objdump() -> str:
    tool = shutil.which("objdump")
    if tool is None:
        raise RuntimeError("objdump is required to decode executable sections")
    return tool


def _disassemble(path: Path, section: str | None = None, symbol: str | None = None) -> str:
    command = [_objdump(), "-d"]
    if section is not None:
        command.extend(["-j", section])
    if symbol is not None:
        command.append(f"--disassemble={symbol}")
    command.append(str(path))
    proc = subprocess.run(command, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip() or "objdump failed"
        raise RuntimeError(err)
    return proc.stdout


def _instruction(line: str) -> tuple[str, str, str] | None:
    match = OBJDUMP_LINE.match(line)
    if match is None:
        return None
    addr = match.group(1)
    rest = match.group(2).split("#", 1)[0].strip()
    if not rest:
        return None
    parts = rest.split(None, 1)
    mnemonic = parts[0]
    operands = parts[1] if len(parts) > 1 else ""
    return addr, mnemonic, operands


def check_syscalls(path: Path, data: bytes) -> list[str]:
    violations: list[str] = []
    for section in _sections(data):
        if not (int(section["flags"]) & SHF_EXECINSTR):
            continue
        name = str(section["name"])
        dump = _disassemble(path, section=name)
        for line in dump.splitlines():
            parsed = _instruction(line)
            if parsed is None:
                continue
            addr, mnemonic, operands = parsed
            if mnemonic == "syscall":
                violations.append(f"syscall: syscall at 0x{addr} in {name}")
            elif mnemonic == "sysenter":
                violations.append(f"syscall: sysenter at 0x{addr} in {name}")
            elif mnemonic == "int" and re.search(r"(?:\$)?0x80\b", operands):
                violations.append(f"syscall: int 0x80 at 0x{addr} in {name}")
    return violations


def _defined_functions(data: bytes) -> list[str]:
    sections = _sections(data)
    symtab = next((item for item in sections if item["name"] == ".symtab"), None)
    if symtab is None:
        return []
    link = int(symtab["link"])
    strtab_sec = sections[link]
    strtab = data[int(strtab_sec["offset"]) : int(strtab_sec["offset"]) + int(strtab_sec["size"])]
    entsize = int(symtab["entsize"]) or 24
    names: list[str] = []
    base = int(symtab["offset"])
    size = int(symtab["size"])
    for offset in range(0, size, entsize):
        entry = base + offset
        st_name = _u32(data, entry)
        st_info = data[entry + 4]
        st_shndx = _u16(data, entry + 6)
        if (st_info & 0x0F) != 2 or st_shndx == SHN_UNDEF or st_name == 0:
            continue
        end = strtab.find(b"\x00", st_name)
        name = strtab[st_name:end].decode("utf-8", "replace")
        if name.startswith("lm_idx_"):
            names.append(name)
    return names


def _function_calls_abort(path: Path, symbol: str) -> bool:
    dump = _disassemble(path, symbol=symbol)
    for line in dump.splitlines():
        parsed = _instruction(line)
        if parsed is None:
            continue
        _addr, mnemonic, operands = parsed
        if mnemonic in {"call", "jmp"} and "abort" in operands:
            return True
    return False


def check_bounds(path: Path, data: bytes) -> list[str]:
    """The emitter promises lm_idx_* helpers that trap out-of-bounds indexes with abort.

    It does not pass -fstack-protector*, so this rule does not require __stack_chk_fail.
    """
    violations: list[str] = []
    helpers = _defined_functions(data)
    promised = b"out of bounds" in data
    if promised and not helpers:
        violations.append("bounds: missing lm_idx_ bounds-trap helper")
    for name in helpers:
        if not _function_calls_abort(path, name):
            violations.append(f"bounds: {name} has no abort call")
    return violations


def check_binary(path: Path, allowlist: set[str] | None = None) -> list[str]:
    data = _read_elf(path)
    allowed = load_allowlist() if allowlist is None else allowlist
    violations: list[str] = []
    violations.extend(check_wx(data))
    violations.extend(check_imports(data, allowed))
    violations.extend(check_syscalls(path, data))
    violations.extend(check_bounds(path, data))
    return violations


def run_check_bin(binary: str) -> int:
    path = Path(binary)
    if not path.is_file():
        print(f"error: binary not found: {binary}", file=sys.stderr)
        return 1
    try:
        violations = check_binary(path)
    except (OSError, ValueError, RuntimeError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    for line in violations:
        print(line)
    return 1 if violations else 0
