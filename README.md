# Lemma

This is attempt one of Lemma, a general-purpose verified language, first applied to the kingsparrow stack.

The North Star intent is [visualizer issue 113](https://github.com/p10ns11y/visualizer/issues/113). This repository is the first small slice of that intent.

Source files use `.lm`. Interface files use `.lmi`. An interface lists the public signatures of a module. The matching source file defines them. A source file may also define helpers that the interface does not list.

## Syntax

A newline ends a statement. An indent starts a block. Built-in types are `i32`, `bool`, `string`, and bounds-checked slices `[]T`, plus user-defined `struct` and `enum` types. Control flow includes `if`/`else` and `while` loops. `print` writes one value and a newline; `len` returns a slice's `i32` length.

Interface files (`.lmi`) may also declare [`AppGenMathPhyLang`](https://github.com/thecuriousts/ensembly/blob/1fc8ced18a2c2db5d9c4e88810ab99f45d2bd43a/prototype/arch-design/formal_problem_definition.AppGenMathPhyLang.md)-inspired `axiom` and `invariant` specifications using either ASCII (`forall`, `&&`, `||`, `!`, `=>`, `<=>`, `<=`, `>=`, `!=`, `->`, `:=`) or Unicode math operators (`∀`, `∧`, `∨`, `¬`, `⇒`, `⇔`, `≤`, `≥`, `≠`, `→`, `≔`), which are typechecked by `verify` and erased before C emission. See [issue #2](https://github.com/p10ns11y/lemma/issues/2) for the staged compiler roadmap.

```
module hello

fn main() -> i32
    print("hello")
    return 0
```

An interface is only signatures. `examples/math.lmi` begins:

```
module math

fn add(a: i32, b: i32) -> i32
```

`examples/calc.lm` imports `math` and does a little arithmetic. `examples/math.lmi` declares `add`, `sub`, and `both_positive`. `examples/math.lm` defines them, plus a helper that stays out of the interface. The surface syntax has no manual memory management.

## Build and run

The compiler needs Python 3 and a C compiler named `cc` or `gcc`.

```
./lemma build examples/hello.lm -o hello
./hello

./lemma build examples/calc.lm -o calc
./calc
```

`./lemma build examples/bad.lm -o bad` stops with an error and writes no binary. `examples/bad.lm` assigns a boolean to an `i32`.

Run the tests with `python3 tests/test_lemma.py`.

## Token dump

`./lemma tokens <file>` and `stage0/target/release/lemma0 tokens <file>` write one token per line to stdout. Each line has three tab-separated fields: kind, `line:col`, and lexeme. Line and column are 1-based. The kind is the ASCII name (`&&`, `forall`, `->`, and so on). A Unicode operator keeps its original lexeme, so `∀` dumps as kind `forall` with lexeme `∀`. Empty lexemes stay empty. In a lexeme, `\`, tab, newline, and carriage return are written as `\\`, `\t`, `\n`, and `\r`.

A lexer error writes one line to stderr and exits with status 1:

```
<path>:<line>:<column>: error: <message>
```

`tests/diff_tokens.sh` checks that the two commands write byte-identical stdout and stderr for every `examples/*.lm`, `examples/*.lmi`, and `tests/fixtures/*` file.

## Stage-0 status

The Rust Stage-0 seed in `stage0/` is a lexer only. `lemma0 tokens` matches the Python prototype. The parser is next.

## Implementation

The prototype compiler is written in Python. It parses the program, runs static checks, emits C, and calls the system C compiler. A Python frontend that emits C is the fastest way to a working compiler. Python keeps the parser and the checks easy to change. The C compiler produces the machine code. The Stage-0 seed is a separate Rust lexer; see Stage-0 status above.

Parsing, checking, and lowering are separate. `src/lemma/check.py` defines `verify`. `verify` takes the parsed program and returns a list of errors. It typechecks the program, checks that each name is initialised before use, and checks that every `.lm` definition matches its `.lmi` signature. If `verify` returns any error, the build stops before it emits C and before it writes a binary. Each error names the file and the line. A later proof pass can sit beside `verify` and follow the same rule.

## Open / future work

- Formal proofs (Lean-style)
- Multi-chip targeting (CPU/GPU/TPU/peripherals)
- The security-by-default mandate for small communicating devices
- On-the-fly compilation
- Prompt-level interface
