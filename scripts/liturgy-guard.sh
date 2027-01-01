#!/bin/sh
# Run all Liturgy Guard layers in order. Missing or empty layers fail non-zero.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

require_file() {
  if [ ! -s "$1" ]; then
    echo "liturgy-guard: missing or empty required file: $1" >&2
    exit 1
  fi
}

require_nonempty_dir() {
  if [ ! -d "$1" ]; then
    echo "liturgy-guard: missing required layer directory: $1" >&2
    exit 1
  fi
  if [ -z "$(find "$1" -type f -size +0c 2>/dev/null | head -n 1)" ]; then
    echo "liturgy-guard: layer directory is empty: $1" >&2
    exit 1
  fi
}

require_file "$ROOT/docs/liturgy-guard-placement.md"
require_file "$ROOT/docs/invariants.md"
require_file "$ROOT/config/liturgy-guard.json"
require_nonempty_dir "$ROOT/tests/bdd"
require_nonempty_dir "$ROOT/tests/tdd"
require_nonempty_dir "$ROOT/tests/mbt"
require_nonempty_dir "$ROOT/tests/pbt"

run_layer() {
  layer=$1
  cmd=$2
  echo "=== [liturgy-guard] $layer ==="
  "$ROOT/scripts/liturgy" "$cmd"
}

run_layer "bdd"      "liturgy:bdd"
run_layer "tdd"      "liturgy:tdd"
run_layer "mbt"      "liturgy:mbt"
run_layer "pbt"      "liturgy:pbt"
run_layer "mutate"   "liturgy:mutate"
run_layer "coverage" "liturgy:coverage"
run_layer "crap"     "liturgy:crap"
run_layer "formal"   "liturgy:formal"
run_layer "rc"       "liturgy:rc"
run_layer "drift"    "liturgy:drift"

echo "=== [liturgy-guard] ALL 10 LAYERS PASSED ==="
