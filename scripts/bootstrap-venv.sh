#!/bin/sh
# Diff-gated venv bootstrap into ${CLAUDE_PLUGIN_DATA}, run from the plugin's
# SessionStart hook. Rebuilds the venv only on first run or a deps change
# (fingerprinted on uv.lock), so it is a no-op on an unchanged tree. A failed
# build removes the stored fingerprint, so the next session retries. It never
# exits non-zero: a broken bootstrap must not block SessionStart -- the bin/orch
# shim falls back to a repo .venv or uv. Uses `set -u` (not -e): the script
# handles its own exit codes via if/else + explicit `exit 0`, so no stray
# command failure (e.g. mkdir) can abort it non-zero.
set -u

DATA="${CLAUDE_PLUGIN_DATA:-}"
[ -z "$DATA" ] && exit 0   # not a plugin-managed run; shim uses repo .venv / uv

ROOT="${CLAUDE_PLUGIN_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
FP="$ROOT/uv.lock"
[ -f "$FP" ] || FP="$ROOT/pyproject.toml"
STAMP="$DATA/deps.fingerprint"
VENV="$DATA/venv"

if [ -x "$VENV/bin/python" ] && [ -f "$STAMP" ] && cmp -s "$FP" "$STAMP"; then
  exit 0   # up to date
fi

command -v uv >/dev/null 2>&1 || exit 0   # no uv: shim falls back to repo .venv

mkdir -p "$DATA"
if uv venv "$VENV" >/dev/null 2>&1 \
   && uv pip install --python "$VENV/bin/python" "$ROOT" >/dev/null 2>&1; then
  cp "$FP" "$STAMP"
else
  rm -f "$STAMP"   # failed: retry next session
fi
exit 0
