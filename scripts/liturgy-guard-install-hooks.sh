#!/bin/sh
# Install a git pre-push hook that runs liturgy:guard.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

HOOK_PATH=$(git rev-parse --git-path hooks/pre-push)
mkdir -p "$(dirname "$HOOK_PATH")"

cat > "$HOOK_PATH" <<'EOF'
#!/bin/sh
# Installed by scripts/liturgy-guard-install-hooks.sh
set -eu
ROOT=$(git rev-parse --show-toplevel)
exec "$ROOT/scripts/liturgy" liturgy:guard
EOF

chmod +x "$HOOK_PATH"
echo "installed pre-push hook at $HOOK_PATH"
