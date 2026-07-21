#!/bin/sh
# Explicit-only analysis tool installation. SessionStart never invokes this.
set -u

ROOT=${CLAUDE_PLUGIN_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}
exec "$ROOT/bin/orch" analysis-tools setup --json "$@"
