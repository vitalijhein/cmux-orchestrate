"""Durable semantic watcher that wakes an idle orchestration master.

The watcher is deliberately external to the master session.  Its lease and
cursor live below the orchestration store, so a context compaction or process
restart can resume the same logical watch without replaying an already
acknowledged wake.  UI text is never interpreted: only dispatch terminal
events and newly available actionable frontier capacity can create a wake.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import subprocess
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

from orch.capture import CLOSED_DISPATCH_OUTCOMES, logical_dispatches
from orch.frontier import compute_frontier
from orch.producers import has_trusted_producer
from orch.schema import OrchError, age_seconds, now_ts, validate_node_id
from orch.store import Store, _atomic_write_text

_WATCHER_SCHEMA = 1
_WATCHERS_DIR = "watchers"
_WORKER_TERMINAL_OUTCOMES = frozenset({"worker_terminal"})


class WatcherError(OrchError):
    pass


class WatcherNotFoundError(WatcherError):
    pass


class WatcherLeaseConflict(WatcherError):
    pass


class StaleWatcherOwnerError(WatcherLeaseConflict):
    pass


class WatcherStateError(WatcherError):
    pass


class WatcherNudgeError(WatcherError):
    pass


class WatcherPhase(StrEnum):
    ARMED = "armed"
    CANCELLED = "cancelled"
    PAUSED = "paused"
    COMPLETE = "complete"


class PollAction(StrEnum):
    WAIT = "wait"
    WOKE = "woke"
    STOPPED = "stopped"


@dataclass(frozen=True)
class WatchCursor:
    ordinal: int
    semantic_fingerprint: str
    open_dispatches: tuple[str, ...]
    actionable_slots: int


@dataclass(frozen=True)
class WakeRequest:
    wake_id: str
    watcher_id: str
    control_surface: str
    reason: str


@dataclass(frozen=True)
class WatcherRecord:
    watcher_id: str
    owner_token: str
    control_surface: str
    phase: WatcherPhase
    bound_snapshot: str
    armed_at: str
    heartbeat_at: str
    cursor: WatchCursor
    backoff_seconds: float
    pending_wake: WakeRequest | None = None
    last_wake_id: str | None = None
    stop_reason: str | None = None
    delivery_token: str | None = None
    delivery_started_at: str | None = None
    retry_not_before: str | None = None


@dataclass(frozen=True)
class PollResult:
    action: PollAction
    reason: str
    record: WatcherRecord
    next_poll_seconds: float | None


@dataclass(frozen=True)
class _Observation:
    cursor: WatchCursor
    snapshot_id: str
    paused: bool
    last_terminal_ordinal: int

    @property
    def has_work(self) -> bool:
        return bool(self.cursor.open_dispatches) or self.cursor.actionable_slots > 0


def _watcher_path(store: Store, watcher_id: str) -> Path:
    return store.root / _WATCHERS_DIR / f"{validate_node_id(watcher_id)}.json"


def _record_from_dict(raw: dict[str, Any], *, path: Path) -> WatcherRecord:
    try:
        if raw.pop("schema_version") != _WATCHER_SCHEMA:
            raise WatcherStateError(f"unsupported watcher schema in {path}")
        cursor_raw = raw.pop("cursor")
        cursor_raw["open_dispatches"] = tuple(cursor_raw["open_dispatches"])
        cursor = WatchCursor(**cursor_raw)
        phase = WatcherPhase(raw.pop("phase"))
        pending_raw = raw.pop("pending_wake", None)
        pending = WakeRequest(**pending_raw) if pending_raw is not None else None
        return WatcherRecord(
            **raw,
            phase=phase,
            cursor=cursor,
            pending_wake=pending,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise WatcherStateError(f"invalid watcher state in {path}: {exc}") from exc


def _read(store: Store, watcher_id: str) -> WatcherRecord | None:
    path = _watcher_path(store, watcher_id)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WatcherStateError(f"cannot read watcher state {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise WatcherStateError(f"watcher state {path} is not an object")
    return _record_from_dict(dict(raw), path=path)


def _write(store: Store, record: WatcherRecord) -> None:
    path = _watcher_path(store, record.watcher_id)
    path.parent.mkdir(exist_ok=True)
    body = asdict(record)
    body["schema_version"] = _WATCHER_SCHEMA
    _atomic_write_text(path, json.dumps(body, indent=2, sort_keys=True) + "\n")


def _timestamp_after(timestamp: str, seconds: float) -> str:
    value = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    return (value + timedelta(seconds=seconds)).isoformat(
        timespec="microseconds"
    ).replace("+00:00", "Z")


def _seconds_until(timestamp: str, now: str) -> float:
    return max(0.0, -age_seconds(timestamp, now))


def load(store: Store, watcher_id: str) -> WatcherRecord:
    """Load one durable watcher record without changing its heartbeat."""
    record = _read(store, watcher_id)
    if record is None:
        raise WatcherNotFoundError(f"no watcher registered under {watcher_id!r}")
    return record


def _dispatch_key(node: str, lane: str) -> str:
    return f"{node}:{lane}"


def _observe(store: Store) -> _Observation:
    projection = store.project_all()
    events = projection.events
    last_terminal_ordinal = max(
        (
            event.ordinal
            for event in events
            if event.type == "dispatch_result"
            and has_trusted_producer(event)
            and (event.data or {}).get("outcome") in _WORKER_TERMINAL_OUTCOMES
        ),
        default=0,
    )
    open_dispatches = tuple(
        sorted(
            _dispatch_key(dispatch.node, dispatch.lane)
            for dispatch in logical_dispatches(events)
            if dispatch.latest_outcome not in CLOSED_DISPATCH_OUTCOMES
        )
    )
    frontier = compute_frontier(store, persist=False)
    graph = store._read_graph()
    pause_state = graph.get("pause")
    paused = isinstance(pause_state, dict) and pause_state.get("active") is True
    semantic = {
        "actionable_slots": frontier.wip,
        "frontier_snapshot": frontier.snapshot_id,
        "last_terminal_ordinal": last_terminal_ordinal,
        "open_dispatches": open_dispatches,
        "paused": paused,
    }
    canonical = json.dumps(semantic, sort_keys=True, separators=(",", ":"))
    fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return _Observation(
        cursor=WatchCursor(
            ordinal=max((event.ordinal for event in events), default=0),
            semantic_fingerprint=fingerprint,
            open_dispatches=open_dispatches,
            actionable_slots=frontier.wip,
        ),
        snapshot_id=frontier.snapshot_id,
        paused=paused,
        last_terminal_ordinal=last_terminal_ordinal,
    )


def _validate_identity(owner_token: str, control_surface: str) -> None:
    if not owner_token.strip():
        raise WatcherStateError("watcher owner_token must be non-empty")
    if not control_surface.strip():
        raise WatcherStateError("watcher control_surface must be non-empty")


def arm(
    store: Store,
    *,
    watcher_id: str,
    owner_token: str,
    control_surface: str,
    now: str | None = None,
    stale_after_seconds: float = 30.0,
    min_backoff_seconds: float = 0.25,
) -> WatcherRecord:
    """Arm or resume a watcher without implicitly taking another owner.

    An active record owned by the same token is a durable resume and preserves
    its cursor.  A foreign record always requires ``supersede``; even an old
    heartbeat is only diagnosed as stale, never treated as takeover authority.
    """
    validate_node_id(watcher_id)
    _validate_identity(owner_token, control_surface)
    if stale_after_seconds <= 0 or min_backoff_seconds <= 0:
        raise WatcherStateError("stale and backoff bounds must be positive")
    timestamp = now or now_ts()
    with store._lock():
        existing = _read(store, watcher_id)
        if existing is not None and existing.phase is WatcherPhase.ARMED:
            if existing.owner_token != owner_token:
                age = age_seconds(existing.heartbeat_at, timestamp)
                if age > stale_after_seconds:
                    raise StaleWatcherOwnerError(
                        f"watcher {watcher_id!r} owner {existing.owner_token!r}"
                        f" is stale ({age:.1f}s); explicit supersede is required"
                    )
                raise WatcherLeaseConflict(
                    f"watcher {watcher_id!r} has live owner"
                    f" {existing.owner_token!r}; refusing takeover"
                )
            if existing.control_surface != control_surface:
                raise WatcherLeaseConflict(
                    f"watcher {watcher_id!r} is bound to"
                    f" {existing.control_surface!r}; explicit supersede is required"
                )
            resumed = replace(existing, heartbeat_at=timestamp)
            _write(store, resumed)
            return resumed

        observed = _observe(store)
        phase = (
            WatcherPhase.PAUSED
            if observed.paused
            else WatcherPhase.ARMED
            if observed.has_work
            else WatcherPhase.COMPLETE
        )
        reason = (
            "store is paused"
            if phase is WatcherPhase.PAUSED
            else "no open dispatch or actionable work"
            if phase is WatcherPhase.COMPLETE
            else None
        )
        # Treat capacity that is already actionable at arm time as a new edge
        # on the first poll. This prevents arming an idle master while work is
        # already placeable, while the semantic fingerprint remains truthful.
        initial_cursor = replace(observed.cursor, actionable_slots=0)
        record = WatcherRecord(
            watcher_id=watcher_id,
            owner_token=owner_token,
            control_surface=control_surface,
            phase=phase,
            bound_snapshot=observed.snapshot_id,
            armed_at=timestamp,
            heartbeat_at=timestamp,
            cursor=initial_cursor,
            backoff_seconds=min_backoff_seconds,
            stop_reason=reason,
        )
        _write(store, record)
        return record


def cancel(
    store: Store,
    *,
    watcher_id: str,
    owner_token: str,
    now: str | None = None,
) -> WatcherRecord:
    """Cancel the exact owned watcher lease; idempotent for that owner."""
    timestamp = now or now_ts()
    with store._lock():
        record = load(store, watcher_id)
        if record.owner_token != owner_token:
            raise WatcherLeaseConflict(
                f"watcher {watcher_id!r} belongs to {record.owner_token!r}"
            )
        cancelled = replace(
            record,
            phase=WatcherPhase.CANCELLED,
            heartbeat_at=timestamp,
            pending_wake=None,
            stop_reason="cancelled by owner",
            delivery_token=None,
            delivery_started_at=None,
            retry_not_before=None,
        )
        _write(store, cancelled)
        return cancelled


def supersede(
    store: Store,
    *,
    watcher_id: str,
    expected_owner_token: str,
    new_owner_token: str,
    control_surface: str,
    now: str | None = None,
) -> WatcherRecord:
    """Explicit compare-and-swap ownership transfer preserving the cursor."""
    _validate_identity(new_owner_token, control_surface)
    timestamp = now or now_ts()
    with store._lock():
        record = load(store, watcher_id)
        if record.owner_token != expected_owner_token:
            raise WatcherLeaseConflict(
                f"watcher {watcher_id!r} owner changed from expected"
                f" {expected_owner_token!r} to {record.owner_token!r}"
            )
        if record.phase is not WatcherPhase.ARMED:
            raise WatcherLeaseConflict(
                f"watcher {watcher_id!r} is {record.phase}, not armed"
            )
        pending = (
            replace(record.pending_wake, control_surface=control_surface)
            if record.pending_wake is not None
            else None
        )
        replacement = replace(
            record,
            owner_token=new_owner_token,
            control_surface=control_surface,
            heartbeat_at=timestamp,
            pending_wake=pending,
            stop_reason=None,
            delivery_token=None,
            delivery_started_at=None,
            retry_not_before=None,
        )
        _write(store, replacement)
        return replacement


def _wake_reason(has_terminal: bool, has_capacity: bool) -> str:
    if has_terminal and has_capacity:
        return "worker terminal evidence and newly free actionable capacity"
    if has_terminal:
        return "worker terminal evidence"
    return "newly free actionable capacity"


def _wake_request(record: WatcherRecord, observation: _Observation, reason: str) -> WakeRequest:
    material = (
        f"{record.watcher_id}\0{observation.cursor.semantic_fingerprint}"
        f"\0{observation.cursor.ordinal}\0{reason}"
    )
    wake_id = hashlib.sha256(material.encode("utf-8")).hexdigest()[:20]
    return WakeRequest(
        wake_id=wake_id,
        watcher_id=record.watcher_id,
        control_surface=record.control_surface,
        reason=reason,
    )


def poll(
    store: Store,
    *,
    watcher_id: str,
    owner_token: str,
    nudger: Callable[[WakeRequest], None],
    now: str | None = None,
    min_backoff_seconds: float = 0.25,
    max_backoff_seconds: float = 5.0,
    delivery_lease_seconds: float = 15.0,
) -> PollResult:
    """Poll one semantic edge and durably coalesce its fenced one-shot wake.

    The delivery token is a short-lived runner fence, not an owner lease. It
    prevents two processes carrying the same owner token from concurrently
    sending Enter for one pending wake. A crashed delivery becomes retryable
    after the bounded lease; an explicit delivery failure releases the fence
    and records a durable retry deadline.
    """
    if min_backoff_seconds <= 0 or max_backoff_seconds < min_backoff_seconds:
        raise WatcherStateError("invalid watcher backoff bounds")
    if delivery_lease_seconds <= 0:
        raise WatcherStateError("delivery lease must be positive")
    timestamp = now or now_ts()
    observation: _Observation | None = None
    delivery_token: str | None = None
    with store._lock():
        record = load(store, watcher_id)
        if record.owner_token != owner_token:
            return PollResult(
                action=PollAction.STOPPED,
                reason="watcher owner was superseded",
                record=record,
                next_poll_seconds=None,
            )
        if record.phase is not WatcherPhase.ARMED:
            return PollResult(
                action=PollAction.STOPPED,
                reason=record.stop_reason or f"watcher is {record.phase}",
                record=record,
                next_poll_seconds=None,
            )

        observation = _observe(store)
        if observation.paused:
            stopped = replace(
                record,
                phase=WatcherPhase.PAUSED,
                heartbeat_at=timestamp,
                cursor=observation.cursor,
                pending_wake=None,
                stop_reason="store is paused",
                delivery_token=None,
                delivery_started_at=None,
                retry_not_before=None,
            )
            _write(store, stopped)
            return PollResult(
                action=PollAction.STOPPED,
                reason="store is paused",
                record=stopped,
                next_poll_seconds=None,
            )

        pending = record.pending_wake
        if pending is None:
            has_terminal = observation.last_terminal_ordinal > record.cursor.ordinal
            has_capacity = (
                observation.cursor.actionable_slots > record.cursor.actionable_slots
            )
            if has_terminal or has_capacity:
                reason = _wake_reason(has_terminal, has_capacity)
                pending = _wake_request(record, observation, reason)
                record = replace(
                    record,
                    heartbeat_at=timestamp,
                    cursor=observation.cursor,
                    backoff_seconds=min_backoff_seconds,
                    pending_wake=pending,
                    delivery_token=None,
                    delivery_started_at=None,
                    retry_not_before=None,
                )
                # Persist before the external side effect. A failed nudge is
                # retryable with the same deterministic id rather than becoming
                # a second logical wake edge.
                _write(store, record)
            else:
                if not observation.has_work:
                    complete = replace(
                        record,
                        phase=WatcherPhase.COMPLETE,
                        heartbeat_at=timestamp,
                        cursor=observation.cursor,
                        stop_reason="no open dispatch or actionable work",
                    )
                    _write(store, complete)
                    return PollResult(
                        action=PollAction.STOPPED,
                        reason=complete.stop_reason or "watch complete",
                        record=complete,
                        next_poll_seconds=None,
                    )
                delay = max(min_backoff_seconds, record.backoff_seconds)
                waiting = replace(
                    record,
                    heartbeat_at=timestamp,
                    cursor=observation.cursor,
                    backoff_seconds=min(max_backoff_seconds, delay * 2),
                )
                _write(store, waiting)
                return PollResult(
                    action=PollAction.WAIT,
                    reason="semantic state unchanged",
                    record=waiting,
                    next_poll_seconds=delay,
                )

        if record.retry_not_before is not None:
            retry_delay = _seconds_until(record.retry_not_before, timestamp)
            if retry_delay > 0:
                waiting = replace(record, heartbeat_at=timestamp)
                _write(store, waiting)
                return PollResult(
                    action=PollAction.WAIT,
                    reason="pending wake is in bounded retry backoff",
                    record=waiting,
                    next_poll_seconds=retry_delay,
                )

        if record.delivery_token is not None:
            if record.delivery_started_at is None:
                raise WatcherStateError(
                    f"watcher {watcher_id!r} has an incomplete delivery fence"
                )
            delivery_age = age_seconds(record.delivery_started_at, timestamp)
            if delivery_age < delivery_lease_seconds:
                waiting = replace(record, heartbeat_at=timestamp)
                _write(store, waiting)
                return PollResult(
                    action=PollAction.WAIT,
                    reason="pending wake is fenced by another runner",
                    record=waiting,
                    next_poll_seconds=max(
                        min_backoff_seconds,
                        delivery_lease_seconds - max(0.0, delivery_age),
                    ),
                )

        delivery_token = secrets.token_hex(16)
        record = replace(
            record,
            heartbeat_at=timestamp,
            delivery_token=delivery_token,
            delivery_started_at=timestamp,
            retry_not_before=None,
        )
        _write(store, record)

    assert pending is not None
    assert observation is not None
    assert delivery_token is not None
    try:
        nudger(pending)
    except Exception as exc:
        with store._lock():
            current = load(store, watcher_id)
            if (
                current.owner_token != owner_token
                or current.phase is not WatcherPhase.ARMED
            ):
                return PollResult(
                    action=PollAction.STOPPED,
                    reason="watcher stopped while failed nudge was in flight",
                    record=current,
                    next_poll_seconds=None,
                )
            if current.delivery_token != delivery_token:
                return PollResult(
                    action=PollAction.WAIT,
                    reason="failed nudge lost its delivery fence",
                    record=current,
                    next_poll_seconds=min_backoff_seconds,
                )
            delay = max(min_backoff_seconds, current.backoff_seconds)
            retrying = replace(
                current,
                heartbeat_at=timestamp,
                backoff_seconds=min(max_backoff_seconds, delay * 2),
                delivery_token=None,
                delivery_started_at=None,
                retry_not_before=_timestamp_after(timestamp, delay),
            )
            _write(store, retrying)
        return PollResult(
            action=PollAction.WAIT,
            reason=(
                f"cmux nudge {pending.wake_id} failed ({exc}); durable wake"
                " remains pending"
            ),
            record=retrying,
            next_poll_seconds=delay,
        )

    with store._lock():
        current = load(store, watcher_id)
        if current.owner_token != owner_token or current.phase is not WatcherPhase.ARMED:
            return PollResult(
                action=PollAction.STOPPED,
                reason="watcher stopped while nudge was in flight",
                record=current,
                next_poll_seconds=None,
            )
        if current.delivery_token != delivery_token:
            return PollResult(
                action=PollAction.WAIT,
                reason="wake delivery fence changed before acknowledgement",
                record=current,
                next_poll_seconds=min_backoff_seconds,
            )
        if current.pending_wake is None or current.pending_wake.wake_id != pending.wake_id:
            raise WatcherStateError(
                f"watcher {watcher_id!r} pending wake changed during delivery"
            )
        phase = WatcherPhase.ARMED if observation.has_work else WatcherPhase.COMPLETE
        acknowledged = replace(
            current,
            phase=phase,
            heartbeat_at=timestamp,
            pending_wake=None,
            last_wake_id=pending.wake_id,
            delivery_token=None,
            delivery_started_at=None,
            retry_not_before=None,
            stop_reason=(
                None
                if phase is WatcherPhase.ARMED
                else "wake delivered; no open dispatch or actionable work remains"
            ),
        )
        _write(store, acknowledged)
    return PollResult(
        action=PollAction.WOKE,
        reason=pending.reason,
        record=acknowledged,
        next_poll_seconds=(
            min_backoff_seconds if acknowledged.phase is WatcherPhase.ARMED else None
        ),
    )


def run(
    store: Store,
    *,
    watcher_id: str,
    owner_token: str,
    nudger: Callable[[WakeRequest], None],
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], str] = now_ts,
    max_polls: int | None = None,
    min_backoff_seconds: float = 0.25,
    max_backoff_seconds: float = 5.0,
    delivery_lease_seconds: float = 15.0,
) -> PollResult:
    """Run until stopped, or until ``max_polls`` in deterministic tests."""
    if max_polls is not None and max_polls < 1:
        raise WatcherStateError("max_polls must be at least one")
    polls = 0
    while True:
        result = poll(
            store,
            watcher_id=watcher_id,
            owner_token=owner_token,
            nudger=nudger,
            now=clock(),
            min_backoff_seconds=min_backoff_seconds,
            max_backoff_seconds=max_backoff_seconds,
            delivery_lease_seconds=delivery_lease_seconds,
        )
        polls += 1
        if result.action is PollAction.STOPPED:
            return result
        if max_polls is not None and polls >= max_polls:
            return result
        if result.next_poll_seconds is not None:
            sleep(result.next_poll_seconds)


Runner = Callable[..., subprocess.CompletedProcess[str]]


class CmuxNudger:
    """Production one-shot adapter: send only the allowed idle nudge key."""

    def __init__(self, runner: Runner = subprocess.run) -> None:
        self._runner = runner

    def __call__(self, request: WakeRequest) -> None:
        self._runner(
            ["cmux", "send-key", "--surface", request.control_surface, "enter"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
