#!/usr/bin/env python3
"""Seeded robustness check (RC): mutate corpus sources and feed to parser and checker.

Every mutated input must finish cleanly (pass or clean refusal diagnostic) within
the per-input timeout, with zero Python tracebacks and zero hangs.
"""

from __future__ import annotations

import json
import random
import signal
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "liturgy-guard.json"
sys.path.insert(0, str(ROOT / "src"))

from lemma.ast import LocatedError
from lemma.check import verify, verify_interface
from lemma.load import load_program
from lemma.parse import parse


class InputTimeout(Exception):
    pass


def _alarm_handler(_signum: int, _frame: object) -> None:
    raise InputTimeout("per-input timeout exceeded")


def _corpus_files() -> list[Path]:
    found: list[Path] = []
    for folder in (
        ROOT / "bench" / "corpus",
        ROOT / "examples",
        ROOT / "contracts" / "examples",
    ):
        if folder.is_dir():
            found.extend(sorted(folder.glob("*.lm")))
            found.extend(sorted(folder.glob("*.lmi")))
    # Deduplicate by resolved path.
    unique: list[Path] = []
    seen: set[Path] = set()
    for p in found:
        rp = p.resolve()
        if rp not in seen:
            seen.add(rp)
            unique.append(p)
    return unique


def _mutate_bytes(rng: random.Random, raw: bytes, kind: int) -> bytes:
    op = kind % 6
    if op == 0:
        # Random byte flips (including non-ASCII / invalid UTF-8)
        buf = bytearray(raw)
        if buf:
            flips = rng.randint(1, min(6, len(buf)))
            for _ in range(flips):
                pos = rng.randrange(len(buf))
                buf[pos] ^= rng.randint(1, 255)
        return bytes(buf)
    if op == 1:
        # Truncation at random offset
        if not raw:
            return b""
        cut = rng.randint(0, len(raw) - 1)
        return raw[:cut]
    if op == 2:
        # Deep parenthesis or bracket nesting (>256)
        depth = rng.randint(260, 320)
        opener, closer = rng.choice([(b"(", b")"), (b"[", b"]")])
        snippet = b"module deep\n\nfn main() -> i32\n    return " + opener * depth + b"1" + closer * depth + b"\n"
        return snippet
    if op == 3:
        # Deep indentation / nested if blocks
        depth = rng.randint(40, 90)
        lines = ["module nested", "", "fn main() -> i32"]
        for d in range(depth):
            lines.append("    " * (d + 1) + "if true")
        lines.append("    " * (depth + 1) + "return 0")
        return ("\n".join(lines) + "\n").encode("utf-8")
    if op == 4:
        # Line deletion / duplication / shuffle
        lines = raw.splitlines(keepends=True)
        if len(lines) >= 2:
            action = rng.choice(["drop", "dup", "swap"])
            if action == "drop":
                del lines[rng.randrange(len(lines))]
            elif action == "dup":
                idx = rng.randrange(len(lines))
                lines.insert(idx, lines[idx])
            else:
                i, j = rng.sample(range(len(lines)), 2)
                lines[i], lines[j] = lines[j], lines[i]
        return b"".join(lines)
    # op == 5: NUL and control-byte injection
    buf = bytearray(raw)
    pos = rng.randrange(len(buf) + 1)
    inject = rng.choice([b"\x00", b"\xff\xfe", b"\\" * 4, b"\r\n\t\t", b'"""'])
    buf[pos:pos] = inject
    return bytes(buf)


def _exercise_input(data: bytes, is_interface: bool, tmp: Path, case_id: str, timeout_s: float) -> str | None:
    suffix = ".lmi" if is_interface else ".lm"
    case_path = tmp / f"rc_{case_id}{suffix}"
    case_path.write_bytes(data)

    prev = signal.signal(signal.SIGALRM, _alarm_handler)
    signal.setitimer(signal.ITIMER_REAL, timeout_s)
    try:
        if is_interface:
            try:
                text = case_path.read_text(encoding="utf-8")
            except UnicodeError:
                return None  # Clean read refusal
            try:
                mod = parse(text, str(case_path), interface=True)
            except LocatedError:
                return None  # Clean parse/lex refusal
            verify_interface(mod)
            return None

        # .lm file: exercise load_program + verify
        loaded = load_program(str(case_path))
        if loaded.program is not None and not loaded.diagnostics:
            verify(loaded.program)
        return None
    except InputTimeout:
        return f"timeout after {timeout_s}s"
    except Exception as err:
        tb = traceback.format_exc()
        return f"unhandled {type(err).__name__}: {err}\n{tb}"
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0)
        signal.signal(signal.SIGALRM, prev)


def main() -> int:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["rc"]
    seed = int(cfg["seed"])
    per_file = int(cfg["mutations_per_file"])
    timeout_s = float(cfg["timeout_seconds"])

    sources = _corpus_files()
    if not sources:
        print("rc: no corpus source files found", file=sys.stderr)
        return 1
    if per_file <= 0:
        print("rc: mutations_per_file must be > 0", file=sys.stderr)
        return 1

    rng = random.Random(seed)
    total_inputs = 0
    failures: list[str] = []

    with tempfile.TemporaryDirectory(prefix="lemma-rc-") as directory:
        tmp = Path(directory)
        # Always test empty inputs for both .lm and .lmi
        for label, is_iface in (("empty_lm", False), ("empty_lmi", True)):
            total_inputs += 1
            err = _exercise_input(b"", is_iface, tmp, label, timeout_s)
            if err is not None:
                failures.append(f"{label}: {err}")

        for src_path in sources:
            raw = src_path.read_bytes()
            is_iface = src_path.suffix == ".lmi"
            for k in range(per_file):
                mutated = _mutate_bytes(rng, raw, k)
                total_inputs += 1
                case_id = f"{src_path.stem}_{k}"
                err = _exercise_input(mutated, is_iface, tmp, case_id, timeout_s)
                if err is not None:
                    failures.append(
                        f"{src_path.relative_to(ROOT)}#{k} (op={k % 6}): {err}"
                    )

    if failures:
        print(
            f"rc: FAIL {len(failures)} crash(es)/hang(s) across {total_inputs} mutated inputs (seed={seed})",
            file=sys.stderr,
        )
        for item in failures[:10]:
            print(f"--- {item}", file=sys.stderr)
        return 1

    print(
        f"rc: seed={seed} sources={len(sources)} inputs={total_inputs} "
        f"crashes=0 hangs=0 timeout={timeout_s}s passed"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
