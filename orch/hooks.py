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
import sys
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

_DISPATCH_SUBCOMMANDS = frozenset({"send", "send-key"})

_PAUSE_HINT = "suspend loudly with 'orch pause --reason ...'"


def store_from_env() -> Store | None:
    root = os.environ.get("ORCH_STORE")
    if not root:
        return None
    return Store.open(Path(root))


# ---- Stop -----------------------------------------------------------------------


def hook_stop(payload: dict[str, Any], store: Store | None) -> dict[str, Any]:
    if os.environ.get("ORCH_LANE"):
        return {}  # a lane session is not the orchestrator; lane-stop owns its Stop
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
                " (cmux-fleet.py sweep --reconcile --orch-store $ORCH_STORE):"
                " any lane observed IDLE is freed (its open dispatch is"
                " RELEASED), which reopens capacity and re-surfaces unfinished"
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
            f" {view.wip} now: {listing}. Send via cmux-fleet.py (--stage"
            " renders + routes + captures), record a reasoned 'orch override'"
            f" to pick another, or {_PAUSE_HINT}; deviation without override"
            " is refused."
        )
    else:
        reason = (
            f"orch frontier has {len(actionable)} startable node(s) and free"
            f" capacity ({capacity}); dispatch up to {view.wip} now:"
            f" {listing}. Choose freely and send via cmux-fleet.py (--stage"
            f" renders + routes + captures), or {_PAUSE_HINT}."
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
        if subcommand == "send-key" and len(rest) == 3 and rest[2] == "enter":
            continue  # bare nudge `send-key <target> enter` only; anything
            # carrying key/text tokens before enter is a real dispatch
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
    if os.environ.get("ORCH_LANE"):
        return {}  # a lane session is not the orchestrator; no dispatch gate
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


# ---- lane Stop (same-slice pull, U8) ----------------------------------------------


def hook_lane_stop(payload: dict[str, Any], store: Store | None) -> dict[str, Any]:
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
    payload: dict[str, Any], store: Store | None
) -> dict[str, Any]:
    if os.environ.get("ORCH_LANE"):
        return {}  # a lane session is not the orchestrator; no brief
    if store is None:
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
            "- dispatch: cmux-fleet.py send --node <lane>=<node> --stage"
            " <plan|impl|review|compound> --orch-store $ORCH_STORE (renders +"
            " routes + captures the slice; never raw 'cmux send').\n"
            "- monitor: cmux-fleet.py sweep --reconcile;"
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
