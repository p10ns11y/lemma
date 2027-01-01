# Lemma

```mermaid
flowchart LR
  SRC[".lm source"] --> FE["front end"]
  FE --> CHECK["check"]
  CHECK --> EMIT["C emit"]
  EMIT --> CC["cc"]
  CC --> RUN["run"]
```

Lemma is a general-purpose verified language. Its first use is the kingsparrow stack. Source files use `.lm`. Interface files use `.lmi`.

The compile pipeline is: the front end loads and parses, `check` runs `verify`, the compiler emits C, `cc` builds a binary, and the binary runs.

The North Star intent is [visualizer #113](https://github.com/p10ns11y/visualizer/issues/113). The staged compiler roadmap is [lemma #2](https://github.com/p10ns11y/lemma/issues/2). LaTeX input is [lemma #7](https://github.com/p10ns11y/lemma/issues/7). Bootstrap without a long-lived intermediate compiler is [lemma #11](https://github.com/p10ns11y/lemma/issues/11).

Syntax lives in [docs/REFERENCE.md](docs/REFERENCE.md).

## What Lemma is

Lemma compiles a small imperative language to C. `verify` in `src/lemma/check.py` typechecks the program, checks that each name is initialised before use, and checks that every `.lm` definition matches its `.lmi` signature. Proofs sit after that seam.

A `.lmi` file holds public signatures, `axiom` and `invariant` contracts, and `notation`. A `.lm` file holds the definitions. `lemma latex` prints the checked interface tree. `lemma load` reads that LaTeX subset back into the same tree.

## Quick start

Install Python 3 and a C compiler named `cc` or `gcc`. Run every command from the repository root. CI runs every `sh` block below.

The CLI commands on `main` are `build`, `check-bin`, `check-contract`, `tokens`, `parse`, `latex`, `load`, `fmt`, `escapes`, and `test`. `./lemma build` calls `verify` and stops before it writes a binary when `verify` reports an error. `./lemma build --emit-c PATH` keeps the generated C at `PATH`.

## check-bin

`./lemma check-bin <binary>` inspects a linked ELF x86-64 binary and exits non-zero with one line per violation.

It fails when a `PT_LOAD` segment is both writable and executable, when an undefined dynamic symbol is missing from [`config/check-bin-allowlist.toml`](config/check-bin-allowlist.toml), or when an executable section contains a decoded `syscall`, `sysenter`, or `int 0x80` instruction. The emitter generates `lm_idx_*` helpers that call `abort` on an out-of-bounds slice index. If a binary defines those helpers, each one must still call `abort`. The emitter does not pass `-fstack-protector*`, so `check-bin` does not require `__stack_chk_fail`.

CI builds every bench corpus program and runs `check-bin` on each binary. That step is required: a corpus failure fails the job.

`check-bin` does not prove that the binary matches the Lemma source, that `cc` compiled the emitted C correctly, or that the program is free of other machine-code faults.

## check-contract

`./lemma check-contract <spec.lmi> --facts <facts.json>` typechecks a contract interface and evaluates every `invariant` over the finite domains and fact tables in `facts.json`. Exit 0 prints `holds over facts`. A failed invariant exits 1 and prints one line per failure: the invariant name and, for `forall`, the binding that broke it, or for `exists`, that no witness exists in the domain. A missing fact, a value outside its domain, a negative `Nat` value, or an empty domain that is not declared `may_be_empty` exits 2. This command reports whether the invariants hold over the given facts.

`./lemma check-contract <spec.lmi> --program <module.lm>` checks invariants that call program functions over `i32`, `Nat`, or `Bool`. MiniZinc tries first. `proven (bounded domain, MiniZinc <ver>)` means the invariant holds over the modelled domain and the modelled semantics. That label is not a proof of the emitted machine code. Signed overflow of ordinary `+`, `-`, `*`, and unary `-` is undefined in the emitted C today, and `check-contract` reports it as a `signed overflow (UB)` counterexample. A MiniZinc counterexample exits 1 and prints the values. A timeout or an unsupported body falls back to `tested (bounded)`, which checks the inputs with a bounded interpreter and the compiled program, using the range, seed, and count in `contracts/check-contract.json`.

The facts file is a JSON object with `domains` and `facts`. Each domain name maps to a list of member strings. Each fact name maps to a list of rows `{"args": [...], "value": ...}`. Later PRs add fact extractors for the emitted C and the binary.

```sh
./lemma check-contract contracts/examples/lines.lmi --facts contracts/examples/lines.facts.json
```

`./lemma check-contract contracts/examples/math.lmi --program contracts/examples/math.lm` is the program-mode example. CI records that run as report-only while `add_comm` fails with a signed overflow counterexample.

1. Build and run the hello program.

```sh
./lemma build examples/hello.lm -o hello
./hello
rm -f hello
```

Why: this shows that parse, `verify`, C emission, and the system C compiler work together.

2. Build programs that import another module.

```sh
./lemma build examples/calc.lm -o calc
./calc
./lemma build examples/shapes.lm -o shapes
./shapes
rm -f calc shapes
```

Why: this shows `.lm` files, matching `.lmi` files, and `use` imports.

3. Confirm that a type error stops the build.

```sh
if ./lemma build examples/bad.lm -o bad; then
  echo "examples/bad.lm compiled" >&2
  exit 1
fi
test ! -e bad
```

Why: `verify` rejects a boolean stored in an `i32` before any binary is written.

4. Print an interface as LaTeX.

```sh
./lemma latex examples/geom.lmi
./lemma latex --json examples/math.lmi
```

Why: a person can read the same interface tree that `verify` checks.

5. Import a `.tex` file.

```sh
./lemma load tests/tex/forms.tex
./lemma latex examples/geom.lmi > geom.tex
./lemma load geom.tex
rm -f geom.tex
```

Why: a paper can carry the same interface that a native `.lmi` file carries.

6. Rewrite ASCII words and escapes to Unicode.

```sh
work=$(mktemp -d)
cp tests/fixtures/fmt_ascii.lmi "$work/fmt_ascii.lmi"
./lemma fmt "$work/fmt_ascii.lmi"
grep -q '∀' "$work/fmt_ascii.lmi"
rm -rf "$work"
```

Why: Unicode is the stored syntax. `fmt` rewrites the file in place and prints nothing.

7. Dump tokens and the parse tree.

```sh
./lemma tokens examples/hello.lm
./lemma parse examples/hello.lm
./lemma parse examples/geom.lmi
```

Why: these dumps are the parity surface with Stage-0.

8. Build Stage-0 and dump the same files.

```sh
cd stage0
cargo build --release
./target/release/lemma0 tokens ../examples/hello.lm
./target/release/lemma0 parse ../examples/hello.lm
```

Why: `lemma0` is the second compiler in the Diverse Double-Compiling check ([#11](https://github.com/p10ns11y/lemma/issues/11)). The Python compiler stays the main compiler.

9. Keep the generated C.

```sh
work=$(mktemp -d)
./lemma build examples/hello.lm -o "$work/hello" --emit-c "$work/hello.c"
test -s "$work/hello.c"
"$work/hello"
rm -rf "$work"
```

Why: `--emit-c` writes the C that `cc` compiled. The default build still deletes that temporary C.

## Test runner

`lemma test` finds `fn test_*() -> bool` functions, builds one binary per file through the C backend, compiles with `cc`, runs each test, and reports pass, fail, and time.

```mermaid
flowchart LR
  D["discover test_*"] --> E["emit C"]
  E --> C["cc"]
  C --> R["run"]
  R --> P["report"]
```

A test is a function whose name starts with `test_`, takes no parameters, and returns `bool`. The runner looks in `.lm` files. A directory walk skips `stage0`, `.git`, and `node_modules`. A parse or read error in a discovered file is a failure. A file may omit `main`; the runner supplies `fn main() -> i32` for `verify`. Each file becomes one binary whose `main` reads the test name from `argv` and returns 0 for `true` or 1 for `false`. `--filter <pattern>` keeps tests whose path or name contains the pattern. Any failure, including a build error, makes `lemma test` exit non-zero.

```sh
./lemma test tests/lm/pass.lm
./lemma test tests/lm/pass.lm --filter test_add
if ./lemma test tests/lm/fail.lm; then
  echo "tests/lm/fail.lm passed" >&2
  exit 1
fi
```

## Benchmarks

`python3 bench/run` measures a small corpus in `bench/corpus`. Each Lemma program has a hand-written C equivalent. The script records front-end time (load, `verify`, C emit), check time (`verify` alone), `cc` time, Lemma runtime, and hand-written C runtime. It builds both sides twice: once with the existing flags and no `-O` option (`-O0`), and once with those flags plus `-O2`. It takes the median of the run count in `bench/config.json` and writes JSON plus a Markdown table for each profile.

The CI bench job keeps those absolute times in the job log, the job summary, and the tables below. Absolute times never fail the job. The only fail signals are ratios measured on the same runner in the same job: Lemma runtime over hand-written C runtime, per program and per profile (`-O0`, `-O2`), and front-end time over a fixed calibration step timed in the same job. `bench/baseline.json` stores those ratios. A ratio fails only when it grows by more than 10%, and a confirmation rerun in the same job shows the same rise. The Lemma-to-C ratio counts toward failure only when the hand-written C runtime in that run is at least `ratio_min_c_runtime_ms` in `bench/config.json` (5 ms). Below that, process start-up takes most of both runtimes, so the ratio stays in the report and never fails the job. Today only `mix_points` runs long enough to count. The front-end signal is the summed front-end time of all programs over the calibration step, per profile. Each program's front end takes under 3 ms, so its own ratio stays in the report only.

The calibration step is a deterministic integer loop with no I/O. Each of `calibration_iterations` in `bench/config.json` (500000) does `acc = (acc + i * 3) ^ (acc >> 1)` and keeps the low 32 bits. The job takes the median of the same run count used for the other timings. Front-end time divided by that median is the front-end ratio. A uniformly slower runner raises every absolute time together and leaves the ratios unchanged. The run count is 31 so each median sits on a larger sample.

`-O0` compares unoptimized code. `-O2` is closer to real builds.

The `-O0` table below is from the CI bench job on 1 January 2027. Runner: ubuntu-latest, image ubuntu-26.04 version 20261220.41.1 (Ubuntu 26.04.1 LTS). Machine class: Linux x86_64, 4 CPU. Median of 31 runs. Times are milliseconds.

| Program | Front end (ms) | Check (ms) | cc (ms) | Runtime (ms) | Hand-written C runtime (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| calc | 1.591 | 0.286 | 32.843 | 0.671 | 0.506 |
| hello | 0.383 | 0.070 | 31.015 | 0.682 | 0.496 |
| mix_points | 1.192 | 0.221 | 35.230 | 155.924 | 121.688 |
| range_sum | 0.479 | 0.088 | 31.590 | 0.792 | 0.623 |
| shapes | 2.870 | 0.529 | 35.874 | 0.649 | 0.497 |

The `-O2` table below is from the CI bench job on head `895f7f4`, 1 January 2027. Runner: ubuntu-latest, image ubuntu-26.04 version 20261220.41.1 (Ubuntu 26.04.1 LTS). Machine class: Linux x86_64, 4 CPU. Median of 31 runs. Times are milliseconds.

| Program | Front end (ms) | Check (ms) | cc (ms) | Runtime (ms) | Hand-written C runtime (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| calc | 1.415 | 0.213 | 33.078 | 0.676 | 0.583 |
| hello | 0.304 | 0.050 | 31.486 | 0.655 | 0.580 |
| mix_points | 1.055 | 0.175 | 43.431 | 77.847 | 77.199 |
| range_sum | 0.459 | 0.067 | 35.546 | 0.744 | 0.620 |
| shapes | 2.575 | 0.390 | 36.741 | 0.678 | 0.591 |

`mix_points` walks 1,500,000 struct values and prints a checksum. The Lemma binary and the hand-written C twin both print `36294824` at `-O0` and at `-O2`. At `-O0`, Lemma runtime is 155.924 ms and hand-written C runtime is 121.688 ms, a Lemma-to-C ratio of 1.281. At `-O2`, Lemma runtime is 77.847 ms and hand-written C runtime is 77.199 ms, a Lemma-to-C ratio of 1.008.

```sh
python3 bench/run
```

Why: this records compile and runtime medians for the corpus.

## What Lemma solves better

Lean, F\*, Dafny, Idris, Coq/Rocq, Ada/SPARK, and Rust are far ahead on proofs, ecosystems, and production compilers. Lemma has no proof engine yet. `verify` does typechecking and scope checks.

| Language | Far ahead today | Lemma today |
| --- | --- | --- |
| Lean 4 | Proof assistant, library, compiled compiler | No proof engine |
| F\* | Dependent types, SMT, extraction | Typecheck and scope checks |
| Dafny | Automatic SMT verification | Specs are typechecked, then erased |
| Idris 2 | Dependent types and totality | No dependent types |
| Coq/Rocq | Interactive proofs | No proof engine |
| Ada/SPARK | Industrial contracts and proofs | Contracts exist; proofs do not |
| Rust | Ownership, ecosystem, production compiler | C backend; no borrow checker |

| Claim | Status | Evidence |
| --- | --- | --- |
| Contracts live in a separate `.lmi` in math notation: Unicode, ASCII words, LaTeX escapes, `notation`, `lemma latex`, `.tex` import | built | `examples/geom.lmi`, `src/lemma/lex.py`, `src/lemma/escape.py`, `src/lemma/notation.py`, `src/lemma/latex.py`, `src/lemma/teximport.py`, `tests/test_lemma.py` |
| The same tree renders for people and checks for machines | built | `lemma latex` prints the tree; `verify_interface` checks it; `test_tex_roundtrip` in `tests/test_lemma.py` |
| A small core planned to self-host and compile through a seed | planned | [#11](https://github.com/p10ns11y/lemma/issues/11) |
| Designed so "SI proposes, rules decide, a person signs" can be checked | planned | [visualizer #113](https://github.com/p10ns11y/visualizer/issues/113) |
| Bounded big operators, `first` as the only early exit, `forever` only at the entry point, measured recursion, and `escape` with a module opt-in | built | `src/lemma/parse.py`, `src/lemma/check.py`, `src/lemma/emit.py`, `docs/WHILE.md`, `tests/test_lemma.py` |
| `⋃`, dropping a proved overflow check, accumulator tuples, linear types, a CI escape-count check with signed approval, and a Rust `.tex` importer | planned | [#13](https://github.com/p10ns11y/lemma/issues/13) |

## Where it shines

- First use is the kingsparrow stack ([visualizer #113](https://github.com/p10ns11y/visualizer/issues/113)). [visualizer #109](https://github.com/p10ns11y/visualizer/issues/109) names L0 as keys and approvals. Lemma is the language under that stack.
- SI agents can generate building blocks and a person can sign them. That path is planned. `verify` is the seam in `src/lemma/check.py`. Proofs and signatures stay planned.
- Math-heavy specs can live next to papers. `lemma latex` and `lemma load` cover the documented LaTeX subset. See `tests/tex/forms.tex`.
- Small static freestanding binaries are planned. The C backend writes a hosted binary through `cc`.

## How it extends

```mermaid
flowchart TD
  LM[".lm source"] --> TREE["one tree"]
  LMI[".lmi interface"] --> TREE
  TEX[".tex import"] --> TREE
  NOT["notation"] --> TREE
  TREE --> VER["verify"]
  VER --> CBE["C backend built"]
  VER --> ZERO["zerolang with zero prove next"]
  VER --> WASM["Wasm seed candidate 11"]
  VER --> LLVM["LLVM or MLIR candidate"]
  VER --> EXPORT["proof export to Lean candidate"]
  PY["lemma Python"] -.-> PAR["Python and Rust parity"]
  RS["lemma0 Rust"] -.-> PAR
```

Front ends `.lm`, `.lmi`, `.tex` import, and `notation` feed one tree. The tree goes to `verify`, then to backends. The C backend exists today. zerolang with `zero prove` for memory and termination is next. A direct Wasm seed, LLVM/MLIR, and proof export to Lean or another proof assistant are candidates that branch from `verify`. The Wasm seed is the path in [#11](https://github.com/p10ns11y/lemma/issues/11).

Python `lemma` and Rust `lemma0` already match on `tokens` and `parse`. See `tests/diff_tokens.sh` and `tests/diff_parse.sh`. `tests/ddc.sh` builds each bench corpus program with both compilers and compares normalized C plus binary output. Named skips live in `tests/ddc_skips.txt`.
