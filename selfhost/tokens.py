#!/usr/bin/env python3
"""Drive the Lemma lexer on one source file and print `lemma tokens` output."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from lemma.ast import Diagnostic
from lemma.dump import escape_lexeme, format_lex_error
from lemma.escape import format_escape_spelling
from lemma.lex import unexpected_char_repr
from lemma.load import normalize


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: selfhost/tokens.py <file>", file=sys.stderr)
        return 1
    path = argv[1]
    display = normalize(Path(path))
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        diagnostic = Diagnostic(display, 1, 1, f"cannot read {display}")
        print(format_lex_error(diagnostic), file=sys.stderr)
        return 1
    src = [ord(ch) for ch in text]
    with tempfile.TemporaryDirectory(prefix="lemma-selfhost-") as raw:
        work = Path(raw)
        (work / "lexer.lm").write_text(
            (ROOT / "selfhost" / "lexer.lm").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        (work / "lexer.lmi").write_text(
            (ROOT / "selfhost" / "lexer.lmi").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        entry = work / "dump_one.lm"
        entry.write_text(_entry_source(src), encoding="utf-8")
        binary = work / "dump_one"
        built = subprocess.run(
            [str(ROOT / "lemma"), "build", str(entry), "-o", str(binary)],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if built.returncode != 0:
            sys.stderr.write(built.stderr)
            return 1
        ran = subprocess.run([str(binary)], capture_output=True, text=True)
        if ran.returncode != 0:
            sys.stderr.write(ran.stderr)
            sys.stderr.write(ran.stdout)
            return 1
        return _emit_protocol(ran.stdout, display)


def _entry_source(src: list[int]) -> str:
    if src:
        body = ", ".join(str(cp) for cp in src)
        slice_lit = f"[{body}]"
    else:
        slice_lit = "[]"
    return (
        "module dump_one\n"
        "\n"
        "use lexer\n"
        "\n"
        "fn main() -> i32\n"
        f"    let src: []i32 = {slice_lit}\n"
        "    return lexer.dump(src)\n"
    )


def _emit_protocol(stdout: str, display: str) -> int:
    lines = stdout.splitlines()
    index = 0
    out: list[str] = []
    while index < len(lines):
        tag = lines[index]
        index += 1
        if tag == "Z":
            sys.stdout.write("".join(out))
            return 0
        if tag == "E":
            line = int(lines[index])
            col = int(lines[index + 1])
            code = int(lines[index + 2])
            index += 3
            message, index = _error_message(code, lines, index)
            diagnostic = Diagnostic(display, line, col, message)
            print(format_lex_error(diagnostic), file=sys.stderr)
            return 1
        if tag != "T":
            print("error: self-hosted lexer protocol", file=sys.stderr)
            return 1
        kind = lines[index]
        line = int(lines[index + 1])
        col = int(lines[index + 2])
        count = int(lines[index + 3])
        index += 4
        chars = [chr(int(lines[index + offset])) for offset in range(count)]
        index += count
        lexeme = escape_lexeme("".join(chars))
        out.append(f"{kind}\t{line}:{col}\t{lexeme}\n")
    print("error: self-hosted lexer protocol", file=sys.stderr)
    return 1


def _error_message(code: int, lines: list[str], index: int) -> tuple[str, int]:
    if code == 1:
        return "tabs are not allowed", index
    if code == 2:
        return "indent does not match an outer block", index
    if code == 3:
        return "unterminated string", index
    if code == 4:
        char = chr(int(lines[index]))
        return f"unknown string escape '\\{char}'", index + 1
    if code == 5:
        count = int(lines[index])
        index += 1
        spelling = "".join(chr(int(lines[index + offset])) for offset in range(count))
        index += count
        return f"unknown escape '\\{format_escape_spelling(spelling)}'", index
    if code == 6:
        char = chr(int(lines[index]))
        return f"unexpected character {unexpected_char_repr(char)}", index + 1
    return "lexer error", index


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
