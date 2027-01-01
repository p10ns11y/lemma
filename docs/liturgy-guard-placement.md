# Liturgy Guard Placement

## Why this exists

This file records where each Liturgy Guard layer lives in `p10ns11y/lemma` and why each placement choice fits the repository.

## Stack summary

- Primary compiler: Python 3 in `src/lemma/` invoked through `./lemma`.
- Second compiler: Rust in `stage0/` built with `cargo build --release` to `stage0/target/release/lemma0`.
- Existing test suite: `tests/test_lemma.py` (custom runner, `python3 tests/test_lemma.py`) and `tests/test_runner.py`.
- Root package manager: none (`tests/package.json` holds KaTeX for LaTeX rendering only).
- CI workflows: `.github/workflows/ci.yml` (untouched) and `.github/workflows/liturgy-guard.yml` (new, runs on every pull request).

## Task runner choice: `scripts/liturgy`

We chose a single POSIX dispatcher `scripts/liturgy` over a `Makefile`.

Why:
- The repository has no root `Makefile` and uses shell and Python scripts in `scripts/` plus the root `./lemma` wrapper.
- `scripts/liturgy` runs on any POSIX shell with Python 3, without requiring GNU Make.
- Exact `liturgy:<layer>` command names work directly without colon escaping rules.

## Ten commands

| Command | Target | Purpose |
| --- | --- | --- |
| `./scripts/liturgy liturgy:bdd` | `tests/bdd/run_bdd.py` | Run Given/When/Then CLI scenarios from `tests/bdd/cli.feature`. |
| `./scripts/liturgy liturgy:tdd` | `tests/tdd/run_tdd.py` | Run `tests/test_lemma.py` and `tests/test_runner.py`. |
| `./scripts/liturgy liturgy:mbt` | `tests/mbt/run_mbt.py` | Walk every pipeline state transition and refusal in `docs/invariants.md`. |
| `./scripts/liturgy liturgy:pbt` | `tests/pbt/run_pbt.py` | Generate seeded well-typed and ill-typed programs; check Python vs Rust `lemma0`. |
| `./scripts/liturgy liturgy:mutate` | `scripts/liturgy_mutate.py` | Mutate `src/lemma/check.py` and `src/lemma/emit.py`; enforce minimum kill score. |
| `./scripts/liturgy liturgy:coverage` | `scripts/liturgy_coverage.py` | Measure line and branch coverage over `src/lemma/`; enforce baselines. |
| `./scripts/liturgy liturgy:crap` | `scripts/liturgy_crap.py` | Compute CRAP per function from coverage and cyclomatic complexity; list worst ten. |
| `./scripts/liturgy liturgy:formal` | `scripts/liturgy_formal.py` | Run `lemma check-contract` on `contracts/examples` (facts and program contracts) and zerolang checks (required in CI; prints `SKIPPED` locally when absent). |
| `./scripts/liturgy liturgy:rc` | `scripts/liturgy_rc.py` | Run seeded corpus mutations against parser and checker with per-input timeout. |
| `./scripts/liturgy liturgy:guard` | `scripts/liturgy-guard.sh` | Run `bdd`, `tdd`, `mbt`, `pbt`, `mutate`, `coverage`, `crap`, `formal`, `rc`, `drift` in order. |

## Tooling dependencies

All Liturgy Guard tools use the Python standard library (`ast`, `sys.monitoring`, `subprocess`, `concurrent.futures`, `json`, `random`). No third-party Python package is required, which keeps local runs on `laptop-1` and GitHub Actions identical with zero extra supply-chain surface.

## Guard scripts and hooks

- `scripts/liturgy-guard.sh` runs all ten steps in order and exits non-zero if any layer is missing, empty, or fails.
- `scripts/liturgy-guard-install-hooks.sh` installs `.git/hooks/pre-push` to run `./scripts/liturgy liturgy:guard`.
- `scripts/liturgy_drift.py` fails when any `INV-*` or `T-*` id in `docs/invariants.md` has no matching test in `tests/mbt/` or `tests/pbt/`.
- Thresholds and seeds live in `config/liturgy-guard.json`.

## Observed CLI gaps (recorded, not changed)

`src/lemma` behaviour is unchanged by init. Two CLI gaps were observed while writing BDD scenarios:

1. `lemma verify` is not a standalone CLI subcommand; `verify` currently runs inside `lemma build` (`src/lemma/check.py`).
2. Empty argv prints standard `argparse` usage without a worked next-step example; missing files print a diagnostic line without a next-step hint.
