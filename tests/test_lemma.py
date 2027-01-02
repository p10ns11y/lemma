#!/usr/bin/env python3

import importlib.machinery
import importlib.util
import inspect
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import get_args

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT)

from lemma.ast import (
    Assign,
    Escape,
    ExprStmt,
    Forever,
    If,
    Let,
    LocatedError,
    Return,
    Stmt,
    While,
)
from lemma.check import verify, verify_interface
from lemma.escape import INPUT_ESCAPES
from lemma.fmt import format_source
from lemma.latex import print_module
from lemma.symbols import SYMBOL_LATEX
from lemma.emit import _assigned_names, emit_c
from lemma.lex import lex
from lemma.load import load_program
from lemma.parse import parse
from lemma.teximport import parse_tex
from lemma.tree import equal_span_free, module_key, span_free

_BENCH_LOADER = importlib.machinery.SourceFileLoader(
    "bench_run", str(ROOT / "bench" / "run")
)
_BENCH_SPEC = importlib.util.spec_from_loader("bench_run", _BENCH_LOADER)
if _BENCH_SPEC is None:
    raise RuntimeError("cannot load bench/run")
bench_run = importlib.util.module_from_spec(_BENCH_SPEC)
_BENCH_LOADER.exec_module(bench_run)


class Fail(Exception):
    pass


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise Fail(message)


def compile_source(
    source: str, output: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["./lemma", "build", source, "-o", str(output)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
    )


def run_binary(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(path)], capture_output=True, text=True)


def compile_trap_source(source: str, output: Path) -> subprocess.CompletedProcess[str]:
    c_path = Path(str(output) + ".c")
    built = subprocess.run(
        ["./lemma", "build", source, "-o", str(output), "--emit-c", str(c_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if built.returncode != 0:
        return built
    compiler = shutil.which("cc") or shutil.which("gcc")
    if compiler is None:
        return subprocess.CompletedProcess(built.args, 1, "", "C compiler not found")
    return subprocess.run(
        [
            compiler,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-function",
            "-Wno-unused-variable",
            "-Wno-unused-parameter",
            "-DLM_TRAP_EXIT=1",
            "-o",
            str(output),
            str(c_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _content_tokens(source: str) -> list[tuple[str, str]]:
    return [
        (token.kind, token.value)
        for token in lex(source, "pair.lm")
        if token.kind not in {"newline", "eof", "indent", "dedent"}
    ]


def test_lexer_escapes() -> None:
    pairs = [
        ("\\forall", "∀", "forall", "forall"),
        ("\\land", "∧", "&&", "&&"),
        ("\\lor", "∨", "||", "||"),
        ("\\neg", "¬", "!", "!"),
        ("\\Rightarrow", "⇒", "=>", "=>"),
        ("\\implies", "⇒", "=>", "=>"),
        ("\\iff", "⇔", "<=>", "<=>"),
        ("\\le", "≤", "<=", "<="),
        ("\\ge", "≥", ">=", ">="),
        ("\\ne", "≠", "!=", "!="),
        ("\\to", "→", "->", "->"),
        ("\\coloneqq", "≔", ":=", ":="),
        ("\\exists", "∃", "exists", "exists"),
        ("\\Nat", "ℕ", "Nat", "Nat"),
        ("\\mathbb{N}", "ℕ", "Nat", "Nat"),
        ("\\sum", "∑", "sum", "sum"),
        ("\\prod", "∏", "prod", "prod"),
        ("\\max", "max", "max", "max"),
        ("\\min", "min", "min", "min"),
        ("\\in", "∈", "in", "in"),
    ]
    for escape, unicode, ascii_src, kind in pairs:
        escape_tokens = _content_tokens(escape)
        unicode_tokens = _content_tokens(unicode)
        ascii_tokens = _content_tokens(ascii_src)
        expect(escape_tokens == [(kind, escape)], str(escape_tokens))
        expect(unicode_tokens == [(kind, unicode)], str(unicode_tokens))
        expect(ascii_tokens == [(kind, ascii_src)], str(ascii_tokens))
    expect(set(INPUT_ESCAPES) == {escape[1:] for escape, _, _, _ in pairs}, str(INPUT_ESCAPES))
    try:
        lex("\\nope", "bad.lm")
    except LocatedError as err:
        expect(err.diagnostic.line == 1, str(err.diagnostic.line))
        expect(err.diagnostic.column == 1, str(err.diagnostic.column))
        expect(
            err.diagnostic.message == "unknown escape '\\nope'",
            err.diagnostic.message,
        )
    else:
        raise Fail("unknown escape lexed")
    for source, spelling in (
        ("\\forall2", "\\forall2"),
        ("\\forall_x", "\\forall_x"),
        ("\\forallé", "\\forallé"),
    ):
        try:
            lex(source, "bad.lm")
        except LocatedError as err:
            expect(err.diagnostic.line == 1, str(err.diagnostic.line))
            expect(err.diagnostic.column == 1, str(err.diagnostic.column))
            expect(
                err.diagnostic.message == f"unknown escape '{spelling}'",
                err.diagnostic.message,
            )
        else:
            raise Fail(f"{source} lexed")
    try:
        lex("\\\u200b", "bad.lm")
    except LocatedError as err:
        expect(
            err.diagnostic.message == "unknown escape '\\U+200B'",
            err.diagnostic.message,
        )
    else:
        raise Fail("invisible escape lexed")


def _load_interface(path: Path, display: str) -> tuple[object, str]:
    text = path.read_text(encoding="utf-8")
    module = parse(text, display, interface=True)
    diagnostics = verify_interface(module)
    expect(diagnostics == [], str(diagnostics))
    return module, print_module(module)


def test_latex_roundtrip(tmp: Path) -> None:
    keys: list[object] = []
    outputs: list[str] = []
    for name in ("roundtrip_unicode", "roundtrip_ascii", "roundtrip_escape"):
        source = ROOT / "tests/fixtures" / f"{name}.lmi"
        dest = tmp / "roundtrip.lmi"
        dest.write_text(source.read_text(encoding="utf-8").replace(
            f"module {name}", "module roundtrip"
        ), encoding="utf-8")
        module, latex = _load_interface(dest, "roundtrip.lmi")
        keys.append(module_key(module))
        proc = subprocess.run(
            ["./lemma", "latex", str(dest)],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(proc.returncode == 0, proc.stderr)
        expect(proc.stdout == latex, proc.stdout)
        outputs.append(proc.stdout)
    expect(keys[0] == keys[1] == keys[2], str(keys))
    expect(outputs[0] == outputs[1] == outputs[2], "\n---\n".join(outputs))
    expect("\\forall" in outputs[0], outputs[0])
    expect("\\exists" in outputs[0], outputs[0])
    expect("\\mathbb{N}" in outputs[0], outputs[0])
    expect("\\mathbin{\\oplus}" in outputs[0], outputs[0])
    expect("\\mathop{\\star}" in outputs[0], outputs[0])


def test_latex_escapes() -> None:
    proc = subprocess.run(
        ["./lemma", "latex", "examples/geom.lmi"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr)
    expect(r"\mathit{sum\_manhattan}" in proc.stdout, proc.stdout)
    expect(r"\label{sum_manhattan}" in proc.stdout, proc.stdout)
    proc = subprocess.run(
        ["./lemma", "latex", "tests/fixtures/latex_escape.lmi"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr)
    expect(r"\mathit{sum\_x}" in proc.stdout, proc.stdout)
    expect(
        r"\text{a\^{}b\textasciitilde{}c\_\{\}\textbackslash{}\$\%\&\#}" in proc.stdout,
        proc.stdout,
    )
    dollar = subprocess.run(
        ["./lemma", "latex", "tests/fixtures/latex_dollar.lmi"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(dollar.returncode == 0, dollar.stderr)
    expect(r"\text{cost \$1}" in dollar.stdout, dollar.stdout)
    greek = subprocess.run(
        ["./lemma", "latex", "tests/fixtures/latex_greek.lmi"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(greek.returncode == 0, greek.stderr)
    expect(r"\mathit{α}" in greek.stdout, greek.stdout)
    ops = subprocess.run(
        ["./lemma", "latex", "tests/fixtures/notation_ops.lmi"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(ops.returncode == 0, ops.stderr)
    expect(r"\mathbin{\otimes}" in ops.stdout, ops.stdout)


def test_notation_atom_before_infix(tmp: Path) -> None:
    source = (ROOT / "tests/fixtures/notation_atom.lmi").read_text(encoding="utf-8")
    dest = tmp / "notation_atom.lmi"
    dest.write_text(source, encoding="utf-8")
    module = parse(source, "notation_atom.lmi", interface=True)
    diagnostics = verify_interface(module)
    expect(diagnostics == [], str(diagnostics))
    spec = module.specs[0]
    body = spec.body
    expect(body.__class__.__name__ == "Binary", type(body).__name__)
    right = body.right
    expect(right.__class__.__name__ == "NotationInfix", type(right).__name__)
    expect(right.symbol == "⊕", right.symbol)
    expect(right.left.__class__.__name__ == "NotationAtom", type(right.left).__name__)
    expect(right.left.symbol == "◇", right.left.symbol)
    proc = subprocess.run(
        ["./lemma", "latex", str(dest)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr)
    expect(r"\mathord{\diamond}" in proc.stdout, proc.stdout)
    expect(r"\mathbin{\oplus}" in proc.stdout, proc.stdout)


def test_notation_prefix_before_infix() -> None:
    source = (ROOT / "tests/fixtures/notation_prefix_infix.lmi").read_text(encoding="utf-8")
    module = parse(source, "notation_prefix_infix.lmi", interface=True)
    diagnostics = verify_interface(module)
    expect(diagnostics == [], str(diagnostics))
    body = module.specs[0].body
    expect(body.__class__.__name__ == "Binary", type(body).__name__)
    left = body.left
    expect(left.__class__.__name__ == "NotationInfix", type(left).__name__)
    expect(left.symbol == "⊕", left.symbol)
    expect(left.left.__class__.__name__ == "NotationPrefix", type(left.left).__name__)
    expect(left.left.symbol == "⋆", left.left.symbol)


def test_notation_adjacent_symbols() -> None:
    source = (ROOT / "tests/fixtures/notation_adjacent.lmi").read_text(encoding="utf-8")
    module = parse(source, "notation_adjacent.lmi", interface=True)
    diagnostics = verify_interface(module)
    expect(diagnostics == [], str(diagnostics))
    body = module.specs[0].body
    expect(body.__class__.__name__ == "Binary", type(body).__name__)
    left = body.left
    expect(left.__class__.__name__ == "NotationInfix", type(left).__name__)
    expect(left.left.__class__.__name__ == "NotationAtom", type(left.left).__name__)
    expect(left.right.__class__.__name__ == "NotationAtom", type(left.right).__name__)


def test_parse_dump_hello() -> None:
    proc = subprocess.run(
        ["./lemma", "parse", "examples/hello.lm"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr)
    expect(proc.stdout.startswith("0\tmodule hello examples/hello.lm @1:1 name @1:8\n"), proc.stdout)
    expect('6\tstring "hello" @4:11' in proc.stdout, proc.stdout)


def test_parse_precedence_and_associativity() -> None:
    prec = subprocess.run(
        ["./lemma", "parse", "tests/fixtures/parse_prec.lm"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(prec.returncode == 0, prec.stderr)
    expect("binary + @4:14" in prec.stdout, prec.stdout)
    expect("binary * @4:18" in prec.stdout, prec.stdout)
    assoc = subprocess.run(
        ["./lemma", "parse", "tests/fixtures/parse_assoc.lmi"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(assoc.returncode == 0, assoc.stderr)
    expect("notation-infix ⊕ @7:20" in assoc.stdout, assoc.stdout)
    expect("notation-infix ⊕ @7:16" in assoc.stdout, assoc.stdout)
    ops = subprocess.run(
        ["./lemma", "parse", "tests/fixtures/parse_ops.lmi"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(ops.returncode == 0, ops.stderr)
    expect(ops.stdout.count("axiom p") == 225, ops.stdout)
    expect("notation-infix ⊕" in ops.stdout, ops.stdout)


def test_parse_depth_ints_and_unclosed(tmp: Path) -> None:
    for name, code in (
        ("tests/fixtures/parse_depth_255.lmi", 0),
        ("tests/fixtures/parse_depth_256.lmi", 0),
        ("tests/fixtures/parse_depth_257.lmi", 1),
        ("tests/fixtures/parse_unary_depth_255.lmi", 0),
        ("tests/fixtures/parse_unary_depth_256.lmi", 0),
        ("tests/fixtures/parse_unary_depth_257.lmi", 1),
        ("tests/fixtures/parse_struct_depth_255.lmi", 0),
        ("tests/fixtures/parse_struct_depth_256.lmi", 0),
        ("tests/fixtures/parse_struct_depth_257.lmi", 1),
        ("tests/fixtures/parse_fold_depth_255.lmi", 0),
        ("tests/fixtures/parse_fold_depth_256.lmi", 0),
        ("tests/fixtures/parse_fold_depth_257.lmi", 1),
        ("tests/fixtures/parse_first_depth_255.lm", 0),
        ("tests/fixtures/parse_first_depth_256.lm", 0),
        ("tests/fixtures/parse_first_depth_257.lm", 1),
    ):
        proc = subprocess.run(
            ["./lemma", "parse", name],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(proc.returncode == code, proc.stderr)
        if code == 1:
            expect("program is nested too deeply" in proc.stderr, proc.stderr)
    max_int = subprocess.run(
        ["./lemma", "parse", "tests/fixtures/parse_int_max.lm"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(max_int.returncode == 0, max_int.stderr)
    expect("int 2147483647" in max_int.stdout, max_int.stdout)
    overflow = subprocess.run(
        ["./lemma", "parse", "tests/fixtures/parse_int_overflow.lm"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(overflow.returncode == 1, overflow.stdout)
    expect("integer does not fit in i32" in overflow.stderr, overflow.stderr)
    min_ok = subprocess.run(
        ["./lemma", "parse", "tests/fixtures/parse_int_min.lm"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(min_ok.returncode == 0, min_ok.stderr)
    expect("int 2147483648" in min_ok.stdout, min_ok.stdout)
    min_space = subprocess.run(
        ["./lemma", "parse", "tests/fixtures/parse_int_min_space.lm"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(min_space.returncode == 0, min_space.stderr)
    expect("int 2147483648" in min_space.stdout, min_space.stdout)
    min_paren = subprocess.run(
        ["./lemma", "parse", "tests/fixtures/parse_int_min_paren.lm"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(min_paren.returncode == 1, min_paren.stdout)
    expect("integer does not fit in i32" in min_paren.stderr, min_paren.stderr)
    huge = tmp / "parse_int_5000.lm"
    huge.write_text(
        "module parse_int_5000\n\nfn main() -> i32\n    return " + ("1" * 5000) + "\n",
        encoding="utf-8",
    )
    huge_proc = subprocess.run(
        ["./lemma", "parse", str(huge)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(huge_proc.returncode == 1, huge_proc.stdout)
    expect("integer does not fit in i32" in huge_proc.stderr, huge_proc.stderr)
    chain = tmp / "parse_chain_10k.lm"
    chain.write_text(
        "module parse_chain_10k\n\nfn main() -> i32\n    return " + " + ".join(["1"] * 10000) + "\n",
        encoding="utf-8",
    )
    chain_proc = subprocess.run(
        ["./lemma", "parse", str(chain)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(chain_proc.returncode == 0, chain_proc.stderr)
    expect(chain_proc.stdout.count("binary +") == 9999, "10k chain dump is incomplete")
    spec_chain = tmp / "parse_spec_chain_10k.lmi"
    spec_chain.write_text(
        "module parse_spec_chain_10k\n\naxiom a: "
        + " + ".join(["1"] * 10000)
        + " == 10000\n",
        encoding="utf-8",
    )
    parse_commands = [["./lemma", "parse", str(spec_chain)]]
    lemma0 = ROOT / "stage0/target/release/lemma0"
    if lemma0.is_file():
        parse_commands.append([str(lemma0), "parse", str(spec_chain)])
    debug0 = ROOT / "stage0/target/debug/lemma0"
    if debug0.is_file():
        parse_commands.append([str(debug0), "parse", str(spec_chain)])
        parse_commands.append([str(debug0), "parse", "tests/fixtures/parse_depth_256.lmi"])
    for command in parse_commands:
        proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        expect(proc.returncode == 0, proc.stderr)
        if command[-1] == str(spec_chain):
            expect(proc.stdout.count("binary +") == 9999, "10k spec chain dump is incomplete")
    spec_text = spec_chain.read_text(encoding="utf-8")
    spec_module = parse(spec_text, str(spec_chain), interface=True)
    expect(verify_interface(spec_module) == [], "10k spec chain failed verify")
    latex_proc = subprocess.run(
        ["./lemma", "latex", str(spec_chain)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(latex_proc.returncode == 0, latex_proc.stderr)
    fmt_proc = subprocess.run(
        ["./lemma", "fmt", str(spec_chain)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(fmt_proc.returncode == 0, fmt_proc.stderr)
    unclosed = tmp / "parse_unclosed_16k.lm"
    unclosed.write_text("module parse_unclosed_16k\n\n" + "fn a(\n" * 16000, encoding="utf-8")
    commands = [["./lemma", "parse", str(unclosed)]]
    lemma0 = ROOT / "stage0/target/release/lemma0"
    if lemma0.is_file():
        commands.append([str(lemma0), "parse", str(unclosed)])
    for command in commands:
        started = time.monotonic()
        proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        elapsed = time.monotonic() - started
        expect(proc.returncode == 1, proc.stdout)
        expect(elapsed < 1, f"{command[0]} unclosed prescan took {elapsed:.2f}s")


def test_parse_notation_diagnostics() -> None:
    cases = [
        (
            "tests/fixtures/notation_unknown.lmi",
            "5:1: error: notation symbol ↯ is not in the LaTeX allowlist",
        ),
        (
            "tests/fixtures/notation_arity.lmi",
            "5:17: error: notation ⊕ needs a target with 0, 1, or 2 parameters, found 3",
        ),
    ]
    for path, text in cases:
        proc = subprocess.run(
            ["./lemma", "parse", path],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(proc.returncode == 1, proc.stdout)
        expect(text in proc.stderr, proc.stderr)


def test_notation_errors() -> None:
    cases = [
        (
            "tests/fixtures/notation_scope.lmi",
            "unknown function missing",
        ),
        (
            "tests/fixtures/notation_arity.lmi",
            "needs a target with 0, 1, or 2 parameters, found 3",
        ),
        (
            "tests/fixtures/notation_special.lmi",
            "is not in the LaTeX allowlist",
        ),
        (
            "tests/fixtures/notation_unknown.lmi",
            "is not in the LaTeX allowlist",
        ),
        (
            "tests/fixtures/notation_emoji.lmi",
            "is not in the LaTeX allowlist",
        ),
        (
            "tests/fixtures/notation_merged.lmi",
            "is not in the LaTeX allowlist",
        ),
    ]
    for path, text in cases:
        proc = subprocess.run(
            ["./lemma", "latex", path],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(proc.returncode == 1, proc.stdout)
        expect(text in proc.stderr, proc.stderr)
        expect(re.search(r":\d+:\d+: error:", proc.stderr) is not None, proc.stderr)


def test_exists_nat_are_two_tokens() -> None:
    expect(
        _content_tokens("∃ℕ") == [("exists", "∃"), ("Nat", "ℕ")],
        str(_content_tokens("∃ℕ")),
    )
    expect(_content_tokens("xℕ") == [("ident", "xℕ")], str(_content_tokens("xℕ")))


def test_unicode_runtime_name(tmp: Path) -> None:
    output = tmp / "unicode_name"
    proc = compile_source("tests/fixtures/unicode_name.lm", output)
    expect(proc.returncode == 0, proc.stderr)
    ran = run_binary(output)
    expect(ran.returncode == 0, ran.stderr)
    expect(ran.stdout == "8\n", repr(ran.stdout))


def test_fmt_unicode(tmp: Path) -> None:
    source = (ROOT / "tests/fixtures/fmt_ascii.lmi").read_text(encoding="utf-8")
    dest = tmp / "fmt_ascii.lmi"
    dest.write_text(source, encoding="utf-8")
    before = parse(source, "fmt_ascii.lmi", interface=True)
    proc = subprocess.run(
        ["./lemma", "fmt", str(dest)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr)
    once = dest.read_text(encoding="utf-8")
    expect("∀" in once, once)
    expect("ℕ" in once, once)
    expect("forall" not in once, once)
    expect("->" not in once, once)
    after = parse(once, "fmt_ascii.lmi", interface=True)
    expect(module_key(before) == module_key(after), "fmt changed the parsed tree")
    proc = subprocess.run(
        ["./lemma", "fmt", str(dest)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr)
    twice = dest.read_text(encoding="utf-8")
    expect(twice == once, "fmt is not idempotent")
    expect(format_source(once) == once, "format_source is not idempotent")
    escaped = "axiom t: \\forall n: \\mathbb{N}. n \\le n\n"
    formatted = format_source(escaped)
    expect(formatted == "axiom t: ∀ n: ℕ. n ≤ n\n", formatted)
    expect(format_source(formatted) == formatted, format_source(formatted))
    kept = 'print("forall ->") # forall\n'
    expect(format_source(kept) == kept, format_source(kept))


def test_fmt_crlf(tmp: Path) -> None:
    source = (ROOT / "tests/fixtures/fmt_crlf.lm").read_bytes()
    expect(b"\r\n" in source, "fmt_crlf fixture must use CRLF")
    expect(b"\n" not in source.replace(b"\r\n", b""), "fmt_crlf fixture mixed endings")
    dest = tmp / "fmt_crlf.lm"
    dest.write_bytes(source)
    proc = subprocess.run(
        ["./lemma", "fmt", str(dest)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr)
    formatted = dest.read_bytes()
    expect(b"\r\n" in formatted, repr(formatted))
    expect(b"\n" not in formatted.replace(b"\r\n", b""), repr(formatted))
    expect(formatted == source.replace(b"->", "→".encode("utf-8")), repr(formatted))


def test_symbol_allowlist() -> None:
    commands = list(SYMBOL_LATEX.values())
    expect(len(commands) == len(set(commands)), "LaTeX commands are not unique")
    inverse = {command: symbol for symbol, command in SYMBOL_LATEX.items()}
    expect(len(inverse) == len(SYMBOL_LATEX), "LaTeX commands are not reversible")
    for symbol, command in SYMBOL_LATEX.items():
        expect(len(symbol) == 1, symbol)
        expect(inverse[command] == symbol, command)
        expect(command.startswith("\\"), command)


def test_rust_symbol_latex_matches_python() -> None:
    rust_pairs = _rust_symbol_latex_pairs()
    python_pairs = list(SYMBOL_LATEX.items())
    expect(rust_pairs == python_pairs, f"Rust SYMBOL_LATEX {rust_pairs} != Python {python_pairs}")
    expect(len(rust_pairs) == 21, f"expected 21 notation pairs, found {len(rust_pairs)}")


def _rust_symbol_latex_pairs() -> list[tuple[str, str]]:
    text = (ROOT / "stage0/src/symbols.rs").read_text(encoding="utf-8")
    start = text.find("pub const SYMBOL_LATEX")
    expect(start >= 0, "stage0/src/symbols.rs is missing SYMBOL_LATEX")
    end = text.find("];", start)
    expect(end > start, "SYMBOL_LATEX table is not closed")
    body = text[start:end]
    pairs: list[tuple[str, str]] = []
    for match in re.finditer(r'\("([^"]+)",\s*"((?:\\.|[^"\\])*)"\)', body):
        symbol = match.group(1)
        command = match.group(2).replace("\\\\", "\\")
        pairs.append((symbol, command))
    expect(pairs, "SYMBOL_LATEX table has no pairs")
    return pairs


def test_han_name_compiles(tmp: Path) -> None:
    output = tmp / "han_name"
    proc = compile_source("tests/fixtures/han_name.lm", output)
    expect(proc.returncode == 0, proc.stderr)
    ran = run_binary(output)
    expect(ran.returncode == 0, ran.stderr)
    expect(ran.stdout == "3\n", repr(ran.stdout))
    latex = subprocess.run(
        ["./lemma", "latex", "tests/fixtures/latex_cjk.lmi"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(latex.returncode == 1, latex.stdout)
    expect("U+6F22" in latex.stderr, latex.stderr)
    expect(re.search(r":\d+:\d+: error:", latex.stderr) is not None, latex.stderr)


def test_unicode_latex_samples(tmp: Path) -> None:
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            raise Fail("node is required to render lemma latex output")
        return
    katex = ROOT / "tests/node_modules/katex"
    if not katex.exists():
        if os.environ.get("CI"):
            raise Fail("katex is required to render lemma latex output")
        return
    script = ROOT / "tests/render_katex.mjs"
    samples = [
        ("latin", "é"),
        ("greek", "α"),
        ("cjk", "漢字"),
        ("emoji", "😀"),
        ("mark", "e\u0301"),
    ]
    for label, sample in samples:
        ident_ok = sample[0].isalpha() or sample[0] == "_"
        if ident_ok and all(char == "_" or char.isalnum() for char in sample):
            path = tmp / f"ident_{label}.lmi"
            path.write_text(
                f"module ident_{label}\n\nfn {sample}(n: i32) -> i32\n\n"
                f"axiom same: {sample}(1) == 1\n",
                encoding="utf-8",
            )
            _assert_latex_or_error(node, script, path)
        path = tmp / f"string_{label}.lmi"
        path.write_text(
            f"module string_{label}\n\nfn tag(s: string) -> bool\n\n"
            f'axiom same: tag("{sample}")\n',
            encoding="utf-8",
        )
        _assert_latex_or_error(node, script, path)


def _assert_latex_or_error(node: str, script: Path, path: Path) -> None:
    proc = subprocess.run(
        ["./lemma", "latex", str(path), "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        expect(re.search(r":\d+:\d+: error:", proc.stderr) is not None, proc.stderr)
        expect("U+" in proc.stderr, proc.stderr)
        return
    _render_text(node, script, proc.stdout)


def test_katex_examples() -> None:
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            raise Fail("node is required to render lemma latex output")
        return
    katex = ROOT / "tests/node_modules/katex"
    if not katex.exists():
        if os.environ.get("CI"):
            raise Fail("katex is required to render lemma latex output")
        return
    script = ROOT / "tests/render_katex.mjs"
    paths = sorted((ROOT / "examples").glob("*.lmi"))
    expect(paths, "no example interface files")
    for path in paths:
        _render_latex(node, script, path)
    fixtures = sorted((ROOT / "tests/fixtures").glob("*.lmi"))
    rendered_fixtures = 0
    for path in fixtures:
        proc = subprocess.run(
            ["./lemma", "latex", str(path), "--json"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            continue
        _render_text(node, script, proc.stdout)
        rendered_fixtures += 1
    expect(rendered_fixtures > 0, "no LaTeX fixture rendered")
    for name in ("latex_escape", "latex_dollar", "latex_greek", "notation_ops", "notation_atom"):
        proc = subprocess.run(
            ["./lemma", "latex", f"tests/fixtures/{name}.lmi", "--json"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(proc.returncode == 0, proc.stderr)
        _render_text(node, script, proc.stdout)
    with tempfile.TemporaryDirectory(prefix="lemma-latex-") as directory:
        dest = Path(directory) / "roundtrip.lmi"
        for name in ("roundtrip_unicode", "roundtrip_ascii", "roundtrip_escape"):
            source = (ROOT / "tests/fixtures" / f"{name}.lmi").read_text(encoding="utf-8")
            dest.write_text(
                source.replace(f"module {name}", "module roundtrip"),
                encoding="utf-8",
            )
            _render_latex(node, script, dest)
    star = subprocess.run(
        [node, str(script)],
        cwd=ROOT,
        input='["\\\\mathop{\\\\star} \\\\mathit{n}"]\n',
        capture_output=True,
        text=True,
    )
    expect(star.returncode == 0, star.stderr or star.stdout)
    dollar = subprocess.run(
        [node, str(script)],
        cwd=ROOT,
        input='["\\\\mathit{f}(\\\\text{\\\\$})"]\n',
        capture_output=True,
        text=True,
    )
    expect(dollar.returncode == 0, dollar.stderr or dollar.stdout)
    table = subprocess.run(
        [node, str(ROOT / "tests/check_latex_chars.mjs")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(table.returncode == 0, table.stderr or table.stdout)
    reference = (ROOT / "docs/REFERENCE.md").read_text(encoding="utf-8")
    for path in paths:
        proc = subprocess.run(
            ["./lemma", "latex", str(path)],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(proc.returncode == 0, proc.stderr)
        expect(
            proc.stdout in reference,
            f"docs/REFERENCE.md is missing latex output for {path}",
        )


def _render_latex(node: str, script: Path, path: Path) -> None:
    proc = subprocess.run(
        ["./lemma", "latex", str(path), "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr)
    _render_text(node, script, proc.stdout)


def _render_text(node: str, script: Path, text: str) -> None:
    rendered = subprocess.run(
        [node, str(script)],
        cwd=ROOT,
        input=text,
        capture_output=True,
        text=True,
    )
    expect(rendered.returncode == 0, rendered.stderr or rendered.stdout)


def _accepted_latex(path: Path) -> str | None:
    proc = subprocess.run(
        ["./lemma", "latex", str(path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout


# Interface files lemma latex cannot print. latex_cjk.lmi is excluded because
# the name 漢字 cannot be rendered. The other files are refused before printing.
TEX_ROUNDTRIP_EXCLUSIONS = (
    "tests/fixtures/latex_cjk.lmi",
    "tests/fixtures/lex_latex.lmi",
    "tests/fixtures/notation_arity.lmi",
    "tests/fixtures/notation_emoji.lmi",
    "tests/fixtures/notation_form.lmi",
    "tests/fixtures/notation_merged.lmi",
    "tests/fixtures/notation_scope.lmi",
    "tests/fixtures/notation_special.lmi",
    "tests/fixtures/notation_unknown.lmi",
    "tests/fixtures/parse_depth_257.lmi",
    "tests/fixtures/parse_fold_depth_257.lmi",
    "tests/fixtures/parse_infix.lmi",
    "tests/fixtures/parse_ops.lmi",
    "tests/fixtures/parse_struct_depth_255.lmi",
    "tests/fixtures/parse_struct_depth_256.lmi",
    "tests/fixtures/parse_struct_depth_257.lmi",
    "tests/fixtures/parse_unary_depth_257.lmi",
)


def test_tex_roundtrip(tmp: Path) -> None:
    accepted = 0
    paths = sorted((ROOT / "examples").glob("*.lmi")) + sorted(
        (ROOT / "tests/fixtures").glob("*.lmi")
    )
    expect(paths, "no interface files")
    seen_exclusions: list[str] = []
    for path in paths:
        relative = str(path.relative_to(ROOT))
        source_path = path
        text = path.read_text(encoding="utf-8")
        if path.name.startswith("roundtrip_"):
            source_path = tmp / "roundtrip.lmi"
            text = text.replace(f"module {path.stem}", "module roundtrip")
            source_path.write_text(text, encoding="utf-8")
        latex = _accepted_latex(source_path)
        if relative in TEX_ROUNDTRIP_EXCLUSIONS:
            expect(latex is None, f"{relative} was expected to stay unprinted")
            seen_exclusions.append(relative)
            continue
        expect(latex is not None, f"{relative} could not be printed")
        tex_path = tmp / f"{source_path.stem}.tex"
        tex_path.write_text(latex, encoding="utf-8")
        loaded = subprocess.run(
            ["./lemma", "load", str(tex_path)],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(loaded.returncode == 0, f"{relative}\n{loaded.stderr}")
        imported = parse_tex(tex_path.read_text(encoding="utf-8"), str(tex_path))
        original = parse(text, str(source_path), interface=True)
        expect(
            equal_span_free(imported, original),
            f"{path} round trip changed the tree",
        )
        accepted += 1
    expect(tuple(seen_exclusions) == TEX_ROUNDTRIP_EXCLUSIONS, str(seen_exclusions))
    expect(accepted > 0, "no interface accepted by lemma latex")
    forms = (ROOT / "tests/tex/forms.tex").read_text(encoding="utf-8")
    imported = parse_tex(forms, "tests/tex/forms.tex")
    native = parse(
        "module forms\n\nfn f(x: i32) -> i32\n\n"
        "invariant pos: ∀ x: i32. (f(x) ≥ 0) ⇒ true ∨ false\n",
        "forms.lmi",
        interface=True,
    )
    expect(equal_span_free(imported, native), str(span_free(imported)))
    expect(verify_interface(imported) == [], str(verify_interface(imported)))
    loaded = subprocess.run(
        ["./lemma", "load", "tests/tex/forms.tex"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(loaded.returncode == 0, loaded.stderr)
    dollar = (ROOT / "tests/tex/latex_dollar.tex").read_text(encoding="utf-8")
    imported_dollar = parse_tex(dollar, "tests/tex/latex_dollar.tex")
    native_dollar = parse(
        (ROOT / "tests/fixtures/latex_dollar.lmi").read_text(encoding="utf-8"),
        "latex_dollar.lmi",
        interface=True,
    )
    expect(
        equal_span_free(imported_dollar, native_dollar),
        str(span_free(imported_dollar)),
    )
    shifted = parse(
        (ROOT / "tests/fixtures/latex_dollar.lmi").read_text(encoding="utf-8"),
        "other/latex_dollar.lmi",
        interface=True,
    )
    expect(
        equal_span_free(native_dollar, shifted),
        "span-free comparison still depends on path or spans",
    )
    loaded = subprocess.run(
        ["./lemma", "load", "tests/tex/latex_dollar.tex"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(loaded.returncode == 0, loaded.stderr)
    commented = parse_tex(
        (ROOT / "tests/tex/commented_axiom.tex").read_text(encoding="utf-8"),
        "tests/tex/commented_axiom.tex",
    )
    expect([spec.name for spec in commented.specs] == ["kept"], str(commented.specs))
    loaded = subprocess.run(
        ["./lemma", "load", "tests/tex/commented_axiom.tex"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(loaded.returncode == 0, loaded.stderr)
    percent = parse_tex(
        (ROOT / "tests/tex/percent_text.tex").read_text(encoding="utf-8"),
        "tests/tex/percent_text.tex",
    )
    native_percent = parse(
        'module percent_text\n\nfn tag(s: string) -> bool\n\naxiom tagged: tag("100%")\n',
        "percent_text.lmi",
        interface=True,
    )
    expect(equal_span_free(percent, native_percent), str(span_free(percent)))
    loaded = subprocess.run(
        ["./lemma", "load", "tests/tex/percent_text.tex"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(loaded.returncode == 0, loaded.stderr)
    prose = parse_tex(
        (ROOT / "tests/tex/prose_math.tex").read_text(encoding="utf-8"),
        "tests/tex/prose_math.tex",
    )
    expect([spec.name for spec in prose.specs] == ["kept"], str(prose.specs))
    loaded = subprocess.run(
        ["./lemma", "load", "tests/tex/prose_math.tex"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(loaded.returncode == 0, loaded.stderr)
    spaced = parse_tex(
        (ROOT / "tests/tex/spaced_call.tex").read_text(encoding="utf-8"),
        "tests/tex/spaced_call.tex",
    )
    native_spaced = parse(
        "module spaced_call\n\nfn f(n: i32) -> i32\n\n"
        "axiom same: forall n: i32. f(n) == f(n)\n",
        "spaced_call.lmi",
        interface=True,
    )
    expect(equal_span_free(spaced, native_spaced), str(span_free(spaced)))
    loaded = subprocess.run(
        ["./lemma", "load", "tests/tex/spaced_call.tex"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(loaded.returncode == 0, loaded.stderr)
    display_backslash = parse_tex(
        (ROOT / "tests/tex/display_text_backslash.tex").read_text(encoding="utf-8"),
        "tests/tex/display_text_backslash.tex",
    )
    native_backslash = parse(
        'module display_text_backslash\n\nfn tag(s: string) -> bool\n\n'
        'axiom raw: tag("end \\\\] here")\n',
        "display_text_backslash.lmi",
        interface=True,
    )
    expect(
        equal_span_free(display_backslash, native_backslash),
        str(span_free(display_backslash)),
    )
    loaded = subprocess.run(
        ["./lemma", "load", "tests/tex/display_text_backslash.tex"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(loaded.returncode == 0, loaded.stderr)
    for relative in (
        "tests/tex/comment_outside.tex",
        "tests/tex/comment_math.tex",
        "tests/tex/comment_decl.tex",
        "tests/tex/percent_literal.tex",
    ):
        loaded = subprocess.run(
            ["./lemma", "load", relative],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(loaded.returncode == 0, f"{relative}\n{loaded.stderr}")
    commented_math = parse_tex(
        (ROOT / "tests/tex/comment_math.tex").read_text(encoding="utf-8"),
        "tests/tex/comment_math.tex",
    )
    native_one = parse(
        "module comment_math\n\naxiom kept: 1 == 1\n",
        "comment_math.lmi",
        interface=True,
    )
    expect(equal_span_free(commented_math, native_one), str(span_free(commented_math)))
    hidden = parse_tex(
        (ROOT / "tests/tex/comment_decl.tex").read_text(encoding="utf-8"),
        "tests/tex/comment_decl.tex",
    )
    expect([spec.name for spec in hidden.specs] == ["kept"], str(hidden.specs))
    commented_text = parse_tex(
        (ROOT / "tests/tex/text_comment.tex").read_text(encoding="utf-8"),
        "tests/tex/text_comment.tex",
    )
    native_joined = parse(
        'module text_comment\n\nfn tag(s: string) -> bool\n\n'
        'axiom joined: tag("helloworld")\n',
        "text_comment.lmi",
        interface=True,
    )
    expect(equal_span_free(commented_text, native_joined), str(span_free(commented_text)))
    loaded = subprocess.run(
        ["./lemma", "load", "tests/tex/text_comment.tex"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(loaded.returncode == 0, loaded.stderr)


def test_tex_errors() -> None:
    cases = [
        ("tests/tex/unsupported.tex", "unsupported macro \\operatorname", None),
        ("tests/tex/def.tex", "unsupported macro \\def", None),
        ("tests/tex/newcommand.tex", "unsupported macro \\newcommand", None),
        ("tests/tex/unbalanced.tex", "unbalanced delimiter", None),
        ("tests/tex/unknown_env.tex", "unknown environment proof", None),
        ("tests/tex/juxtaposition.tex", "ambiguous juxtaposition", None),
        ("tests/tex/nested_slice.tex", "expected ']', found '['", None),
        ("tests/tex/bad_label.tex", "invalid name a{b", "5:1"),
        ("tests/tex/unicode_digit.tex", "unexpected character '²'", None),
        ("tests/tex/digit_super.tex", "unexpected character '²'", None),
        ("tests/tex/digit_arabic.tex", "unexpected character '١'", None),
        ("tests/tex/empty_label.tex", "invalid name", "5:1"),
        ("tests/tex/label_brace.tex", "invalid name a{b", "5:1"),
        ("tests/tex/label_dollar.tex", "invalid name a$b", "5:1"),
        ("tests/tex/label_percent.tex", "unterminated \\label", None),
        ("tests/tex/comment_text.tex", "unbalanced math delimiter", None),
        ("tests/tex/display_text_bracket.tex", "unsupported macro \\]", None),
        ("tests/tex/slice_depth_255.tex", "expected ']', found '['", None),
        ("tests/tex/slice_depth_256.tex", "expected ']', found '['", None),
        ("tests/tex/slice_depth_257.tex", "program is nested too deeply", None),
        ("tests/tex/prose_dollar_before.tex", "unbalanced math delimiter", None),
        ("tests/tex/prose_dollar_after.tex", "unbalanced math delimiter", None),
        ("tests/tex/prose_wrap_inline.tex", "unbalanced math delimiter", None),
        ("tests/tex/prose_wrap_display.tex", "unbalanced math delimiter", None),
        ("tests/tex/prose_text_unclosed.tex", "unbalanced math delimiter", None),
    ]
    for path, text, where in cases:
        proc = subprocess.run(
            ["./lemma", "load", path],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(proc.returncode == 1, proc.stdout)
        expect(text in proc.stderr, proc.stderr)
        expect(re.search(rf"{re.escape(path)}:\d+:\d+: error:", proc.stderr) is not None, proc.stderr)
        if where is not None:
            expect(f"{path}:{where}: error:" in proc.stderr, proc.stderr)


def _tex_module(name: str, body: str) -> str:
    return (
        "\\begin{definition}\n"
        f"$\\mathrm{{module}}\\;\\mathtt{{{name}}}$\n"
        "\\end{definition}\n"
        "\\begin{axiom}\n"
        "\\label{a}\n"
        f"${body}$\n"
        "\\end{axiom}\n"
    )


def test_tex_limits(tmp: Path) -> None:
    def load_tex(name: str, body: str) -> subprocess.CompletedProcess[str]:
        path = tmp / f"{name}.tex"
        path.write_text(_tex_module(name, body), encoding="utf-8")
        return subprocess.run(
            ["./lemma", "load", str(path)],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    native_depth = subprocess.run(
        ["./lemma", "parse", "tests/fixtures/parse_depth_257.lmi"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(native_depth.returncode == 1, native_depth.stdout)
    expect("program is nested too deeply" in native_depth.stderr, native_depth.stderr)
    for depth, code in ((255, 0), (256, 0), (257, 1)):
        relative = f"tests/tex/tex_depth_{depth}.tex"
        path = ROOT / relative
        proc = subprocess.run(
            ["./lemma", "load", relative],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(proc.returncode == code, proc.stderr)
        if code == 0:
            imported = parse_tex(path.read_text(encoding="utf-8"), relative)
            native = parse(
                f"module tex_depth_{depth}\n\naxiom a: "
                + "(" * depth
                + "1"
                + ")" * depth
                + " == 1\n",
                f"tex_depth_{depth}.lmi",
                interface=True,
            )
            expect(
                equal_span_free(imported, native),
                f"tex_depth_{depth} changed the tree",
            )
        else:
            expect("program is nested too deeply" in proc.stderr, proc.stderr)
            expect(
                "program is nested too deeply" in native_depth.stderr,
                native_depth.stderr,
            )
            expect(
                re.search(rf"{re.escape(relative)}:\d+:\d+: error:", proc.stderr)
                is not None,
                proc.stderr,
            )
        unary = load_tex(f"texunary{depth}", "-" * depth + "1 = 0")
        expect(unary.returncode == code, unary.stderr)
        if code == 1:
            expect("program is nested too deeply" in unary.stderr, unary.stderr)
    max_int = load_tex("texintmax", "2147483647 = 2147483647")
    expect(max_int.returncode == 0, max_int.stderr)
    overflow = load_tex("textitoverflow", "2147483648 = 0")
    expect(overflow.returncode == 1, overflow.stdout)
    expect("integer does not fit in i32" in overflow.stderr, overflow.stderr)
    expect(re.search(r":\d+:\d+: error:", overflow.stderr) is not None, overflow.stderr)
    min_ok = load_tex("textitmin", "-2147483648 = 0")
    expect(min_ok.returncode == 0, min_ok.stderr)
    min_space = load_tex("textitminspace", "- 2147483648 = 0")
    expect(min_space.returncode == 0, min_space.stderr)
    min_paren = load_tex("textitminparen", "-(2147483648) = 0")
    expect(min_paren.returncode == 1, min_paren.stdout)
    expect("integer does not fit in i32" in min_paren.stderr, min_paren.stderr)
    huge = load_tex("textit5000", ("1" * 5000) + " = 0")
    expect(huge.returncode == 1, huge.stdout)
    expect("integer does not fit in i32" in huge.stderr, huge.stderr)


def test_tex_chain_10k(tmp: Path) -> None:
    relative = "tests/tex/chain_10k.tex"
    chain_path = ROOT / relative
    loaded = subprocess.run(
        ["./lemma", "load", relative],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(loaded.returncode == 0, loaded.stderr)
    expect("RecursionError" not in loaded.stderr, loaded.stderr)
    try:
        imported = parse_tex(chain_path.read_text(encoding="utf-8"), relative)
    except RecursionError as err:
        raise Fail(f"10k importer chain raised RecursionError: {err}") from err
    native_source = (
        "module chain_10k\n\naxiom total: " + " + ".join(["1"] * 10000) + " == 10000\n"
    )
    native = parse(native_source, "chain_10k.lmi", interface=True)
    expect(equal_span_free(imported, native), "10k importer chain changed the tree")
    native_path = tmp / "chain_10k.lmi"
    native_path.write_text(native_source, encoding="utf-8")
    dumped = subprocess.run(
        ["./lemma", "parse", str(native_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(dumped.returncode == 0, dumped.stderr)
    expect(dumped.stdout.count("binary +") == 9999, "10k native dump is incomplete")
    started = time.perf_counter()
    timed = subprocess.run(
        ["./lemma", "load", relative],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    elapsed = time.perf_counter() - started
    expect(timed.returncode == 0, timed.stderr)
    expect(elapsed < 1, f"10k importer chain took {elapsed:.3f}s")


def test_tex_review_cases(tmp: Path) -> None:
    def load_text(name: str, text: str) -> subprocess.CompletedProcess[str]:
        path = tmp / f"{name}.tex"
        path.write_text(text, encoding="utf-8")
        return subprocess.run(
            ["./lemma", "load", str(path)],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    empty = load_text(
        "emptylabel",
        _tex_module("emptylabel", "1 = 1").replace("\\label{a}", "\\label{}"),
    )
    expect(empty.returncode == 1, empty.stdout)
    expect("invalid name" in empty.stderr, empty.stderr)
    expect(":5:1: error:" in empty.stderr, empty.stderr)
    dollar = load_text(
        "dollarlabel",
        _tex_module("dollarlabel", "1 = 1").replace("\\label{a}", "\\label{a$b}"),
    )
    expect(dollar.returncode == 1, dollar.stdout)
    expect("invalid name a$b" in dollar.stderr, dollar.stderr)
    expect(":5:1: error:" in dollar.stderr, dollar.stderr)
    percent_label = load_text(
        "percentlabel",
        _tex_module("percentlabel", "1 = 1").replace("\\label{a}", "\\label{a\\%b}"),
    )
    expect(percent_label.returncode == 1, percent_label.stdout)
    expect("invalid name a%b" in percent_label.stderr, percent_label.stderr)
    expect(":5:1: error:" in percent_label.stderr, percent_label.stderr)
    arabic = load_text("arabicdigit", _tex_module("arabicdigit", "١ = 1"))
    expect(arabic.returncode == 1, arabic.stdout)
    expect("unexpected character '١'" in arabic.stderr, arabic.stderr)
    raw_percent = load_text(
        "rawpercent",
        "\\begin{definition}\n"
        "$\\mathrm{module}\\;\\mathtt{rawpercent}$\n"
        "\\end{definition}\n"
        "\\begin{definition}\n"
        "\\label{tag}\n"
        "$\\mathit{tag}(\\mathit{s}: \\mathtt{string}) \\to \\mathtt{bool}$\n"
        "\\end{definition}\n"
        "\\begin{axiom}\n"
        "\\label{tagged}\n"
        "$\\mathit{tag}(\\text{100%})$\n"
        "\\end{axiom}\n",
    )
    expect(raw_percent.returncode == 1, raw_percent.stdout)
    expect(re.search(r":\d+:\d+: error:", raw_percent.stderr) is not None, raw_percent.stderr)
    nested = load_text(
        "deepslice",
        "\\begin{definition}\n"
        "$\\mathrm{module}\\;\\mathtt{deepslice}$\n"
        "\\end{definition}\n"
        "\\begin{definition}\n"
        "\\label{f}\n"
        "$\\mathit{f}(\\mathit{x}: "
        + "[" * 30000
        + "\\mathtt{i32}"
        + "]" * 30000
        + ") \\to \\mathtt{i32}$\n"
        "\\end{definition}\n",
    )
    expect(nested.returncode == 1, nested.stdout)
    expect("RecursionError" not in nested.stderr, nested.stderr)
    expect("program is nested too deeply" in nested.stderr, nested.stderr)
    expect(re.search(r":\d+:\d+: error:", nested.stderr) is not None, nested.stderr)


def test_verify_seam() -> None:
    hello = load_program("examples/hello.lm")
    expect(hello.program is not None, str(hello.diagnostics))
    expect(verify(hello.program) == [], "hello failed static checks")
    calc = load_program("examples/calc.lm")
    expect(calc.program is not None, str(calc.diagnostics))
    expect(verify(calc.program) == [], "calc failed static checks")
    bad = load_program("examples/bad.lm")
    expect(bad.program is not None, str(bad.diagnostics))
    diagnostics = verify(bad.program)
    expect(len(diagnostics) == 1, str(diagnostics))
    diagnostic = diagnostics[0]
    expect(diagnostic.path == "examples/bad.lm", diagnostic.path)
    expect(diagnostic.line == 4, str(diagnostic.line))
    expect(diagnostic.column == 18, str(diagnostic.column))
    expect(diagnostic.message == "expected i32, found bool", diagnostic.message)


def _bench_program(
    name: str,
    front_end_ms: float,
    runtime_ms: float,
    c_runtime_ms: float,
    scale: float = 1.0,
) -> dict[str, object]:
    return {
        "name": name,
        "front_end_ms": front_end_ms * scale,
        "check_ms": 10.0 * scale,
        "cc_ms": 10.0 * scale,
        "runtime_ms": runtime_ms * scale,
        "c_runtime_ms": c_runtime_ms * scale,
    }


def _bench_run_snapshot(
    programs: list[dict[str, object]],
    calibration_ms: float,
    o2_programs: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    o2 = programs if o2_programs is None else o2_programs
    return {
        "calibration_ms": calibration_ms,
        "programs": programs,
        "profiles": {
            "O0": {"programs": programs},
            "O2": {"programs": o2},
        },
    }


def _bench_ratio_baseline(
    programs: list[dict[str, object]],
    calibration_ms: float,
    o2_programs: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    def ratios(items: list[dict[str, object]]) -> list[dict[str, object]]:
        stored: list[dict[str, object]] = []
        for program in items:
            stored.append(
                {
                    "name": program["name"],
                    "lemma_over_c": float(program["runtime_ms"])
                    / float(program["c_runtime_ms"]),
                    "front_end_over_calibration": float(program["front_end_ms"])
                    / calibration_ms,
                }
            )
        return stored

    o2 = programs if o2_programs is None else o2_programs
    return {
        "profiles": {
            "O0": {"programs": ratios(programs)},
            "O2": {"programs": ratios(o2)},
        }
    }


def test_bench_uniform_slowdown_passes() -> None:
    config = bench_run.load_config()
    threshold = float(config["threshold"])
    programs = [
        _bench_program("hello", 1.0, 2.0, 1.5),
        _bench_program("mix_points", 1.2, 150.0, 120.0),
    ]
    o2_programs = [
        _bench_program("hello", 0.9, 1.8, 1.6),
        _bench_program("mix_points", 1.1, 80.0, 79.0),
    ]
    baseline = _bench_ratio_baseline(programs, 20.0, o2_programs)
    slowed = _bench_run_snapshot(
        [
            _bench_program("hello", 1.0, 2.0, 1.5, scale=1.5),
            _bench_program("mix_points", 1.2, 150.0, 120.0, scale=1.5),
        ],
        20.0 * 1.5,
        [
            _bench_program("hello", 0.9, 1.8, 1.6, scale=1.5),
            _bench_program("mix_points", 1.1, 80.0, 79.0, scale=1.5),
        ],
    )
    found = bench_run.profile_regressions(slowed, baseline, threshold, config)
    expect(found == [], str(found))
    expect(bench_run.flags_for("O0") == bench_run.C_FLAGS, "O0 flags changed")
    expect("-O2" in bench_run.flags_for("O2"), "O2 flags missing -O2")
    expect("-O2" not in bench_run.flags_for("O0"), "O0 flags include -O2")


def test_bench_lemma_to_c_ratio_rise_fails() -> None:
    config = bench_run.load_config()
    threshold = float(config["threshold"])
    programs = [_bench_program("mix_points", 1.0, 150.0, 120.0)]
    baseline = _bench_ratio_baseline(programs, 20.0)
    grown = _bench_run_snapshot(
        [_bench_program("mix_points", 1.0, 150.0 * 1.15, 120.0)],
        20.0,
    )
    found = bench_run.profile_regressions(grown, baseline, threshold, config)
    expect(found != [], "15% rise in the Lemma-to-C ratio passed")
    expect(
        any(item.startswith("mix_points.lemma_over_c:") for item in found),
        str(found),
    )
    o2_grown = _bench_run_snapshot(
        programs,
        20.0,
        [_bench_program("mix_points", 1.0, 150.0 * 1.15, 120.0)],
    )
    o2_found = bench_run.profile_regressions(o2_grown, baseline, threshold, config)
    expect(
        any(item.startswith("O2.mix_points.lemma_over_c:") for item in o2_found),
        str(o2_found),
    )


def test_bench_front_end_ratio_rise_fails() -> None:
    config = bench_run.load_config()
    threshold = float(config["threshold"])
    programs = [_bench_program("hello", 1.0, 2.0, 1.5)]
    baseline = _bench_ratio_baseline(programs, 20.0)
    grown = _bench_run_snapshot(
        [_bench_program("hello", 1.0 * 1.15, 2.0, 1.5)],
        20.0,
    )
    found = bench_run.profile_regressions(grown, baseline, threshold, config)
    expect(found != [], "15% rise in the front-end ratio passed")
    expect(
        any(item.startswith("front_end_total_over_calibration:") for item in found),
        str(found),
    )
    o2_grown = _bench_run_snapshot(
        programs,
        20.0,
        [_bench_program("hello", 1.0 * 1.15, 2.0, 1.5)],
    )
    o2_found = bench_run.profile_regressions(o2_grown, baseline, threshold, config)
    expect(
        any(
            item.startswith("O2.front_end_total_over_calibration:")
            for item in o2_found
        ),
        str(o2_found),
    )


def test_bench_short_program_ratio_is_report_only() -> None:
    config = bench_run.load_config()
    threshold = float(config["threshold"])
    floor = float(config["ratio_min_c_runtime_ms"])
    expect(floor > 1.5, "short-program floor must exceed a sub-ms start-up run")
    programs = [_bench_program("hello", 1.0, 2.0, 1.5)]
    baseline = _bench_ratio_baseline(programs, 20.0, programs)
    grown = _bench_run_snapshot(
        [_bench_program("hello", 1.0, 2.0 * 1.3, 1.5)],
        20.0,
        [_bench_program("hello", 1.0, 2.0 * 1.3, 1.5)],
    )
    found = bench_run.profile_regressions(grown, baseline, threshold, config)
    expect(found == [], str(found))


def test_bench_one_front_end_rise_within_total_passes() -> None:
    config = bench_run.load_config()
    threshold = float(config["threshold"])
    programs = [
        _bench_program("hello", 0.3, 150.0, 120.0),
        _bench_program("shapes", 2.5, 150.0, 120.0),
        _bench_program("calc", 1.4, 150.0, 120.0),
    ]
    baseline = _bench_ratio_baseline(programs, 20.0, programs)
    noisy = [
        _bench_program("hello", 0.3 * 1.3, 150.0, 120.0),
        _bench_program("shapes", 2.5, 150.0, 120.0),
        _bench_program("calc", 1.4, 150.0, 120.0),
    ]
    found = bench_run.profile_regressions(
        _bench_run_snapshot(noisy, 20.0, noisy), baseline, threshold, config
    )
    expect(found == [], str(found))

def test_mix_points_o2_keeps_checksum(tmp: Path) -> None:
    compiler = shutil.which("cc") or shutil.which("gcc")
    expect(compiler is not None, "C compiler not found")
    loaded = load_program("bench/corpus/mix_points.lm")
    expect(loaded.program is not None, str(loaded.diagnostics))
    expect(verify(loaded.program) == [], "mix_points failed static checks")
    work = tmp / "mix_points_o2"
    work.mkdir()
    generated = work / "mix_points.generated.c"
    generated.write_text(emit_c(loaded.program), encoding="utf-8")
    lemma_bin = work / "mix_points.lemma"
    hand_bin = work / "mix_points.hand"
    flags = bench_run.flags_for("O2")
    for source, output in (
        (generated, lemma_bin),
        (ROOT / "bench" / "corpus" / "mix_points.c", hand_bin),
    ):
        proc = subprocess.run(
            [compiler, *flags, "-o", str(output), str(source)],
            capture_output=True,
            text=True,
        )
        expect(proc.returncode == 0, proc.stderr)
    lemma_out = subprocess.run(
        [str(lemma_bin)], capture_output=True, text=True, check=True
    ).stdout
    hand_out = subprocess.run(
        [str(hand_bin)], capture_output=True, text=True, check=True
    ).stdout
    expect(lemma_out == "36294824\n", lemma_out)
    expect(hand_out == "36294824\n", hand_out)


def test_emit_c_keeps_generated_c(tmp: Path) -> None:
    default_bin = tmp / "hello_default"
    proc = compile_source("examples/hello.lm", default_bin)
    expect(proc.returncode == 0, proc.stderr)
    expect(not (tmp / "hello_default.c").exists(), "default build wrote a C file")
    leftover = list(tmp.glob("*.c"))
    expect(leftover == [], f"default build left C files: {leftover}")

    kept = tmp / "kept" / "hello.c"
    kept_bin = tmp / "hello_kept"
    proc = subprocess.run(
        [
            "./lemma",
            "build",
            "examples/hello.lm",
            "-o",
            str(kept_bin),
            "--emit-c",
            str(kept),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr)
    expect(kept.is_file(), "--emit-c did not write the C file")
    source = kept.read_text(encoding="utf-8")
    expect("#include <stdio.h>" in source, source[:80])
    expect("hello" in source, source)
    ran = run_binary(kept_bin)
    expect(ran.returncode == 0, ran.stderr)
    expect(ran.stdout == "hello\n", repr(ran.stdout))

    rebuilt = tmp / "hello_from_kept"
    compiler = shutil.which("cc") or shutil.which("gcc")
    expect(compiler is not None, "C compiler not found")
    rebuilt_proc = subprocess.run(
        [
            compiler,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-function",
            "-Wno-unused-variable",
            "-Wno-unused-parameter",
            "-o",
            str(rebuilt),
            str(kept),
        ],
        capture_output=True,
        text=True,
    )
    expect(rebuilt_proc.returncode == 0, rebuilt_proc.stderr)
    ran = run_binary(rebuilt)
    expect(ran.returncode == 0, ran.stderr)
    expect(ran.stdout == "hello\n", repr(ran.stdout))


HELLO_DEFAULT_C = """#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#if defined(LM_TRAP_EXIT) && LM_TRAP_EXIT
#include <unistd.h>
#endif

int main(void);

int main(void) {
    printf("%s\\n", "hello");
    return (int)(INT32_C(0));
}

"""


def test_default_emit_output_unchanged() -> None:
    loaded = load_program("examples/hello.lm")
    expect(loaded.program is not None, str(loaded.diagnostics))
    expect(verify(loaded.program) == [], "hello failed static checks")
    source = emit_c(loaded.program)
    expect(source == HELLO_DEFAULT_C, source)
    expect(emit_c(loaded.program, entry_name=None) == HELLO_DEFAULT_C, source)


def test_selfhost_lexer_matches_python_tokens() -> None:
    proc = subprocess.run(
        ["tests/diff_selfhost_tokens.sh"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr + proc.stdout)
    expect("dumps match" in proc.stdout, proc.stdout)


def test_default_emitter_matches_main_golden() -> None:
    for name in ("hello", "calc", "shapes", "range_sum", "mix_points", "arith"):
        loaded = load_program(f"bench/corpus/{name}.lm")
        expect(loaded.program is not None, str(loaded.diagnostics))
        expect(verify(loaded.program) == [], f"{name} failed static checks")
        source = emit_c(loaded.program)
        golden = (ROOT / "tests" / "golden" / "emit" / f"{name}.c").read_text(encoding="utf-8")
        expect(source == golden, f"{name} emitter output drifted from main")


def test_emit_custom_entry_links_dispatcher(tmp: Path) -> None:
    loaded = load_program("examples/hello.lm")
    expect(loaded.program is not None, str(loaded.diagnostics))
    expect(verify(loaded.program) == [], "hello failed static checks")
    source = emit_c(loaded.program, entry_name="lm_entry_main")
    expect("int main(void)" not in source, source)
    expect("static int lm_entry_main(void)" in source, source)
    linked = (
        source
        + "int main(void) {\n"
        + "    return lm_entry_main();\n"
        + "}\n"
    )
    expect(linked.count("int main(") == 1, linked)
    c_path = tmp / "hello_entry.c"
    binary = tmp / "hello_entry"
    c_path.write_text(linked, encoding="utf-8")
    compiler = shutil.which("cc") or shutil.which("gcc")
    expect(compiler is not None, "C compiler not found")
    proc = subprocess.run(
        [
            compiler,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-function",
            "-Wno-unused-variable",
            "-Wno-unused-parameter",
            "-o",
            str(binary),
            str(c_path),
        ],
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr)
    ran = run_binary(binary)
    expect(ran.returncode == 0, ran.stderr)
    expect(ran.stdout == "hello\n", repr(ran.stdout))


def _cc() -> str:
    compiler = shutil.which("cc") or shutil.which("gcc")
    expect(compiler is not None, "C compiler not found")
    return compiler


def _check_bin(binary: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["./lemma", "check-bin", str(binary)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def test_check_bin_wx(tmp: Path) -> None:
    obj = tmp / "wx.o"
    binary = tmp / "wx"
    assembled = subprocess.run(
        ["as", "-o", str(obj), str(ROOT / "tests/check_bin/wx.s")],
        capture_output=True,
        text=True,
    )
    expect(assembled.returncode == 0, assembled.stderr)
    linked = subprocess.run(
        ["ld", "-T", str(ROOT / "tests/check_bin/wx.ld"), "-o", str(binary), str(obj)],
        capture_output=True,
        text=True,
    )
    expect(linked.returncode == 0, linked.stderr)
    checked = _check_bin(binary)
    expect(checked.returncode != 0, checked.stdout + checked.stderr)
    expect(
        any(line.startswith("wx:") for line in checked.stdout.splitlines()),
        checked.stdout,
    )


def test_check_bin_import(tmp: Path) -> None:
    binary = tmp / "import"
    built = subprocess.run(
        [_cc(), "-o", str(binary), str(ROOT / "tests/check_bin/import.c")],
        capture_output=True,
        text=True,
    )
    expect(built.returncode == 0, built.stderr)
    checked = _check_bin(binary)
    expect(checked.returncode != 0, checked.stdout + checked.stderr)
    expect(
        any(line.startswith("import:") and "getenv" in line for line in checked.stdout.splitlines()),
        checked.stdout,
    )


def test_check_bin_syscall(tmp: Path) -> None:
    binary = tmp / "syscall"
    built = subprocess.run(
        [_cc(), "-o", str(binary), str(ROOT / "tests/check_bin/syscall.c")],
        capture_output=True,
        text=True,
    )
    expect(built.returncode == 0, built.stderr)
    checked = _check_bin(binary)
    expect(checked.returncode != 0, checked.stdout + checked.stderr)
    expect(
        any(line.startswith("syscall:") for line in checked.stdout.splitlines()),
        checked.stdout,
    )


def test_check_bin_bounds(tmp: Path) -> None:
    binary = tmp / "bounds"
    built = subprocess.run(
        [
            _cc(),
            "-O0",
            "-fno-inline",
            "-o",
            str(binary),
            str(ROOT / "tests/check_bin/bounds.c"),
        ],
        capture_output=True,
        text=True,
    )
    expect(built.returncode == 0, built.stderr)
    checked = _check_bin(binary)
    expect(checked.returncode != 0, checked.stdout + checked.stderr)
    expect(
        any(line.startswith("bounds:") for line in checked.stdout.splitlines()),
        checked.stdout,
    )


def test_check_bin_corpus_hello(tmp: Path) -> None:
    binary = tmp / "hello"
    proc = compile_source("bench/corpus/hello.lm", binary)
    expect(proc.returncode == 0, proc.stderr)
    checked = _check_bin(binary)
    expect(checked.returncode == 0, checked.stdout + checked.stderr)
    expect(checked.stdout == "", checked.stdout)


def test_hello_and_calc(tmp: Path) -> None:
    hello = tmp / "hello"
    proc = compile_source("examples/hello.lm", hello)
    expect(proc.returncode == 0, proc.stderr)
    expect(proc.stdout == "", proc.stdout)
    expect(proc.stderr == "", proc.stderr)
    ran = run_binary(hello)
    expect(ran.returncode == 0, ran.stderr)
    expect(ran.stdout == "hello\n", repr(ran.stdout))

    calc = tmp / "calc"
    proc = compile_source("examples/calc.lm", calc)
    expect(proc.returncode == 0, proc.stderr)
    ran = run_binary(calc)
    expect(ran.returncode == 0, ran.stderr)
    expect(ran.stdout == "42\n40\ntrue\n", repr(ran.stdout))

    init = tmp / "init"
    proc = compile_source("tests/fixtures/init.lm", init)
    expect(proc.returncode == 0, proc.stderr)
    ran = run_binary(init)
    expect(ran.stdout == "3\n", repr(ran.stdout))

    shapes = tmp / "shapes"
    proc = compile_source("examples/shapes.lm", shapes)
    expect(proc.returncode == 0, proc.stderr)
    ran = run_binary(shapes)
    expect(ran.returncode == 0, ran.stderr)
    expect(ran.stdout == "14\ntrue\ntrue\n", repr(ran.stdout))

    chain_dir = tmp / "chain_build"
    chain_dir.mkdir()
    terms = ["1", "1", "1"] + ["0"] * 9997
    chain_src = (
        "module chain_build\n\nfn main() -> i32\n    let x: i32 = "
        + " + ".join(terms)
        + "\n    return x\n"
    )
    chain_lm = chain_dir / "chain_build.lm"
    chain_lm.write_text(chain_src, encoding="utf-8")
    (chain_dir / "chain_build.lmi").write_text(
        "module chain_build\n\nfn main() -> i32\n",
        encoding="utf-8",
    )
    chain_bin = chain_dir / "chain_build"
    proc = compile_source(str(chain_lm), chain_bin)
    expect(proc.returncode == 0, proc.stderr)
    ran = run_binary(chain_bin)
    expect(ran.returncode == 3, f"10k chain exit {ran.returncode}")


def test_phase1_checks_and_bounds(tmp: Path) -> None:
    def write_case(name: str, source: str, iface: str | None = None) -> Path:
        case_dir = tmp / name
        case_dir.mkdir(parents=True, exist_ok=True)
        lm = case_dir / f"{name}.lm"
        lm.write_text(source, encoding="utf-8")
        if iface is not None:
            (case_dir / f"{name}.lmi").write_text(iface, encoding="utf-8")
        return lm

    # 1. Non-bool axiom body is rejected
    bad_spec = write_case(
        "bad_spec",
        "module bad_spec\n\nfn main() -> i32\n    return 0\n",
        "module bad_spec\n\nfn main() -> i32\naxiom bad: ∀ x: i32. x + 1\n",
    )
    proc = compile_source(str(bad_spec), tmp / "bad_spec_bin")
    expect(proc.returncode == 1, "non-bool axiom compiled")
    expect("expected bool, found i32" in proc.stderr, proc.stderr)

    # 2. Impure print inside invariant is rejected
    impure_spec = write_case(
        "impure_spec",
        "module impure_spec\n\nfn main() -> i32\n    return 0\n",
        "module impure_spec\n\nfn main() -> i32\ninvariant bad: print(1)\n",
    )
    proc = compile_source(str(impure_spec), tmp / "impure_spec_bin")
    expect(proc.returncode == 1, "impure invariant compiled")
    expect("print cannot be used in a specification" in proc.stderr, proc.stderr)

    # 3. while is rejected and points at the migration note
    while_uninit = write_case(
        "while_uninit",
        "module while_uninit\n\nfn main() -> i32\n    let x: i32\n    let i: i32 = 0\n    while i < 1\n        x = 5\n        i = 1\n    return x\n",
    )
    proc = compile_source(str(while_uninit), tmp / "while_uninit_bin")
    expect(proc.returncode == 1, "while compiled")
    expect("while is not allowed; see docs/WHILE.md" in proc.stderr, proc.stderr)

    # 4. Returning a slice from a function is rejected (prevents dangling pointers)
    ret_slice = write_case(
        "ret_slice",
        "module ret_slice\n\nfn make() -> []i32\n    return [1, 2]\n\nfn main() -> i32\n    return 0\n",
    )
    proc = compile_source(str(ret_slice), tmp / "ret_slice_bin")
    expect(proc.returncode == 1, "returning slice compiled")
    expect("cannot return a slice from a function" in proc.stderr, proc.stderr)

    # 5. Missing struct field is rejected
    bad_struct = write_case(
        "bad_struct",
        "module bad_struct\n\nstruct Pair\n    a: i32\n    b: i32\n\nfn main() -> i32\n    let p: Pair = Pair { a: 1 }\n    return p.a\n",
    )
    proc = compile_source(str(bad_struct), tmp / "bad_struct_bin")
    expect(proc.returncode == 1, "missing struct field compiled")
    expect("struct Pair is missing field b" in proc.stderr, proc.stderr)

    # 6. Struct mismatch with .lmi is rejected
    bad_lmi_struct = write_case(
        "bad_lmi_struct",
        "module bad_lmi_struct\n\nstruct S\n    a: i32\n\nfn main() -> i32\n    return 0\n",
        "module bad_lmi_struct\n\nstruct S\n    a: bool\n\nfn main() -> i32\n",
    )
    proc = compile_source(str(bad_lmi_struct), tmp / "bad_lmi_struct_bin")
    expect(proc.returncode == 1, "mismatched struct compiled")
    expect("struct S does not match bad_lmi_struct.lmi" in proc.stderr, proc.stderr)

    # 7. Runtime bounds check traps on out-of-bounds slice access
    oob = write_case(
        "oob",
        "module oob\n\nfn main() -> i32\n    let xs: []i32 = [10, 20]\n    let v: i32 = xs[5]\n    print(v)\n    return 0\n",
    )
    oob_bin = tmp / "oob_bin"
    proc = compile_trap_source(str(oob), oob_bin)
    expect(proc.returncode == 0, proc.stderr)
    ran = run_binary(oob_bin)
    expect(ran.returncode != 0, "out-of-bounds slice access did not trap")
    expect("out of bounds" in ran.stderr, ran.stderr)


def test_slice_string_python_and_lemma0_agree(tmp: Path) -> None:
    source = ROOT / "bench" / "corpus" / "slice_strings.lm"
    py_bin = tmp / "slice_strings_py"
    proc = compile_source(str(source), py_bin)
    expect(proc.returncode == 0, proc.stderr)
    py_ran = run_binary(py_bin)
    expect(py_ran.returncode == 0, py_ran.stderr)
    expect(py_ran.stdout == "alpha\nbeta\n2\n", repr(py_ran.stdout))

    lemma0 = ROOT / "stage0" / "target" / "release" / "lemma0"
    if not lemma0.is_file():
        if shutil.which("cargo") is None:
            expect(not os.environ.get("CI"), "cargo is required in CI to build lemma0")
            return
        built = subprocess.run(
            ["cargo", "build", "--release"],
            cwd=ROOT / "stage0",
            capture_output=True,
            text=True,
        )
        expect(built.returncode == 0, built.stderr)
    expect(lemma0.is_file(), "missing lemma0 binary")
    rs_bin = tmp / "slice_strings_rs"
    rs_build = subprocess.run(
        [str(lemma0), "build", str(source), "-o", str(rs_bin)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(rs_build.returncode == 0, rs_build.stderr)
    rs_ran = run_binary(rs_bin)
    expect(rs_ran.returncode == py_ran.returncode, rs_ran.stderr)
    expect(rs_ran.stdout == py_ran.stdout, repr(rs_ran.stdout))
    expect(rs_ran.stderr == py_ran.stderr, repr(rs_ran.stderr))


def test_arith_python_and_lemma0_agree(tmp: Path) -> None:
    source = ROOT / "bench" / "corpus" / "arith.lm"
    work = tmp / "arith_agree"
    work.mkdir()
    py_c = work / "arith.python.c"
    py_bin = work / "arith_py"
    proc = subprocess.run(
        ["./lemma", "build", str(source), "-o", str(py_bin), "--emit-c", str(py_c)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr)
    py_ran = run_binary(py_bin)
    expect(py_ran.returncode == 0, py_ran.stderr)
    expect(py_ran.stdout == "42\n40\n80\n-80\n", repr(py_ran.stdout))
    emitted = py_c.read_text(encoding="utf-8")
    calc_c = _emit_c_text(ROOT / "bench" / "corpus" / "calc.lm", work / "calc_helpers")
    expect("__builtin_add_overflow" in calc_c and "__builtin_sub_overflow" in calc_c, calc_c)
    shapes_c = _emit_c_text(ROOT / "bench" / "corpus" / "shapes.lm", work / "shapes_helpers")
    expect("__builtin_add_overflow" in shapes_c, shapes_c)

    lemma0 = ROOT / "stage0" / "target" / "release" / "lemma0"
    if not lemma0.is_file():
        if shutil.which("cargo") is None:
            expect(not os.environ.get("CI"), "cargo is required in CI to build lemma0")
            return
        built = subprocess.run(
            ["cargo", "build", "--release"],
            cwd=ROOT / "stage0",
            capture_output=True,
            text=True,
        )
        expect(built.returncode == 0, built.stderr)
    expect(lemma0.is_file(), "missing lemma0 binary")
    rs_c = work / "arith.rust.c"
    rs_bin = work / "arith_rs"
    rs_build = subprocess.run(
        [str(lemma0), "build", str(source), "-o", str(rs_bin), "--emit-c", str(rs_c)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(rs_build.returncode == 0, rs_build.stderr)
    expect(rs_c.read_text(encoding="utf-8") == emitted, "lemma0 C differed from Python")
    rs_ran = run_binary(rs_bin)
    expect(rs_ran.returncode == py_ran.returncode, rs_ran.stderr)
    expect(rs_ran.stdout == py_ran.stdout, repr(rs_ran.stdout))
    expect(rs_ran.stderr == py_ran.stderr, repr(rs_ran.stderr))


def _emit_c_text(source: Path, output: Path) -> str:
    c_path = output.with_suffix(".c")
    proc = subprocess.run(
        ["./lemma", "build", str(source), "-o", str(output), "--emit-c", str(c_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr)
    return c_path.read_text(encoding="utf-8")


def test_range_elision_and_kept_checks(tmp: Path) -> None:
    def emit(name: str, source: str) -> str:
        path = tmp / f"{name}.lm"
        path.write_text(source, encoding="utf-8")
        return _emit_c_text(path, tmp / name)

    bounded = emit(
        "bounded_step",
        "module bounded_step\n\nfn main() -> i32\n"
        "    return ∑ k ∈ 0..24, k + 1\n",
    )
    expect("v_k = (v_k + INT32_C(1));" in bounded, bounded)
    expect("(v_k + INT32_C(1))" in bounded, bounded)
    expect("lm_add_i32(v_k" not in bounded, bounded)

    unbounded = emit(
        "unbounded_add",
        "module unbounded_add\n\nfn bump(k: i32) -> i32\n    return k + 1\n\n"
        "fn main() -> i32\n    print(bump(3))\n    return 0\n",
    )
    expect("lm_add_i32(v_k, INT32_C(1))" in unbounded, unbounded)

    variable_limit = emit(
        "variable_limit",
        "module variable_limit\n\nfn total(n: i32) -> i32\n"
        "    return ∑ k ∈ 0..n, 1\n\nfn main() -> i32\n    print(total(4))\n    return 0\n",
    )
    expect("lm_add_i32(v_k, INT32_C(1))" in variable_limit, variable_limit)

    remainders = emit(
        "remainders",
        "module remainders\n\nfn mix(x: i32, y: i32) -> i32\n"
        "    return (x % 97) + (y % 89)\n\nfn main() -> i32\n"
        "    print(mix(10, 20))\n    return 0\n",
    )
    mix_body = remainders.split("lm_remainders_mix", 2)[2]
    expect("lm_add_i32" not in mix_body.split("int main", 1)[0], mix_body)
    expect("% lm_c_97" in mix_body and "% lm_c_89" in mix_body, mix_body)
    expect("lm_mod_i32" not in mix_body, mix_body)

    open_mod = emit(
        "open_mod",
        "module open_mod\n\nfn rem(x: i32, d: i32) -> i32\n"
        "    return x % d\n\nfn main() -> i32\n    print(rem(10, 3))\n    return 0\n",
    )
    expect("lm_mod_i32(v_x, v_d)" in open_mod, open_mod)

    open_add = emit(
        "open_add",
        "module open_add\n\nfn mix(x: i32, y: i32) -> i32\n"
        "    return (x % 97) + y\n\nfn main() -> i32\n"
        "    print(mix(10, 20))\n    return 0\n",
    )
    expect("lm_add_i32" in open_add.split("lm_open_u5f_add_mix", 1)[1], open_add)

    near_max = emit(
        "near_max",
        "module near_max\n\nfn main() -> i32\n"
        "    return ∑ k ∈ 2147483640..2147483647, k + 10\n",
    )
    expect("lm_add_i32(v_k, lm_c_10)" in near_max, near_max)

    literal_limit = emit(
        "literal_limit",
        "module literal_limit\n\nfn main() -> i32\n"
        "    let p: i32 = 3 % 1009\n    return ∑ k ∈ 0..24, p + k\n",
    )
    expect("lm_add_i32" not in literal_limit.split("for (; v_k", 1)[1].split("}", 1)[0], literal_limit)

    slice_step = emit(
        "slice_step",
        "module slice_step\n\nfn main() -> i32\n"
        "    let xs: []i32 = [1, 2]\n    return ∑ x ∈ xs, x\n",
    )
    expect("t_3 = (t_3 + INT32_C(1));" in slice_step, slice_step)
    expect("lm_add_i32(t_3" not in slice_step, slice_step)

    max_edge = emit(
        "max_edge",
        "module max_edge\n\nfn main() -> i32\n    print(2147483646 + 1)\n    return 0\n",
    )
    expect("(lm_c_2147483646 + INT32_C(1))" in max_edge, max_edge)
    expect("lm_add_i32(lm_c_2147483646" not in max_edge, max_edge)

    struct_field = emit(
        "struct_field",
        "module struct_field\n\nstruct Point\n    x: i32\n    y: i32\n\n"
        "fn main() -> i32\n    print(Point { x: 3, y: 4 }.x + 1)\n    return 0\n",
    )
    expect("lm_add_i32" not in struct_field.split("int main", 1)[1], struct_field)


def test_range_python_and_lemma0_agree(tmp: Path) -> None:
    source = tmp / "range_agree.lm"
    source.write_text(
        "module range_agree\n\n"
        "struct Point\n    x: i32\n    y: i32\n\n"
        "fn mix(i: i32) -> i32\n"
        "    let p: Point = Point { x: i % 1009, y: (i / 1009) % 1009 }\n"
        "    return ∑ k ∈ 0..24, ((p.x + k) % 97) + ((p.y + k) % 89)\n\n"
        "fn bump(k: i32) -> i32\n    return k + 1\n\n"
        "fn main() -> i32\n    print(mix(3) + bump(4))\n    return 0\n",
        encoding="utf-8",
    )
    work = tmp / "range_agree"
    work.mkdir()
    py_c = work / "range.python.c"
    py_bin = work / "range_py"
    proc = subprocess.run(
        ["./lemma", "build", str(source), "-o", str(py_bin), "--emit-c", str(py_c)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr)
    emitted = py_c.read_text(encoding="utf-8")
    expect("((v_p).f_x + v_k)" in emitted, emitted)
    expect("lm_add_i32(v_k, INT32_C(1))" in emitted, emitted)
    py_ran = run_binary(py_bin)
    expect(py_ran.returncode == 0, py_ran.stderr)

    lemma0 = ROOT / "stage0" / "target" / "release" / "lemma0"
    if not lemma0.is_file():
        if shutil.which("cargo") is None:
            expect(not os.environ.get("CI"), "cargo is required in CI to build lemma0")
            return
        built = subprocess.run(
            ["cargo", "build", "--release"],
            cwd=ROOT / "stage0",
            capture_output=True,
            text=True,
        )
        expect(built.returncode == 0, built.stderr)
    rs_c = work / "range.rust.c"
    rs_bin = work / "range_rs"
    rs_build = subprocess.run(
        [str(lemma0), "build", str(source), "-o", str(rs_bin), "--emit-c", str(rs_c)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(rs_build.returncode == 0, rs_build.stderr)
    expect(rs_c.read_text(encoding="utf-8") == emitted, "lemma0 C differed from Python")
    rs_ran = run_binary(rs_bin)
    expect(rs_ran.returncode == py_ran.returncode, rs_ran.stderr)
    expect(rs_ran.stdout == py_ran.stdout, repr(rs_ran.stdout))


def test_identical_comparison_folds(tmp: Path) -> None:
    cases = {
        "==": "true",
        "!=": "false",
        "<": "false",
        "<=": "true",
        ">": "false",
        ">=": "true",
        "<=>": "true",
    }
    names = {
        "==": "cmp_eq",
        "!=": "cmp_ne",
        "<": "cmp_lt",
        "<=": "cmp_le",
        ">": "cmp_gt",
        ">=": "cmp_ge",
        "<=>": "cmp_eqeq",
    }
    for op, folded in cases.items():
        name = names[op]
        path = tmp / f"{name}.lm"
        binding = "    let x: bool = true\n" if op == "<=>" else "    let x: i32 = 1\n"
        path.write_text(
            "module " + name + "\n\nfn main() -> i32\n"
            + binding
            + f"    if x {op} x\n"
            "        print(1)\n"
            "    else\n"
            "        print(0)\n"
            "    return 0\n",
            encoding="utf-8",
        )
        emitted = _emit_c_text(path, tmp / name)
        expect(f"if ({folded})" in emitted, emitted)
        expect("v_x > v_x" not in emitted and "v_x < v_x" not in emitted, emitted)
        expect("v_x == v_x" not in emitted, emitted)
        ran = run_binary(tmp / name)
        expect(ran.returncode == 0, ran.stderr)
        want = "1\n" if folded == "true" else "0\n"
        expect(ran.stdout == want, repr(ran.stdout))

    side = tmp / "cmp_side.lm"
    side.write_text(
        "module cmp_side\n\nfn bump(n: i32) -> i32\n    return n\n\n"
        "fn main() -> i32\n    if bump(1) > bump(1)\n        return 1\n    return 0\n",
        encoding="utf-8",
    )
    side_c = _emit_c_text(side, tmp / "cmp_side")
    expect(side_c.count("lm_cmp_u5f_side_bump") >= 2, side_c)
    ran = run_binary(tmp / "cmp_side")
    expect(ran.returncode == 0, ran.stderr)

    nested = tmp / "cmp_nested.lm"
    nested.write_text(
        "module cmp_nested\n\nfn main() -> i32\n"
        "    let b: bool = true\n"
        "    print(!b == !b)\n"
        "    print(-1 == -1)\n"
        "    return 0\n",
        encoding="utf-8",
    )
    nested_c = _emit_c_text(nested, tmp / "cmp_nested")
    expect("true" in nested_c, nested_c)
    nested_ran = run_binary(tmp / "cmp_nested")
    expect(nested_ran.returncode == 0, nested_ran.stderr)
    expect(nested_ran.stdout == "true\ntrue\n", repr(nested_ran.stdout))


def test_identical_comparison_python_and_lemma0_agree(tmp: Path) -> None:
    source = tmp / "self_cmp.lm"
    source.write_text(
        "module self_cmp\n\nfn main() -> i32\n    let x: i32 = 1\n"
        "    if x > x\n        return 1\n    return 0\n",
        encoding="utf-8",
    )
    py_c = tmp / "self_cmp.python.c"
    py_bin = tmp / "self_cmp_py"
    proc = subprocess.run(
        ["./lemma", "build", str(source), "-o", str(py_bin), "--emit-c", str(py_c)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr)
    emitted = py_c.read_text(encoding="utf-8")
    expect("false" in emitted and "v_x > v_x" not in emitted, emitted)
    lemma0 = ROOT / "stage0" / "target" / "release" / "lemma0"
    if not lemma0.is_file():
        if shutil.which("cargo") is None:
            expect(not os.environ.get("CI"), "cargo is required in CI to build lemma0")
            return
        built = subprocess.run(
            ["cargo", "build", "--release"],
            cwd=ROOT / "stage0",
            capture_output=True,
            text=True,
        )
        expect(built.returncode == 0, built.stderr)
    rs_c = tmp / "self_cmp.rust.c"
    rs_bin = tmp / "self_cmp_rs"
    rs_build = subprocess.run(
        [str(lemma0), "build", str(source), "-o", str(rs_bin), "--emit-c", str(rs_c)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(rs_build.returncode == 0, rs_build.stderr)
    expect(rs_c.read_text(encoding="utf-8") == emitted, "lemma0 C differed from Python")
    py_ran = run_binary(py_bin)
    rs_ran = run_binary(rs_bin)
    expect(py_ran.returncode == 0 and rs_ran.returncode == 0, py_ran.stderr + rs_ran.stderr)


def test_verify_rejects_shadowed_let(tmp: Path) -> None:
    source = tmp / "shadow.lm"
    source.write_text(
        "module shadow\n\nfn main() -> i32\n    let x: i32 = 1\n"
        "    if true\n        let x: i32 = 2\n        print(x)\n    return x\n",
        encoding="utf-8",
    )
    proc = compile_source(str(source), tmp / "shadow_bin")
    expect(proc.returncode == 1, proc.stderr)
    expect("x is already declared" in proc.stderr, proc.stderr)
    lemma0 = ROOT / "stage0" / "target" / "release" / "lemma0"
    if lemma0.is_file():
        rs = subprocess.run(
            [str(lemma0), "build", str(source), "-o", str(tmp / "shadow_rs")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(rs.returncode == 1, rs.stderr)
        expect("x is already declared" in rs.stderr, rs.stderr)


def test_assigned_names_covers_statement_kinds() -> None:
    kinds = {Let, Assign, Return, If, While, Forever, Escape, ExprStmt}
    expect(set(get_args(Stmt)) == kinds, repr(get_args(Stmt)))
    source = inspect.getsource(_assigned_names)
    for kind in kinds:
        expect(kind.__name__ in source, kind.__name__)
    rust = (ROOT / "stage0" / "src" / "emit.rs").read_text(encoding="utf-8")
    rust_ast = (ROOT / "stage0" / "src" / "ast.rs").read_text(encoding="utf-8")
    for variant in ("Let", "Assign", "Return", "If", "While", "Forever", "Escape", "Expr"):
        expect(f"Stmt::{variant}" in rust, variant)
        expect(f"    {variant} {{" in rust_ast or f"    {variant} {{" in rust_ast, variant)


def test_bad_example_is_refused(tmp: Path) -> None:
    bindir = tmp / "bin"
    bindir.mkdir()
    marker = tmp / "cc-called"
    script = "#!/bin/sh\ntouch " + shlex.quote(str(marker)) + "\nexit 1\n"
    for name in ("cc", "gcc"):
        path = bindir / name
        path.write_text(script, encoding="utf-8")
        path.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    output = tmp / "bad"
    proc = compile_source("examples/bad.lm", output, env)
    expect(proc.returncode == 1, proc.stderr)
    expect(
        "examples/bad.lm:4:18: error: expected i32, found bool" in proc.stderr,
        proc.stderr,
    )
    expect("let n: i32 = true" in proc.stderr, proc.stderr)
    expect(not output.exists(), "ill-typed program emitted a binary")
    expect(not marker.exists(), "ill-typed program invoked the C compiler")


def test_other_checks_refuse(tmp: Path) -> None:
    cases = [
        ("tests/fixtures/uninit.lm", "used before it is initialised"),
        ("tests/fixtures/half.lm", "used before it is initialised"),
        ("tests/fixtures/divzero.lm", "division by zero"),
        ("tests/fixtures/mismatch.lm", "does not match mismatch.lmi"),
        ("tests/fixtures/missing.lm", "does not define it"),
        ("tests/fixtures/peek.lm", "box.lmi does not declare hidden"),
        ("tests/fixtures/syntax.lm", "expected a declaration"),
        ("tests/fixtures/arity.lm", "expects 1 argument, found 2 arguments"),
        ("tests/fixtures/nolmi.lm", "needs an interface file"),
        ("tests/fixtures/loop.lm", "import cycle"),
        ("examples/math.lm", "program needs fn main() -> i32"),
    ]
    problems: list[str] = []
    for source, text in cases:
        output = tmp / Path(source).stem
        proc = compile_source(source, output)
        if proc.returncode == 0:
            problems.append(f"{source} compiled\n{proc.stderr}")
        elif text not in proc.stderr:
            problems.append(f"{source}\n{proc.stderr}")
        elif re.search(r":\d+:\d+: error:", proc.stderr) is None:
            problems.append(f"{source} missing file and line\n{proc.stderr}")
        elif output.exists():
            problems.append(f"{source} emitted a binary")
    expect(not problems, "\n\n".join(problems))


def _write_case(tmp: Path, name: str, source: str, iface: str | None = None) -> Path:
    case_dir = tmp / name
    case_dir.mkdir(parents=True, exist_ok=True)
    lm = case_dir / f"{name}.lm"
    lm.write_text(source, encoding="utf-8")
    if iface is not None:
        (case_dir / f"{name}.lmi").write_text(iface, encoding="utf-8")
    return lm


def _reject(tmp: Path, name: str, source: str, message: str) -> None:
    path = _write_case(tmp, name, source)
    proc = compile_source(str(path), tmp / f"{name}_bin")
    expect(proc.returncode == 1, f"{name} compiled")
    expect(message in proc.stderr, proc.stderr)
    expect(re.search(rf"{re.escape(path.name)}:\d+:\d+: error:", proc.stderr) is not None, proc.stderr)


def _trap(tmp: Path, name: str, source: str, message: str) -> None:
    path = _write_case(tmp, name, source)
    binary = tmp / f"{name}_bin"
    proc = compile_trap_source(str(path), binary)
    expect(proc.returncode == 0, proc.stderr)
    ran = run_binary(binary)
    expect(ran.returncode != 0, f"{name} did not trap")
    expect(message in ran.stderr, ran.stderr)


def test_issue13_happy(tmp: Path) -> None:
    fold = _write_case(
        tmp,
        "fold",
        "module fold\n\nfn main() -> i32\n    let s: i32 = ∑ i ∈ 0..4, i\n    let p: i32 = prod i in 1..4, i\n    let a: bool = forall i ∈ 0..3, i ≥ 0\n    let e: bool = exists i ∈ 0..3, i == 2\n    let hi: i32 = max i ∈ 1..4, i\n    let lo: i32 = min i ∈ 1..4, i\n    let found: ?i32 = first i ∈ 0..4, i == 2\n    let xs: []i32 = [1, 2, 3]\n    print(s)\n    print(p)\n    print(a)\n    print(e)\n    print(hi)\n    print(lo)\n    print(is_some(found))\n    print(get(found))\n    print(∑ x ∈ xs, x)\n    return 0\n",
    )
    out = tmp / "fold_bin"
    proc = compile_source(str(fold), out)
    expect(proc.returncode == 0, proc.stderr)
    ran = run_binary(out)
    expect(ran.stdout == "6\n6\ntrue\ntrue\n3\n1\ntrue\n2\n6\n", repr(ran.stdout))
    rec = _write_case(
        tmp,
        "rec",
        "module rec\n\nfn count(n: i32) -> i32\n    decreases n\n    if n <= 0\n        return 0\n    return 1 + count(n - 1)\n\nfn main() -> i32\n    print(count(3))\n    return 0\n",
    )
    rec_bin = tmp / "rec_bin"
    proc = compile_source(str(rec), rec_bin)
    expect(proc.returncode == 0, proc.stderr)
    expect(run_binary(rec_bin).stdout == "3\n", "measured recursion")
    noted = _write_case(
        tmp,
        "forall_full",
        "module forall_full\n\nfn note(i: i32) -> bool\n    print(i)\n    return i < 1\n\nfn main() -> i32\n    print(forall i ∈ 0..3, note(i))\n    return 0\n",
    )
    noted_bin = tmp / "forall_full_bin"
    proc = compile_source(str(noted), noted_bin)
    expect(proc.returncode == 0, proc.stderr)
    expect(run_binary(noted_bin).stdout == "0\n1\n2\nfalse\n", "forall full fold")
    declared = _write_case(
        tmp,
        "escape_ax",
        "module escape_ax\nescapes\n\nfn main() -> i32\n    escape \"library secret\"\n        return 1\n",
        "module escape_ax\n\nfn main() -> i32\n\naxiom escape_secret: \"library secret\"\n",
    )
    declared_bin = tmp / "escape_ax_bin"
    proc = compile_source(str(declared), declared_bin)
    expect(proc.returncode == 0, proc.stderr)
    expect(run_binary(declared_bin).returncode == 1, "declared escape body")
    listed_ax = subprocess.run(["./lemma", "escapes", str(declared)], cwd=ROOT, capture_output=True, text=True)
    expect(listed_ax.returncode == 0 and "escape library secret" in listed_ax.stdout, listed_ax.stdout)
    latex_ax = subprocess.run(["./lemma", "latex", str(declared.with_suffix(".lmi"))], cwd=ROOT, capture_output=True, text=True)
    expect(latex_ax.returncode == 0 and r"\mathrm{escape}" in latex_ax.stdout and "library secret" in latex_ax.stdout, latex_ax.stdout)
    allowed = _write_case(
        tmp,
        "escape_ok",
        "module escape_ok\nescapes\n\nfn main() -> i32\n    escape \"raw\"\n        return 1\n",
    )
    allowed_bin = tmp / "escape_ok_bin"
    proc = compile_source(str(allowed), allowed_bin)
    expect(proc.returncode == 0, proc.stderr)
    expect(run_binary(allowed_bin).returncode == 1, "escape body")
    listed = subprocess.run(["./lemma", "escapes", str(allowed)], cwd=ROOT, capture_output=True, text=True)
    expect(listed.returncode == 0 and "escape raw" in listed.stdout, listed.stdout)
    latex = subprocess.run(["./lemma", "latex", str(allowed)], cwd=ROOT, capture_output=True, text=True)
    expect(latex.returncode == 0 and r"\mathrm{escape}" in latex.stdout, latex.stdout)
    forever = _write_case(tmp, "forever_ok", "module forever_ok\n\nfn main() -> i32\n    forever\n        return 0\n")
    forever_bin = tmp / "forever_bin"
    proc = compile_source(str(forever), forever_bin)
    expect(proc.returncode == 0, proc.stderr)
    expect(run_binary(forever_bin).returncode == 0, "forever happy path")


def test_issue13_rejects(tmp: Path) -> None:
    _reject(tmp, "while_bad", "module while_bad\n\nfn main() -> i32\n    while true\n        return 0\n    return 0\n", "while is not allowed; see docs/WHILE.md")
    _reject(tmp, "nested_forever", "module nested_forever\n\nfn main() -> i32\n    forever\n        forever\n            return 0\n    return 0\n", "forever cannot be nested")
    _reject(tmp, "helper_forever", "module helper_forever\n\nfn spin() -> i32\n    forever\n        return 0\n\nfn main() -> i32\n    return spin()\n", "forever is only allowed in the program entry point")
    _reject(tmp, "escape_denied", "module escape_denied\n\nfn main() -> i32\n    escape \"raw\"\n        return 1\n", "escape is rejected unless the module declares escapes")
    path = _write_case(tmp, "escape_noreason", "module escape_noreason\nescapes\n\nfn main() -> i32\n    escape\n        return 1\n")
    proc = compile_source(str(path), tmp / "escape_noreason_bin")
    expect(proc.returncode == 1, "escape without a reason compiled")
    expect("escape needs a reason string" in proc.stderr, proc.stderr)
    expect("escape_noreason.lm:" in proc.stderr, proc.stderr)
    _reject(tmp, "escape_forever", "module escape_forever\nescapes\n\nfn main() -> i32\n    escape \"raw\"\n        forever\n            return 0\n    return 0\n", "escape cannot wrap forever")
    _reject(tmp, "escape_first", "module escape_first\nescapes\n\nfn main() -> i32\n    escape \"raw\"\n        let found: ?i32 = first i ∈ 0..1, true\n        return 0\n", "escape cannot wrap first")
    _reject(tmp, "missing_dec", "module missing_dec\n\nfn count(n: i32) -> i32\n    if n <= 0\n        return 0\n    return 1 + count(n - 1)\n\nfn main() -> i32\n    return count(1)\n", "needs a decreases measure")
    _reject(tmp, "escape_comment", "module escape_comment\nescapes\n\nfn main() -> i32\n    escape \"x */ return 42; /*\"\n        return 1\n", "escape reason cannot contain */")
    _reject(tmp, "bad_measure", "module bad_measure\n\nfn id(n: i32) -> i32\n    return n\n\nfn count(n: i32) -> i32\n    decreases id(n)\n    if n <= 0\n        return 0\n    return count(n - 1)\n\nfn main() -> i32\n    return count(1)\n", "decreases measure must be an integer expression")
    missing = _write_case(tmp, "escape_missing_ax", "module escape_missing_ax\nescapes\n\nfn main() -> i32\n    escape \"library secret\"\n        return 1\n", "module escape_missing_ax\n\nfn main() -> i32\n")
    proc = compile_source(str(missing), tmp / "escape_missing_ax_bin")
    expect(proc.returncode == 1, "missing escape axiom compiled")
    expect("escape needs a matching axiom in the interface" in proc.stderr, proc.stderr)
    expect("escape_missing_ax.lm:" in proc.stderr, proc.stderr)
    mismatch = _write_case(tmp, "escape_mismatch_ax", "module escape_mismatch_ax\nescapes\n\nfn main() -> i32\n    escape \"library secret\"\n        return 1\n", "module escape_mismatch_ax\n\nfn main() -> i32\n\naxiom escape_secret: \"other\"\n")
    proc = compile_source(str(mismatch), tmp / "escape_mismatch_ax_bin")
    expect(proc.returncode == 1, "mismatched escape axiom compiled")
    expect("escape needs a matching axiom in the interface" in proc.stderr, proc.stderr)
    listed = subprocess.run(["./lemma", "escapes", str(mismatch)], cwd=ROOT, capture_output=True, text=True)
    expect(listed.returncode == 1 and "escape needs a matching axiom in the interface" in listed.stderr, listed.stderr)
    lib = tmp / "lib_forever"
    lib.mkdir()
    (lib / "lib.lm").write_text("module lib\n\nfn spin() -> i32\n    forever\n        return 0\n", encoding="utf-8")
    (lib / "lib.lmi").write_text("module lib\n\nfn spin() -> i32\n", encoding="utf-8")
    entry = lib / "entry.lm"
    entry.write_text("module entry\n\nuse lib\n\nfn main() -> i32\n    return lib.spin()\n", encoding="utf-8")
    proc = compile_source(str(entry), tmp / "lib_forever_bin")
    expect(proc.returncode == 1, "library forever compiled")
    expect("forever is only allowed in the program entry point" in proc.stderr, proc.stderr)
    expect("lib.lm:" in proc.stderr, proc.stderr)


def _c_function_body(source: str, signature: str) -> str:
    start = source.find(signature)
    expect(start >= 0, f"missing {signature}")
    brace = source.find("{", start)
    expect(brace >= 0, f"missing body for {signature}")
    depth = 0
    for index, char in enumerate(source[brace:], start=brace):
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[brace : index + 1]
    raise Fail(f"unclosed body for {signature}")


def _undefined_symbols(obj: Path) -> set[str]:
    proc = subprocess.run(["nm", str(obj)], capture_output=True, text=True)
    expect(proc.returncode == 0, proc.stderr or proc.stdout)
    names: set[str] = set()
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-2] == "U":
            names.add(parts[-1].split("@", 1)[0])
    return names


def test_trap_exit_modes(tmp: Path) -> None:
    crash_c = tmp / "real_crash.c"
    crash_c.write_text(
        "#include <signal.h>\nint main(void) { raise(SIGKILL); return 0; }\n",
        encoding="utf-8",
    )
    crash_bin = tmp / "real_crash"
    compiler = shutil.which("cc") or shutil.which("gcc")
    expect(compiler is not None, "C compiler not found")
    built = subprocess.run(
        [compiler, "-std=c11", "-o", str(crash_bin), str(crash_c)],
        capture_output=True,
        text=True,
    )
    expect(built.returncode == 0, built.stderr)
    crashed = run_binary(crash_bin)
    expect(crashed.returncode == -9, f"real crash status {crashed.returncode}")

    source = tmp / "sum_overflow.lm"
    source.write_text(
        "module sum_overflow\n\nfn main() -> i32\n    return ∑ i ∈ 0..3, 2000000000\n",
        encoding="utf-8",
    )
    overflow_c = tmp / "sum_overflow.c"
    overflow_built = subprocess.run(
        ["./lemma", "build", str(source), "-o", str(tmp / "sum_overflow_emit"), "--emit-c", str(overflow_c)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(overflow_built.returncode == 0, overflow_built.stderr)
    overflow_text = overflow_c.read_text(encoding="utf-8")
    expect("abort();" in _c_function_body(overflow_text, "static void lm_trap("), overflow_text)

    slice_source = tmp / "slice_trap.lm"
    slice_source.write_text(
        "module slice_trap\n\nfn main() -> i32\n"
        "    let xs: []i32 = [10, 20]\n"
        "    let v: i32 = xs[0]\n"
        "    print(v)\n"
        "    return 0\n",
        encoding="utf-8",
    )
    slice_c = tmp / "slice_trap.c"
    slice_built = subprocess.run(
        ["./lemma", "build", str(slice_source), "-o", str(tmp / "slice_trap_emit"), "--emit-c", str(slice_c)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(slice_built.returncode == 0, slice_built.stderr)
    slice_text = slice_c.read_text(encoding="utf-8")
    slice_sig = next((line for line in slice_text.splitlines() if " lm_idx_" in line and line.endswith("{")), "")
    expect(slice_sig != "", slice_text)
    expect("abort();" in _c_function_body(slice_text, slice_sig), slice_text)

    preprocessed = subprocess.run(
        [compiler, "-E", "-DLM_TRAP_EXIT=1", str(overflow_c)],
        capture_output=True,
        text=True,
    )
    expect(preprocessed.returncode == 0, preprocessed.stderr)
    expect("_exit(134);" in preprocessed.stdout, preprocessed.stdout)

    default_obj = tmp / "sum_overflow_default.o"
    macro_obj = tmp / "sum_overflow_macro.o"
    default_compiled = subprocess.run(
        [compiler, "-std=c11", "-c", "-o", str(default_obj), str(overflow_c)],
        capture_output=True,
        text=True,
    )
    expect(default_compiled.returncode == 0, default_compiled.stderr)
    macro_compiled = subprocess.run(
        [compiler, "-std=c11", "-DLM_TRAP_EXIT=1", "-c", "-o", str(macro_obj), str(overflow_c)],
        capture_output=True,
        text=True,
    )
    expect(macro_compiled.returncode == 0, macro_compiled.stderr)
    default_undef = _undefined_symbols(default_obj)
    macro_undef = _undefined_symbols(macro_obj)
    expect("abort" in default_undef, str(sorted(default_undef)))
    expect("abort" not in macro_undef, str(sorted(macro_undef)))
    expect("_exit" in macro_undef, str(sorted(macro_undef)))

    quiet_bin = tmp / "sum_overflow_quiet"
    quiet_built = compile_trap_source(str(source), quiet_bin)
    expect(quiet_built.returncode == 0, quiet_built.stderr)
    quiet_ran = run_binary(quiet_bin)
    expect(quiet_ran.returncode == 134, f"LM_TRAP_EXIT status {quiet_ran.returncode}")
    expect("panic: integer overflow" in quiet_ran.stderr, quiet_ran.stderr)


def test_issue13_traps(tmp: Path) -> None:
    _trap(tmp, "sum_overflow", "module sum_overflow\n\nfn main() -> i32\n    return ∑ i ∈ 0..3, 2000000000\n", "integer overflow")
    _trap(tmp, "prod_overflow", "module prod_overflow\n\nfn main() -> i32\n    return ∏ i ∈ 0..3, 2000000000\n", "integer overflow")
    _trap(tmp, "add_overflow", "module add_overflow\n\nfn main() -> i32\n    return 2147483647 + 1\n", "integer overflow")
    _trap(tmp, "sub_overflow", "module sub_overflow\n\nfn main() -> i32\n    return -2147483647 - 1 - 1\n", "integer overflow")
    _trap(tmp, "mul_overflow", "module mul_overflow\n\nfn main() -> i32\n    return 2147483647 * 2\n", "integer overflow")
    _trap(tmp, "neg_overflow", "module neg_overflow\n\nfn main() -> i32\n    let n: i32 = -2147483647 - 1\n    return -n\n", "integer overflow")
    _trap(tmp, "get_none", "module get_none\n\nfn main() -> i32\n    let x: ?i32 = none\n    return get(x)\n", "get of none")
    _trap(tmp, "neg_measure", "module neg_measure\n\nfn count(n: i32) -> i32\n    decreases n\n    return 0\n\nfn main() -> i32\n    return count(0 - 1)\n", "decreases measure is negative")
    _trap(tmp, "flat_measure", "module flat_measure\n\nfn count(n: i32) -> i32\n    decreases n\n    if n <= 0\n        return 0\n    return count(n)\n\nfn main() -> i32\n    return count(1)\n", "decreases measure did not fall")
    _trap(tmp, "cycle_flat", "module cycle_flat\n\nfn a(n: i32) -> i32\n    decreases n\n    return b(n)\n\nfn b(n: i32) -> i32\n    decreases n\n    return a(n)\n\nfn main() -> i32\n    return a(1)\n", "decreases measure did not fall")
    _trap(tmp, "cycle_up", "module cycle_up\n\nfn a(n: i32) -> i32\n    decreases n\n    if n > 2\n        return n\n    return b(n + 1)\n\nfn b(n: i32) -> i32\n    decreases n\n    if n > 2\n        return n\n    return a(n)\n\nfn main() -> i32\n    return a(1)\n", "decreases measure did not fall")


def test_issue13_roundtrip(tmp: Path) -> None:
    cases = (
        ("sum", "(∑ i ∈ 0..2, i) == 1", "(sum i in 0..2, i) == 1", "(\\sum i \\in 0..2, i) == 1", "\\sum"),
        ("prod", "(∏ i ∈ 1..3, i) == 2", "(prod i in 1..3, i) == 2", "(\\prod i \\in 1..3, i) == 2", "\\prod"),
        ("forall", "∀ i ∈ 0..2, i ≥ 0", "forall i in 0..2, i ≥ 0", "\\forall i \\in 0..2, i ≥ 0", "\\forall"),
        ("exists", "∃ i ∈ 0..2, i == 1", "exists i in 0..2, i == 1", "\\exists i \\in 0..2, i == 1", "\\exists"),
        ("max", "(max i ∈ 1..3, i) == 2", "(max i in 1..3, i) == 2", "(\\max i \\in 1..3, i) == 2", "\\max"),
        ("min", "(min i ∈ 1..3, i) == 1", "(min i in 1..3, i) == 1", "(\\min i \\in 1..3, i) == 1", "\\min"),
        ("first", "is_some(first i ∈ 0..2, i == 1)", "is_some(first i in 0..2, i == 1)", "is_some(first i \\in 0..2, i == 1)", "\\mathrm{first}"),
    )
    for name, uni, ascii_src, latex_src, printed in cases:
        for label, body in (("uni", uni), ("ascii", ascii_src), ("tex", latex_src)):
            path = tmp / f"{name}_{label}.lmi"
            path.write_text(f"module {name}_{label}\n\naxiom a: {body}\n", encoding="utf-8")
            formatted = subprocess.run(["./lemma", "fmt", str(path)], cwd=ROOT, capture_output=True, text=True)
            expect(formatted.returncode == 0, formatted.stderr)
            text = path.read_text(encoding="utf-8")
            module = parse(text, str(path), interface=True)
            expect(verify_interface(module) == [], f"{name} {label}: {verify_interface(module)}")
            latex = subprocess.run(["./lemma", "latex", str(path)], cwd=ROOT, capture_output=True, text=True)
            expect(latex.returncode == 0, latex.stderr)
            expect(printed in latex.stdout, latex.stdout)
            tex = tmp / f"{name}_{label}.tex"
            tex.write_text(latex.stdout, encoding="utf-8")
            loaded = subprocess.run(["./lemma", "load", str(tex)], cwd=ROOT, capture_output=True, text=True)
            expect(loaded.returncode == 0, loaded.stderr)
            imported = parse_tex(tex.read_text(encoding="utf-8"), str(tex))
            original = parse(text, str(path), interface=True)
            expect(equal_span_free(imported, original), f"{name} {label} round trip")


def test_issue13_fold_chain(tmp: Path) -> None:
    case = tmp / "fold_chain"
    case.mkdir()
    source = "module fold_chain\n\nfn main() -> i32\n    print(∑ i ∈ 0..1, " + " + ".join(["1"] * 10000) + ")\n    return 0\n"
    path = case / "fold_chain.lm"
    path.write_text(source, encoding="utf-8")
    parsed = subprocess.run(["./lemma", "parse", str(path)], cwd=ROOT, capture_output=True, text=True)
    expect(parsed.returncode == 0, parsed.stderr)
    expect("RecursionError" not in parsed.stderr, parsed.stderr)
    lemma0 = ROOT / "stage0/target/release/lemma0"
    if lemma0.is_file():
        rust = subprocess.run([str(lemma0), "parse", str(path)], cwd=ROOT, capture_output=True, text=True)
        expect(rust.returncode == 0, rust.stderr)
    binary = case / "fold_chain"
    proc = compile_source(str(path), binary)
    expect(proc.returncode == 0, proc.stderr)
    expect("RecursionError" not in proc.stderr, proc.stderr)
    ran = run_binary(binary)
    expect(ran.returncode == 0, ran.stderr)
    expect(ran.stdout == "10000\n", repr(ran.stdout))


def test_issue13_option_not_nested(tmp: Path) -> None:
    proc = subprocess.run(["./lemma", "parse", "tests/fixtures/parse_option_nested.lm"], cwd=ROOT, capture_output=True, text=True)
    expect(proc.returncode == 1, "nested option parsed")
    expect("expected a name, found '?'" in proc.stderr, proc.stderr)
    expect("parse_option_nested.lm:" in proc.stderr, proc.stderr)


def test_issue13_parse_errors(tmp: Path) -> None:
    cases = (
        ("tests/fixtures/parse_fold_no_in.lm", "expected 'in', found integer 0"),
        ("tests/fixtures/parse_fold_no_comma.lm", "expected ',', found name i"),
        ("tests/fixtures/parse_first_no_in.lm", "expected 'in', found integer 0"),
        ("tests/fixtures/parse_first_no_comma.lm", "expected ',', found 'true'"),
        ("tests/fixtures/parse_escape_no_reason.lm", "escape needs a reason string"),
        ("tests/fixtures/parse_escape_bad_reason.lm", "escape reason cannot contain */"),
        ("tests/fixtures/parse_forever_no_body.lm", "expected an indented block, found 'return'"),
        ("tests/fixtures/parse_option_nested.lm", "expected a name, found '?'"),
        ("tests/fixtures/parse_option_slice.lm", "option of a slice is not allowed"),
        ("tests/fixtures/parse_decreases_missing.lm", "expected an expression, found newline"),
        ("tests/fixtures/parse_fold_depth_257.lmi", "program is nested too deeply"),
        ("tests/fixtures/parse_first_depth_257.lm", "program is nested too deeply"),
    )
    for path, message in cases:
        proc = subprocess.run(["./lemma", "parse", path], cwd=ROOT, capture_output=True, text=True)
        expect(proc.returncode == 1, f"{path} parsed")
        expect(message in proc.stderr, proc.stderr)
        expect(re.search(rf"{re.escape(Path(path).name)}:\d+:\d+: error:", proc.stderr) is not None, proc.stderr)


def _write_contract(tmp: Path, name: str, spec: str, facts: str) -> tuple[Path, Path]:
    spec_path = tmp / f"{name}.lmi"
    facts_path = tmp / f"{name}.facts.json"
    spec_path.write_text(spec, encoding="utf-8")
    facts_path.write_text(facts, encoding="utf-8")
    return spec_path, facts_path


def _run_contract(spec: Path, facts: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["./lemma", "check-contract", str(spec), "--facts", str(facts)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


LINES_FACTS = """{
  "domains": {"Fn": ["main", "helper"]},
  "facts": {
    "lines": [
      {"args": ["main"], "value": 3},
      {"args": ["helper"], "value": 1}
    ]
  }
}
"""

CONN_FACTS = """{
  "domains": {"Fn": ["main", "helper"]},
  "facts": {
    "ready": [
      {"args": ["main"], "value": true},
      {"args": ["helper"], "value": false}
    ],
    "lines": [
      {"args": ["main"], "value": 3},
      {"args": ["helper"], "value": 1}
    ]
  }
}
"""

BASE_FACTS = """{
  "domains": {"Fn": ["main", "helper"]},
  "facts": {
    "ready": [
      {"args": ["main"], "value": true},
      {"args": ["helper"], "value": false}
    ],
    "lines": [
      {"args": ["main"], "value": 3},
      {"args": ["helper"], "value": 1}
    ],
    "calls": [
      {"args": ["main", "main"], "value": false},
      {"args": ["main", "helper"], "value": true},
      {"args": ["helper", "main"], "value": false},
      {"args": ["helper", "helper"], "value": false}
    ]
  }
}
"""


def test_check_contract_connectives(tmp: Path) -> None:
    cases = (
        ("and_ok", "exists f: Fn. ready(f) && lines(f) >= 3", True),
        ("and_bad", "forall f: Fn. ready(f) && lines(f) >= 1", False),
        ("or_ok", "forall f: Fn. ready(f) || lines(f) >= 1", True),
        ("or_bad", "forall f: Fn. ready(f) || lines(f) > 3", False),
        ("not_ok", "exists f: Fn. !ready(f)", True),
        ("not_bad", "forall f: Fn. !ready(f)", False),
        ("imp_ok", "forall f: Fn. ready(f) => lines(f) >= 3", True),
        ("imp_bad", "forall f: Fn. lines(f) >= 1 => ready(f)", False),
        ("iff_ok", "forall f: Fn. ready(f) <=> lines(f) >= 3", True),
        ("iff_bad", "forall f: Fn. ready(f) <=> lines(f) >= 1", False),
    )
    for name, formula, holds in cases:
        spec = (
            f"module {name}\n\n"
            "domain Fn\n\n"
            "fn ready(f: Fn) -> Bool\n"
            "fn lines(f: Fn) -> Nat\n\n"
            f"invariant {name}: {formula}\n"
        )
        spec_path, facts_path = _write_contract(tmp, name, spec, CONN_FACTS)
        proc = _run_contract(spec_path, facts_path)
        if holds:
            expect(proc.returncode == 0, f"{name} failed: {proc.stdout}{proc.stderr}")
            expect(proc.stdout.strip() == "holds over facts", proc.stdout)
            expect("proven" not in proc.stdout.lower(), proc.stdout)
        else:
            expect(proc.returncode == 1, f"{name} held: {proc.stdout}{proc.stderr}")
            expect(name in proc.stdout, proc.stdout)


def test_check_contract_quantifiers(tmp: Path) -> None:
    spec_ok = """module quant_ok

domain Fn

fn ready(f: Fn) -> Bool
fn lines(f: Fn) -> Nat
fn calls(a: Fn, b: Fn) -> Bool

invariant all_sized: forall f: Fn. lines(f) >= 1
invariant some_ready: exists f: Fn. ready(f)
invariant nested: forall f: Fn. exists g: Fn. calls(f, g) || f == g
"""
    spec_path, facts_path = _write_contract(tmp, "quant_ok", spec_ok, BASE_FACTS)
    proc = _run_contract(spec_path, facts_path)
    expect(proc.returncode == 0, proc.stdout + proc.stderr)
    expect(proc.stdout.strip() == "holds over facts", proc.stdout)

    spec_bad = """module quant_bad

domain Fn

fn ready(f: Fn) -> Bool
fn lines(f: Fn) -> Nat
fn calls(a: Fn, b: Fn) -> Bool

invariant all_ready: forall f: Fn. ready(f)
invariant all_call: exists f: Fn. calls(f, f)
invariant nested_bad: forall f: Fn. exists g: Fn. calls(f, g) && ready(g)
"""
    spec_path, facts_path = _write_contract(tmp, "quant_bad", spec_bad, BASE_FACTS)
    proc = _run_contract(spec_path, facts_path)
    expect(proc.returncode == 1, proc.stdout + proc.stderr)
    expect("all_ready: f=helper" in proc.stdout, proc.stdout)
    expect("all_call: no witness exists in the domain" in proc.stdout, proc.stdout)
    expect("nested_bad:" in proc.stdout, proc.stdout)


def test_check_contract_missing_fact(tmp: Path) -> None:
    spec = """module missing

domain Fn

fn lines(f: Fn) -> Nat

invariant sized: forall f: Fn. lines(f) >= 0
"""
    facts = """{
  "domains": {"Fn": ["main", "helper"]},
  "facts": {}
}
"""
    spec_path, facts_path = _write_contract(tmp, "missing", spec, facts)
    proc = _run_contract(spec_path, facts_path)
    expect(proc.returncode == 2, proc.stdout + proc.stderr)
    expect("missing fact lines" in proc.stderr, proc.stderr)
    expect("holds over facts" not in proc.stdout, proc.stdout)


def test_check_contract_out_of_domain(tmp: Path) -> None:
    spec = """module outside

domain Fn

fn lines(f: Fn) -> Nat

invariant sized: forall f: Fn. lines(f) >= 0
"""
    facts = """{
  "domains": {"Fn": ["main"]},
  "facts": {
    "lines": [
      {"args": ["main"], "value": 1},
      {"args": ["ghost"], "value": 2}
    ]
  }
}
"""
    spec_path, facts_path = _write_contract(tmp, "outside", spec, facts)
    proc = _run_contract(spec_path, facts_path)
    expect(proc.returncode == 2, proc.stdout + proc.stderr)
    expect("outside domain Fn" in proc.stderr, proc.stderr)


def test_check_contract_witness(tmp: Path) -> None:
    spec = """module witness

domain Fn

fn lines(f: Fn) -> Nat

invariant big: forall f: Fn. lines(f) >= 3
"""
    spec_path, facts_path = _write_contract(tmp, "witness", spec, LINES_FACTS)
    proc = _run_contract(spec_path, facts_path)
    expect(proc.returncode == 1, proc.stdout + proc.stderr)
    expect(proc.stdout.strip() == "big: f=helper", proc.stdout)


def test_check_contract_negative_nat(tmp: Path) -> None:
    spec = """module negative

domain Fn

fn lines(f: Fn) -> Nat

invariant sized: forall f: Fn. lines(f) >= 0
"""
    facts = """{
  "domains": {"Fn": ["main"]},
  "facts": {
    "lines": [
      {"args": ["main"], "value": -3}
    ]
  }
}
"""
    spec_path, facts_path = _write_contract(tmp, "negative", spec, facts)
    proc = _run_contract(spec_path, facts_path)
    expect(proc.returncode == 2, proc.stdout + proc.stderr)
    expect("Nat value -3 is negative" in proc.stderr, proc.stderr)
    expect("holds over facts" not in proc.stdout, proc.stdout)


def test_check_contract_empty_domain(tmp: Path) -> None:
    spec = """module empty_fn

domain Fn

fn lines(f: Fn) -> Nat

invariant sized: forall f: Fn. lines(f) >= 0
"""
    facts = """{
  "domains": {"Fn": []},
  "facts": {
    "lines": []
  }
}
"""
    spec_path, facts_path = _write_contract(tmp, "empty_fn", spec, facts)
    proc = _run_contract(spec_path, facts_path)
    expect(proc.returncode == 2, proc.stdout + proc.stderr)
    expect("domain Fn is empty" in proc.stderr, proc.stderr)
    expect("holds over facts" not in proc.stdout, proc.stdout)


def test_check_contract_empty_domain_allowed(tmp: Path) -> None:
    spec_all = """module empty_ok

domain Fn may_be_empty

fn lines(f: Fn) -> Nat

invariant sized: forall f: Fn. lines(f) >= 0
"""
    spec_some = """module empty_exists

domain Fn may_be_empty

fn lines(f: Fn) -> Nat

invariant some_line: exists f: Fn. lines(f) >= 0
"""
    facts = """{
  "domains": {"Fn": []},
  "facts": {
    "lines": []
  }
}
"""
    spec_path, facts_path = _write_contract(tmp, "empty_ok", spec_all, facts)
    proc = _run_contract(spec_path, facts_path)
    expect(proc.returncode == 0, proc.stdout + proc.stderr)
    expect(proc.stdout.strip() == "holds over facts", proc.stdout)

    spec_path, facts_path = _write_contract(tmp, "empty_exists", spec_some, facts)
    proc = _run_contract(spec_path, facts_path)
    expect(proc.returncode == 1, proc.stdout + proc.stderr)
    expect("some_line: no witness exists in the domain" in proc.stdout, proc.stdout)


def test_domain_may_be_empty_roundtrip(tmp: Path) -> None:
    source = (
        "module empty_roundtrip\n\n"
        "domain Fn may_be_empty\n\n"
        "fn lines(f: Fn) -> Nat\n\n"
        "invariant sized: forall f: Fn. lines(f) >= 0\n"
    )
    dest = tmp / "empty_roundtrip.lmi"
    dest.write_text(source, encoding="utf-8")
    before = parse(source, "empty_roundtrip.lmi", interface=True)
    expect(before.domains is not None and before.domains[0].may_be_empty, "marker missing")
    proc = subprocess.run(
        ["./lemma", "fmt", str(dest)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stderr)
    once = dest.read_text(encoding="utf-8")
    expect("domain Fn may_be_empty" in once, once)
    after = parse(once, "empty_roundtrip.lmi", interface=True)
    expect(module_key(before) == module_key(after), "fmt changed the parsed tree")
    dump = subprocess.run(
        ["./lemma", "parse", str(dest)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(dump.returncode == 0, dump.stderr)
    expect("domain Fn may_be_empty" in dump.stdout, dump.stdout)
    latex = subprocess.run(
        ["./lemma", "latex", str(dest)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(latex.returncode == 0, latex.stderr)
    expect(r"\mathrm{may\_be\_empty}" in latex.stdout, latex.stdout)


def test_strict_c_shadow_fixture() -> None:
    proc = subprocess.run(
        [sys.executable, "scripts/strict_c.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stdout + proc.stderr)
    expect("strict-c: ok" in proc.stdout, proc.stdout)
    flags = [
        "-std=c11",
        "-pedantic-errors",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-Wconversion",
        "-Wshadow",
    ]
    compiler = "gcc" if shutil.which("gcc") else "cc"
    bad = subprocess.run(
        [compiler, *flags, "-O0", "-c", "tests/strict_c/shadow.c", "-o", "/tmp/lemma-shadow.o"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(bad.returncode != 0, bad.stdout + bad.stderr)
    expect("shadow" in bad.stderr, bad.stderr)


def test_bbox_contract_sample() -> None:
    proc = subprocess.run(
        [
            "./lemma",
            "check-contract",
            "contracts/bbox.lmi",
            "--facts",
            "contracts/examples/bbox.facts.json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stdout + proc.stderr)
    expect(proc.stdout.strip() == "holds over facts", proc.stdout)


def test_bbox_facts_closure(tmp: Path) -> None:
    closed = tmp / "bbox.closed.json"
    extracted = subprocess.run(
        [
            "./lemma",
            "bbox-facts",
            "contracts/examples/bbox.facts.json",
            "-o",
            str(closed),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(extracted.returncode == 0, extracted.stderr)
    payload = json.loads(closed.read_text(encoding="utf-8"))
    rows = {
        (row["args"][0], row["args"][1]): row["value"]
        for row in payload["facts"]["ancestor"]
    }
    expect(rows[("left", "root")] is True, str(rows))
    expect(rows[("root", "left")] is False, str(rows))
    expect(rows[("left", "left")] is False, str(rows))
    proc = subprocess.run(
        ["./lemma", "check-contract", "contracts/bbox.lmi", "--facts", str(closed)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stdout + proc.stderr)
    expect(proc.stdout.strip() == "holds over facts", proc.stdout)


def test_c_legible_hello(tmp: Path) -> None:
    facts = tmp / "hello.c-facts.json"
    extracted = subprocess.run(
        ["./lemma", "c-facts", "examples/hello.lm", "-o", str(facts)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(extracted.returncode == 0, extracted.stderr)
    proc = subprocess.run(
        [
            "./lemma",
            "check-contract",
            "contracts/c_legible.lmi",
            "--facts",
            str(facts),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stdout + proc.stderr)
    expect(proc.stdout.strip() == "holds over facts", proc.stdout)
    payload = json.loads(facts.read_text(encoding="utf-8"))
    lines = {row["args"][0]: row["value"] for row in payload["facts"]["lines"]}
    depth = {row["args"][0]: row["value"] for row in payload["facts"]["depth"]}
    expect(lines["main"] == 4, str(lines))
    expect(depth["main"] == 0, str(depth))
    expect(payload["domains"]["Section"] == ["includes", "main"], str(payload["domains"]))


def test_c_legible_shapes_depth(tmp: Path) -> None:
    facts = tmp / "shapes.c-facts.json"
    extracted = subprocess.run(
        ["./lemma", "c-facts", "examples/shapes.lm", "-o", str(facts)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(extracted.returncode == 0, extracted.stderr)
    payload = json.loads(facts.read_text(encoding="utf-8"))
    depth = {row["args"][0]: row["value"] for row in payload["facts"]["depth"]}
    expect(depth["lm_geom_sum_u5f_manhattan"] == 2, str(depth))
    lines = {row["args"][0]: row["value"] for row in payload["facts"]["lines"]}
    expect(lines["lm_geom_classify"] == 31, str(lines))
    expect(lines["lm_trap"] == 9, str(lines))
    expect(
        payload["domains"]["Section"][:3] == ["includes", "constants", "types"],
        str(payload["domains"]),
    )


def test_c_legible_bad_cases() -> None:
    cases = [
        ("contracts/c_legible/short.bad.facts.json", "short: f=lm_mainish"),
        ("contracts/c_legible/shallow.bad.facts.json", "shallow: f=lm_mainish"),
        ("contracts/c_legible/no_recursion.bad.facts.json", "no_recursion: f=lm_a"),
        ("contracts/c_legible/no_goto.bad.facts.json", "no_goto: f=lm_mainish"),
        ("contracts/c_legible/prefixed.bad.facts.json", "prefixed: s=plain"),
        ("contracts/c_legible/literals.bad.facts.json", "literals: n=lit_0"),
        ("contracts/c_legible/layout.bad.facts.json", "layout: a=helpers"),
        ("contracts/c_legible/loops.bad.facts.json", "loops: loop=lm_mainish_0"),
    ]
    for facts, witness in cases:
        proc = subprocess.run(
            ["./lemma", "check-contract", "contracts/c_legible.lmi", "--facts", facts],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(proc.returncode == 1, proc.stdout + proc.stderr)
        expect(witness in proc.stdout, proc.stdout)
        failed = [line.split(":", 1)[0] for line in proc.stdout.splitlines() if line.strip()]
        expect(failed == [witness.split(":", 1)[0]], proc.stdout)


def _write_c_project(
    root: Path,
    source: str,
    header: str | None = None,
    base_header: str | None = None,
    mutation: str = '{"score": 0.96, "min": 0.95, "crap_limit": 6}',
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "lm_ok.c").write_text(source, encoding="utf-8")
    (root / "compile_commands.json").write_text(
        json.dumps(
            [
                {
                    "directory": str(root),
                    "arguments": ["clang", "-std=c11", "-I", str(root), "-c", "lm_ok.c", "-o", "lm_ok.o"],
                    "file": "lm_ok.c",
                }
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (root / "mutation.json").write_text(mutation + "\n", encoding="utf-8")
    if header is not None:
        (root / "lm_ok.h").write_text(header, encoding="utf-8")
    if base_header is not None:
        (root / "base.h").write_text(base_header, encoding="utf-8")


OK_HEADER = """#ifndef LM_OK_H
#define LM_OK_H
#include <stdint.h>
enum { LM_ABI_VERSION = 1, LM_LIMIT = 4 };
__attribute__((warn_unused_result)) int32_t lm_add(int32_t a, int32_t b);
#endif
"""

OK_SOURCE = """#include "lm_ok.h"
int32_t lm_add(int32_t a, int32_t b) {
    if (a > LM_LIMIT) {
        return b;
    }
    return a + b;
}
int main(void) {
    int32_t sum = lm_add(1, 0);
    if (sum == 0) {
        return 0;
    }
    return 1;
}
"""


def _extract_c_project(root: Path, facts: Path, header: bool = True, base: bool = False) -> subprocess.CompletedProcess[str]:
    command = [
        "./lemma",
        "c-facts",
        "--project",
        str(root),
        "-o",
        str(facts),
        "--prefix",
        "lm_",
    ]
    if header:
        command.extend(["--header", str(root / "lm_ok.h")])
    if base:
        command.extend(["--base-header", str(root / "base.h")])
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True)


def test_c_project_facts(tmp: Path) -> None:
    project = tmp / "cproj-ok"
    _write_c_project(project, OK_SOURCE, OK_HEADER, OK_HEADER)
    facts = tmp / "cproj-ok-facts"
    extracted = _extract_c_project(project, facts, base=True)
    expect(extracted.returncode == 0, extracted.stderr)
    profiles = {
        "legible": "contracts/c/legible.lmi",
        "ebpf_style": "contracts/c/ebpf_style.lmi",
        "ffi": "contracts/c/ffi.lmi",
        "quality": "contracts/c/quality.lmi",
        "c_legible": "contracts/c_legible.lmi",
    }
    for name, spec in profiles.items():
        proc = subprocess.run(
            ["./lemma", "check-contract", spec, "--facts", str(facts / f"{name}.facts.json")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(proc.returncode == 0, name + " " + proc.stdout + proc.stderr)

    missing = subprocess.run(
        ["./lemma", "c-facts", "--project", str(tmp / "cproj-missing"), "-o", str(tmp / "cproj-missing-facts")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(missing.returncode == 2, missing.stderr)

    generated_src = tmp / "cproj-hello"
    generated_src.mkdir()
    (generated_src / "hello.lm").write_text((ROOT / "examples/hello.lm").read_text(encoding="utf-8"), encoding="utf-8")
    (generated_src / "mutation.json").write_text(
        '{"score": 0.96, "min": 0.95, "crap_limit": 6}\n',
        encoding="utf-8",
    )
    generated = tmp / "cproj-generated-facts"
    emitted = subprocess.run(
        ["./lemma", "c-facts", str(generated_src / "hello.lm"), "-o", str(generated)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(emitted.returncode == 0, emitted.stderr)
    held = subprocess.run(
        [
            "./lemma",
            "check-contract",
            "contracts/c_legible.lmi",
            "--facts",
            str(generated / "c_legible.facts.json"),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(held.returncode == 0, held.stdout + held.stderr)

    cases = [
        ("short", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("return a + b;", "return a + b;\n" + "    a = b;\n" * 40)),
        ("shallow", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("if (a > LM_LIMIT) {\n        return b;\n    }", "if (a > LM_LIMIT) {\n        if (b > LM_LIMIT) {\n            if (a > b) {\n                return b;\n            }\n        }\n    }")),
        ("no_recursion", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("return a + b;", "return lm_add(a, b);")),
        ("no_goto", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("return a + b;", "goto done;\ndone:\n    return a + b;")),
        ("prefixed", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("lm_add", "add")),
        ("literals", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("a > LM_LIMIT", "a > 4")),
        ("layout", "contracts/c/legible.lmi", "legible", OK_SOURCE + "typedef int32_t lm_late;\n"),
        ("loops", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("return a + b;", "while (1) {\n        return a;\n    }\n    return a + b;")),
        ("params", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("int32_t lm_add(int32_t a, int32_t b)", "int32_t lm_add(int32_t a, int32_t b, int32_t c, int32_t d, int32_t e)").replace("lm_add(1, 0)", "lm_add(1, 0, 0, 0, 0)")),
        ("loop_body", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("return a + b;", "for (int32_t i = 0; i < LM_LIMIT; i = i + 1) {\n" + "        a = b;\n" * 12 + "    }\n    return a + b;")),
        ("complexity", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("return a + b;", "".join("if (a > LM_LIMIT) {\n        return b;\n    }\n    " for _ in range(16)) + "return a + b;")),
        ("no_func_static", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("return a + b;", "static int32_t lm_seen = 0;\n    lm_seen = a;\n    return a + b;")),
        ("switches", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("return a + b;", "switch (a) {\n    case 0:\n        return b;\n    }\n    return a + b;")),
        ("deref", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("int32_t lm_add(int32_t a, int32_t b) {", "struct lm_box { int32_t *p; };\nint32_t lm_add(int32_t a, int32_t b) {\n    struct lm_box box;\n    struct lm_box *outer = &box;\n    box.p = &a;\n    return *outer->p + b;\n}\nint32_t lm_unused(int32_t a, int32_t b) {")),
        ("fnptr", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("return a + b;", "int32_t (*lm_fn)(int32_t, int32_t) = lm_add;\n    return lm_fn(a, b);")),
        ("fixed_width", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("int32_t sum", "int sum")),
        ("const_ptr", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("int32_t lm_add(int32_t a, int32_t b)", "int32_t lm_add(int32_t *a, int32_t b)").replace("if (a > LM_LIMIT)", "if (*a > LM_LIMIT)").replace("return a + b;", "return *a + b;").replace("lm_add(1, 0)", "lm_add(&one, 0)").replace("int main(void) {", "int main(void) {\n    int32_t one = 1;")),
        ("union_tag", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace('#include "lm_ok.h"\n', '#include "lm_ok.h"\nunion lm_value { int32_t n; };\n')),
        ("initialized", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("int32_t sum = lm_add(1, 0);", "int32_t sum;\n    sum = lm_add(1, 0);")),
        ("no_assign_cond", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("if (a > LM_LIMIT)", "if ((a = b))")),
        ("no_nested_ternary", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("return a + b;", "return a ? b : (b ? a : b);")),
        ("macros", "contracts/c/legible.lmi", "legible", "#define LM_BAD() return 0\n" + OK_SOURCE),
        ("headers", "contracts/c/legible.lmi", "legible", OK_SOURCE),
        ("status_checked", "contracts/c/legible.lmi", "legible", OK_SOURCE.replace("int32_t sum = lm_add(1, 0);", "lm_add(1, 0);\n    int32_t sum = 0;")),
        ("stack", "contracts/c/ebpf_style.lmi", "ebpf_style", OK_SOURCE.replace("return a + b;", "int32_t lm_buf[800];\n    lm_buf[0] = a;\n    return lm_buf[0] + b;")),
        ("chain", "contracts/c/ebpf_style.lmi", "ebpf_style", OK_SOURCE.replace('#include "lm_ok.h"\n', '#include "lm_ok.h"\nstatic int32_t lm_e(int32_t v) { return v; }\nstatic int32_t lm_d(int32_t v) { return lm_e(v); }\nstatic int32_t lm_c(int32_t v) { return lm_d(v); }\nstatic int32_t lm_b(int32_t v) { return lm_c(v); }\n').replace("return a + b;", "return lm_b(a) + b;")),
        ("no_indirect", "contracts/c/ebpf_style.lmi", "ebpf_style", OK_SOURCE.replace("return a + b;", "int32_t (*lm_fn)(int32_t, int32_t) = lm_add;\n    return lm_fn(a, b);")),
        ("helpers", "contracts/c/ebpf_style.lmi", "ebpf_style", OK_SOURCE.replace("return a + b;", "return a + puts(\"x\");")),
        ("export_prefix", "contracts/c/ffi.lmi", "ffi", OK_SOURCE.replace("lm_add", "add")),
        ("nodiscard", "contracts/c/ffi.lmi", "ffi", OK_SOURCE),
        ("no_mutable_global", "contracts/c/ffi.lmi", "ffi", OK_SOURCE.replace('#include "lm_ok.h"\n', '#include "lm_ok.h"\nint32_t lm_seen = 0;\n')),
        ("enum_append_only", "contracts/c/ffi.lmi", "ffi", OK_SOURCE),
        ("abi_bump", "contracts/c/ffi.lmi", "ffi", OK_SOURCE),
        ("crap", "contracts/c/quality.lmi", "quality", OK_SOURCE.replace("return a + b;", "".join("if (a > LM_LIMIT) {\n        return b;\n    }\n    " for _ in range(8)) + "return a + b;")),
        ("mutation", "contracts/c/quality.lmi", "quality", OK_SOURCE),
    ]
    for rule, spec, profile, source in cases:
        bad = tmp / ("cproj-" + rule)
        header = OK_HEADER
        base = None
        mutation = '{"score": 0.96, "min": 0.95, "crap_limit": 6}'
        if rule == "nodiscard":
            header = OK_HEADER.replace("__attribute__((warn_unused_result)) ", "")
        if rule == "headers":
            header = OK_HEADER.replace("#endif\n", "int32_t lm_body(void) { return 0; }\n#endif\n")
        if rule == "params":
            header = OK_HEADER.replace("int32_t lm_add(int32_t a, int32_t b);", "int32_t lm_add(int32_t a, int32_t b, int32_t c, int32_t d, int32_t e);")
        if rule == "const_ptr":
            header = OK_HEADER.replace("int32_t lm_add(int32_t a, int32_t b);", "int32_t lm_add(int32_t *a, int32_t b);")
        if rule in {"prefixed", "export_prefix"}:
            header = OK_HEADER.replace("lm_add", "add")
        if rule == "mutation":
            mutation = '{"score": 0.10, "min": 0.95, "crap_limit": 6}'
        if rule == "crap":
            mutation = '{"score": 0.96, "min": 0.95, "crap_limit": 1}'
        if rule == "helpers":
            source = '#include <stdio.h>\n' + source
        if rule == "enum_append_only":
            header = OK_HEADER.replace("LM_LIMIT = 4", "LM_LIMIT = 5")
            base = OK_HEADER
        if rule == "abi_bump":
            header = OK_HEADER.replace("int32_t lm_add(int32_t a, int32_t b);", "int32_t lm_add(int32_t a);")
            base = OK_HEADER
            source = (
                source.replace("int32_t lm_add(int32_t a, int32_t b)", "int32_t lm_add(int32_t a)")
                .replace("return b;", "return a;")
                .replace("return a + b;", "return a;")
                .replace("lm_add(1, 0)", "lm_add(1)")
            )
        _write_c_project(bad, source, header, base, mutation=mutation)
        out = tmp / ("cproj-" + rule + "-facts")
        extracted = _extract_c_project(bad, out, base=base is not None)
        expect(extracted.returncode == 0, rule + " " + extracted.stderr)
        proc = subprocess.run(
            ["./lemma", "check-contract", spec, "--facts", str(out / f"{profile}.facts.json")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(proc.returncode == 1, rule + " " + proc.stdout + proc.stderr)
        expect(any(line.startswith(rule + ":") for line in proc.stdout.splitlines()), rule + " " + proc.stdout)


def test_c_legible_skip_list(tmp: Path) -> None:
    listed = subprocess.run(
        [sys.executable, "scripts/c_legible_ci.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(listed.returncode == 0, listed.stdout + listed.stderr)
    expect("skipped 5" in listed.stdout, listed.stdout)

    missing = tmp / "missing-skips.txt"
    missing.write_text(
        "bench/corpus/geom.lm\tprogram needs fn main() -> i32\n",
        encoding="utf-8",
    )
    unexpected = subprocess.run(
        [sys.executable, "scripts/c_legible_ci.py", str(missing)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(unexpected.returncode == 1, unexpected.stdout + unexpected.stderr)
    expect("unexpected skip examples/bad.lm:" in unexpected.stdout, unexpected.stdout)

    stale = tmp / "stale-skips.txt"
    stale.write_text(
        (ROOT / "contracts" / "c_legible_skips.txt").read_text(encoding="utf-8")
        + "examples/hello.lm\tprogram needs fn main() -> i32\n",
        encoding="utf-8",
    )
    current = subprocess.run(
        [sys.executable, "scripts/c_legible_ci.py", str(stale)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(current.returncode == 1, current.stdout + current.stderr)
    expect(
        "examples/hello.lm now emits successfully; update" in current.stdout,
        current.stdout,
    )
    expect("skip list stays current" in current.stdout, current.stdout)


def test_c_overlay_profiles() -> None:
    profiles = {
        "contracts/c/legible.lmi": "contracts/c/legible",
        "contracts/c/ebpf_style.lmi": "contracts/c/ebpf_style",
        "contracts/c/ffi.lmi": "contracts/c/ffi",
        "contracts/c/quality.lmi": "contracts/c/quality",
    }
    for spec, folder in profiles.items():
        ok = subprocess.run(
            ["./lemma", "check-contract", spec, "--facts", f"{folder}/ok.facts.json"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(ok.returncode == 0, ok.stdout + ok.stderr)
        for bad in sorted((ROOT / folder).glob("*.bad.facts.json")):
            rule = bad.name.removesuffix(".bad.facts.json")
            proc = subprocess.run(
                ["./lemma", "check-contract", spec, "--facts", str(bad.relative_to(ROOT))],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            expect(proc.returncode == 1, proc.stdout + proc.stderr)
            failed = [line.split(":", 1)[0] for line in proc.stdout.splitlines() if line.strip()]
            expect(failed == [rule], proc.stdout)


def test_bbox_contract_bad_cases() -> None:
    cases = [
        ("contracts/examples/bbox.escape.facts.json", "contained: c=child"),
        ("contracts/examples/bbox.overlap.facts.json", "no_overlap: a=left"),
        ("contracts/examples/bbox.two_parents.facts.json", "one_parent: c=child"),
        ("contracts/examples/bbox.self_parent.facts.json", "no_self_parent: e=loop"),
        ("contracts/examples/bbox.cycle.facts.json", "no_cycle: e=a"),
    ]
    for facts, witness in cases:
        proc = subprocess.run(
            ["./lemma", "check-contract", "contracts/bbox.lmi", "--facts", facts],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(proc.returncode == 1, proc.stdout + proc.stderr)
        expect(witness in proc.stdout, proc.stdout)


def test_flow_contract_sample(tmp: Path) -> None:
    facts = tmp / "fetch.facts.json"
    extracted = subprocess.run(
        [
            "./lemma",
            "flow-facts",
            "contracts/examples/fetch.machine.json",
            "-o",
            str(facts),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(extracted.returncode == 0, extracted.stderr)
    checked = subprocess.run(
        ["./lemma", "check-flow", "contracts/examples/fetch.machine.json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(checked.returncode == 0, checked.stdout + checked.stderr)
    expect(checked.stdout.strip() == "structural (guards assumed possible)", checked.stdout)
    table = json.loads(facts.read_text(encoding="utf-8"))
    expect(table["domains"]["State"] == ["closed", "failed", "idle", "loading.done", "loading.pending"], repr(table["domains"]))
    reach = {
        (row["args"][0], row["args"][1]): row["value"]
        for row in table["facts"]["reach"]
    }
    expect(reach[("idle", "loading.done")] is True, repr(reach))
    expect(reach[("closed", "idle")] is False, repr(reach))


def test_flow_contract_bad_cases() -> None:
    cases = [
        ("tests/fixtures/flow/unreachable.machine.json", "reachable: s=orphan"),
        ("tests/fixtures/flow/dead_end.machine.json", "outgoing: s=stuck"),
        ("tests/fixtures/flow/unknown_target.machine.json", "known_target: s=idle"),
        ("tests/fixtures/flow/no_final.machine.json", "reaches_final: s=left"),
    ]
    for path, witness in cases:
        proc = subprocess.run(
            ["./lemma", "check-flow", path],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(proc.returncode == 1, proc.stdout + proc.stderr)
        expect(witness in proc.stdout, proc.stdout)


def test_flow_contract_special_edges(tmp: Path) -> None:
    cases = [
        ("tests/fixtures/flow/after.machine.json", ("wait", "done")),
        ("tests/fixtures/flow/invoke.machine.json", ("loading", "done")),
        ("tests/fixtures/flow/compound_ondone.machine.json", ("work.finished", "closed")),
    ]
    for path, pair in cases:
        facts = tmp / (Path(path).stem + ".facts.json")
        extracted = subprocess.run(
            ["./lemma", "flow-facts", path, "-o", str(facts)],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(extracted.returncode == 0, extracted.stderr)
        checked = subprocess.run(
            ["./lemma", "check-flow", path],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(checked.returncode == 0, checked.stdout + checked.stderr)
        expect(checked.stdout.strip() == "structural (guards assumed possible)", checked.stdout)
        table = json.loads(facts.read_text(encoding="utf-8"))
        edges = {
            (row["args"][0], row["args"][1]): row["value"]
            for row in table["facts"]["edge"]
        }
        expect(edges[pair] is True, repr(edges))
        reach = {
            (row["args"][0], row["args"][1]): row["value"]
            for row in table["facts"]["reach"]
        }
        expect(reach[("idle", pair[1])] is True, repr(reach))


def test_flow_contract_onsnapshot(tmp: Path) -> None:
    path = "tests/fixtures/flow/onsnapshot.machine.json"
    facts = tmp / "onsnapshot.facts.json"
    extracted = subprocess.run(
        ["./lemma", "flow-facts", path, "-o", str(facts)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(extracted.returncode == 0, extracted.stderr)
    checked = subprocess.run(
        ["./lemma", "check-flow", path],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(checked.returncode == 0, checked.stdout + checked.stderr)
    expect(checked.stdout.strip() == "structural (guards assumed possible)", checked.stdout)
    table = json.loads(facts.read_text(encoding="utf-8"))
    edges = {
        (row["args"][0], row["args"][1]): row["value"]
        for row in table["facts"]["edge"]
    }
    expect(edges[("loading", "snap")] is True, repr(edges))
    on_rows = {
        (row["args"][0], row["args"][1], row["args"][2]): row["value"]
        for row in table["facts"]["on"]
    }
    expect(on_rows[("loading", "invoke.onSnapshot", "snap")] is True, repr(on_rows))

    # Without the onSnapshot edge, snap is unreachable from idle.
    for row in table["facts"]["edge"]:
        if row["args"] == ["loading", "snap"]:
            row["value"] = False
    for row in table["facts"]["on"]:
        if row["args"] == ["loading", "invoke.onSnapshot", "snap"]:
            row["value"] = False
    states = [row["args"][0] for row in table["facts"]["initial"]]
    edge_true = {
        (row["args"][0], row["args"][1])
        for row in table["facts"]["edge"]
        if row["value"] is True
    }
    reach = {(state, state) for state in states}
    changed = True
    while changed:
        changed = False
        for src, dst in list(reach):
            for edge_src, edge_dst in edge_true:
                if edge_src == dst and (src, edge_dst) not in reach:
                    reach.add((src, edge_dst))
                    changed = True
    expect(("idle", "snap") not in reach, repr(sorted(reach)))
    for row in table["facts"]["reach"]:
        row["value"] = (row["args"][0], row["args"][1]) in reach
    stripped = tmp / "onsnapshot.stripped.facts.json"
    stripped.write_text(json.dumps(table), encoding="utf-8")
    failed = subprocess.run(
        ["./lemma", "check-contract", "contracts/flow.lmi", "--facts", str(stripped)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(failed.returncode == 1, failed.stdout + failed.stderr)
    expect("reachable: s=snap" in failed.stdout, failed.stdout)


def test_flow_contract_rejects_unsupported() -> None:
    cases = [
        ("tests/fixtures/flow/parallel.machine.json", "unsupported: parallel at both"),
        ("tests/fixtures/flow/history.machine.json", "unsupported: history at hist"),
    ]
    for path, message in cases:
        proc = subprocess.run(
            ["./lemma", "check-flow", path],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        expect(proc.returncode == 2, proc.stdout + proc.stderr)
        expect(proc.stderr.strip() == message, proc.stderr)


def test_check_contract_example() -> None:
    proc = subprocess.run(
        [
            "./lemma",
            "check-contract",
            "contracts/examples/lines.lmi",
            "--facts",
            "contracts/examples/lines.facts.json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stdout + proc.stderr)
    expect(proc.stdout.strip() == "holds over facts", proc.stdout)


def _write_program_contract(tmp: Path, source: str, spec: str) -> tuple[Path, Path]:
    module = "mod"
    for line in source.splitlines():
        if line.startswith("module "):
            module = line.split()[1]
            break
    program = tmp / f"{module}.lm"
    iface = tmp / f"{module}.lmi"
    program.write_text(source, encoding="utf-8")
    iface.write_text(spec, encoding="utf-8")
    return iface, program


def _run_program_contract(
    spec: Path, program: Path, config: Path | None = None
) -> subprocess.CompletedProcess[str]:
    command = ["./lemma", "check-contract", str(spec), "--program", str(program)]
    if config is not None:
        command.extend(["--config", str(config)])
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True)


ADD_SOURCE = """module math

fn add(a: i32, b: i32) -> i32
    return a + b
"""


def test_check_contract_program_proven(tmp: Path) -> None:
    spec, program = _write_program_contract(
        tmp,
        ADD_SOURCE,
        """module math

fn add(a: i32, b: i32) -> i32

invariant add_zero: forall n: i32. add(n, 0) == n
""",
    )
    proc = _run_program_contract(spec, program)
    expect(proc.returncode == 0, proc.stdout + proc.stderr)
    expect(
        "add_zero: proven (bounded domain, MiniZinc 2.11.1)" in proc.stdout,
        proc.stdout,
    )


def test_check_contract_program_minizinc_counterexample(tmp: Path) -> None:
    spec, program = _write_program_contract(
        tmp,
        ADD_SOURCE,
        """module math

fn add(a: i32, b: i32) -> i32

invariant add_one: forall n: i32. add(n, 1) == n
""",
    )
    proc = _run_program_contract(spec, program)
    expect(proc.returncode == 1, proc.stdout + proc.stderr)
    expect("add_one: counterexample" in proc.stdout, proc.stdout)
    expect("n=" in proc.stdout, proc.stdout)


def test_check_contract_program_bounded_counterexample(tmp: Path) -> None:
    spec, program = _write_program_contract(
        tmp,
        ADD_SOURCE,
        """module math

fn add(a: i32, b: i32) -> i32

invariant add_one: forall n: i32. add(n, 1) == n
""",
    )
    config = tmp / "tiny.json"
    config.write_text(
        '{"minizinc_timeout_ms": 1, "minizinc_solver": "cp-sat",'
        ' "bounded_range": 4, "bounded_seed": 1, "bounded_count": 32}\n',
        encoding="utf-8",
    )
    proc = _run_program_contract(spec, program, config)
    expect(proc.returncode == 1, proc.stdout + proc.stderr)
    expect("add_one: counterexample" in proc.stdout, proc.stdout)
    expect("n=" in proc.stdout, proc.stdout)


def test_check_contract_program_unsupported_fallback(tmp: Path) -> None:
    spec, program = _write_program_contract(
        tmp,
        """module fold

fn total(n: i32) -> i32
    return sum i in 0..n, 1
""",
        """module fold

fn total(n: i32) -> i32

invariant total_zero: total(0) == 0
""",
    )
    proc = _run_program_contract(spec, program)
    expect(proc.returncode == 0, proc.stdout + proc.stderr)
    expect(proc.stdout.strip() == "total_zero: tested (bounded)", proc.stdout)


def test_check_contract_program_bounded_operators(tmp: Path) -> None:
    spec, program = _write_program_contract(
        tmp,
        ADD_SOURCE,
        """module math

fn add(a: i32, b: i32) -> i32

invariant ops: forall a: i32. forall b: i32. ((a + 0) == a) && ((a - 0) == a) && ((a * 1) == a) && ((a / 1) == a) && ((a % 1) == 0) && ((-(-a)) == a || a == -2147483648) && (a < b || a >= b) && (a != b || a == b) && ((a <= b) => (a < b || a == b)) && !(a != a)
""",
    )
    config = tmp / "ops.json"
    config.write_text(
        '{"minizinc_timeout_ms": 1, "minizinc_solver": "cp-sat",'
        ' "bounded_range": 3, "bounded_seed": 1, "bounded_count": 16}\n',
        encoding="utf-8",
    )
    proc = _run_program_contract(spec, program, config)
    expect(proc.returncode == 0, proc.stdout + proc.stderr)
    expect(proc.stdout.strip() == "ops: tested (bounded)", proc.stdout)


def test_check_contract_program_timeout_fallback(tmp: Path) -> None:
    spec, program = _write_program_contract(
        tmp,
        ADD_SOURCE,
        """module math

fn add(a: i32, b: i32) -> i32

invariant add_zero: forall n: i32. add(n, 0) == n
""",
    )
    config = tmp / "tiny.json"
    config.write_text(
        '{"minizinc_timeout_ms": 1, "minizinc_solver": "cp-sat",'
        ' "bounded_range": 4, "bounded_seed": 1, "bounded_count": 32}\n',
        encoding="utf-8",
    )
    proc = _run_program_contract(spec, program, config)
    expect(proc.returncode == 0, proc.stdout + proc.stderr)
    expect(proc.stdout.strip() == "add_zero: tested (bounded)", proc.stdout)


def test_check_contract_program_overflow(tmp: Path) -> None:
    spec, program = _write_program_contract(
        tmp,
        ADD_SOURCE,
        """module math

fn add(a: i32, b: i32) -> i32

invariant add_increases: forall n: i32. add(n, 1) > n
""",
    )
    proc = _run_program_contract(spec, program)
    expect(proc.returncode == 0, proc.stdout + proc.stderr)
    expect("add_increases: proven (bounded domain, MiniZinc 2.11.1)" in proc.stdout, proc.stdout)


def test_check_contract_program_add_comm_overflow(tmp: Path) -> None:
    spec, program = _write_program_contract(
        tmp,
        ADD_SOURCE,
        """module math

fn add(a: i32, b: i32) -> i32

invariant add_comm: forall a: i32, b: i32. add(a, b) == add(b, a)
""",
    )
    proc = _run_program_contract(spec, program)
    expect(proc.returncode == 0, proc.stdout + proc.stderr)
    expect("add_comm: proven (bounded domain, MiniZinc 2.11.1)" in proc.stdout, proc.stdout)


def test_check_contract_program_add_comm_bounded(tmp: Path) -> None:
    spec, program = _write_program_contract(
        tmp,
        ADD_SOURCE,
        """module math

fn add(a: i32, b: i32) -> i32

invariant add_comm: forall a: i32, b: i32. add(a, b) == add(b, a)
""",
    )
    config = tmp / "tiny.json"
    config.write_text(
        '{"minizinc_timeout_ms": 1, "minizinc_solver": "cp-sat",'
        ' "bounded_range": 4, "bounded_seed": 1, "bounded_count": 256}\n',
        encoding="utf-8",
    )
    proc = _run_program_contract(spec, program, config)
    expect(proc.returncode == 0, proc.stdout + proc.stderr)
    expect("add_comm: tested (bounded)" in proc.stdout, proc.stdout)


def test_check_contract_program_example() -> None:
    proc = subprocess.run(
        [
            "./lemma",
            "check-contract",
            "contracts/examples/math.lmi",
            "--program",
            "contracts/examples/math.lm",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expect(proc.returncode == 0, proc.stdout + proc.stderr)
    expect(
        "add_zero: proven (bounded domain, MiniZinc 2.11.1)" in proc.stdout,
        proc.stdout,
    )
    expect(
        "add_comm: proven (bounded domain, MiniZinc 2.11.1)" in proc.stdout,
        proc.stdout,
    )


def main() -> int:
    failures: list[str] = []
    with tempfile.TemporaryDirectory(prefix="lemma-test-") as directory:
        tmp = Path(directory)
        tests = [
            lambda: test_lexer_escapes(),
            lambda: test_exists_nat_are_two_tokens(),
            lambda: test_unicode_runtime_name(tmp),
            lambda: test_han_name_compiles(tmp),
            lambda: test_symbol_allowlist(),
            lambda: test_rust_symbol_latex_matches_python(),
            lambda: test_unicode_latex_samples(tmp),
            lambda: test_fmt_unicode(tmp),
            lambda: test_latex_roundtrip(tmp),
            lambda: test_latex_escapes(),
            lambda: test_notation_atom_before_infix(tmp),
            lambda: test_notation_prefix_before_infix(),
            lambda: test_notation_adjacent_symbols(),
            lambda: test_parse_dump_hello(),
            lambda: test_parse_precedence_and_associativity(),
            lambda: test_parse_depth_ints_and_unclosed(tmp),
            lambda: test_parse_notation_diagnostics(),
            lambda: test_notation_errors(),
            lambda: test_fmt_crlf(tmp),
            lambda: test_katex_examples(),
            lambda: test_tex_roundtrip(tmp),
            lambda: test_tex_errors(),
            lambda: test_tex_limits(tmp),
            lambda: test_tex_chain_10k(tmp),
            lambda: test_tex_review_cases(tmp),
            lambda: test_verify_seam(),
            lambda: test_bench_uniform_slowdown_passes(),
            lambda: test_bench_lemma_to_c_ratio_rise_fails(),
            lambda: test_bench_front_end_ratio_rise_fails(),
            lambda: test_bench_short_program_ratio_is_report_only(),
            lambda: test_bench_one_front_end_rise_within_total_passes(),
            lambda: test_mix_points_o2_keeps_checksum(tmp),
            lambda: test_emit_c_keeps_generated_c(tmp),
            lambda: test_default_emit_output_unchanged(),
            lambda: test_selfhost_lexer_matches_python_tokens(),
            lambda: test_default_emitter_matches_main_golden(),
            lambda: test_emit_custom_entry_links_dispatcher(tmp),
            lambda: test_check_bin_wx(tmp),
            lambda: test_check_bin_import(tmp),
            lambda: test_check_bin_syscall(tmp),
            lambda: test_check_bin_bounds(tmp),
            lambda: test_check_bin_corpus_hello(tmp),
            lambda: test_hello_and_calc(tmp),
            lambda: test_bad_example_is_refused(tmp),
            lambda: test_other_checks_refuse(tmp),
            lambda: test_phase1_checks_and_bounds(tmp),
            lambda: test_slice_string_python_and_lemma0_agree(tmp),
            lambda: test_arith_python_and_lemma0_agree(tmp),
            lambda: test_range_elision_and_kept_checks(tmp),
            lambda: test_range_python_and_lemma0_agree(tmp),
            lambda: test_identical_comparison_folds(tmp),
            lambda: test_identical_comparison_python_and_lemma0_agree(tmp),
            lambda: test_verify_rejects_shadowed_let(tmp),
            lambda: test_assigned_names_covers_statement_kinds(),
            lambda: test_issue13_happy(tmp),
            lambda: test_issue13_rejects(tmp),
            lambda: test_trap_exit_modes(tmp),
            lambda: test_issue13_traps(tmp),
            lambda: test_issue13_roundtrip(tmp),
            lambda: test_issue13_fold_chain(tmp),
            lambda: test_issue13_option_not_nested(tmp),
            lambda: test_issue13_parse_errors(tmp),
            lambda: test_check_contract_connectives(tmp),
            lambda: test_check_contract_quantifiers(tmp),
            lambda: test_check_contract_missing_fact(tmp),
            lambda: test_check_contract_out_of_domain(tmp),
            lambda: test_check_contract_witness(tmp),
            lambda: test_check_contract_negative_nat(tmp),
            lambda: test_check_contract_empty_domain(tmp),
            lambda: test_check_contract_empty_domain_allowed(tmp),
            lambda: test_domain_may_be_empty_roundtrip(tmp),
            lambda: test_strict_c_shadow_fixture(),
            lambda: test_bbox_contract_sample(),
            lambda: test_bbox_facts_closure(tmp),
            lambda: test_c_legible_hello(tmp),
            lambda: test_c_legible_shapes_depth(tmp),
            lambda: test_c_legible_bad_cases(),
            lambda: test_c_legible_skip_list(tmp),
            lambda: test_c_overlay_profiles(),
            lambda: test_c_project_facts(tmp),
            lambda: test_bbox_contract_bad_cases(),
            lambda: test_flow_contract_sample(tmp),
            lambda: test_flow_contract_bad_cases(),
            lambda: test_flow_contract_special_edges(tmp),
            lambda: test_flow_contract_onsnapshot(tmp),
            lambda: test_flow_contract_rejects_unsupported(),
            lambda: test_check_contract_example(),
            lambda: test_check_contract_program_proven(tmp),
            lambda: test_check_contract_program_minizinc_counterexample(tmp),
            lambda: test_check_contract_program_bounded_counterexample(tmp),
            lambda: test_check_contract_program_unsupported_fallback(tmp),
            lambda: test_check_contract_program_bounded_operators(tmp),
            lambda: test_check_contract_program_timeout_fallback(tmp),
            lambda: test_check_contract_program_overflow(tmp),
            lambda: test_check_contract_program_add_comm_overflow(tmp),
            lambda: test_check_contract_program_add_comm_bounded(tmp),
            lambda: test_check_contract_program_example(),
        ]
        for test in tests:
            try:
                test()
            except Fail as err:
                failures.append(str(err))
            except Exception as err:
                failures.append(f"{type(err).__name__}: {err}")
    if failures:
        print("\n\n".join(failures), file=sys.stderr)
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
