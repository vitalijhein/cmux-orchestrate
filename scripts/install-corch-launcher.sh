#!/bin/sh
# Install the stable external corch shim only after full registry/cache preflight.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
PYTHON=${CORCH_PYTHON:-python3}
TARGET=${1:-${CORCH_INSTALL_PATH:-$HOME/.local/bin/corch}}

if [ "$#" -gt 1 ]; then
    echo "usage: $0 [launcher-path]" >&2
    exit 2
fi

exec "$PYTHON" -I -S "$ROOT/bin/corch-internal" --install-launcher "$TARGET"
