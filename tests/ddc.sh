#!/bin/sh
# Diverse Double-Compiling check: Python lemma and Rust lemma0.
# Fails if normalized C differs, or if the two binaries print different output.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

LEMMA0=${LEMMA0:-"$ROOT/stage0/target/release/lemma0"}
SKIPS="$ROOT/tests/ddc_skips.txt"

if [ ! -x "$LEMMA0" ]; then
    echo "missing lemma0 binary: $LEMMA0" >&2
    exit 1
fi
if [ ! -f "$SKIPS" ]; then
    echo "missing skip list: $SKIPS" >&2
    exit 1
fi

echo "DDC skip list:"
skip_count=0
while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in
        ""|\#*) continue ;;
    esac
    echo "  skip: $line"
    skip_count=$((skip_count + 1))
done < "$SKIPS"
if [ "$skip_count" -eq 0 ]; then
    echo "  (none)"
fi

is_skipped() {
    name=$1
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in
            ""|\#*) continue ;;
        esac
        if [ "$line" = "$name" ]; then
            return 0
        fi
    done < "$SKIPS"
    return 1
}

tmpdir=$(mktemp -d)
trap 'rm -rf "$tmpdir"' EXIT

failed=0
compared=0
for c_path in "$ROOT"/bench/corpus/*.c; do
    name=$(basename "$c_path" .c)
    lm_path="$ROOT/bench/corpus/${name}.lm"
    if [ ! -f "$lm_path" ]; then
        echo "missing Lemma source for $name" >&2
        failed=1
        continue
    fi
    if is_skipped "$name"; then
        echo "DDC skip program $name"
        continue
    fi

    py_c="$tmpdir/${name}.python.c"
    rs_c="$tmpdir/${name}.rust.c"
    py_bin="$tmpdir/${name}.python"
    rs_bin="$tmpdir/${name}.rust"

    if ! ./lemma build "$lm_path" -o "$py_bin" --emit-c "$py_c"; then
        echo "python lemma failed to build $name" >&2
        failed=1
        continue
    fi
    if ! "$LEMMA0" build "$lm_path" -o "$rs_bin" --emit-c "$rs_c"; then
        echo "lemma0 failed to build $name and $name is not on the skip list" >&2
        failed=1
        continue
    fi

    python3 tests/normalize_c.py "$py_c" > "$tmpdir/${name}.python.norm"
    python3 tests/normalize_c.py "$rs_c" > "$tmpdir/${name}.rust.norm"
    if ! cmp -s "$tmpdir/${name}.python.norm" "$tmpdir/${name}.rust.norm"; then
        echo "DDC C mismatch for $name after normalizing whitespace and comments" >&2
        failed=1
        continue
    fi

    py_out="$tmpdir/${name}.python.out"
    rs_out="$tmpdir/${name}.rust.out"
    py_err="$tmpdir/${name}.python.err"
    rs_err="$tmpdir/${name}.rust.err"
    set +e
    "$py_bin" >"$py_out" 2>"$py_err"
    py_status=$?
    "$rs_bin" >"$rs_out" 2>"$rs_err"
    rs_status=$?
    set -e
    if [ "$py_status" -ne "$rs_status" ] \
        || ! cmp -s "$py_out" "$rs_out" \
        || ! cmp -s "$py_err" "$rs_err"; then
        echo "DDC binary output mismatch for $name" >&2
        echo "python exit $py_status, rust exit $rs_status" >&2
        echo "python stdout:" >&2
        cat "$py_out" >&2
        echo "rust stdout:" >&2
        cat "$rs_out" >&2
        failed=1
        continue
    fi
    echo "DDC pass $name"
    compared=$((compared + 1))
done

if [ "$compared" -eq 0 ]; then
    echo "no corpus programs compared" >&2
    exit 1
fi
if [ "$failed" -ne 0 ]; then
    echo "DDC failed" >&2
    exit 1
fi
echo "DDC compared $compared corpus programs"
