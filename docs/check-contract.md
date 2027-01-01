# check-contract

`./lemma check-contract <spec.lmi> --facts <facts.json>` typechecks a contract interface and evaluates every `invariant` over the finite domains and fact tables in `facts.json`. Exit 0 prints `holds over facts`. A failed invariant exits 1 and prints one line per failure: the invariant name and, for `forall`, the binding that broke it, or for `exists`, that no witness exists in the domain. A missing fact, a value outside its domain, a negative `Nat` value, or an empty domain that is not declared `may_be_empty` exits 2. This command reports whether the invariants hold over the given facts.

The facts file is a JSON object with `domains` and `facts`. Each domain name maps to a list of member strings. Each fact name maps to a list of rows `{"args": [...], "value": ...}`. Later PRs add fact extractors for the emitted C and the binary.

```sh
./lemma check-contract contracts/examples/lines.lmi --facts contracts/examples/lines.facts.json
```

## Program functions

`./lemma check-contract <spec.lmi> --program <module.lm>` checks invariants that call program functions over `i32`, `Nat`, or `Bool`. MiniZinc tries first. `proven (bounded domain, MiniZinc <ver>)` means the invariant holds over the modelled domain and the modelled semantics. That label is not a proof of the emitted machine code. Signed overflow of ordinary `+`, `-`, `*`, and unary `-` is undefined in the emitted C today, and `check-contract` reports it as a `signed overflow (UB)` counterexample. A MiniZinc counterexample exits 1 and prints the values. A timeout or an unsupported body falls back to `tested (bounded)`, which checks the inputs with a bounded interpreter and the compiled program, using the range, seed, and count in `contracts/check-contract.json`.

`./lemma check-contract contracts/examples/math.lmi --program contracts/examples/math.lm` is the program-mode example. CI records that run as report-only while `add_comm` fails with a signed overflow counterexample. The full rules are in [REFERENCE](REFERENCE.md#program-functions).
