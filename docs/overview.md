# Overview

Lemma is a general-purpose verified language. Its first use is the kingsparrow stack. Source files use `.lm`. Interface files use `.lmi`.

The compile pipeline is: the front end loads and parses, `check` runs `verify`, the compiler emits C, `cc` builds a binary, and the binary runs.

The North Star intent is [visualizer #113](https://github.com/p10ns11y/visualizer/issues/113). The staged compiler roadmap is [lemma #2](https://github.com/p10ns11y/lemma/issues/2). LaTeX input is [lemma #7](https://github.com/p10ns11y/lemma/issues/7). Bootstrap without a long-lived intermediate compiler is [lemma #11](https://github.com/p10ns11y/lemma/issues/11).

Syntax lives in [docs/REFERENCE.md](REFERENCE.md).

# What Lemma is

Lemma compiles a small imperative language to C. `verify` in `src/lemma/check.py` typechecks the program, checks that each name is initialised before use, and checks that every `.lm` definition matches its `.lmi` signature. Proofs sit after that seam.

A `.lmi` file holds public signatures, `axiom` and `invariant` contracts, and `notation`. A `.lm` file holds the definitions. `lemma latex` prints the checked interface tree. `lemma load` reads that LaTeX subset back into the same tree.

# What Lemma solves better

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
| Bounded big operators, `first` as the only early exit, `forever` only at the entry point, measured recursion, and `escape` with a module opt-in | built | `src/lemma/parse.py`, `src/lemma/check.py`, `src/lemma/emit.py`, `WHILE.md`, `tests/test_lemma.py` |
| `⋃`, dropping a proved overflow check, accumulator tuples, linear types, a CI escape-count check with signed approval, and a Rust `.tex` importer | planned | [#13](https://github.com/p10ns11y/lemma/issues/13) |

# Where it shines

- First use is the kingsparrow stack ([visualizer #113](https://github.com/p10ns11y/visualizer/issues/113)). [visualizer #109](https://github.com/p10ns11y/visualizer/issues/109) names L0 as keys and approvals. Lemma is the language under that stack.
- SI agents can generate building blocks and a person can sign them. That path is planned. `verify` is the seam in `src/lemma/check.py`. Proofs and signatures stay planned.
- Math-heavy specs can live next to papers. `lemma latex` and `lemma load` cover the documented LaTeX subset. See `tests/tex/forms.tex`.
- Small static freestanding binaries are planned. The C backend writes a hosted binary through `cc`.

# How it extends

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
