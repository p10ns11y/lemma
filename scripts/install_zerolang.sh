#!/bin/sh
# Download zerolang v0.21.1 for linux-x86_64 and fail if a SHA-256 digest differs.
set -eu

root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
dest=${1:-"$root/.zerolang-bin"}
base=https://github.com/vercel-labs/zerolang/releases/download/v0.21.1
sums="$root/third_party/zerolang/v0.21.1-linux-x86_64.sha256"

arch=$(uname -m)
if [ "$arch" != "x86_64" ]; then
  echo "error: zerolang pin is linux-x86_64 only; this host is $arch" >&2
  exit 1
fi

mkdir -p "$dest"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

curl -fsSL -o "$tmp/zero-linux-x64" "$base/zero-linux-x64"
curl -fsSL -o "$tmp/guest-exec-linux-x64" "$base/guest-exec-linux-x64"

(
  cd "$tmp"
  sha256sum --check "$sums"
)

install -m 0755 "$tmp/zero-linux-x64" "$dest/zero"
install -m 0755 "$tmp/guest-exec-linux-x64" "$dest/guest-exec"
echo "installed zerolang v0.21.1 into $dest"
