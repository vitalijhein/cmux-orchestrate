"""Claude Code hook adapters (self-steering U7/U8).

Each hook is a pure function from (stdin payload, store) to the decision
dict Claude Code expects; ``hooks/hooks.json`` wires the events to
``orch hook <event>`` one-liners. All intelligence stays here in the
package so the logic is unit-testable and portable to other harnesses.

Fail-closed posture: with ORCH_STORE configured but unreadable, the Stop
hook BLOCKS with a diagnostic (silent idle would be the fail-open hole);
without ORCH_STORE the hooks are inert -- a session without a configured
program is not an orchestrator session.
"""

from __future__ import annotations

import os
import shlex
from pathlib import Path
from typing import Any

from orch.brief import render_brief
from orch.frontier import compute_frontier, liveness_candidates
from orch.graph import is_paused
from orch.store import Store

_DISPATCH_SUBCOMMANDS = frozenset({"send", "send-key"})

_PAUSE_HINT = "suspend loudly with 'orch pause --reason ...'"


def store_from_env() -> Store | None:
    root = os.environ.get("ORCH_STORE")
    if not root:
        return None
    return Store.open(Path(root))


# ---- Stop -----------------------------------------------------------------------


def hook_stop(payload: dict[str, Any], store: Store | None) -> dict[str, Any]:
    if store is None:
        return {}
    try:
        if is_paused(store):
            return {}
        view = compute_frontier(store, persist=False)
        actionable = liveness_candidates(view)
    except Exception as exc:
        # Fail closed: an unreadable store must not silently allow idle.
        return {
            "decision": "block",
            "reason": (
                f"orch store unreadable ({exc}); fix the store or run"
                f" 'orch pause --reason ...' before stopping (fail-closed)"
            ),
        }
    if not actionable:
        return {}
    listing = "; ".join(f"{c.node} ({c.why})" for c in actionable[:3])
    if view.binding:
        reason = (
            f"orch frontier (BINDING) has {len(actionable)} startable"
            f" node(s), wip {view.wip}: {listing}. Dispatch the top pick via"
            " cmux-fleet (orch template render + send) or record a reasoned"
            " 'orch override'; deviation without override is refused."
        )
    else:
        reason = (
            f"orch frontier has {len(actionable)} startable node(s),"
            f" wip {view.wip}: {listing}. Choose freely and dispatch via"
            f" cmux-fleet (orch template render + send), or {_PAUSE_HINT}."
        )
    return {"decision": "block", "reason": reason}


# ---- PreToolUse (dispatch gate) ---------------------------------------------------


def classify_dispatch_command(command: str) -> str | None:
    """Deny-reason for a raw cmux dispatch, None when the command passes.

    Tokenizes rather than substring-matching: catches absolute paths,
    env prefixes, and compound commands, while letting cmux-fleet, the
    bare ``send-key <target> enter`` recovery nudge, and non-dispatch
    cmux verbs through. Cooperative drift-prevention, not a sandbox:
    unparseable quoting passes (conformance reporting backstops).
    """
    try:
        tokens = shlex.split(command)
    except ValueError:
        return None
    for index in _command_positions(tokens):
        if Path(tokens[index]).name != "cmux":
            continue
        rest = tokens[index + 1:]
        if not rest:
            continue
        subcommand = rest[0]
        if subcommand not in _DISPATCH_SUBCOMMANDS:
            continue
        if subcommand == "send-key" and rest[-1] == "enter":
            continue  # benign composer nudge for stuck panes
        return (
            f"raw 'cmux {subcommand}' dispatches bypass capture-before-"
            "dispatch; send through cmux-fleet.py instead (it renders the"
            " stage template, routes the profile, and captures the slice)"
        )
    return None


_WRAPPERS = frozenset({"env", "exec", "nohup", "command"})
_SEPARATORS = frozenset({"&&", "||", ";", "|", "&"})


def _command_positions(tokens: list[str]) -> list[int]:
    """Indexes of tokens in command position (start, after separators),
    skipping VAR=val prefixes and thin wrappers. 'cmux' as an ordinary
    argument (e.g. to echo) is not a command."""
    positions: list[int] = []
    expect_command = True
    for index, token in enumerate(tokens):
        if token in _SEPARATORS:
            expect_command = True
            continue
        if not expect_command:
            continue
        if "=" in token.split("/")[-1] and not token.startswith("-"):
            head, _, _ = token.partition("=")
            if head.replace("_", "").isalnum():
                continue  # VAR=val prefix; still expecting the command
        if token in _WRAPPERS:
            continue
        positions.append(index)
        expect_command = False
    return positions


def hook_pretool(payload: dict[str, Any], store: Store | None) -> dict[str, Any]:
    if payload.get("tool_name") != "Bash":
        return {}
    command = (payload.get("tool_input") or {}).get("command") or ""
    reason = classify_dispatch_command(command)
    if reason is None:
        return {}
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


# ---- SessionStart -----------------------------------------------------------------


def hook_session_start(
    payload: dict[str, Any], store: Store | None
) -> dict[str, Any]:
    if store is None:
        return {}
    try:
        brief = render_brief(store)
        view = compute_frontier(store, persist=False)
        context = f"{brief}\n\nfrontier wip: {view.wip}"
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
