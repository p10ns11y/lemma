#!/bin/sh
# Download MiniZinc 2.11.1 for linux-x86_64 and fail if the SHA-256 digest differs.
set -eu

root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
dest=${1:-"$root/.minizinc-bin"}
base=https://github.com/MiniZinc/libminizinc/releases/download/2.11.1
archive=MiniZinc-2.11.1-x86_64-linux-gnu.tar.gz
sums="$root/third_party/minizinc/2.11.1-linux-x86_64.sha256"
tree=MiniZinc-2.11.1-x86_64-linux-gnu

arch=$(uname -m)
if [ "$arch" != "x86_64" ]; then
  echo "error: MiniZinc pin is linux-x86_64 only; this host is $arch" >&2
  exit 1
fi

mkdir -p "$dest"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

curl -fsSL -o "$tmp/$archive" "$base/$archive"

(
  cd "$tmp"
  sha256sum --check "$sums"
)

rm -rf "$dest/$tree"
tar -xzf "$tmp/$archive" -C "$dest"
echo "installed MiniZinc 2.11.1 into $dest/$tree"
