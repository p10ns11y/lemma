# Lemma

Lemma is a small language that compiles to C. Checks run before a binary is written. A `.lmi` file is a contract: it states what must hold. Lemma checks that contract. It does not erase it.

## Pipeline

```mermaid
flowchart TD
  LM[".lm source"] --> VER["verify"]
  LMI[".lmi contract"] --> VER
  VER --> EMIT["emit C"]
  EMIT --> CC["cc"]
  CC --> BIN["binary"]
  VER --> DDC["DDC with Rust lemma0"]
  VER --> FACTS["check-contract: facts"]
  VER --> MZN["check-contract: MiniZinc"]
  BIN --> CBIN["check-bin"]
  BIN --> LEAF["zerolang verify-leaf"]
  BIN --> BENCH["bench ratios"]
```

`verify` typechecks the program and matches each `.lm` definition to its `.lmi` signature. DDC means Diverse Double-Compiling: Python `lemma` and Rust `lemma0` build the same program, and the results must match. `check-contract` tests each invariant against a facts table. With `--program`, it asks MiniZinc, a constraint solver, whether an invariant over pure arithmetic functions can fail. `check-bin` inspects a linked x86-64 binary. zerolang `verify-leaf` reports on small machine-code routines. Bench ratios compare Lemma runtime with hand-written C on the same runner.

## Install

Install Python 3, a C compiler named `cc` or `gcc`, and `objdump`. Clone this repository. Run every command from the repository root.

## Quick start

```sh
./lemma build examples/hello.lm -o hello
./hello
./lemma check-contract contracts/examples/lines.lmi --facts contracts/examples/lines.facts.json
./lemma check-bin hello
rm -f hello
```

## Where Lemma helps

| Domain | What Lemma gives | Status | See |
| --- | --- | --- | --- |
| Checked arithmetic and business rules in C libraries | `check-contract` over facts, and overflow traps in `sum` and `prod` folds and in ordinary `+`, `-`, `*`, and unary `-` unless range analysis proves the result fits | works today | [check-contract](docs/check-contract.md) |
| Contracts for generated C that follows write-legible-c | A `.lmi` contract beside generated C | in progress | [write-legible-c](https://github.com/7etsuo/write-legible-c) |
| Machine-code safety checks on binaries | `check-bin` and the zerolang leaf report | works today | [check-bin](docs/check-bin.md), [zerolang](docs/zerolang.md) |
| Solver-backed checks for hard constraint problems through MiniZinc | Invariants over pure arithmetic functions. Overflowing inputs trap and are excluded | works today | [program functions](docs/REFERENCE.md#program-functions) |
| Visualizer verification layers | Checks that sit under the Visualizer stack | in progress | |
| Flow graphs from XState machines | `check-flow` extracts facts and checks that every state is reachable, can reach a final state, and names a known target | works today | [check-contract](docs/check-contract.md) |
| Layout boxes from facts | `check-contract` checks that every child box stays inside its parent and that sibling boxes do not overlap | works today | [check-contract](docs/check-contract.md) |
| Dependency and extract audits for JS/Wasm in p10ns11y/imm | Contract checks on audited extracts | planned | [imm](https://github.com/p10ns11y/imm) |
| Wasm | Emitted C for the bench corpus builds with wasi-sdk and matches native stdout and exit code under wasmtime. Trap programs fail with the same panic line | works today | [wasm](docs/wasm.md) |
| Wasm modules with an exact import contract | A Wasm seed with a stated import list | planned | [#11](https://github.com/p10ns11y/lemma/issues/11) |
| eBPF-style packet filters | An idea: packet filters in the style of Cloudflare programmable flow protection | planned | [Cloudflare](https://developers.cloudflare.com/ddos-protection/advanced-ddos-systems/programmable-flow-protection/) |
| elomaxz MVU C apps | Contracts for Model-View-Update C apps | planned | [elomaxz](https://github.com/p10ns11y/elomaxz) |
| Teaching and the self-hosting compiler | A self-hosted lexer in Lemma | in progress | [lexer.lm](selfhost/lexer.lm), [#2](https://github.com/p10ns11y/lemma/issues/2) |
| SI-written code that must prove its own claims | An agent's output is accepted only with a contract label. Facts work today | works today | [check-contract](docs/check-contract.md) |

SI writes the code. A contract label is the `check-contract` result.

## Docs

- [Overview](docs/overview.md)
- [Usage](docs/usage.md)
- [Syntax](docs/REFERENCE.md)
- [Migrating `while`](docs/WHILE.md)
- [check-contract](docs/check-contract.md)
- [C rules](docs/c-rules.md)
- [check-bin](docs/check-bin.md)
- [Diverse Double-Compiling](docs/ddc.md)
- [Benchmarks](docs/bench.md)
- [zerolang](docs/zerolang.md)
- [Wasm](docs/wasm.md)
- [Reading](docs/reading/README.md)
