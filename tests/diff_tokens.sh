#!/bin/sh
# Compare Python and Stage-0 token dumps over examples and fixtures.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

LEMMA0=${LEMMA0:-"$ROOT/stage0/target/release/lemma0"}
if [ ! -x "$LEMMA0" ]; then
    echo "missing lemma0 binary: $LEMMA0" >&2
    exit 1
fi

count=0
failed=0
tmpdir=$(mktemp -d)
trap 'rm -rf "$tmpdir"' EXIT

compare_one() {
    path=$1
    py_out="$tmpdir/py.out"
    py_err="$tmpdir/py.err"
    rs_out="$tmpdir/rs.out"
    rs_err="$tmpdir/rs.err"

    set +e
    ./lemma tokens "$path" >"$py_out" 2>"$py_err"
    py_status=$?
    "$LEMMA0" tokens "$path" >"$rs_out" 2>"$rs_err"
    rs_status=$?
    set -e

    if [ "$py_status" -ne "$rs_status" ] \
        || ! cmp -s "$py_out" "$rs_out" \
        || ! cmp -s "$py_err" "$rs_err"; then
        echo "mismatch: $path" >&2
        echo "python exit $py_status, rust exit $rs_status" >&2
        echo "python stdout:" >&2
        cat "$py_out" >&2
        echo "rust stdout:" >&2
        cat "$rs_out" >&2
        echo "python stderr:" >&2
        cat "$py_err" >&2
        echo "rust stderr:" >&2
        cat "$rs_err" >&2
        failed=1
    fi
    count=$((count + 1))
}

for path in examples/*.lm examples/*.lmi tests/fixtures/*; do
    if [ -f "$path" ]; then
        compare_one "$path"
    fi
done

# Missing files whose spelling needs path normalisation.
for path in a//b/missing.lm missing/ a/./missing.lm 'a\b\missing.lm'; do
    compare_one "$path"
done

if [ "$count" -eq 0 ]; then
    echo "no files compared" >&2
    exit 1
fi

if [ "$failed" -ne 0 ]; then
    echo "compared $count files; dumps differed" >&2
    exit 1
fi

echo "compared $count files; dumps match"
