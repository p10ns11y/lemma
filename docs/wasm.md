# Wasm

`scripts/install_wasi.sh` downloads wasi-sdk 35.0 and wasmtime 52.0.1 for linux-x86_64 and checks each archive against the SHA-256 file in `third_party/`. `scripts/run_wasm_corpus.py` then builds every bench corpus program with Python `lemma` and with `lemma0`, requires the emitted C to match, compiles that C once with the native `cc` and once with wasi-sdk clang, and runs the module under wasmtime. Stdout and the exit code must match the native build.

The same script builds the trap programs in `tests/wasm_traps/`. Each one must fail on the native build and under wasmtime with the same `panic:` line. `lm_trap` writes that line and calls `fflush(stderr)` before it stops. A slice index out of bounds does the same. The default build stops with `abort()`. A build with `-DLM_TRAP_EXIT=1` calls `_exit(134)` on a native host, and still calls `abort()` on `wasm32-wasip1`, because WASI accepts exit statuses only in `0..126`. The trap parity run compiles both sides with that macro. Division by zero, modulo by zero, `INT32_MIN / -1`, and `INT32_MIN % -1` now go through `lm_div_i32` and `lm_mod_i32`, which trap with a message instead of a bare hardware fault.

wasi-sdk 35 names the preview 1 target `wasm32-wasip1`. The older `wasm32-wasi` triple no longer has a sysroot in this release, so the compile uses `--target=wasm32-wasip1`. Native C flags stay `-std=c11 -Wall -Wextra -Werror -Wno-unused-function -Wno-unused-variable -Wno-unused-parameter`. The wasm compile uses the same flags.

Pins:

- wasi-sdk 35.0, `wasi-sdk-35.0-x86_64-linux.tar.gz`, SHA-256 `92848e3c1e3ba924d88489232ab916af7e7ff143ae9dd5f0e437ee0ba4e88d72`
- wasmtime 52.0.1, `wasmtime-v52.0.1-x86_64-linux.tar.xz`, SHA-256 `d9ba28a44c5eef07c6ca9290264433087895a601aef48ba7ea37d92922fdca9b`

Corpus programs compared today: `arith`, `calc`, `hello`, `mix_points`, `range_sum`, `shapes`, `slice_strings`.

Trap programs compared today: `add_overflow`, `sum_overflow`, `prod_overflow`, `slice_oob`, `div_zero`, `div_min`, `mod_neg1`, `get_none`.

Exit codes:

| Result | Native | wasmtime |
| --- | ---: | ---: |
| Normal return | 0 | 0 |
| `lm_trap` or slice `abort` | 134 | 134 |

On the trap parity run, the native build exits 134 through `_exit(134)`. A default build without the macro dies from `SIGABRT`, and Python reports that signal death as `-6`. The script converts a negative status to `128 + signal` before the comparison. wasmtime reports the WASI abort trap with status 134 for these programs. wasmtime also writes its own diagnostic after the `panic:` line. The script compares the `panic:` line and requires both exits to be 134.

Skipped programs: none. A program that cannot run under WASI is named in `SKIPPED` in `scripts/run_wasm_corpus.py` and listed here with the reason. The script prints every skip. A silent skip is a failure.

```sh
scripts/install_wasi.sh
cargo build --release --manifest-path stage0/Cargo.toml
python3 scripts/run_wasm_corpus.py
```

This corpus run is the base for later running checks in the browser. A browser check must fail closed: a trap has to stop the run and keep the trap message. The flush before the process stops is what keeps that message visible when the module stops.
