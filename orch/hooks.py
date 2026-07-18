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
import shlex
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from orch.brief import render_brief
from orch.frontier import (
    NextError,
    compute_frontier,
    liveness_candidates,
    next_for_lane,
)
from orch.graph import is_paused
from orch.lane_stop import lane_stop_evidence
from orch.store import Store
from orch.store_resolve import BindingState, StoreResolution

_DISPATCH_SUBCOMMANDS = frozenset({"send", "send-key"})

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


# ---- Stop -----------------------------------------------------------------------


def hook_stop(payload: dict[str, Any], binding: HookBinding) -> dict[str, Any]:
    if os.environ.get("ORCH_LANE"):
        return {}  # a lane session is not the orchestrator; lane-stop owns its Stop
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
        f"{view.occupied_lanes}/{view.max_lanes} lanes busy,"
        f" {view.free_lanes} free"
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
        rest = tokens[index + 1:]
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


_WRAPPERS = frozenset(
    {
        "env",
        "exec",
        "nohup",
        "command",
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
    for token in tokens[index + 1:]:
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
        if not single_quoted and command[index:index + 2] in {"$(", "<(", ">("}:
            return True
    return False


def _nested_dispatch_reason(command: str, tokens: list[str]) -> str | None:
    """Classify literal interpreter/eval/env command strings recursively."""

    if _has_executable_parenthesized_substitution(command):
        return (
            "could not safely classify command or process substitution; raw"
            " dispatch cannot be excluded"
        )

    backticks, balanced = _executable_backtick_commands(command)
    if not balanced:
        return (
            "could not safely parse command substitution; raw dispatch"
            " cannot be excluded"
        )
    for nested in backticks:
        reason = classify_dispatch_command(nested)
        if reason is not None:
            return reason

    for index in _command_positions(tokens):
        executable_token = tokens[index]
        executable = Path(executable_token).name
        dynamic = _dynamic_command_reason(executable_token)
        if dynamic is not None:
            return dynamic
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
                        return (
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
                        return (
                            "could not safely parse env split-string; raw"
                            " dispatch cannot be excluded"
                        )
                    nested = segment[option_index + 1]
                    break
                for prefix in ("-S=", "--split-string="):
                    if option.startswith(prefix):
                        nested = option[len(prefix):]
                        break
                if nested is None and option.startswith("-S") and len(option) > 2:
                    nested = option[2:]
                if nested is not None:
                    break
        if nested is not None:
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


def hook_pretool(payload: dict[str, Any], binding: HookBinding) -> dict[str, Any]:
    if os.environ.get("ORCH_LANE"):
        return {}  # a lane session is not the orchestrator; no dispatch gate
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
    lane = os.environ.get("ORCH_LANE")
    state, store, _error = _binding_parts(binding)
    if state is not BindingState.RESOLVED:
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
            f" \"$ORCH_STORE\"', work it, and claim per the contract."
        ),
    }


# ---- SessionStart -----------------------------------------------------------------


def hook_session_start(
    payload: dict[str, Any], binding: HookBinding
) -> dict[str, Any]:
    if os.environ.get("ORCH_LANE"):
        return {}  # a lane session is not the orchestrator; no brief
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
            " <plan|impl|review|compound> --orch-store $ORCH_STORE (renders +"
            " routes + captures the slice; never raw 'cmux send').\n"
            "- monitor: cmux-fleet sweep --reconcile;"
            " `orch reconcile-observed` frees idle lanes.\n"
            "- evidence: `orch stage complete <node> <stage>`;"
            " `orch verdict <node> --stage review --verdict ... --reason ...`;"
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
