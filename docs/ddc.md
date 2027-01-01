# Diverse Double-Compiling

Python `lemma` and Rust `lemma0` already match on `tokens` and `parse`. See `tests/diff_tokens.sh` and `tests/diff_parse.sh`. `tests/ddc.sh` builds each bench corpus program with both compilers and compares normalized C plus binary output. Named skips live in `tests/ddc_skips.txt`.
