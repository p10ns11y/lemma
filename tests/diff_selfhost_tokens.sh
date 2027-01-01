#!/bin/sh
# Compare the self-hosted Lemma lexer with `lemma tokens` on every .lm file.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

count=0
failed=0
tmpdir=$(mktemp -d)
trap 'rm -rf "$tmpdir"' EXIT

compare_one() {
    path=$1
    py_out="$tmpdir/py.out"
    py_err="$tmpdir/py.err"
    sh_out="$tmpdir/sh.out"
    sh_err="$tmpdir/sh.err"

    set +e
    ./lemma tokens "$path" >"$py_out" 2>"$py_err"
    py_status=$?
    python3 selfhost/tokens.py "$path" >"$sh_out" 2>"$sh_err"
    sh_status=$?
    set -e

    if [ "$py_status" -ne "$sh_status" ] \
        || ! cmp -s "$py_out" "$sh_out" \
        || ! cmp -s "$py_err" "$sh_err"; then
        echo "mismatch: $path" >&2
        echo "python exit $py_status, selfhost exit $sh_status" >&2
        echo "python stdout:" >&2
        cat "$py_out" >&2
        echo "selfhost stdout:" >&2
        cat "$sh_out" >&2
        echo "python stderr:" >&2
        cat "$py_err" >&2
        echo "selfhost stderr:" >&2
        cat "$sh_err" >&2
        failed=1
    fi
    count=$((count + 1))
}

# Every .lm file in the repository.
find . -name '*.lm' ! -path './.git/*' ! -path './stage0/*' ! -path './node_modules/*' | sort >"$tmpdir/files"
while IFS= read -r path; do
    compare_one "$path"
done <"$tmpdir/files"

if [ "$count" -eq 0 ]; then
    echo "no files compared" >&2
    exit 1
fi

if [ "$failed" -ne 0 ]; then
    echo "compared $count files; dumps differed" >&2
    exit 1
fi

echo "compared $count files; dumps match"
