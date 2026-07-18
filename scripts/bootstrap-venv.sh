#!/bin/sh
# Prepare the immutable dependency environment for this exact plugin root.
#
# The environment key covers the committed production dependency export, the
# CPython implementation/version, platform/ABI, and this script's format.  The
# key is recomputed by bin/orch through --env-dir, so an old session rooted in
# an old plugin cache continues selecting its old environment after an update.
# Ready environments are immutable and are never automatically deleted.
set -u

BOOTSTRAP_FORMAT=4
DATA=${CLAUDE_PLUGIN_DATA:-}
ROOT=${CLAUDE_PLUGIN_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}
REQUIREMENTS="$ROOT/scripts/requirements.lock"
PYTHON=${ORCH_BOOTSTRAP_PYTHON:-}
MODE=${1:-bootstrap}

fail() {
  echo "orch bootstrap: $*" >&2
  exit 2
}

if [ -n "${CLAUDE_PLUGIN_ROOT:-}" ] && [ -z "$DATA" ]; then
  fail "CLAUDE_PLUGIN_DATA is required for a managed plugin invocation; reinstall or refresh the plugin and retry in a new session"
fi

if [ -z "$PYTHON" ]; then
  PYTHON=$(command -v python3 2>/dev/null || true)
fi
[ -n "$PYTHON" ] || fail "compatible CPython >=3.12 was not found; install python3 and retry"
[ -x "$PYTHON" ] || fail "configured Python is not executable: $PYTHON"
[ -f "$REQUIREMENTS" ] || fail "production lock export is missing: $REQUIREMENTS"

# Keep this calculation in one place.  bin/orch calls --env-dir rather than
# duplicating it, which makes bootstrap-format changes select a new directory
# for both producer and consumer.
if ! KEY=$(PYTHONPATH= PYTHONSAFEPATH=1 \
    "$PYTHON" -P - "$REQUIREMENTS" "$BOOTSTRAP_FORMAT" "$ROOT" <<'PY'
import hashlib
from pathlib import Path
import platform
import sys
import sysconfig

if sys.implementation.name != "cpython" or sys.version_info < (3, 12):
    version = ".".join(map(str, sys.version_info[:3]))
    raise SystemExit(f"requires CPython >=3.12, found {sys.implementation.name} {version}")

requirements = Path(sys.argv[1]).read_bytes()
bootstrap_format = sys.argv[2].encode()
plugin_root = str(Path(sys.argv[3]).resolve(strict=True))
version = (
    f"{sys.version_info.major}.{sys.version_info.minor}."
    f"{sys.version_info.micro}-{sys.version_info.releaselevel}."
    f"{sys.version_info.serial}"
)
identity = "\0".join(
    (
        plugin_root,
        sys.implementation.name,
        version,
        str(Path(sys.executable).resolve()),
        str(Path(sys.base_prefix).resolve()),
        platform.system(),
        platform.machine(),
        sysconfig.get_platform(),
        str(sysconfig.get_config_var("SOABI") or ""),
    )
).encode()
digest = hashlib.sha256()
for part in (requirements, identity, bootstrap_format):
    digest.update(len(part).to_bytes(8, "big"))
    digest.update(part)
print(digest.hexdigest())
PY
); then
  fail "could not fingerprint $REQUIREMENTS with $PYTHON"
fi

case "$KEY" in
  *[!0-9a-f]*|'') fail "Python returned an invalid environment fingerprint: $KEY" ;;
esac

if [ "$MODE" = "--fingerprint" ]; then
  echo "$KEY"
  exit 0
fi

[ -n "$DATA" ] || {
  if [ "$MODE" = "--env-dir" ]; then
    fail "CLAUDE_PLUGIN_DATA is not set; no installed-plugin environment exists"
  fi
  exit 0
}

ENV_DIR="$DATA/envs/$KEY"
READY="$ENV_DIR/.orch-ready"

if [ "$MODE" = "--env-dir" ]; then
  echo "$ENV_DIR"
  exit 0
fi
[ "$MODE" = "bootstrap" ] || fail "unknown argument: $MODE"

is_ready() {
  [ -x "$ENV_DIR/bin/python" ] \
    && [ -f "$READY" ] \
    && [ "$(cat "$READY" 2>/dev/null || true)" = "$KEY" ]
}

if is_ready; then
  exit 0
fi

mkdir -p "$DATA/envs" "$DATA/staging" \
  || fail "could not create bootstrap directories under $DATA"

LOCK="$DATA/bootstrap.lock"
TIMEOUT=${ORCH_BOOTSTRAP_LOCK_TIMEOUT_SECONDS:-60}
case "$TIMEOUT" in
  *[!0-9]*|'') fail "ORCH_BOOTSTRAP_LOCK_TIMEOUT_SECONDS must be a non-negative integer" ;;
esac

WAITED=0
while ! mkdir "$LOCK" 2>/dev/null; do
  # A concurrent builder may have completed our exact environment while this
  # process waited; avoid waiting for unrelated later work when it is ready.
  if is_ready; then
    exit 0
  fi
  if [ "$WAITED" -ge "$TIMEOUT" ]; then
    OWNER=$(cat "$LOCK/owner" 2>/dev/null || echo "owner unavailable")
    fail "timed out after ${TIMEOUT}s waiting for $LOCK ($OWNER); if no bootstrap process is running, remove that lock directory and retry"
  fi
  sleep 1
  WAITED=$((WAITED + 1))
done

STAGE="$DATA/staging/$KEY.$$"
cleanup() {
  rm -rf "$STAGE"
  rm -rf "$LOCK"
}
ACTIVE_CHILD=
run_child() {
  # POSIX asynchronous commands inherit ignored INT/QUIT. Reset the complete
  # forwarded set before exec so every build/readiness child receives it.
  PYTHONPATH="${SAFE_CHILD_PYTHONPATH:-}" PYTHONSAFEPATH=1 \
  "$PYTHON" -P -c '
import os
import signal
import sys

for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGQUIT, signal.SIGTERM):
    signal.signal(signum, signal.SIG_DFL)
os.execv(sys.argv[1], sys.argv[1:])
' "$@" &
  ACTIVE_CHILD=$!
  wait "$ACTIVE_CHILD"
  status=$?
  ACTIVE_CHILD=
  return "$status"
}
abort_children() {
  signal_name=$1
  signal_number=$2
  if [ -n "$ACTIVE_CHILD" ]; then
    kill -s "$signal_name" "$ACTIVE_CHILD" 2>/dev/null || true
    wait "$ACTIVE_CHILD" 2>/dev/null || true
    ACTIVE_CHILD=
  fi
  exit $((128 + signal_number))
}
trap cleanup 0
trap 'abort_children HUP 1' 1
trap 'abort_children INT 2' 2
trap 'abort_children QUIT 3' 3
trap 'abort_children TERM 15' 15
printf 'pid=%s root=%s key=%s\n' "$$" "$ROOT" "$KEY" >"$LOCK/owner"

# The other process may have published while this process was acquiring the
# lock.  The trap releases only the lock this process successfully created.
if is_ready; then
  exit 0
fi
if [ -e "$ENV_DIR" ]; then
  fail "$ENV_DIR exists without a valid readiness marker; move it aside after inspection and retry"
fi

rm -rf "$STAGE"
if ! run_child "$PYTHON" -P -m venv "$STAGE"; then
  fail "failed to create staged environment with $PYTHON at $STAGE"
fi
if ! run_child "$STAGE/bin/python" -P -m pip install \
    --disable-pip-version-check \
    --require-hashes \
    -r "$REQUIREMENTS"; then
  fail "dependency install failed from $REQUIREMENTS; the previous ready environments were left untouched"
fi

if ! SAFE_CHILD_PYTHONPATH="$ROOT" \
    run_child "$STAGE/bin/python" -P -c \
    'from orch.cli import build_parser; import pydantic, textual; build_parser()'; then
  fail "readiness import failed in $STAGE; the environment was not published"
fi

printf '%s\n' "$KEY" >"$STAGE/.orch-ready" \
  || fail "could not write readiness marker in $STAGE"
if ! mv "$STAGE" "$ENV_DIR"; then
  fail "could not atomically publish $STAGE as $ENV_DIR"
fi

echo "orch bootstrap: prepared $ENV_DIR" >&2
exit 0
