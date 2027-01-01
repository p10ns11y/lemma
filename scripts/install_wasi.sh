#!/bin/sh
# Download wasi-sdk 35.0 and wasmtime 52.0.1 for linux-x86_64.
# Fail if either SHA-256 digest differs from the pin.
set -eu

root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
wasi_dest=${1:-"$root/.wasi-bin"}
wasmtime_dest=${2:-"$root/.wasmtime-bin"}

wasi_base=https://github.com/WebAssembly/wasi-sdk/releases/download/wasi-sdk-35
wasi_archive=wasi-sdk-35.0-x86_64-linux.tar.gz
wasi_sums="$root/third_party/wasi-sdk/35.0-x86_64-linux.sha256"
wasi_tree=wasi-sdk-35.0-x86_64-linux

wasmtime_base=https://github.com/bytecodealliance/wasmtime/releases/download/v52.0.1
wasmtime_archive=wasmtime-v52.0.1-x86_64-linux.tar.xz
wasmtime_sums="$root/third_party/wasmtime/52.0.1-x86_64-linux.sha256"
wasmtime_tree=wasmtime-v52.0.1-x86_64-linux

arch=$(uname -m)
if [ "$arch" != "x86_64" ]; then
  echo "error: wasi-sdk and wasmtime pins are linux-x86_64 only; this host is $arch" >&2
  exit 1
fi

mkdir -p "$wasi_dest" "$wasmtime_dest"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

curl -fsSL -o "$tmp/$wasi_archive" "$wasi_base/$wasi_archive"
curl -fsSL -o "$tmp/$wasmtime_archive" "$wasmtime_base/$wasmtime_archive"

(
  cd "$tmp"
  sha256sum --check "$wasi_sums"
  sha256sum --check "$wasmtime_sums"
)

rm -rf "$wasi_dest/$wasi_tree" "$wasmtime_dest/$wasmtime_tree"
tar -xzf "$tmp/$wasi_archive" -C "$wasi_dest"
tar -xJf "$tmp/$wasmtime_archive" -C "$wasmtime_dest"
echo "installed wasi-sdk 35.0 into $wasi_dest/$wasi_tree"
echo "installed wasmtime 52.0.1 into $wasmtime_dest/$wasmtime_tree"
