# C rules coverage

This table maps every C-related rule from the four source skills to exactly one class:

- **(a)** an `.lmi` invariant, with its file and its bad-case test
- **(b)** enforced elsewhere, with a pointer
- **(c)** skill-only, with the reason it cannot be checked here

Facts for (a) come from `lemma c-facts` (the Python emitter) and from `check-bin`. The checker does not parse C text. `contracts/c_legible.lmi` is report-only in CI until every corpus program holds. `contracts/ebpf_style.lmi` is required. The bad-case tests still run.

## Sources

| Source | Link | Commit |
| --- | --- | --- |
| write-legible-c | [7etsuo/write-legible-c](https://github.com/7etsuo/write-legible-c) `references/c-standard.md` §1–18 and the §14 checklist; MIT | `2f624ed0298702354dffd9aa9900df24ce286ed2` |
| programmable-flow-protection | [cloudflare/skills `skills/programmable-flow-protection`](https://github.com/cloudflare/skills/tree/a2a6b8909fefcc5324a6f62ffe7b8909a7e602fa/skills/programmable-flow-protection) | `a2a6b8909fefcc5324a6f62ffe7b8909a7e602fa` |
| craft | skill snapshot `craft` version 0.1.0, including `references/thresholds.md` and `references/acceptance.md` | no public commit on the snapshot |
| mvu-refactor-plan | [p10ns11y/skills `mvu-refactor-plan`](https://github.com/p10ns11y/skills/blob/329a03bf214f1b7988d65311a86aa5f638b1cbfa/mvu-refactor-plan/SKILL.md) | `329a03bf214f1b7988d65311a86aa5f638b1cbfa` |

The PFP skill points at the Cloudflare write-programs page for C-to-eBPF constraints. Those constraints are listed under PFP below and cited to the same skill commit.

## write-legible-c

| Id | Rule | Class | Where |
| --- | --- | --- | --- |
| W1 | `.c` file order: comment, includes, constants, types, prototypes, public definitions, static definitions | (a) | `contracts/c_legible.lmi` invariant `layout`; bad case `contracts/c_legible/layout.bad.facts.json`. Corpus still fails: helpers are emitted before types. |
| W2 | `.h` file holds guard, includes, constants, types, prototypes only | (c) | The emitter writes one `.c` file and no header. |
| W3 | No naked literals except 0 and 1 | (a) | `contracts/c_legible.lmi` invariant `literals`; bad case `contracts/c_legible/literals.bad.facts.json`. Corpus still fails: many literals are bare `INT32_C` values. |
| W4 | `enum` for related integer constants; `#define` only for strings and conditional compilation | (c) | `c-facts` records whether a literal is named, not whether the name is an enum or a define. |
| W5 | Units go in the constant name | (c) | Unit meaning is not a fact the emitter records. |
| W6 | Derived values are computed, never restated | (c) | Requires reading the constant expressions, which this checker does not do from C text. |
| W7 | One definition site per constant | (c) | Needs a whole-program name index the emitter does not yet export. |
| W8 | External and static symbols carry the module prefix | (a) | `contracts/c_legible.lmi` invariant `prefixed`; bad case `contracts/c_legible/prefixed.bad.facts.json`. `main` is the hosted exception. |
| W9 | Functions are verb_object; predicates start with `is_` or `has_` and are never negated | (c) | Name quality is not a finite fact. |
| W10 | Lifetime pairs `_create`/`_destroy`, `_init`/`_deinit`, `_open`/`_close` | (c) | Lemma C does not use those ownership APIs. |
| W11 | Sanctioned abbreviations only: `buf`, `len`, `ctx`, `cfg`, `idx` | (c) | Abbreviation policy is a naming judgment. |
| W12 | Variable name length scales with distance between declaration and last use | (c) | Needs live-range analysis the emitter does not export. |
| W13 | Precise names beat verbose names | (c) | Name quality is not a finite fact. |
| W14 | One job per function; a contract comment with "and" means split | (c) | "One job" is a reading of intent, not a fact. |
| W15 | Target 15 lines; hard cap 40 | (a) | `contracts/c_legible.lmi` invariant `short`; bad case `contracts/c_legible/short.bad.facts.json`. Corpus still fails: some generated `main` functions exceed 40 lines. |
| W16 | Maximum nesting depth 2 | (a) | `contracts/c_legible.lmi` invariant `shallow`; bad case `contracts/c_legible/shallow.bad.facts.json`. |
| W17 | Parameter order: context, outputs, inputs; buffer beside length | (c) | Emitted signatures follow Lemma types, not this C API order. |
| W18 | Maximum 4 parameters | (c) | `c-facts` does not yet record parameter counts. |
| W19 | No static variables inside functions except `static const` tables | (c) | The emitter does not record function-local static storage. |
| W20 | Every function is an orchestrator, a leaf, or an adapter | (c) | Altitude is a design classification. |
| W21 | Name test: inline a helper whose name only paraphrases its body | (c) | Requires judging the name against the body. |
| W22 | Cognitive complexity target 8, hard cap 15 | (c) | `c-facts` records nesting depth, not Sonar cognitive complexity. |
| W23 | Early return over else chains | (c) | Control-flow shape is not a current fact. |
| W24 | No `goto` | (a) | `contracts/c_legible.lmi` invariant `no_goto`; bad case `contracts/c_legible/no_goto.bad.facts.json`. |
| W25 | A `goto` whose label only returns is banned | (a) | Same `no_goto` invariant: the emitter records any `goto`. |
| W26 | Narrow cleanup-`goto` exception with a justifying comment | (c) | The exception needs a comment and a resource count. |
| W27 | Every `switch` case ends in `break` or `fallthrough`; `default` is present | (c) | Emitted C does not use `switch` today, and `c-facts` does not record cases. |
| W28 | A loop body over 10 lines becomes a named function | (c) | `c-facts` records whether a loop is bounded, not the body length. |
| W29 | Every loop has a statically evident upper bound, or a nonterminating marker | (a) | `contracts/c_legible.lmi` invariant `loops`; bad case `contracts/c_legible/loops.bad.facts.json`. |
| W30 | No recursion, direct or indirect | (a) | `contracts/c_legible.lmi` invariant `no_recursion`; bad case `contracts/c_legible/no_recursion.bad.facts.json`. Lemma recursion is compiled to a measured check, and the C call graph must stay acyclic. |
| W31 | No side effects in conditions; no assignment in `if`; ternaries only for simple selection | (c) | Expression shape is not a current fact. |
| W32 | Every fallible function returns a module status enum; success is 0 and named | (c) | Lemma traps or returns `i32`; it does not emit status enums. |
| W33 | One status enum per module, values prefixed | (c) | Same: no status enum is emitted. |
| W34 | Never return `bool` from a function that can fail more than one way | (c) | Failure is a trap, not a bool return. |
| W35 | Every fallible call is checked and status propagates | (b) | Overflow, bounds, and option traps in the emitted helpers; see `docs/wasm.md` and the trap tests in `tests/test_lemma.py`. |
| W36 | Minimize producers per error value | (c) | Needs a producer count per panic string. |
| W37 | Fixed-width types; `size_t` for sizes; bare `int` only when an API forces it | (b) | `scripts/strict_c.py` compiles with `-Wconversion -Werror`. |
| W38 | `const` on every pointer parameter the function does not write through | (c) | `c-facts` does not record pointer constness. |
| W39 | Struct fields grouped; invariants documented above the struct | (c) | Field grouping and comments are not facts. |
| W40 | Opaque structs only at true library boundaries | (c) | Lemma emits complete layouts. |
| W41 | Unions tagged; variables initialized; designated initializers | (c) | The emitter does not record initializer form. |
| W42 | Declare every object at the smallest scope, at the latest point | (c) | Scope placement is not a current fact. |
| W43 | One dereference per expression | (c) | Expression shape is not a current fact. |
| W44 | Function pointers only as entries in `static const` dispatch tables | (a) | `contracts/c_legible.lmi` invariant `no_indirect`; bad case `contracts/c_legible/no_indirect.bad.facts.json`. The emitter records a call whose callee is not a direct name. |
| W45 | Public entry points validate arguments and return `ERR_ARG` | (c) | Lemma `main` takes no arguments. |
| W46 | Internal helpers assert invariants and do not re-validate | (c) | Emitted helpers trap; they do not use `assert`. |
| W47 | Assertion density, including two asserts per function | (c) | The emitted C has no `assert` calls. |
| W48 | Macro hygiene: uppercase, parenthesized, `do { } while (0)` | (c) | The emitter writes no function-like macros. |
| W49 | No macro contains `return`, `goto`, `break`, or `continue`, except `MODULE_TRY` | (c) | Same: no such macros are emitted. |
| W50 | `TRY` only in functions that acquire nothing | (c) | No `TRY` macro is emitted. |
| W51 | Prefer `static inline` over function-like macros | (b) | Arithmetic helpers are emitted as `static inline`; see `tests/golden/emit/calc.c`. |
| W52 | Logic never appears twice | (c) | Duplication needs a semantic compare the checker does not run. |
| W53 | A string literal used twice becomes a define | (c) | String reuse is not a current fact. |
| W54 | Contract comment above every prototype | (c) | Comment presence is not a fact from the emitter structures used today. |
| W55 | Comments say why, never what | (c) | Comment quality is a reading. |
| W56 | No commented-out code | (c) | Requires scanning comment text. |
| W57 | 4-space indent, no tabs, 100-column limit | (c) | Formatting is not a current fact. The emitter uses 4-space indent. |
| W58 | One statement per line; one declaration per line | (c) | Some emitted trap lines still hold more than one statement. |
| W59 | Function brace on its own line; control-flow braces on the same line | (c) | Brace style is not a current fact. |
| W60 | A single-statement guard may omit braces | (c) | Brace policy is not a current fact. |
| W61 | Clean under `-Wall -Wextra -Werror -Wconversion -Wshadow` | (b) | `scripts/strict_c.py` and the `strict-c` CI job. |
| W62 | C11 minimum; no compiler extensions without a wrapping macro and a comment | (b) | `scripts/strict_c.py` uses `-std=c11 -pedantic-errors`. The emitter uses `__builtin_*_overflow` and `always_inline`; those extensions are required for the overflow traps. |
| W63 | Checklist: name any literal that is not 0 or 1 | (a) | Same as W3, invariant `literals`. |
| W64 | Checklist: split a function over 40 lines or nested past depth 2 | (a) | Same as W15 and W16, invariants `short` and `shallow`. |
| W65 | Checklist: split a function whose contract comment contains "and" | (c) | Same as W14. |
| W66 | Checklist: remove or justify any `goto` | (a) | Same as W24, invariant `no_goto`. |
| W67 | Checklist: every fallible call checked and propagated | (b) | Same as W35. |
| W68 | Checklist: prototypes at the top, matching every definition | (c) | The emitter writes prototypes before definitions; `c-facts` does not record prototype order. |
| W69 | Checklist: reduce producers of each new error value toward one | (c) | Same as W36. |
| W70 | Checklist: extract logic pasted twice | (c) | Same as W52. |
| W71 | Checklist: struct a parameter list past 4 | (c) | Same as W18. |
| W72 | Checklist: header exposes only what callers need | (c) | Same as W2: no header is emitted. |
| W73 | Checklist: a function must not mix helper calls with inline logic | (c) | Same as W20. |
| W74 | Checklist: inline a helper whose name paraphrases its body | (c) | Same as W21. |
| W75 | Checklist: no `TRY` in a function that acquires anything | (c) | Same as W50. |
| W76 | Checklist: parameter order context, outputs, inputs | (c) | Same as W17. |
| W77 | Checklist: bound every loop or mark it nonterminating | (a) | Same as W29, invariant `loops`. |
| W78 | Checklist: convert recursion to a bounded worklist loop | (a) | Same as W30, invariant `no_recursion`. |
| W79 | Checklist: a state-mutating leaf with zero asserts must state the invariant | (c) | Same as W47. |
| W80 | §15 skeleton is the greenfield pattern | (c) | A pattern to copy, not a checkable predicate. |
| W81 | §16 near-miss test: duplicated mutation, data as control flow, interleaved concepts, declaration before first value | (c) | Needs a design review of the function. |
| W82 | §17 repository rules: short `AGENTS.md`, decision tables, examples, no rotting path maps, tests as the feedback loop | (c) | Repository process, not a property of emitted C. |
| W83 | §18 provenance explains why a rule exists | (c) | Provenance is documentation, not a check. |
| W84 | Read the standard before a C change; follow the work order; document deviations; do not claim unchecked compliance | (c) | Agent process from `SKILL.md`. |

## programmable-flow-protection

| Id | Rule | Class | Where |
| --- | --- | --- | --- |
| P1 | Prefer the current PFP docs and `pfp-tools` headers over memory | (c) | Retrieval instruction for a Cloudflare program, not Lemma C. |
| P2 | Build with the upstream Makefile and clang 18 | (c) | PFP toolchain. Lemma uses `cc` and `scripts/strict_c.py`. |
| P3 | Tag each drop reason with `set_network_analytics_tag` | (c) | PFP runtime API. Lemma programs are not PFP programs. |
| P4 | Report the verifier result and what stays unproven until real traffic | (c) | Reporting duty. The lesson that safe is not the same as correct stays skill-only. |
| P5 | Ask before an account change; show the exact request; read the token from the environment | (c) | Account operation, not a C property. |
| P6 | Do not pass when `set_challenge` is rate limited; drop with its own tag; call it only on the drop path | (c) | PFP challenge semantics. |
| P7 | Validate packet format before challenging or writing state for an unknown source | (c) | PFP state and packet checks. |
| P8 | Do not rely on per-source-IP limits; use protocol checks and per-flow state | (c) | PFP capacity rule. |
| P9 | Do not test a challenge program in monitoring mode | (c) | PFP deploy mode. |
| P10 | Do not update a program in place; upload a separate program and move rules one at a time | (c) | PFP deploy rule. |
| P11 | Do not rely on the global rule; match only the prefixes and ports the program handles | (c) | PFP rule placement. |
| P12 | Keep a program slot free for rollback | (c) | PFP account limit. |
| P13 | Skill feedback needs user approval and must omit secrets | (c) | Process for filing skill issues. |
| P14 | Bound every loop so the verifier can prove termination | (a) | Same bound as W29, invariant `loops` in `contracts/c_legible.lmi`. |
| P15 | Keep each function within 2 KiB of stack; at most four functions in a call chain | (a) | `contracts/ebpf_style.lmi` invariants `stack` and `chain`; bad cases `contracts/ebpf_style/stack.bad.facts.json` and `contracts/ebpf_style/chain.bad.facts.json`. The same facts are also invariants in `contracts/c_legible.lmi`. |
| P16 | No unbounded memory; no large stack arrays; no variable-index stack writes in a loop | (c) | The stack cap bounds declared locals. Variable-index stack writes are not a fact the emitter records. |
| P17 | No C library in a PFP program; helper calls only | (b) | `check-bin` rejects an undefined dynamic symbol that is not on `config/check-bin-allowlist.toml`. |
| P18 | Warnings are errors, including `-Wconversion` | (b) | `scripts/strict_c.py`. |
| P19 | No inline assembly | (b) | `check-bin` rejects `syscall`, `sysenter`, and `int 0x80` in executable sections. |
| P20 | Initialize buffers; pass valid pointers to helpers | (c) | Pointer validity is not a current fact. |
| P21 | Check packet bounds against `data_end`; do not trust packet length fields | (c) | Lemma C does not parse packets. |
| P22 | Verifier-friendly control: no indirect calls | (a) | `contracts/ebpf_style.lmi` invariant `no_indirect`; bad case `contracts/ebpf_style/no_indirect.bad.facts.json`. |
| P23 | No recursion | (a) | Same as W30, invariant `no_recursion`. |
| P24 | A verifier pass proves safety, not that the verdict is correct | (c) | Correctness of a decision is not a C shape check. |
| P25 | Helper allowlist | (a) | `contracts/ebpf_style.lmi` invariant `helpers`; bad case `contracts/ebpf_style/helpers.bad.facts.json`. Facts are the undefined dynamic symbols `check-bin` reads, marked allowed from `config/check-bin-allowlist.toml`. |

## craft

| Id | Rule | Class | Where |
| --- | --- | --- | --- |
| K1 | Specifier writes Gherkin, a QA procedure, and optional `LAWS.bend` before a coder runs | (c) | Process order. Lemma tests are not generated from that chain. |
| K2 | CRAP and mutation score come from the tools, on functions the change touched | (b) | Liturgy Guard `crap` and `mutate` layers: `scripts/liturgy_crap.py`, `scripts/liturgy_mutate.py`. |
| K3 | Boy-scout cleanup stays inside the touched files | (c) | Diff scope is a review judgment. |
| K4 | One reason to change per module | (c) | Module purpose is a design judgment. |
| K5 | This skill does not merge | (c) | Process rule. |
| K6 | C and C++ CRAP uses clang AST complexity and gcov coverage | (c) | Liturgy CRAP scores Python functions in `src/lemma`, not emitted C via clang and gcov. |
| K7 | Agent CRAP maximum 6, try 8 at most; human CRAP below 4 | (c) | Lemma's CRAP cap is `config/liturgy-guard.json` `max_crap` 125 on the compiler, a different budget. |
| K8 | Mutation minimum 0.95 | (c) | Lemma's mutation floor is `min_score` 0.74 on `check.py` and `emit.py`. |
| K9 | Acceptance files land with or before the first production file | (c) | Commit-order check from `references/acceptance.md`. |
| K10 | When `LAWS.bend` exists, `PROOF.bend` imports it and the proof check must pass | (c) | Bend proofs are outside this repository. |
| K11 | QA runs as a script in a fresh context; the card comes after QA | (c) | Process rule. |

## mvu-refactor-plan

| Id | Rule | Class | Where |
| --- | --- | --- | --- |
| M1 | Read the attached plan and existing `CMakeLists.txt`, model, and app entry points | (c) | Lemma has no CMake or elomaxz MVU tree. |
| M2 | Grep for symbols mentioned in the plan before moving files | (c) | Refactor process. |
| M3 | Implement in small steps: CMake, headers, `.c`, build after each chunk | (c) | Refactor process. |
| M4 | Run the build and fix compiler errors before the next step | (b) | `scripts/strict_c.py` and `./lemma build` fail the compile. The step order itself stays a process rule; the compile check is the enforceable part. |
| M5 | Update README and license only after the core build passes | (c) | Docs process. |
| M6 | Follow elomaxz naming and MVU boundaries; do not invent a parallel architecture | (c) | Lemma C is emitted, not an MVU application. |
| M7 | Prefer minimal diffs; no drive-by reformat of unrelated C files | (c) | Diff scope is a review judgment. |
| M8 | If ColumnLimit breaks signatures, fix layout in context; do not truncate identifiers | (c) | Formatting judgment. |
| M9 | Done when the build succeeds and plan items are addressed or deferred with a reason | (c) | Process rule. |

## Current corpus

`python3 scripts/c_legible_ci.py` is report-only. The corpus holds `shallow`, `no_recursion`, `no_goto`, `prefixed`, `loops`, `stack`, `chain`, and `no_indirect`. It still fails `short`, `literals`, and `layout`. Those three stay (a): the invariant and the bad-case test exist, and a later emitter change is what makes the corpus hold. `python3 scripts/ebpf_style_ci.py` is required, and the corpus holds it.
