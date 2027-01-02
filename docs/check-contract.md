# check-contract

`./lemma check-contract <spec.lmi> --facts <facts.json>` typechecks a contract interface and evaluates every `invariant` over the finite domains and fact tables in `facts.json`. Exit 0 prints `holds over facts`. A failed invariant exits 1 and prints one line per failure: the invariant name and, for `forall`, the binding that broke it, or for `exists`, that no witness exists in the domain. A missing fact, a value outside its domain, a negative `Nat` value, or an empty domain that is not declared `may_be_empty` exits 2. This command reports whether the invariants hold over the given facts.

The facts file is a JSON object with `domains` and `facts`. Each domain name maps to a list of member strings. Each fact name maps to a list of rows `{"args": [...], "value": ...}`. `lemma c-facts` extracts the emitted-C facts. Helper allowlist facts come from `check-bin` imports on the linked binary.

```sh
./lemma check-contract contracts/examples/lines.lmi --facts contracts/examples/lines.facts.json
```

## Program functions

`./lemma check-contract <spec.lmi> --program <module.lm>` checks invariants that call program functions over `i32`, `Nat`, or `Bool`. MiniZinc tries first. `proven (bounded domain, MiniZinc <ver>)` means the invariant holds over the modelled domain and the modelled semantics. That label is not a proof of the emitted machine code. Ordinary `+`, `-`, `*`, and unary `-` trap on signed overflow in the emitted C, except where range analysis proves the result fits in `i32`. Elision happens only when overflow is impossible, so the traps model is unchanged. `check-contract` excludes the remaining trapping inputs, the same way it excludes `/` and `%` traps. A MiniZinc counterexample exits 1 and prints the values. A timeout or an unsupported body falls back to `tested (bounded)`, which checks the inputs with a bounded interpreter and the compiled program, using the range, seed, and count in `contracts/check-contract.json`.

`./lemma check-contract contracts/examples/math.lmi --program contracts/examples/math.lm` is the program-mode example. CI requires that run. The full rules are in [REFERENCE](REFERENCE.md#program-functions).

## Flow graphs

`./lemma flow-facts <machine.json> -o <facts.json>` reads an XState v5 machine config and writes a facts file for `contracts/flow.lmi`. `./lemma check-flow <machine.json>` extracts those facts and checks the flow contract. Exit 0 prints `structural (guards assumed possible)`. That line means every flow invariant holds on the extracted graph, and every guarded transition was treated as possible. Exit 1 prints each failed invariant and its witness. Exit 2 means the machine JSON or the extracted facts are unusable, including an unsupported construct. Another repository can run the same command against this checkout and use the exit code.

The extractor flattens nested states to dotted ids such as `loading.pending`. The `State` domain contains atomic states only. A transition that targets a compound state is recorded as a transition to that compound state's `initial` child, followed until an atomic state. Relative targets follow XState v5: a bare name is resolved from the parent of the state that owns the transition, a target that starts with `.` is resolved from that owner, and a target that starts with `#` is resolved by state id. The machine root `on` map applies to an atomic state when no closer unguarded transition handles that event.

Facts:

- `initial(State) -> Bool` and `final(State) -> Bool`
- `edge(State, State) -> Bool` and `on(State, Event, State) -> Bool`
- `unknown_target(State, Event) -> Bool` for a target the extractor cannot resolve
- `reach(State, State) -> Bool`, the reflexive transitive closure of `edge`

`always` transitions are recorded under the event name `always`. A guarded transition is treated as possible. That over-approximation can add an edge that a particular guard would refuse. Facts mode has no fixpoint, so the invariant reads the `reach` table computed by the extractor.

The extractor handles these transition sources: `on`, `always`, `after`, `invoke` `onDone`, `onError`, and `onSnapshot`, and compound `onDone`. An `after` delay becomes the event `after.<delay>`. An invoke transition leaves every atomic descendant of the invoking state. A compound `onDone` leaves every final atomic descendant of that compound state and enters the resolved target. `type: "parallel"` exits 2 with `unsupported: parallel at <state id>`. `type: "history"` exits 2 with `unsupported: history at <state id>`. Any other unknown key exits 2 with `unsupported: <key> at <state id>`. Keys that do not carry transitions, such as `entry`, `exit`, `meta`, and `context`, are accepted and ignored.

```sh
./lemma check-flow contracts/examples/fetch.machine.json
```

## Layout boxes

`contracts/bbox.lmi` checks layout facts. This is facts mode only. MiniZinc is not used.

The domain is `Element`. Each element has `x`, `y`, `w`, and `h` as `Nat`. `parent(child, ancestor)` is true when `child` sits directly inside `ancestor`. A layout prover emits one row for every element and every pair, because a missing fact exits 2.

`./lemma bbox-facts <facts.json> -o <closed.json>` reads those parent rows and writes the same file with an `ancestor` table. The closure reuses the flow extractor's reflexive reach: `ancestor(child, other)` is true when some parent of `child` reaches `other`. A tree never makes an element its own ancestor. A cycle does.

`contained` requires every child box to stay inside its parent: `x_c >= x_p`, `y_c >= y_p`, `x_c + w_c <= x_p + w_p`, and `y_c + h_c <= y_p + h_p`. A child may share an edge with the parent.

`no_overlap` compares distinct elements that share a parent. Two boxes do not overlap when one is left, right, above, or below the other: `x_a + w_a <= x_b`, `x_b + w_b <= x_a`, `y_a + h_a <= y_b`, or `y_b + h_b <= y_a`. Touching edges count as no overlap. A box with `w == 0` or `h == 0` counts as no overlap, including when that box shares a point with another box.

`one_parent` allows at most one parent for each element. `no_self_parent` rejects `parent(e, e)`. `no_cycle` rejects `ancestor(e, e)`.

Facts mode already evaluates `+`, `<=`, `>=`, and `==` over `Nat` and domain values, so this contract needs no checker extension.

```sh
./lemma bbox-facts contracts/examples/bbox.facts.json -o /tmp/bbox.closed.json
./lemma check-contract contracts/bbox.lmi --facts contracts/examples/bbox.facts.json
```

## C legibility

`./lemma c-facts <module.lm> -o <facts.json>` loads the module, checks it, and asks the Python emitter to write C. While it writes, the emitter records facts from its own structures. The facts are not recovered by parsing the C text. lemma0 does not emit these facts yet. Parity with lemma0 comes later.

`./lemma check-contract contracts/c_legible.lmi --facts <facts.json>` checks the eleven invariants. CI still runs the corpus in report-only mode. Every emitted corpus program now holds. A later PR makes the check required.

The write-legible-c standard, section 1 File layout, asks for includes, then constants, then types, then prototypes, then definitions. Section 2 allows the bare integers 0 and 1. Section 4 sets a 40-line function cap and nesting depth 2. Section 5 forbids `goto` and recursion, and asks every loop to be statically bounded. The contract follows that order, with helper prototypes and helpers as one section, then functions, then `main`.

Depth counts blocks inside a function body. The function body starts at depth 0. Each `if`, `else`, `for`, `while`, and bare `{` block inside the body adds 1. The function's own braces do not count. The recorded depth is the maximum.

A line is a non-empty line of an emitted function definition, from the signature through the closing brace.

Symbols are file-scope names the emitter writes: functions, types, and enum constants. The emitter writes no macros and no globals today. Locals named `v_`, fields named `f_`, and temporaries named `t_` are not symbols. Helper parameters are not symbols. The hosted entry `main` is recorded as `hosted`, because the host requires that name.

An integer literal is a number the emitter writes, including the argument of `INT32_C` and a bare `0`, `1`, or `-1`. The value is acceptable when it is 0 or 1, or when it is written through a named constant. The emitter writes no named constants today. A trap message string is not an integer literal. `INT32_MIN` is a header macro, not an integer literal written by the emitter.

A loop is bounded when it is a range loop whose ends are integer literals, or a slice loop bounded by `len`, or when the enclosing function has a `decreases` measure.

`reach` reuses the flow closure. A function reaches another when one of its direct callees reaches that function in the reflexive closure. A self-call counts. A function does not reach itself merely because the closure is reflexive.

| Rule | Invariant | Fact | Source |
| --- | --- | --- | --- |
| Function length | `short` | `lines` | emitted definition lines |
| Nesting | `shallow` | `depth` | block depth while writing the body |
| Recursion | `no_recursion` | `reach` | call edges closed like flow `reach` |
| Goto | `no_goto` | `has_goto` | the emitter writes no `goto` |
| Symbol prefix | `prefixed` | `prefixed`, `hosted` | file-scope names written by the emitter |
| Integer literals | `literals` | `literal_ok` | integer values written by the emitter |
| File layout | `layout` | `before`, `rank` | section order while writing the file |
| Loops | `loops` | `bounded` | range ends, slice `len`, or `decreases` |
| Stack cap | `stack` | `stack` | bytes of locals and parameters the emitter declares |
| Call chain | `chain` | `chain` | longest path of program functions; emitted helpers are not counted |
| Indirect calls | `no_indirect` | `indirect` | a call whose callee is not a direct name |

```sh
./lemma c-facts examples/hello.lm -o /tmp/hello.c-facts.json
./lemma check-contract contracts/c_legible.lmi --facts /tmp/hello.c-facts.json
```

## eBPF style

`contracts/ebpf_style.lmi` checks loop bounds, a 2 KiB stack cap, a call chain of at most four functions, no indirect calls, no recursion, and a helper allowlist. Loop, stack, chain, indirect, and recursion facts come from the Python emitter through `lemma c-facts`. Helper facts come from `check-bin`: the undefined dynamic symbols of the linked binary, marked allowed when the name is on `config/check-bin-allowlist.toml`. The checker does not parse C text.

CI builds the corpus, writes those facts, and requires every checked program to hold. Each invariant has a bad-case facts file under `contracts/ebpf_style/`.

