"""Dispatch capture and lane-claim backend (P15).

Capture-before-dispatch: the ``dispatch_attempted`` append is a
precondition of the send; cmux-fleet aborts the send when it fails.
Retries key on ``(node, lane, attempt)`` so a re-send is one logical
dispatch with a bumped attempt, never a duplicate. The ``unattributed``
system node exists only for shadow mode; binding mode refuses it.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import stat
from typing import Iterable

from orch.graph import is_binding
from orch.producers import has_trusted_producer
from orch.schema import Authority, Event, OrchError
from orch.session_bindings import SessionBinding
from orch.store import Store

UNATTRIBUTED_NODE = "unattributed"

# Semantic outcomes are authoritative; terminal UI text is not.  Legacy
# uppercase values remain readable, but new fleet writes use the lowercase
# vocabulary.  In particular ``worker_idle`` and ``verification_unknown`` keep
# capacity occupied.  Only positive non-delivery or an explicit terminal
# worker event closes a dispatch.
_OUTCOMES = frozenset(
    {
        "dispatch_delivered",
        "positively_unsent",
        "pre_dispatch_abort",
        "verification_unknown",
        "worker_started",
        "worker_idle",
        "worker_terminal",
        # Legacy read/write compatibility for existing stores and tooling.
        "WORKING",
        "SENT",
        "NOT-WORKING",
        "RELEASED",
    }
)
CLOSED_DISPATCH_OUTCOMES = frozenset(
    {
        "positively_unsent",
        "pre_dispatch_abort",
        "worker_terminal",
        "operator_superseded",
        "NOT-WORKING",
        "RELEASED",
    }
)
_OPEN_OUTCOMES = frozenset(
    {
        None,
        "dispatch_delivered",
        "verification_unknown",
        "worker_started",
        "worker_idle",
        "SENT",
        "WORKING",
    }
)

# A lane's explicit non-completion signal: it could not stage-complete this
# dispatch and is accounting for why. Distinct from the master-owned lifecycle
# transitions (orch state) -- recorded as the lane's own CLAIM, with a reason.
NON_COMPLETION_OUTCOMES = frozenset({"blocked", "transferred", "cancelled"})
PRE_DISPATCH_CLOSED_OUTCOMES = frozenset({"positively_unsent", "pre_dispatch_abort"})
WORKER_TERMINAL_OUTCOMES = frozenset({"worker_terminal", "NOT-WORKING", "RELEASED"})


class CaptureError(OrchError):
    pass


def acknowledge_worker_started(
    store: Store,
    *,
    binding: SessionBinding,
    packaged_orch_executable: Path,
) -> Event:
    """Acknowledge the exact bound dispatch at its first PreToolUse.

    SessionStart can precede fleet's runtime-binding publication for an
    already-running Claude process.  PreToolUse is therefore the first bounded
    production seam that can prove the worker received the binding.  The
    acknowledgement is serialized with dispatch history, exact-lease checked,
    and idempotent for repeated tool hooks.
    """
    from orch.leases import lease_by_id

    with store._lock():
        lease = lease_by_id(store, binding.lease_id)
        comparisons = {
            "lane": (binding.lane, lease.lane),
            "session": (binding.session_id, lease.session_id),
            "launch": (binding.launch_id, lease.launch_id),
            "workspace": (binding.workspace, lease.workspace),
            "surface": (binding.surface, lease.surface),
            "stage": (binding.stage, lease.stage),
            "checkout": (binding.checkout_path, lease.checkout_path),
            "orch executable": (binding.orch_executable, lease.orch_executable),
        }
        for label, (actual, expected) in comparisons.items():
            if actual != expected:
                raise CaptureError(
                    f"worker-start {label} binding mismatch: got {actual!r},"
                    f" expected {expected!r}"
                )

        try:
            checkout = os.stat(binding.checkout_path, follow_symlinks=False)
        except OSError as exc:
            raise CaptureError(
                f"worker-start checkout identity is unreadable: {exc}"
            ) from exc
        if (
            checkout.st_dev != lease.checkout_device
            or checkout.st_ino != lease.checkout_inode
        ):
            raise CaptureError("worker-start checkout identity no longer matches lease")

        try:
            executable = os.stat(binding.orch_executable, follow_symlinks=False)
            packaged = packaged_orch_executable.resolve(strict=True)
            exact_executable = binding.orch_executable.resolve(strict=True)
        except OSError as exc:
            raise CaptureError(
                f"worker-start orch executable identity is unreadable: {exc}"
            ) from exc
        if exact_executable != packaged:
            raise CaptureError(
                "worker-start binding does not name this packaged orch executable"
            )
        if (
            not stat.S_ISREG(executable.st_mode)
            or executable.st_uid != os.getuid()
            or executable.st_mode & 0o022
            or not os.access(binding.orch_executable, os.X_OK)
        ):
            raise CaptureError(
                "worker-start orch executable is not an executable"
                " owner-controlled regular file"
            )

        events = store.project_node(lease.node).events
        captures = [
            event
            for event in events
            if event.type == "dispatch_attempted"
            and has_trusted_producer(event)
            and (event.data or {}).get("lane") == lease.lane
        ]
        current_attempt = max(
            (
                (event.data or {})["attempt"]
                for event in captures
                if isinstance((event.data or {}).get("attempt"), int)
            ),
            default=0,
        )
        exact_captures = [
            event
            for event in captures
            if (event.data or {}).get("attempt") == lease.attempt
            and (event.data or {}).get("lease_id") == lease.lease_id
        ]
        if current_attempt != lease.attempt or len(exact_captures) != 1:
            raise CaptureError(
                f"worker-start binding is stale or has no exact dispatch capture;"
                f" lease attempt {lease.attempt}, current attempt {current_attempt},"
                f" exact captures {len(exact_captures)}"
            )

        results = [
            event
            for event in events
            if event.type == "dispatch_result"
            and has_trusted_producer(event)
            and (event.data or {}).get("lane") == lease.lane
            and (event.data or {}).get("attempt") == lease.attempt
        ]
        started = [
            event
            for event in results
            if (event.data or {}).get("outcome") == "worker_started"
        ]
        if any(
            (event.data or {}).get("outcome") in CLOSED_DISPATCH_OUTCOMES
            for event in results
        ):
            raise CaptureError("worker-start dispatch is already terminal")
        if len(started) == 1:
            return started[0]
        if len(started) > 1:
            raise CaptureError("worker-start dispatch has duplicate acknowledgements")

        return store.append(
            node=lease.node,
            event_type="dispatch_result",
            author="orch-hook",
            authority=Authority.VERIFIED,
            emitter_verb="orch capture result",
            data={
                "lane": lease.lane,
                "attempt": lease.attempt,
                "outcome": "worker_started",
            },
        )


def capture_dispatch_attempted(
    store: Store,
    *,
    node: str,
    lane: str,
    prompt: str,
    snapshot_ref: str | None = None,
    session_id: str | None = None,
    slice_nodes: list[str] | None = None,
    template_version: str | None = None,
    stage: str | None = None,
    lease_id: str | None = None,
    author: str = "cmux-fleet",
) -> Event:
    if slice_nodes is not None and node not in slice_nodes:
        raise CaptureError(
            f"slice {slice_nodes!r} does not contain its own node {node!r};"
            " a dispatch capture must be a member of the slice it records"
        )
    with store._lock():
        if node == UNATTRIBUTED_NODE:
            if is_binding(store):
                raise CaptureError(
                    "binding mode: a dispatch without a node mapping requires an"
                    " override; 'unattributed' capture is shadow-mode only (P15)"
                )
            if UNATTRIBUTED_NODE not in store.registered_nodes():
                store.register_node(
                    UNATTRIBUTED_NODE, title="unattributed dispatches (shadow mode)"
                )
        attempt = 1 + _max_attempt(store.project_node(node).events, lane)
        data = {"lane": lane, "attempt": attempt, "prompt": prompt}
        if snapshot_ref is not None:
            data["snapshot_ref"] = snapshot_ref
        if session_id is not None:
            data["session_id"] = session_id
        if slice_nodes is not None:
            data["slice"] = list(slice_nodes)
        if template_version is not None:
            data["template_version"] = template_version
        if stage is not None:
            data["stage"] = stage
        if lease_id is not None:
            from orch.leases import lease_by_id

            lease = lease_by_id(store, lease_id)
            if lease.node != node or lease.lane != lane or lease.attempt != attempt:
                raise CaptureError(
                    f"dispatch lease {lease_id!r} does not match"
                    f" {node}/{lane} attempt {attempt}"
                )
            data["lease_id"] = lease_id
            data["session_id"] = lease.session_id
        # Refuse over-dispatch at the write boundary.  A damaged historical
        # store may already be above its configured ceiling; existing lanes
        # remain reconcilable, but a new distinct lane cannot make it worse.
        from orch.config import load_config

        occupied = {
            dispatch.lane
            for dispatch in logical_dispatches(store.project_all().events)
            if dispatch.latest_outcome in _OPEN_OUTCOMES
        }
        if lane not in occupied and len(occupied) >= load_config(store).max_lanes:
            from orch.frontier import CapacityInvariantError

            raise CapacityInvariantError(
                f"worker capacity is full ({len(occupied)} occupied lanes);"
                " refusing dispatch capture before over-capacity history is written"
            )
        return store.append(
            node=node,
            event_type="dispatch_attempted",
            author=author,
            authority=Authority.VERIFIED,
            emitter_verb="orch capture dispatch",
            data=data,
        )


def _max_attempt(events: Iterable[Event], lane: str) -> int:
    highest = 0
    for event in events:
        if event.type != "dispatch_attempted" or not has_trusted_producer(event):
            continue
        data = event.data or {}
        if data.get("lane") == lane and isinstance(data.get("attempt"), int):
            highest = max(highest, data["attempt"])
    return highest


def reconcile_dispatch(
    store: Store,
    *,
    node: str,
    lane: str,
    attempt: int,
    outcome: str,
    author: str = "cmux-fleet",
) -> Event:
    if outcome not in _OUTCOMES:
        raise CaptureError(
            f"unknown dispatch outcome {outcome!r}; known: {sorted(_OUTCOMES)}"
        )
    with store._lock():
        events = store.project_node(node).events
        current = _max_attempt(events, lane)
        if current == 0:
            raise CaptureError(
                f"dispatch result has no matching attempt for {node}/{lane}"
            )
        if attempt != current:
            attempts = _dispatch_attempt_projections(events).get((node, lane), {})
            target = attempts.get(attempt)
            later = [
                attempts[number] for number in sorted(attempts) if number > attempt
            ]
            terminal_reconciliation = (
                target is not None
                and target.latest_outcome in _OPEN_OUTCOMES
                and outcome in WORKER_TERMINAL_OUTCOMES
                and later
                and all(
                    item.latest_outcome in PRE_DISPATCH_CLOSED_OUTCOMES
                    for item in later
                )
            )
            if not terminal_reconciliation:
                raise CaptureError(
                    f"stale dispatch result for {node}/{lane} attempt {attempt};"
                    f" current attempt is {current}"
                )
        event = store.append(
            node=node,
            event_type="dispatch_result",
            author=author,
            authority=Authority.VERIFIED,
            emitter_verb="orch capture result",
            data={"lane": lane, "attempt": attempt, "outcome": outcome},
        )
        if outcome in {"positively_unsent", "pre_dispatch_abort", "worker_terminal"}:
            try:
                _revoke_closed_dispatch_binding(
                    store, node=node, lane=lane, attempt=attempt, reason=outcome
                )
            except Exception as exc:
                raise CaptureError(
                    f"dispatch result was recorded for {node}/{lane} attempt"
                    f" {attempt}, but its runtime binding could not be revoked: {exc}"
                ) from exc
        return event


def supersede_dispatch(
    store: Store,
    *,
    node: str,
    lane: str,
    reason: str,
) -> Event:
    """Truthfully close one active lease so an operator may re-dispatch it.

    Supersession is an orchestration decision, not a claim that the worker
    process terminated.  The exact active lease is recorded on the result and
    its hook binding is revoked before this call succeeds.
    """
    normalized_reason = reason.strip()
    if not normalized_reason:
        raise CaptureError("dispatch supersede requires a non-empty reason")
    with store._lock():
        open_dispatches = [
            dispatch
            for dispatch in logical_dispatches(store.project_node(node).events)
            if dispatch.lane == lane and dispatch.latest_outcome in _OPEN_OUTCOMES
        ]
        if not open_dispatches:
            from orch.leases import execution_leases, superseded_execution_lease_ids

            events = store.project_node(node).events
            superseded = superseded_execution_lease_ids(events)
            captures = {
                (event.data or {}).get("lease_id")
                for event in events
                if event.type == "dispatch_attempted" and has_trusted_producer(event)
            }
            prepared = [
                lease
                for lease in execution_leases(events)
                if lease.node == node
                and lease.lane == lane
                and lease.lease_id not in superseded
                and lease.lease_id not in captures
            ]
            if len(prepared) != 1:
                raise CaptureError(
                    f"dispatch supersede requires exactly one active dispatch or"
                    f" prepared-unbound lease for {node}/{lane}; found 0 active and"
                    f" {len(prepared)} prepared-unbound"
                )
            lease = prepared[0]
            return store.append(
                node=node,
                event_type="execution_lease_superseded",
                author="operator",
                authority=Authority.VERIFIED,
                emitter_verb="orch dispatch supersede",
                data={
                    "lane": lane,
                    "attempt": lease.attempt,
                    "lease_id": lease.lease_id,
                    "reason": normalized_reason,
                },
            )
        if len(open_dispatches) != 1:
            raise CaptureError(
                f"dispatch supersede requires exactly one active dispatch for"
                f" {node}/{lane}; found {len(open_dispatches)}"
            )
        dispatch = open_dispatches[0]
        captures = [
            event
            for event in store.project_node(node).events
            if event.type == "dispatch_attempted"
            and has_trusted_producer(event)
            and (event.data or {}).get("lane") == lane
            and (event.data or {}).get("attempt") == dispatch.attempts
        ]
        lease_id = (
            (captures[0].data or {}).get("lease_id") if len(captures) == 1 else None
        )
        if not isinstance(lease_id, str):
            raise CaptureError(
                f"active dispatch {node}/{lane}#{dispatch.attempts} has no exact lease"
            )
        event = store.append(
            node=node,
            event_type="dispatch_result",
            author="operator",
            authority=Authority.VERIFIED,
            emitter_verb="orch dispatch supersede",
            data={
                "lane": lane,
                "attempt": dispatch.attempts,
                "outcome": "operator_superseded",
                "lease_id": lease_id,
                "reason": normalized_reason,
            },
        )
        try:
            _revoke_closed_dispatch_binding(
                store,
                node=node,
                lane=lane,
                attempt=dispatch.attempts,
                reason="operator_superseded",
            )
        except Exception as exc:
            raise CaptureError(
                f"dispatch supersession was recorded for {node}/{lane}#"
                f"{dispatch.attempts}, but its runtime binding could not be revoked: {exc}"
            ) from exc
        return event


def _revoke_closed_dispatch_binding(
    store: Store, *, node: str, lane: str, attempt: int, reason: str
) -> None:
    """Revoke the exact hook binding after terminal dispatch truth commits."""
    captures = [
        event
        for event in store.project_node(node).events
        if event.type == "dispatch_attempted"
        and has_trusted_producer(event)
        and (event.data or {}).get("lane") == lane
        and (event.data or {}).get("attempt") == attempt
    ]
    if len(captures) != 1:
        return
    lease_id = (captures[0].data or {}).get("lease_id")
    if not isinstance(lease_id, str):
        return  # legacy capture had no runtime binding
    from orch.leases import lease_by_id
    from orch.session_bindings import (
        SessionBindingError,
        load_session_binding,
        revoke_session_binding,
    )

    lease = lease_by_id(store, lease_id)
    binding = load_session_binding(workspace=lease.workspace, surface=lease.surface)
    if binding is None or not binding.active:
        return
    if binding.lease_id != lease_id:
        raise SessionBindingError(
            f"surface is bound to {binding.lease_id!r}, not closing lease {lease_id!r}"
        )
    revoke_session_binding(
        workspace=lease.workspace,
        surface=lease.surface,
        lease_id=lease_id,
        reason=reason,
    )


@dataclass(frozen=True)
class LogicalDispatch:
    node: str
    lane: str
    attempts: int
    latest_outcome: str | None
    stage: str | None = None


@dataclass(frozen=True)
class DispatchAttemptProjection:
    node: str
    lane: str
    attempt: int
    latest_outcome: str | None
    stage: str | None = None


def _dispatch_attempt_projections(
    events: Iterable[Event],
) -> dict[tuple[str, str], dict[int, DispatchAttemptProjection]]:
    """Project trusted dispatch truth without collapsing distinct attempts."""
    projected: dict[tuple[str, str], dict[int, DispatchAttemptProjection]] = {}
    for event in events:
        if event.type not in {"dispatch_attempted", "dispatch_result"}:
            continue
        if not has_trusted_producer(event):
            continue
        data = event.data or {}
        lane = data.get("lane")
        attempt = data.get("attempt")
        if not isinstance(lane, str) or not isinstance(attempt, int):
            continue
        key = (event.node, lane)
        attempts = projected.setdefault(key, {})
        if event.type == "dispatch_attempted":
            attempts.setdefault(
                attempt,
                DispatchAttemptProjection(
                    node=event.node,
                    lane=lane,
                    attempt=attempt,
                    latest_outcome=None,
                    stage=data.get("stage"),
                ),
            )
        elif attempt in attempts and "outcome" in data:
            prior = attempts[attempt]
            attempts[attempt] = DispatchAttemptProjection(
                node=prior.node,
                lane=prior.lane,
                attempt=prior.attempt,
                latest_outcome=data["outcome"],
                stage=prior.stage,
            )
    return projected


def _latest_activity(events: Iterable[Event]) -> dict[str, str]:
    """Latest event ts per lane touching this node (dispatch or lane claim)."""
    activity: dict[str, str] = {}
    attempts: dict[str, int] = {}
    for event in events:
        if event.type in {
            "dispatch_attempted",
            "dispatch_result",
        } and not has_trusted_producer(event):
            continue
        data = event.data or {}
        lane = data.get("lane")
        if event.type == "dispatch_attempted":
            attempt = data.get("attempt")
            if not isinstance(lane, str) or not isinstance(attempt, int):
                continue
            if attempt < attempts.get(lane, 0):
                continue
            attempts[lane] = attempt
        elif event.type == "dispatch_result":
            attempt = data.get("attempt")
            if (
                not isinstance(lane, str)
                or not isinstance(attempt, int)
                or attempt != attempts.get(lane, 0)
            ):
                continue
        if (
            not isinstance(lane, str)
            and isinstance(event.author, str)
            and event.author.startswith("lane-")
        ):
            lane = event.author[len("lane-") :]
        if isinstance(lane, str) and (
            lane not in activity or event.ts > activity[lane]
        ):
            activity[lane] = event.ts
    return activity


def reconcile_observed(
    store: Store,
    *,
    idle_lanes: Iterable[str],
    require_stale: bool = True,
    author: str = "cmux-fleet-sweep",
) -> list[tuple[str, str]]:
    """Record diagnostic screen idleness without releasing capacity.

    By default the dispatch must also be stale, so a periodic sweep does not
    persist every momentary between-units pause. ``require_stale=False``
    records the observation immediately. Neither mode treats screen idleness
    as proof that the bound worker session is gone or releases capacity. Each
    matching open dispatch records ``worker_idle`` and remains open until
    explicit terminal/dead-session proof. Returns the observed ``(node,
    lane)`` pairs.
    """
    from orch.config import load_config
    from orch.schema import age_seconds, now_ts

    idle = set(idle_lanes)
    now = now_ts()
    stale_seconds = load_config(store).lane_stale_seconds
    observed: list[tuple[str, str]] = []
    for node in sorted(store.registered_nodes()):
        events = store.project_node(node).events
        activity = _latest_activity(events)
        for dispatch in logical_dispatches(events):
            if dispatch.lane not in idle:
                continue
            if dispatch.latest_outcome not in _OPEN_OUTCOMES:
                continue
            if dispatch.latest_outcome == "worker_idle":
                continue
            if require_stale:
                seen = activity.get(dispatch.lane)
                if not seen or age_seconds(seen, now) <= stale_seconds:
                    continue  # idle but fresh: a between-units pause, not dead
            reconcile_dispatch(
                store,
                node=node,
                lane=dispatch.lane,
                attempt=dispatch.attempts,
                outcome="worker_idle",
                author=author,
            )
            observed.append((node, dispatch.lane))
    return observed


def logical_dispatches(events: Iterable[Event]) -> tuple[LogicalDispatch, ...]:
    """Group dispatch events by (node, lane): retries collapse into one.

    The newest still-open attempt is authoritative. A later positively-unsent
    pre-dispatch retry cannot hide an older delivered worker. Only when no
    attempt remains open does the newest closed attempt represent the group.
    """
    selected: list[LogicalDispatch] = []
    for key, attempts in sorted(_dispatch_attempt_projections(events).items()):
        open_attempts = [
            item for item in attempts.values() if item.latest_outcome in _OPEN_OUTCOMES
        ]
        chosen = max(
            open_attempts or list(attempts.values()), key=lambda item: item.attempt
        )
        selected.append(
            LogicalDispatch(
                node=key[0],
                lane=key[1],
                attempts=chosen.attempt,
                latest_outcome=chosen.latest_outcome,
                stage=chosen.stage,
            )
        )
    return tuple(selected)


def open_dispatches_for_lane(store: Store, lane: str) -> tuple[LogicalDispatch, ...]:
    """The lane's dispatches whose latest outcome is still open.

    Open includes delivery, started, idle, and verification-unknown states.
    Only positive non-delivery, explicit worker terminality, and legacy
    terminal outcomes drop out, so diagnostic idleness never makes the
    lane-stop gate inert.
    """
    return tuple(
        d
        for d in logical_dispatches(store.project_all().events)
        if d.lane == lane and d.latest_outcome in _OPEN_OUTCOMES
    )


def record_lane_outcome(
    store: Store,
    *,
    node: str,
    outcome: str,
    reason: str,
    author: str = "lane",
) -> Event:
    """Record a lane's explicit non-completion of a dispatched node.

    The lane's own claim that it could not stage-complete this node and is
    accounting for why (blocked / transferred / cancelled). Fail-closed: an
    unknown outcome or an empty reason raises, so a lane can never satisfy
    the lane-stop gate with an empty or bogus signal.
    """
    if outcome not in NON_COMPLETION_OUTCOMES:
        raise CaptureError(
            f"unknown lane outcome {outcome!r};"
            f" known: {sorted(NON_COMPLETION_OUTCOMES)}"
        )
    if not reason or not reason.strip():
        raise CaptureError("a lane outcome requires a non-empty reason")
    return store.append(
        node=node,
        event_type="lane_outcome",
        author=author,
        authority=Authority.CLAIM,
        data={"outcome": outcome, "reason": reason},
    )
