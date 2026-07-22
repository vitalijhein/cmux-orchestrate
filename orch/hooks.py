"""Claude Code hook adapters (self-steering U7/U8).

Each hook is a pure function from (stdin payload, store) to the decision
dict Claude Code expects; ``hooks/hooks.json`` wires the events to
``orch hook <event>`` one-liners. All intelligence stays here in the
package so the logic is unit-testable and portable to other harnesses.

Fail-closed posture: broken binding intent keeps Stop and raw-dispatch
enforcement active, while absent or deliberately parked bindings are inert.
The explicit resolution state prevents normal sessions and malformed orch
sessions from collapsing into the same ``None`` value.
"""

from __future__ import annotations

import os
import json
import math
import re
import shlex
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from orch.brief import render_brief
from orch.capture import acknowledge_worker_started
from orch.dispatch_policy import (
    DispatchPolicy,
    PolicyContractError,
    PolicyViolation,
    runtime_dispatch_policy,
    validate_mutation_path,
)
from orch.frontier import (
    NextError,
    compute_frontier,
    liveness_candidates,
    next_for_lane,
)
from orch.graph import is_paused
from orch.lane_stop import lane_stop_evidence
from orch.session_bindings import (
    SessionBinding,
    load_session_binding,
    resolve_session_binding,
)
from orch.stage_vocab import DISPATCH_STAGES
from orch.store import Store
from orch.store_resolve import BindingState, StoreResolution

_DISPATCH_SUBCOMMANDS = frozenset({"send", "send-key"})
_FLEET_OBSERVATION_MAX_AGE_SECONDS = 30.0


def _fresh_physical_lane_states(store: Store) -> dict[str, str] | None:
    path = store.root / "runtime" / "fleet-observation.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        schema_version = payload["schema_version"]
        snapshot_observed_at = float(payload["observed_at"])
        lanes = payload["lanes"]
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None
    now = time.time()
    snapshot_age = now - snapshot_observed_at
    if (
        type(schema_version) is not int
        or schema_version != 2
        or not math.isfinite(snapshot_observed_at)
        or snapshot_age < 0
        or snapshot_age > _FLEET_OBSERVATION_MAX_AGE_SECONDS
        or not isinstance(lanes, dict)
    ):
        return None
    states: dict[str, str] = {}
    for lane, value in lanes.items():
        if not isinstance(lane, str):
            return None
        if isinstance(value, dict):
            if set(value) != {"state", "observed_at"}:
                return None
            state = value["state"]
            observed_raw = value["observed_at"]
        else:
            return None
        try:
            observed_at = float(observed_raw)
        except (TypeError, ValueError):
            return None
        age = now - observed_at
        if (
            not math.isfinite(observed_at)
            or age < 0
            or age > _FLEET_OBSERVATION_MAX_AGE_SECONDS
            or state not in {"working", "idle"}
        ):
            return None
        states[lane] = state
    return states


_FILE_MUTATING_TOOL_PATHS = {
    "Write": "file_path",
    "Edit": "file_path",
    "MultiEdit": "file_path",
    "NotebookEdit": "notebook_path",
}
_BROWSER_TOOL_MARKERS = (
    "browser",
    "chrome",
    "chromium",
    "computer",
    "playwright",
)
_BROWSER_TOOLS = frozenset({"Computer", "WebFetch", "WebSearch"})
_BROWSER_EXECUTABLES = frozenset(
    {
        "chrome",
        "chromium",
        "chromium-browser",
        "google-chrome",
        "playwright",
    }
)
_MUTATING_EXECUTABLES = frozenset(
    {
        "chmod",
        "chown",
        "cp",
        "install",
        "ln",
        "mkdir",
        "mv",
        "rm",
        "rmdir",
        "tee",
        "touch",
        "truncate",
        "unlink",
    }
)
_READ_ONLY_EXECUTABLES = frozenset(
    {
        "basename",
        "cat",
        "cmp",
        "cut",
        "date",
        "dirname",
        "du",
        "echo",
        "false",
        "fd",
        "file",
        "git",  # command-specific cwd/output handling below
        "head",
        "id",
        "jq",
        "ls",
        "md5",
        "md5sum",
        "printf",
        "pwd",
        "readlink",
        "realpath",
        "rg",
        "sed",  # read-only unless an in-place option is present
        "shasum",
        "sleep",
        "sort",
        "stat",
        "tail",
        "test",
        "true",
        "uname",
        "uniq",
        "wc",
        "which",
    }
)
_WORKSPACE_EXECUTABLES = frozenset(
    {
        "cargo",
        "cmake",
        "cmux-fleet",
        "go",
        "make",
        "meson",
        "mypy",
        "ninja",
        "npm",
        "pnpm",
        "pytest",
        "ruff",
        "swift",
        "tox",
        "tsc",
        "uv",
        "yarn",
    }
)
_INTERPRETER_EVAL_OPTIONS = frozenset({"-c", "-e", "--eval", "--print"})
_GENERIC_OUTPUT_OPTIONS = frozenset(
    {
        "--basetemp",
        "--cache-dir",
        "--out-dir",
        "--output",
        "--output-dir",
        "--target-directory",
        "--target-dir",
        "-o",
    }
)
_CWD_EXECUTABLES = frozenset({"cd", "popd", "pushd"})
_INTERPRETER_EXECUTABLES = frozenset(
    {
        "bun",
        "deno",
        "node",
        "npx",
        "perl",
        "python",
        "python3",
        "ruby",
        "uvx",
    }
)
_RENDERER_MARKER = re.compile(
    r"(?:^|[-_.])render(?:er)?(?:$|[-_.])|^(?:weasyprint|wkhtmltoimage|wkhtmltopdf)$",
    re.IGNORECASE,
)
_OUTPUT_REDIRECT_OPERATORS = frozenset(
    {">", ">>", "&>", "&>>", ">|", "&>|", "<>", ">&"}
)

_PAUSE_HINT = "suspend loudly with 'orch pause --reason ...'"

HookBinding = Store | StoreResolution | None


def _binding_parts(
    binding: HookBinding,
) -> tuple[BindingState, Store | None, str | None]:
    """Normalize legacy direct Store calls and the authoritative CLI result."""
    if isinstance(binding, StoreResolution):
        return binding.state, binding.store, binding.error
    if isinstance(binding, Store):
        return BindingState.RESOLVED, binding, None
    return BindingState.ABSENT, None, None


def _runtime_worker_binding() -> tuple[SessionBinding | None, Store | None, str | None]:
    """Resolve an explicitly launched, owner-controlled worker identity.

    Surface history alone never makes an ordinary Codex session a worker. The
    routed launcher must provide the full lease carrier, and every field must
    agree with the active session binding.
    """
    if not os.environ.get("ORCH_LANE"):
        return None, None, None
    required = (
        "ORCH_SESSION_ID",
        "ORCH_LEASE_ID",
        "ORCH_STORE",
        "CMUX_WORKSPACE_ID",
        "CMUX_SURFACE_ID",
    )
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        # A historical/user-defined ORCH_LANE by itself is not authority and
        # must not turn an ordinary coding session into a trapped worker. Once
        # any lease carrier field is present, however, a partial carrier is a
        # broken routed launch and fails closed.
        lease_carrier_fields = ("ORCH_SESSION_ID", "ORCH_LEASE_ID", "ORCH_STORE")
        if all(not os.environ.get(name) for name in lease_carrier_fields):
            return None, None, None
        return None, None, "explicit worker role lacks " + ", ".join(missing)
    try:
        session = resolve_session_binding()
        if session is None:
            return None, None, "explicit worker role has no active session binding"
        return session, Store.open(session.store_root), None
    except Exception as exc:
        # SessionBindingError is normally sufficient, but Store.open can raise
        # store-specific integrity exceptions. Keep one hook-level diagnostic
        # boundary so a present runtime identity never silently downgrades.
        return None, None, str(exc)


def _is_orchestrator_role() -> bool:
    """Only the dedicated launcher may activate master hooks."""
    return os.environ.get("ORCH_MASTER") == "1"


# ---- Stop -----------------------------------------------------------------------


def hook_stop(payload: dict[str, Any], binding: HookBinding) -> dict[str, Any]:
    if os.environ.get("ORCH_SETUP_MODE") == "1":
        return {}
    runtime_session, _runtime_store, runtime_error = _runtime_worker_binding()
    if runtime_error is not None:
        return {
            "decision": "block",
            "reason": (
                f"cmux worker session binding is invalid ({runtime_error});"
                " repair or revoke the binding before stopping"
            ),
        }
    if os.environ.get("ORCH_LANE") or runtime_session is not None:
        return {}  # a lane session is not the orchestrator; lane-stop owns its Stop
    if not _is_orchestrator_role():
        return {}
    state, store, resolution_error = _binding_parts(binding)
    if state is BindingState.BROKEN:
        return {
            "decision": "block",
            "reason": (
                f"orch store could not be resolved ({resolution_error}); repair"
                " the binding or interrupt this turn -- do not idle past open"
                " work"
            ),
        }
    if store is None:
        return {}
    try:
        if is_paused(store):
            return {}
        view = compute_frontier(store, persist=False)
        actionable = liveness_candidates(view)
    except Exception as exc:
        # Fail closed: an unreadable store must not silently allow idle.
        # Don't promise 'orch pause' here -- pause re-reads the same store
        # and cannot succeed on a torn graph; repair or interrupt.
        return {
            "decision": "block",
            "reason": (
                f"orch store unreadable ({exc}); repair the store or"
                " interrupt this turn -- do not idle past open work"
            ),
        }
    if not actionable:
        return {}
    if view.free_lanes <= 0:
        # At capacity: the queued work cannot be placed right now. If every
        # busy lane looks alive, idling is legitimate waiting, not drift --
        # a lane claim / the wake loop re-invokes this hook when a lane
        # frees. But if a busy lane has gone quiet past the stale bound, do
        # NOT idle on a possibly-dead lane: block and send the orchestrator
        # to sweep it (a stranded WORKING dispatch holds a slot forever
        # otherwise). The lane is never auto-freed -- the orchestrator
        # confirms alive-or-dead and reconciles.
        physical = _fresh_physical_lane_states(store)
        idle_lanes = (
            sorted(lane for lane, state in physical.items() if state == "idle")
            if physical is not None
            else []
        )
        if idle_lanes:
            return {
                "decision": "block",
                "reason": (
                    f"store reports full capacity ({view.occupied_lanes}/"
                    f"{view.max_lanes}) but the foreground fleet monitor sees"
                    f" idle lane(s) {', '.join(idle_lanes)}. Reconcile their"
                    " open dispatch outcomes before stopping; stale occupancy"
                    " is not permission to idle."
                ),
            }
        if (
            physical is None
            or sum(state == "working" for state in physical.values())
            < view.occupied_lanes
        ):
            return {
                "decision": "block",
                "reason": (
                    f"store reports full capacity ({view.occupied_lanes}/"
                    f"{view.max_lanes}) without a fresh physical fleet"
                    " observation. Start or repair `cmux-fleet monitor --orch-store"
                    " $ORCH_STORE` and reconcile capacity before stopping."
                ),
            }
        if view.stale_lanes <= 0:
            return {}
        return {
            "decision": "block",
            "reason": (
                f"at capacity ({view.occupied_lanes}/{view.max_lanes} lanes"
                f" busy) but {view.stale_lanes} lane(s) have gone quiet past"
                " the stale bound with work queued. Run a reconciling sweep"
                " (cmux-fleet sweep --reconcile --orch-store $ORCH_STORE):"
                " any lane observed IDLE is freed (its open dispatch is"
                " closed), which reopens capacity and re-surfaces unfinished"
                f" nodes. Then dispatch, or {_PAUSE_HINT}."
            ),
        }
    listing = "; ".join(f"{c.node} ({c.why})" for c in actionable[:3])
    capacity = (
        f"{view.occupied_lanes}/{view.max_lanes} lanes busy, {view.free_lanes} free"
    )
    if view.binding:
        reason = (
            f"orch frontier (BINDING) has {len(actionable)} startable"
            f" node(s) and free capacity ({capacity}); dispatch up to"
            f" {view.wip} now: {listing}. Send via cmux-fleet (--stage"
            " renders + routes + captures), record a reasoned 'orch override'"
            f" to pick another, or {_PAUSE_HINT}; deviation without override"
            " is refused."
        )
    else:
        reason = (
            f"orch frontier has {len(actionable)} startable node(s) and free"
            f" capacity ({capacity}); dispatch up to {view.wip} now:"
            f" {listing}. Choose freely and send via cmux-fleet (--stage"
            f" renders + routes + captures), or {_PAUSE_HINT}."
        )
    return {"decision": "block", "reason": reason}


# ---- PreToolUse (dispatch gate) ---------------------------------------------------


def classify_dispatch_command(command: str) -> str | None:
    """Deny-reason for a raw cmux dispatch, None when the command passes.

    Tokenizes rather than substring-matching: catches absolute paths,
    env prefixes/options, and compound commands, while letting cmux-fleet,
    the bare ``send-key <target> enter`` recovery nudge, and non-dispatch
    cmux verbs through. Unparseable Bash fails closed because the gate cannot
    prove that a raw dispatch is absent.
    """
    try:
        lexer = shlex.shlex(
            command,
            posix=True,
            punctuation_chars="();&|{}\n",
        )
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        lexer.commenters = ""
        tokens = list(lexer)
    except ValueError as exc:
        return (
            "could not safely parse the Bash command; raw dispatch cannot be"
            f" excluded ({exc})"
        )
    nested_reason = _nested_dispatch_reason(command, tokens)
    if nested_reason is not None:
        return nested_reason
    for index in _command_positions(tokens):
        if Path(tokens[index]).name != "cmux":
            continue
        rest = tokens[index + 1 :]
        if not rest:
            continue
        subcommand = rest[0]
        if subcommand not in _DISPATCH_SUBCOMMANDS:
            continue
        if subcommand == "send-key" and len(rest) == 3 and rest[2] == "enter":
            continue  # bare nudge `send-key <target> enter` only; anything
            # carrying key/text tokens before enter is a real dispatch
        return (
            f"raw 'cmux {subcommand}' dispatches bypass capture-before-"
            "dispatch; send through cmux-fleet instead (it renders the"
            " stage template, routes the profile, and captures the slice)"
        )
    return None


def _is_setup_control_bootstrap(command: str) -> bool:
    """Allow one setup-only raw send containing a fresh corch invocation.

    Work prompts remain denied. The bootstrap must carry a unique Claude
    session id and its handoff prompt in the process invocation itself.
    """
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        return False
    if any(_is_shell_separator(token) for token in tokens):
        return False
    positions = _command_positions(tokens)
    if len(positions) != 1 or Path(tokens[positions[0]]).name != "cmux":
        return False
    rest = tokens[positions[0] + 1 :]
    if "send" not in rest:
        return False
    send_index = rest.index("send")
    if send_index + 1 >= len(rest):
        return False
    try:
        invocation = shlex.split(rest[-1], posix=True)
    except ValueError:
        return False
    if not invocation or Path(invocation[0]).name != "corch":
        return False
    if "--setup" in invocation:
        return False
    try:
        session_index = invocation.index("--session-id")
    except ValueError:
        return False
    if session_index + 2 >= len(invocation):
        return False
    session_id = invocation[session_index + 1]
    try:
        import uuid

        uuid.UUID(session_id)
    except (ValueError, AttributeError):
        return False
    prompt = invocation[-1]
    return bool(prompt.strip()) and prompt != session_id


_WRAPPERS = frozenset(
    {
        "env",
        "exec",
        "nohup",
        "command",
        "sudo",
        # Bash control prefixes occupy command position but do not consume the
        # following command. Treat them like wrappers so compound forms cannot
        # hide a dispatch between punctuation boundaries.
        "!",
        "do",
        "elif",
        "else",
        "if",
        "then",
        "time",
        "until",
        "while",
    }
)
_SEPARATOR_CHARS = frozenset(";&|(){}\n")
_WRAPPER_OPTIONS_WITH_VALUE = frozenset(
    {
        ("env", "-u"),
        ("env", "--unset"),
        ("env", "-C"),
        ("env", "--chdir"),
        ("env", "-S"),
        ("env", "--split-string"),
        ("exec", "-a"),
        ("sudo", "-u"),
        ("sudo", "--user"),
        ("sudo", "-g"),
        ("sudo", "--group"),
        ("sudo", "-h"),
        ("sudo", "--host"),
        ("sudo", "-p"),
        ("sudo", "--prompt"),
        ("sudo", "-C"),
        ("sudo", "--close-from"),
        ("sudo", "-T"),
        ("sudo", "--command-timeout"),
        ("sudo", "-R"),
        ("sudo", "--chroot"),
        ("sudo", "-D"),
        ("sudo", "--chdir"),
    }
)
_NESTED_SHELLS = frozenset({"bash", "dash", "ksh", "sh", "zsh"})


def _is_shell_separator(token: str) -> bool:
    return bool(token) and all(char in _SEPARATOR_CHARS for char in token)


def _is_assignment(token: str) -> bool:
    if "=" not in token.split("/")[-1] or token.startswith("-"):
        return False
    head, _, _ = token.partition("=")
    return bool(head) and head.replace("_", "").isalnum()


def _command_positions(tokens: list[str]) -> list[int]:
    """Indexes of tokens in command position (start, after separators),
    skipping VAR=val prefixes and thin wrappers. 'cmux' as an ordinary
    argument (e.g. to echo) is not a command."""
    positions: list[int] = []
    expect_command = True
    active_wrapper: str | None = None
    wrapper_values_to_skip = 0
    for index, token in enumerate(tokens):
        if _is_shell_separator(token):
            expect_command = True
            active_wrapper = None
            wrapper_values_to_skip = 0
            continue
        if not expect_command:
            continue
        if wrapper_values_to_skip:
            wrapper_values_to_skip -= 1
            continue
        if _is_assignment(token):
            continue  # VAR=val prefix; still expecting the command
        if active_wrapper is not None:
            if token == "--":
                active_wrapper = None
                continue
            if token.startswith("-"):
                if (active_wrapper, token) in _WRAPPER_OPTIONS_WITH_VALUE:
                    wrapper_values_to_skip = 1
                continue
            active_wrapper = None
        executable = Path(token).name
        positions.append(index)
        if executable in _WRAPPERS:
            active_wrapper = executable
            continue
        expect_command = False
    return positions


def _segment_after(tokens: list[str], index: int) -> list[str]:
    segment: list[str] = []
    for token in tokens[index + 1 :]:
        if _is_shell_separator(token):
            break
        segment.append(token)
    return segment


def _dynamic_command_reason(token: str) -> str | None:
    if "$" not in token and "`" not in token:
        return None
    return (
        f"could not safely classify dynamic command position {token!r};"
        " raw dispatch cannot be excluded"
    )


def _executable_backtick_commands(command: str) -> tuple[list[str], bool]:
    """Literal backtick bodies outside single quotes, plus balance status."""

    bodies: list[str] = []
    single_quoted = False
    escaped = False
    active: list[str] | None = None
    for char in command:
        if escaped:
            if active is not None:
                active.append(char)
            escaped = False
            continue
        if char == "\\":
            escaped = True
            if active is not None:
                active.append(char)
            continue
        if char == "'" and active is None:
            single_quoted = not single_quoted
            continue
        if char == "`" and not single_quoted:
            if active is None:
                active = []
            else:
                bodies.append("".join(active))
                active = None
            continue
        if active is not None:
            active.append(char)
    return bodies, active is None


def _has_executable_parenthesized_substitution(command: str) -> bool:
    """Conservatively identify command/process substitution outside literals."""

    single_quoted = False
    double_quoted = False
    escaped = False
    for index, char in enumerate(command[:-1]):
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if char == "'" and not double_quoted:
            single_quoted = not single_quoted
            continue
        if char == '"' and not single_quoted:
            double_quoted = not double_quoted
            continue
        if not single_quoted and command[index : index + 2] in {"$(", "<(", ">("}:
            return True
    return False


def _literal_nested_commands(
    command: str, tokens: list[str]
) -> tuple[list[str], str | None]:
    """Extract literal nested commands or explain why classification is unsafe."""
    if _has_executable_parenthesized_substitution(command):
        return [], (
            "could not safely classify command or process substitution; raw"
            " dispatch cannot be excluded"
        )

    backticks, balanced = _executable_backtick_commands(command)
    if not balanced:
        return [], (
            "could not safely parse command substitution; raw dispatch"
            " cannot be excluded"
        )

    nested_commands = list(backticks)
    for index in _command_positions(tokens):
        executable_token = tokens[index]
        executable = Path(executable_token).name
        dynamic = _dynamic_command_reason(executable_token)
        if dynamic is not None:
            return [], dynamic
        segment = _segment_after(tokens, index)
        nested: str | None = None
        if executable in _NESTED_SHELLS:
            for option_index, option in enumerate(segment):
                if option == "-c" or (
                    option.startswith("-")
                    and not option.startswith("--")
                    and "c" in option[1:]
                ):
                    if option_index + 1 >= len(segment):
                        return [], (
                            "could not safely parse nested shell command; raw"
                            " dispatch cannot be excluded"
                        )
                    nested = segment[option_index + 1]
                    break
        elif executable == "eval":
            nested = " ".join(segment) if segment else None
        elif executable == "env":
            for option_index, option in enumerate(segment):
                if option in {"-S", "--split-string"}:
                    if option_index + 1 >= len(segment):
                        return [], (
                            "could not safely parse env split-string; raw"
                            " dispatch cannot be excluded"
                        )
                    nested = segment[option_index + 1]
                    break
                for prefix in ("-S=", "--split-string="):
                    if option.startswith(prefix):
                        nested = option[len(prefix) :]
                        break
                if nested is None and option.startswith("-S") and len(option) > 2:
                    nested = option[2:]
                if nested is not None:
                    break
        if nested is not None:
            if not nested:
                return [], (
                    "could not safely parse an empty nested command; raw"
                    " dispatch cannot be excluded"
                )
            nested_commands.append(nested)
    return nested_commands, None


def _nested_dispatch_reason(command: str, tokens: list[str]) -> str | None:
    """Classify literal interpreter/eval/env command strings recursively."""

    nested_commands, error = _literal_nested_commands(command, tokens)
    if error is not None:
        return error
    for nested in nested_commands:
        reason = classify_dispatch_command(nested)
        if reason is not None:
            return reason
    return None


def _pretool_denial(reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _browser_tool(tool_name: str) -> bool:
    lowered = tool_name.lower()
    return tool_name in _BROWSER_TOOLS or any(
        marker in lowered for marker in _BROWSER_TOOL_MARKERS
    )


def _policy_cwd(payload: Mapping[str, Any]) -> Path:
    raw = payload.get("cwd", os.getcwd())
    if not isinstance(raw, str) or not raw:
        raise PolicyViolation("unclassifiable mutation: hook cwd is not a path")
    return Path(raw)


def _path_operand(token: str) -> bool:
    return bool(token) and not token.startswith("-") and not _is_shell_separator(token)


def _validate_policy_target(
    token: str,
    *,
    policy: DispatchPolicy,
    cwd: Path,
) -> str | None:
    if any(marker in token for marker in ("$", "`", "\x00")):
        return f"unclassifiable mutation target {token!r}"
    try:
        validate_mutation_path(token, policy=policy, cwd=cwd)
    except PolicyViolation as exc:
        return str(exc)
    return None


def _executable_tokens(tokens: list[str]) -> set[str]:
    candidates: set[str] = set()
    for index in _command_positions(tokens):
        executable_token = tokens[index]
        executable = Path(executable_token).name
        candidates.add(executable_token)
        if executable in _INTERPRETER_EXECUTABLES:
            for token in _segment_after(tokens, index):
                if token.startswith("-") or _is_assignment(token):
                    continue
                candidates.add(token)
                break
    return candidates


def _browser_candidate(candidate: str) -> bool:
    lowered = candidate.lower()
    basename = Path(lowered).name
    return (
        basename in _BROWSER_EXECUTABLES
        or "ms-playwright" in Path(lowered).parts
        or basename.startswith(("chrome-", "chromium-", "playwright-"))
    )


def _option_value(
    segment: list[str],
    index: int,
    *,
    option: str,
) -> tuple[str | None, int]:
    """Return a separate or ``--flag=value`` option value and tokens used."""
    token = segment[index]
    if token == option:
        if index + 1 >= len(segment):
            return None, 1
        return segment[index + 1], 2
    prefix = f"{option}="
    if token.startswith(prefix):
        return token[len(prefix) :], 1
    if (
        option.startswith("-")
        and not option.startswith("--")
        and token.startswith(option)
        and len(token) > len(option)
    ):
        return token[len(option) :], 1
    return None, 0


def _validate_output_options(
    segment: list[str],
    *,
    policy: DispatchPolicy,
    cwd: Path,
) -> str | None:
    """Validate common build/test output flags before allowing the command."""
    index = 0
    while index < len(segment):
        for option in _GENERIC_OUTPUT_OPTIONS:
            target, consumed = _option_value(segment, index, option=option)
            if not consumed:
                continue
            if target is None:
                return f"unclassifiable mutation: {option!r} has no target"
            reason = _validate_policy_target(target, policy=policy, cwd=cwd)
            if reason is not None:
                return reason
            index += consumed
            break
        else:
            index += 1
    return None


def _git_policy_reason(
    segment: list[str], *, policy: DispatchPolicy, cwd: Path
) -> str | None:
    """Fence git's alternate checkout and explicit output-path forms."""
    effective_cwd = cwd
    index = 0
    while index < len(segment):
        token = segment[index]
        target: str | None = None
        consumed = 0
        for option in ("-C", "--git-dir", "--work-tree"):
            target, consumed = _option_value(segment, index, option=option)
            if consumed:
                break
        if consumed:
            if target is None:
                return f"unclassifiable mutation: git {token!r} has no path"
            try:
                validate_mutation_path(target, policy=policy, cwd=effective_cwd)
            except PolicyViolation as exc:
                return str(exc)
            if token == "-C" or token.startswith("-C"):
                effective_cwd = (effective_cwd / target).resolve(strict=False)
            index += consumed
            continue
        index += 1

    reason = _validate_output_options(segment, policy=policy, cwd=effective_cwd)
    if reason is not None:
        return reason

    positional: list[str] = []
    index = 0
    while index < len(segment):
        token = segment[index]
        for option in ("-C", "--git-dir", "--work-tree"):
            _target, consumed = _option_value(segment, index, option=option)
            if consumed:
                index += consumed
                break
        else:
            if not token.startswith("-"):
                positional.append(token)
            index += 1
    command = positional[0] if positional else None
    if command == "clone" and len(positional) >= 3:
        return _validate_policy_target(positional[-1], policy=policy, cwd=effective_cwd)
    if command == "worktree" and len(positional) >= 3 and positional[1] == "add":
        return _validate_policy_target(positional[2], policy=policy, cwd=effective_cwd)
    return None


def _sed_policy_reason(
    segment: list[str], *, policy: DispatchPolicy, cwd: Path
) -> str | None:
    in_place = any(
        token == "--in-place"
        or token.startswith("--in-place=")
        or (token.startswith("-i") and token != "-")
        for token in segment
    )
    if not in_place:
        return None
    # The first non-option is the sed program; every later non-option is an
    # in-place mutation target. Dynamic programs/targets are deliberately
    # refused because the hook cannot determine the write set.
    operands = [token for token in segment if _path_operand(token)]
    targets = operands[1:]
    if not targets:
        return "unclassifiable mutation: sed in-place has no file target"
    for target in targets:
        reason = _validate_policy_target(target, policy=policy, cwd=cwd)
        if reason is not None:
            return reason
    return None


def _dd_policy_reason(
    segment: list[str], *, policy: DispatchPolicy, cwd: Path
) -> str | None:
    outputs = [token[3:] for token in segment if token.startswith("of=")]
    if not outputs:
        return None  # stdout-only dd is not a filesystem mutation
    for target in outputs:
        if not target:
            return "unclassifiable mutation: dd output has no target"
        reason = _validate_policy_target(target, policy=policy, cwd=cwd)
        if reason is not None:
            return reason
    return None


def _interpreter_policy_reason(executable: str, segment: list[str]) -> str | None:
    """Allow bounded test entry points, never opaque inline/script execution."""
    if any(
        token in _INTERPRETER_EVAL_OPTIONS
        or any(token.startswith(f"{option}=") for option in _INTERPRETER_EVAL_OPTIONS)
        or token.startswith(("-c", "-e"))
        or (executable == "node" and token.startswith("-p"))
        for token in segment
    ):
        return (
            f"unclassifiable mutation: {executable!r} inline evaluation is"
            " not inspectable by dispatch policy"
        )
    if executable in {"python", "python3"}:
        if (
            len(segment) >= 2
            and segment[0] == "-m"
            and segment[1]
            in {
                "compileall",
                "mypy",
                "pytest",
                "ruff",
                "unittest",
            }
        ):
            return None
        if segment and segment[0] in {"--version", "-V"}:
            return None
    if executable == "node" and segment and segment[0] in {"--test", "--version", "-v"}:
        return None
    if (
        executable in {"ruby", "perl"}
        and segment
        and segment[0]
        in {
            "--version",
            "-v",
        }
    ):
        return None
    return (
        f"unclassifiable mutation: {executable!r} program execution is"
        " not inspectable by dispatch policy"
    )


def _launcher_nested_command(executable: str, segment: list[str]) -> str | None:
    """Extract common package-runner commands so they get full classification."""
    if executable == "uv" and "run" in segment:
        start = segment.index("run") + 1
    elif executable in {"npx", "uvx"}:
        start = 0
    else:
        return None
    while start < len(segment) and (
        segment[start] == "--" or segment[start].startswith("-")
    ):
        start += 1
    if start >= len(segment):
        return ""
    return shlex.join(segment[start:])


def _policy_bash_reason(
    command: str,
    *,
    policy: DispatchPolicy,
    cwd: Path,
    depth: int = 0,
) -> str | None:
    if depth > 4:
        return "unclassifiable mutation: nested shell depth exceeds policy limit"
    dispatch_reason = classify_dispatch_command(command)
    if dispatch_reason is not None:
        return dispatch_reason
    try:
        lexer = shlex.shlex(
            command,
            posix=True,
            punctuation_chars="();&|{}<>\n",
        )
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        lexer.commenters = ""
        tokens = list(lexer)
    except ValueError as exc:
        return f"unclassifiable mutation: Bash command cannot be parsed ({exc})"

    try:
        validate_mutation_path(cwd, policy=policy, cwd=cwd)
    except PolicyViolation as exc:
        return str(exc)

    nested_commands, nested_error = _literal_nested_commands(command, tokens)
    if nested_error is not None:
        return f"unclassifiable mutation: {nested_error}"
    for nested in nested_commands:
        reason = _policy_bash_reason(
            nested,
            policy=policy,
            cwd=cwd,
            depth=depth + 1,
        )
        if reason is not None:
            return reason

    executables = {
        Path(tokens[index]).name.lower() for index in _command_positions(tokens)
    }
    cwd_executables = executables & _CWD_EXECUTABLES
    if cwd_executables:
        executable = sorted(cwd_executables)[0]
        return (
            "unclassifiable mutation: shell cwd-changing command "
            f"{executable!r} cannot be safely rebased"
        )

    executable_tokens = _executable_tokens(tokens)
    browser_candidates = {
        candidate for candidate in executable_tokens if _browser_candidate(candidate)
    }
    if policy.browser_authority == "deny" and browser_candidates:
        executable = sorted(browser_candidates)[0]
        return f"browser authority is denied; refusing Bash executable {executable!r}"

    candidates = {Path(candidate).name for candidate in executable_tokens}
    for candidate in sorted(candidates):
        normalized = candidate.removesuffix(".py")
        if _RENDERER_MARKER.search(normalized) is None:
            continue
        if candidate not in policy.local_renderer_authority and (
            normalized not in policy.local_renderer_authority
        ):
            return f"local renderer {candidate!r} is not authorized by dispatch policy"

    for index, token in enumerate(tokens):
        if token in _OUTPUT_REDIRECT_OPERATORS:
            if index + 1 >= len(tokens):
                return "unclassifiable mutation: output redirection has no target"
            target = tokens[index + 1]
            if token == ">&" and (target.isdigit() or target == "-"):
                continue
            reason = _validate_policy_target(target, policy=policy, cwd=cwd)
            if reason is not None:
                return reason

    for index in _command_positions(tokens):
        executable = Path(tokens[index]).name.lower()
        segment = _segment_after(tokens, index)
        reason = _validate_output_options(segment, policy=policy, cwd=cwd)
        if reason is not None:
            return reason

        nested = _launcher_nested_command(executable, segment)
        if nested is not None:
            if not nested:
                return f"unclassifiable mutation: {executable!r} has no command"
            reason = _policy_bash_reason(
                nested, policy=policy, cwd=cwd, depth=depth + 1
            )
            if reason is not None:
                return reason
            continue

        if executable in _INTERPRETER_EXECUTABLES - {"npx", "uvx"}:
            reason = _interpreter_policy_reason(executable, segment)
            if reason is not None:
                return reason
            continue
        if executable == "git":
            reason = _git_policy_reason(segment, policy=policy, cwd=cwd)
            if reason is not None:
                return reason
            continue
        if executable == "sed":
            reason = _sed_policy_reason(segment, policy=policy, cwd=cwd)
            if reason is not None:
                return reason
            continue
        if executable == "dd":
            reason = _dd_policy_reason(segment, policy=policy, cwd=cwd)
            if reason is not None:
                return reason
            continue
        if executable in _MUTATING_EXECUTABLES:
            operands = [token for token in segment if _path_operand(token)]
            if not operands:
                return (
                    f"unclassifiable mutation: {executable!r} has no"
                    " classifiable target"
                )
            for operand in operands:
                reason = _validate_policy_target(operand, policy=policy, cwd=cwd)
                if reason is not None:
                    return reason
            continue
        if (
            executable in _READ_ONLY_EXECUTABLES
            or executable in _WORKSPACE_EXECUTABLES
            or executable in _NESTED_SHELLS
            or executable in _WRAPPERS
            or executable in policy.local_renderer_authority
        ):
            continue
        return (
            f"unclassifiable mutation: executable {executable!r} has no"
            " dispatch-policy filesystem classifier"
        )
    return None


def _policy_pretool_reason(
    payload: Mapping[str, Any], policy: DispatchPolicy
) -> str | None:
    tool_name = payload.get("tool_name")
    if not isinstance(tool_name, str) or not tool_name:
        return "unclassifiable mutation: tool_name is missing"
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, Mapping):
        return "unclassifiable mutation: tool_input must be an object"

    if tool_name in _FILE_MUTATING_TOOL_PATHS:
        key = _FILE_MUTATING_TOOL_PATHS[tool_name]
        target = tool_input.get(key)
        if not isinstance(target, str) or not target:
            return f"unclassifiable mutation: {tool_name} has no valid {key}"
        return _validate_policy_target(
            target,
            policy=policy,
            cwd=_policy_cwd(payload),
        )

    if _browser_tool(tool_name):
        if policy.browser_authority == "deny":
            return f"browser authority is denied; refusing tool {tool_name!r}"
        return None

    if tool_name == "Bash":
        command = tool_input.get("command")
        if not isinstance(command, str):
            return "unclassifiable mutation: Bash command must be a string"
        return _policy_bash_reason(
            command,
            policy=policy,
            cwd=_policy_cwd(payload),
        )
    return None


def hook_pretool(
    payload: dict[str, Any],
    binding: HookBinding,
    *,
    policy: DispatchPolicy | None = None,
) -> dict[str, Any]:
    runtime_session, runtime_store, runtime_error = _runtime_worker_binding()
    if runtime_error is not None:
        return _pretool_denial(
            f"active cmux session binding is invalid: {runtime_error}"
        )
    if runtime_session is None:
        workspace = os.environ.get("CMUX_WORKSPACE_ID")
        surface = os.environ.get("CMUX_SURFACE_ID")
        if workspace and surface:
            try:
                historical = load_session_binding(workspace=workspace, surface=surface)
            except Exception as exc:
                return _pretool_denial(f"active cmux session binding is invalid: {exc}")
            if historical is not None and not historical.active:
                return _pretool_denial(
                    "active cmux session binding is terminal/revoked;"
                    " refusing worker tool execution"
                )
    if runtime_session is not None:
        assert runtime_store is not None
        try:
            acknowledge_worker_started(
                runtime_store,
                binding=runtime_session,
                packaged_orch_executable=(
                    Path(__file__).resolve().parents[1] / "bin" / "orch"
                ),
            )
        except Exception as exc:
            return _pretool_denial(f"worker-start acknowledgement failed: {exc}")
    active_policy = policy
    if runtime_session is not None:
        try:
            bound_policy = DispatchPolicy.from_mapping(runtime_session.policy)
            checkout = runtime_session.checkout_path.resolve(strict=False)
            permitted = {
                path.resolve(strict=False)
                for path in bound_policy.permitted_checkout_paths
            }
            if checkout not in permitted:
                raise PolicyContractError(
                    "bound checkout is absent from permitted checkout paths"
                )
            if (
                active_policy is not None
                and active_policy.to_mapping() != bound_policy.to_mapping()
            ):
                raise PolicyContractError(
                    "explicit hook policy conflicts with cmux session binding"
                )
            active_policy = bound_policy
        except (PolicyContractError, OSError) as exc:
            return _pretool_denial(f"active session policy is invalid: {exc}")
    if active_policy is None and os.environ.get("ORCH_LANE"):
        try:
            active_policy = runtime_dispatch_policy()
        except PolicyContractError as exc:
            return _pretool_denial(f"active dispatch policy is invalid: {exc}")
    if active_policy is not None:
        try:
            policy_reason = _policy_pretool_reason(payload, active_policy)
        except PolicyViolation as exc:
            policy_reason = str(exc)
        if policy_reason is not None:
            return _pretool_denial(policy_reason)

    if os.environ.get("ORCH_LANE") or runtime_session is not None:
        return {}  # a lane without an attached policy has no legacy dispatch gate
    if not _is_orchestrator_role() and os.environ.get("ORCH_SETUP_MODE") != "1":
        return {}
    state, _store, _error = _binding_parts(binding)
    if state in {BindingState.ABSENT, BindingState.PARKED}:
        return {}  # normal unbound/parked sessions are outside orch mode
    if payload.get("tool_name") != "Bash":
        return {}
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, Mapping):
        return _pretool_denial(
            "malformed Bash hook payload: tool_input must be an object;"
            " raw dispatch cannot be excluded"
        )
    command = tool_input.get("command")
    if not isinstance(command, str):
        return _pretool_denial(
            "malformed Bash hook payload: command must be a string;"
            " raw dispatch cannot be excluded"
        )
    if os.environ.get("ORCH_SETUP_MODE") == "1" and _is_setup_control_bootstrap(
        command
    ):
        return {}
    reason = classify_dispatch_command(command)
    if reason is None:
        return {}
    return _pretool_denial(reason)


# ---- lane Stop (same-slice pull, U8) ----------------------------------------------


def hook_lane_stop(payload: dict[str, Any], binding: HookBinding) -> dict[str, Any]:
    """Enforce evidence before a dispatched lane stops, then pull its next node.

    Order: (1) an operator override (``ORCH_LANE_STOP=force``) allows the stop
    unconditionally, logged loudly, before any store read. (2) Inert outside a
    real dispatched lane (no ORCH_LANE / no store). (3) The evidence gate: for
    every OPEN dispatch this lane holds, the current epoch must carry either a
    stage-completion for its dispatch stage or an explicit non-completion; a
    silent walk-away blocks with what is missing named. (4) With every open
    dispatch accounted for, fall through to the same-slice pull so the lane
    advances to its next startable node.

    Identity contract: ORCH_LANE must byte-equal the lane token under which
    cmux-fleet recorded the dispatch. A token with no open dispatch is
    loud-inert (trust the store fact, never the hand-set env var alone -- a
    lane is never trapped by someone else's store state). Fail-closed,
    direction-aware: every uncertainty routes to allow/inert.
    """
    if os.environ.get("ORCH_LANE_STOP") == "force":
        print(
            "orch lane-stop: ORCH_LANE_STOP=force -- allowing stop"
            " unconditionally (operator override)",
            file=sys.stderr,
        )
        return {}
    runtime_session, runtime_store, runtime_error = _runtime_worker_binding()
    if runtime_error is not None:
        return {
            "decision": "block",
            "reason": (
                "cmux worker session binding is invalid ("
                f"{runtime_error}); repair or revoke the binding before stopping"
            ),
        }
    lane = (
        runtime_session.lane
        if runtime_session is not None
        else os.environ.get("ORCH_LANE")
    )
    state, store, _error = _binding_parts(binding)
    if runtime_store is not None:
        store = runtime_store
    elif state is not BindingState.RESOLVED:
        store = None
    if not lane or store is None:
        return {}  # silently inert: not an orch-dispatched lane session
    try:
        evidence = lane_stop_evidence(store, lane=lane)
    except Exception as exc:
        # Fail-safe: an unreadable store must not trap the lane.
        print(
            f"orch lane-stop [{lane}]: store unreadable ({exc});"
            " continuing without enforcement",
            file=sys.stderr,
        )
        return {}
    if evidence.stageless:
        # An open dispatch with no recorded stage cannot be enforced (R3
        # fail-safe). Say so loudly rather than fall silently inert -- an
        # unstaged send is the repo's classic silent-wiring hole.
        print(
            f"orch lane-stop [{lane}]: open dispatch(es)"
            f" {', '.join(evidence.stageless)} carry no dispatch stage"
            " (unstaged send); the evidence gate cannot enforce them and"
            " allowed them through. Dispatch via cmux-fleet --stage so"
            " completion is enforced.",
            file=sys.stderr,
        )
    if evidence.verdict == "block":
        return {"decision": "block", "reason": evidence.reason}
    if evidence.verdict == "inert":
        # No open dispatch for this lane: not a real dispatched lane, or every
        # dispatch is closed/released. Loud-inert, stop allowed.
        print(
            f"orch lane-stop [{lane}]: no open dispatch for this lane;"
            " nothing to enforce",
            file=sys.stderr,
        )
        return {}
    # verdict == "allow": every open dispatch is accounted for. Pull the next
    # in-slice node so the lane keeps advancing rather than idling early.
    try:
        result = next_for_lane(store, lane=lane)
    except NextError as exc:
        print(f"orch lane-stop [{lane}]: {exc}", file=sys.stderr)
        return {}
    except Exception as exc:
        print(
            f"orch lane-stop [{lane}]: store unreadable ({exc});"
            " continuing without pull",
            file=sys.stderr,
        )
        return {}
    if result.node is None:
        return {}  # slice exhausted: the final claim signals done
    return {
        "decision": "block",
        "reason": (
            f"your slice has a startable node: {result.node}. Continue with"
            f" it now -- render the prompt via 'orch template render"
            f" {result.node} --stage <your dispatch stage> --store"
            f' "$ORCH_STORE"\', work it, and claim per the contract.'
        ),
    }


# ---- SessionStart -----------------------------------------------------------------


def hook_session_start(payload: dict[str, Any], binding: HookBinding) -> dict[str, Any]:
    if os.environ.get("ORCH_SETUP_MODE") == "1":
        return {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": (
                    "ORCHESTRATOR SETUP MODE. Do not inspect the repository, DAG, "
                    "frontier, lanes, or tools yet. Do not route or dispatch work. "
                    "First invoke /cmux-orchestrate:setup-cmux-orchestrator and "
                    "ask its blocking Round A questions. Wait for the user's answers."
                ),
            }
        }
    runtime_session, _runtime_store, runtime_error = _runtime_worker_binding()
    if runtime_error is not None:
        return {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": (
                    "cmux worker session binding is invalid: " + runtime_error
                ),
            }
        }
    if os.environ.get("ORCH_LANE") or runtime_session is not None:
        return {}  # a lane session is not the orchestrator; no brief
    if not _is_orchestrator_role():
        return {}
    state, store, _error = _binding_parts(binding)
    if state is not BindingState.RESOLVED or store is None:
        return {}
    try:
        brief = render_brief(store)
        view = compute_frontier(store, persist=False)
        context = (
            f"{brief}\n\nfrontier wip: {view.wip}\n\n"
            "ORCH MASTER LOOP: orient -> dispatch -> monitor -> evidence ->"
            " solve -> reconcile.\n"
            "- orient: `orch brief`; `orch frontier` (startable + why-excluded);"
            " `orch watch` (live TUI).\n"
            "- dispatch: cmux-fleet send --node <lane>=<node> --stage"
            f" <{'|'.join(DISPATCH_STAGES)}> --orch-store"
            " $ORCH_STORE (renders +"
            " routes + captures the slice; never raw 'cmux send').\n"
            "- monitor: keep `cmux-fleet monitor --orch-store $ORCH_STORE`"
            " visible in its dedicated control surface; use `cmux-fleet sweep"
            " --reconcile` only for explicit reconciliation;"
            " `orch reconcile-observed` records diagnostic worker_idle without"
            " freeing capacity; only positively_unsent or explicit"
            " worker_terminal releases a lane.\n"
            "- evidence: `orch stage complete <node> <stage>`;"
            " `orch verdict <node> --stage variant-analysis|review --verdict"
            " ... --reason ...`;"
            " `orch gate <node> <stage>`; `orch lane-outcome <node> --outcome"
            " blocked|transferred|cancelled --reason ...`.\n"
            "- solve: `orch solve <node> --tip <sha>` (evidence-gated);"
            " `orch auto-solve`; `orch reconcile-integration` (detect on-main).\n"
            "- control: `orch pause --reason ...`; `orch state <node> --to <s>"
            " --reason <r>` (solved is refused); `orch findings`.\n"
            "Lifecycle: draft -> backlog -> dispatchable -> in-stage ->"
            " in-acceptance -> held/solved (+ blocked/transferred/superseded/"
            "cancelled). A hard-blocker unblocks only on solved AND on-main.\n"
            "Full operating manual: invoke the /cmux-orchestrate:orch-master"
            " skill."
        )
    except Exception as exc:
        # SessionStart cannot block; surface the problem loudly instead.
        context = (
            f"orch store unreadable at session start ({exc});"
            " fix the store before orchestrating"
        )
    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": context,
        }
    }
