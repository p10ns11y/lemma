# Lemma Invariants and Pipeline State Model

## Why this exists

This file lists the checked invariants and the compiler pipeline state machine. Every row has a stable id and the test that proves it. The drift check fails when an id in this file has no matching test in `tests/mbt/` or `tests/pbt/`.

## Invariants

| ID | Invariant | Status | Proof |
| --- | --- | --- | --- |
| `INV-1` | Python `./lemma` and Rust `stage0/target/release/lemma0` produce the same output on well-typed programs and refuse the same ill-typed programs (DDC). | active | `tests/pbt/run_pbt.py::test_inv_1_ddc_agreement` |
| `INV-2` | Default C emitter output matches the golden files in `tests/golden/emit/`. | active | `tests/mbt/run_mbt.py::test_inv_2_golden_emit_unchanged` |
| `INV-3` | Every slice index is bounds-checked at runtime and traps out-of-bounds indices with `abort`. | active | `tests/mbt/run_mbt.py::test_inv_3_slice_bounds_checked` |
| `INV-4` | Every recursive function requires a `decreases` measure; `verify` refuses recursion without one. | active | `tests/mbt/run_mbt.py::test_inv_4_recursion_requires_decreases` |
| `INV-5` | `lemma check-contract` never passes on missing facts or undeclared empty domains. | active | `tests/mbt/run_mbt.py::test_inv_5_check_contract_rejects_missing_or_empty` |
| `INV-6` | Signed `i32` overflow in folds traps at runtime; `lemma check-contract --program` reports signed `i32` overflow in ordinary arithmetic as a `signed overflow (UB)` counterexample (#34). | active | `tests/mbt/run_mbt.py::test_inv_6_signed_overflow` |
| `INV-7` | No refusal before C compilation writes an output binary or invokes the C compiler. | active | `tests/mbt/run_mbt.py::test_inv_7_no_artifact_on_refusal` |

## Pipeline State Machine

States: `source`, `parsed`, `checked`, `emitted_c`, `built_binary`, `failed_read`, `failed_lex`, `failed_parse`, `failed_check`, `failed_emit_write`, `failed_cc`.

| ID | From | Event | To | Exit | Proof |
| --- | --- | --- | --- | --- | --- |
| `T-source-read-fail` | `source` | Missing file or non-`.lm` extension | `failed_read` | 1 | `tests/mbt/run_mbt.py::test_t_source_read_fail` |
| `T-source-lex-fail` | `source` | Unknown escape or invalid token | `failed_lex` | 1 | `tests/mbt/run_mbt.py::test_t_source_lex_fail` |
| `T-source-parse-fail` | `source` | Syntax error or nesting depth above 256 | `failed_parse` | 1 | `tests/mbt/run_mbt.py::test_t_source_parse_fail` |
| `T-source-parsed` | `source` | Valid `.lm` source parses cleanly | `parsed` | 0 | `tests/mbt/run_mbt.py::test_t_source_parsed` |
| `T-parsed-check-fail` | `parsed` | `verify` reports type, init, or recursion error | `failed_check` | 1 | `tests/mbt/run_mbt.py::test_t_parsed_check_fail` |
| `T-parsed-checked` | `parsed` | `verify` reports zero diagnostics | `checked` | 0 | `tests/mbt/run_mbt.py::test_t_parsed_checked` |
| `T-checked-emit-fail` | `checked` | `--emit-c` target path is not writable | `failed_emit_write` | 1 | `tests/mbt/run_mbt.py::test_t_checked_emit_fail` |
| `T-checked-emitted` | `checked` | `emit_c` writes C11 source to `--emit-c` | `emitted_c` | 0 | `tests/mbt/run_mbt.py::test_t_checked_emitted` |
| `T-emitted-cc-fail` | `emitted_c` | System C compiler fails or is absent | `failed_cc` | 1 | `tests/mbt/run_mbt.py::test_t_emitted_cc_fail` |
| `T-emitted-built` | `emitted_c` | `cc` links an executable ELF binary | `built_binary` | 0 | `tests/mbt/run_mbt.py::test_t_emitted_built` |
