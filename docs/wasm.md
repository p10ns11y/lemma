# Wasm

`scripts/install_wasi.sh` downloads wasi-sdk 35.0 and wasmtime 52.0.1 for linux-x86_64 and checks each archive against the SHA-256 file in `third_party/`. `scripts/run_wasm_corpus.py` then builds every bench corpus program with Python `lemma` and with `lemma0`, requires the emitted C to match, compiles that C once with the native `cc` and once with wasi-sdk clang, and runs the module under wasmtime. Stdout and the exit code must match the native build.

wasi-sdk 35 names the preview 1 target `wasm32-wasip1`. The older `wasm32-wasi` triple no longer has a sysroot in this release, so the compile uses `--target=wasm32-wasip1`. Native C flags stay `-std=c11 -Wall -Wextra -Werror -Wno-unused-function -Wno-unused-variable -Wno-unused-parameter`. The wasm compile uses the same flags.

Pins:

- wasi-sdk 35.0, `wasi-sdk-35.0-x86_64-linux.tar.gz`, SHA-256 `92848e3c1e3ba924d88489232ab916af7e7ff143ae9dd5f0e437ee0ba4e88d72`
- wasmtime 52.0.1, `wasmtime-v52.0.1-x86_64-linux.tar.xz`, SHA-256 `d9ba28a44c5eef07c6ca9290264433087895a601aef48ba7ea37d92922fdca9b`

Corpus programs compared today: `arith`, `calc`, `hello`, `mix_points`, `range_sum`, `shapes`, `slice_strings`.

Skipped programs: none. A program that cannot run under WASI is named in `SKIPPED` in `scripts/run_wasm_corpus.py` and listed here with the reason. The script prints every skip. A silent skip is a failure.

```sh
scripts/install_wasi.sh
cargo build --release --manifest-path stage0/Cargo.toml
python3 scripts/run_wasm_corpus.py
```

This corpus run is the base for later running checks in the browser. The browser path is not part of this job.
