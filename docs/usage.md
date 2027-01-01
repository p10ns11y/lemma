# Usage

## Quick start

Install Python 3 and a C compiler named `cc` or `gcc`. Run every command from the repository root. CI runs every `sh` block below.

The CLI commands on `main` are `build`, `check-bin`, `check-contract`, `bbox-facts`, `c-facts`, `flow-facts`, `check-flow`, `tokens`, `parse`, `latex`, `load`, `fmt`, `escapes`, and `test`. `./lemma build` calls `verify` and stops before it writes a binary when `verify` reports an error. `./lemma build --emit-c PATH` keeps the generated C at `PATH`.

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

# Strict C compile

`python3 scripts/strict_c.py` emits C for the bench corpus, the examples that typecheck and define `main`, the wasm trap programs, and the property-test seeds in `config/liturgy-guard.json`. It compiles each file at `-O0` and at `-O2` with exactly `-std=c11 -pedantic-errors -Wall -Wextra -Werror -Wconversion -Wshadow`. gcc and clang both run when they are installed. The emitter writes an arithmetic helper or `lm_trap` only when the program calls it, so an unused `static` function does not fail `-Wunused-function`. `__attribute__((always_inline))` and `__builtin_add_overflow`, `__builtin_sub_overflow`, and `__builtin_mul_overflow` stay in the helpers that remain. gcc and clang accept those forms under `-pedantic-errors` on the compilers this job runs. `tests/strict_c/shadow.c` declares a nested local with the same name as an outer local. The script fails if that file compiles.

The ordinary `./lemma build` flags stay `-std=c11 -Wall -Wextra -Werror -Wno-unused-function -Wno-unused-variable -Wno-unused-parameter`.

```sh
python3 scripts/strict_c.py
```

# Test runner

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
