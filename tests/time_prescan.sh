#!/bin/sh
# Time the notation arity prescan on 16,000 unclosed function headers.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

LEMMA0=${LEMMA0:-"$ROOT/stage0/target/release/lemma0"}
tmpdir=$(mktemp -d)
trap 'rm -rf "$tmpdir"' EXIT
src="$tmpdir/parse_unclosed_16k.lm"
python3 - "$src" <<'PY'
import pathlib
import sys
pathlib.Path(sys.argv[1]).write_text(
    "module parse_unclosed_16k\n\n" + "fn a(\n" * 16000,
    encoding="utf-8",
)
PY

time_one() {
    cmd=$1
    start=$(python3 -c 'import time; print(time.monotonic())')
    set +e
    "$cmd" parse "$src" >/dev/null 2>"$tmpdir/err"
    status=$?
    set -e
    end=$(python3 -c 'import time; print(time.monotonic())')
    python3 - "$cmd" "$start" "$end" "$status" <<'PY'
import sys
cmd, start, end, status = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4])
elapsed = end - start
if status == 0:
    raise SystemExit(f"{cmd} succeeded on unclosed headers")
if elapsed >= 1:
    raise SystemExit(f"{cmd} unclosed prescan took {elapsed:.2f}s")
print(f"{cmd} unclosed prescan {elapsed:.3f}s")
PY
}

time_one ./lemma
if [ -x "$LEMMA0" ]; then
    time_one "$LEMMA0"
fi
