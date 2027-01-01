# check-contract

`./lemma check-contract <spec.lmi> --facts <facts.json>` typechecks a contract interface and evaluates every `invariant` over the finite domains and fact tables in `facts.json`. Exit 0 prints `holds over facts`. A failed invariant exits 1 and prints one line per failure: the invariant name and, for `forall`, the binding that broke it, or for `exists`, that no witness exists in the domain. A missing fact, a value outside its domain, a negative `Nat` value, or an empty domain that is not declared `may_be_empty` exits 2. This command reports whether the invariants hold over the given facts.

The facts file is a JSON object with `domains` and `facts`. Each domain name maps to a list of member strings. Each fact name maps to a list of rows `{"args": [...], "value": ...}`. Later PRs add bounded testing and MiniZinc for invariants over program functions, and fact extractors for the emitted C and the binary.

```sh
./lemma check-contract contracts/examples/lines.lmi --facts contracts/examples/lines.facts.json
```
