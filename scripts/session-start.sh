#!/bin/sh
# Serialized Claude SessionStart entrypoint.
#
# The bootstrap deliberately runs without reading stdin.  On success, exec
# replaces this process with the orch hook while preserving stdin byte-for-byte
# and inheriting Claude's plugin/session environment unchanged.
set -u

ROOT=${CLAUDE_PLUGIN_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}
BOOTSTRAP="$ROOT/scripts/bootstrap-venv.sh"
ORCH="$ROOT/bin/orch"

if [ ! -x "$BOOTSTRAP" ]; then
  echo "orch session-start: bootstrap is missing or not executable: $BOOTSTRAP; reinstall the plugin and retry in a new session" >&2
  exit 126
fi

SIGNAL_PYTHON=${ORCH_BOOTSTRAP_PYTHON:-$(command -v python3 2>/dev/null || true)}
if [ -z "$SIGNAL_PYTHON" ] || [ ! -x "$SIGNAL_PYTHON" ]; then
  echo "orch session-start: python3 is required to launch the signal-safe bootstrap; install CPython and retry in a new session" >&2
  exit 126
fi

bootstrap_pid=
forward_signal() {
  signal_name=$1
  signal_number=$2
  if [ -n "$bootstrap_pid" ]; then
    kill -s "$signal_name" "$bootstrap_pid" 2>/dev/null || true
    wait "$bootstrap_pid" 2>/dev/null || true
    bootstrap_pid=
  fi
  exit $((128 + signal_number))
}
trap 'forward_signal HUP 1' 1
trap 'forward_signal INT 2' 2
trap 'forward_signal QUIT 3' 3
trap 'forward_signal TERM 15' 15

# A POSIX shell starts an asynchronous command with INT and QUIT ignored. A
# shell invoked in that state cannot restore those signals with trap. Reset
# the forwarded signals before exec while preserving one exact child PID.
PYTHONPATH= PYTHONSAFEPATH=1 "$SIGNAL_PYTHON" -P -c '
import os
import signal
import sys

for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGQUIT, signal.SIGTERM):
    signal.signal(signum, signal.SIG_DFL)
os.execv(sys.argv[1], sys.argv[1:])
' "$BOOTSTRAP" </dev/null 1>&2 &
bootstrap_pid=$!
wait "$bootstrap_pid"
status=$?
bootstrap_pid=
trap - 1 2 3 15
if [ "$status" -ne 0 ]; then
  echo "orch session-start: dependency preparation failed (exit $status); repair the bootstrap error above, then retry in a new session; the orch hook was not run" >&2
  exit "$status"
fi

if [ ! -x "$ORCH" ]; then
  echo "orch session-start: orch entrypoint is missing or not executable: $ORCH; reinstall the plugin and retry in a new session" >&2
  exit 126
fi

# Analysis setup is deliberately explicit. SessionStart only revalidates the
# immutable environment and reports the exact repair command; it never
# downloads tools or rewrites Codex/Claude MCP configuration.
analysis_status=$("$ORCH" analysis-tools status --json </dev/null 2>&1) || {
  echo "orch session-start: variant-analysis toolchain is not ready: $analysis_status" >&2
  echo "orch session-start: run '$ORCH analysis-tools setup --json' and then '$ORCH analysis-tools reconcile-hosts --json'; start a fresh session after host changes" >&2
}

exec "$ORCH" hook session-start
