"""Durable, semantic master wake watcher contracts (U5)."""

from __future__ import annotations

import subprocess
import threading
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor

import pytest

from orch.capture import capture_dispatch_attempted, reconcile_dispatch
from orch.graph import pause, spawn
from orch.lifecycle import NodeState
from orch.store import Store
from orch.watcher import (
    CmuxNudger,
    PollAction,
    StaleWatcherOwnerError,
    WatcherLeaseConflict,
    WatcherPhase,
    arm,
    cancel,
    load,
    poll,
    run,
    supersede,
)
from orch.commands.dispatch_read_models import _cmd_monitor


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.init("proj", root_base=tmp_path / "orchestrate")


def _open_worker(store: Store, *, node: str = "n1", lane: str = "worker-1") -> None:
    spawn(store, node, initial_state=NodeState.DISPATCHABLE)
    capture_dispatch_attempted(store, node=node, lane=lane, prompt="implement U5")


def test_wake_status_requires_the_current_owner(store, capsys):
    arm(
        store,
        watcher_id="owned-status",
        owner_token="owner-1",
        control_surface="surface:master",
    )

    def resolve(_args):
        return store

    with pytest.raises(StaleWatcherOwnerError, match="owner-1"):
        _cmd_monitor(
            Namespace(
                monitor_command="wake-status",
                id="owned-status",
                owner="owner-2",
            ),
            resolve,
        )

    assert (
        _cmd_monitor(
            Namespace(
                monitor_command="wake-status",
                id="owned-status",
                owner="owner-1",
            ),
            resolve,
        )
        == 0
    )
    assert '"owner_token": "owner-1"' in capsys.readouterr().out

    assert (
        _cmd_monitor(
            Namespace(
                monitor_command="wake-status",
                id="owned-status",
                owner=None,
            ),
            resolve,
        )
        == 0
    )


class NudgeRecorder:
    def __init__(self) -> None:
        self.requests = []

    def __call__(self, request) -> None:
        self.requests.append(request)


def test_terminal_worker_evidence_wakes_idle_master_exactly_once(store):
    _open_worker(store)
    recorder = NudgeRecorder()
    armed = arm(
        store,
        watcher_id="master-wake",
        owner_token="owner-1",
        control_surface="surface:master",
    )

    assert armed.phase is WatcherPhase.ARMED
    assert (
        poll(
            store,
            watcher_id="master-wake",
            owner_token="owner-1",
            nudger=recorder,
        ).action
        is PollAction.WAIT
    )

    reconcile_dispatch(
        store,
        node="n1",
        lane="worker-1",
        attempt=1,
        outcome="worker_terminal",
    )
    first = poll(
        store,
        watcher_id="master-wake",
        owner_token="owner-1",
        nudger=recorder,
    )
    unchanged = poll(
        store,
        watcher_id="master-wake",
        owner_token="owner-1",
        nudger=recorder,
    )

    assert first.action is PollAction.WOKE
    assert "terminal" in first.reason
    assert unchanged.action is PollAction.WAIT
    assert len(recorder.requests) == 1
    assert recorder.requests[0].control_surface == "surface:master"
    assert recorder.requests[0].wake_id == load(store, "master-wake").last_wake_id


def test_newly_free_actionable_capacity_wakes_once_without_terminal_marker(store):
    _open_worker(store)
    recorder = NudgeRecorder()
    arm(
        store,
        watcher_id="capacity-wake",
        owner_token="owner-1",
        control_surface="surface:master",
    )

    reconcile_dispatch(
        store,
        node="n1",
        lane="worker-1",
        attempt=1,
        outcome="positively_unsent",
    )
    result = poll(
        store,
        watcher_id="capacity-wake",
        owner_token="owner-1",
        nudger=recorder,
    )
    poll(
        store,
        watcher_id="capacity-wake",
        owner_token="owner-1",
        nudger=recorder,
    )

    assert result.action is PollAction.WOKE
    assert "capacity" in result.reason
    assert len(recorder.requests) == 1


def test_cursor_and_wake_coalescing_survive_store_reopen(store):
    _open_worker(store)
    recorder = NudgeRecorder()
    arm(
        store,
        watcher_id="durable-wake",
        owner_token="owner-1",
        control_surface="surface:master",
    )
    reconcile_dispatch(
        store,
        node="n1",
        lane="worker-1",
        attempt=1,
        outcome="worker_terminal",
    )
    assert (
        poll(
            store,
            watcher_id="durable-wake",
            owner_token="owner-1",
            nudger=recorder,
        ).action
        is PollAction.WOKE
    )
    before = load(store, "durable-wake")

    # A fresh Store and re-arm model a compacted/restarted master. Re-arm by
    # the same owner resumes the durable cursor; it never resets the wake edge.
    reopened = Store.open(store.root)
    resumed = arm(
        reopened,
        watcher_id="durable-wake",
        owner_token="owner-1",
        control_surface="surface:master",
    )
    result = poll(
        reopened,
        watcher_id="durable-wake",
        owner_token="owner-1",
        nudger=recorder,
    )

    assert resumed.cursor == before.cursor
    assert resumed.last_wake_id == before.last_wake_id
    assert result.action is PollAction.WAIT
    assert len(recorder.requests) == 1


def test_failed_nudge_retries_same_durable_wake_id(store):
    _open_worker(store)
    arm(
        store,
        watcher_id="retry-wake",
        owner_token="owner-1",
        control_surface="surface:master",
    )
    reconcile_dispatch(
        store,
        node="n1",
        lane="worker-1",
        attempt=1,
        outcome="worker_terminal",
    )

    def fail(_request):
        raise OSError("cmux unavailable")

    failed = poll(
        store,
        watcher_id="retry-wake",
        owner_token="owner-1",
        nudger=fail,
        now="2026-07-19T10:00:00.000000Z",
    )
    assert failed.action is PollAction.WAIT
    assert "remains pending" in failed.reason
    pending_id = load(store, "retry-wake").pending_wake.wake_id

    recorder = NudgeRecorder()
    result = poll(
        store,
        watcher_id="retry-wake",
        owner_token="owner-1",
        nudger=recorder,
        now="2026-07-19T10:00:00.250000Z",
    )

    assert result.action is PollAction.WOKE
    assert [request.wake_id for request in recorder.requests] == [pending_id]
    assert load(store, "retry-wake").pending_wake is None


def test_run_retries_transient_nudge_with_bounded_backoff(store):
    _open_worker(store)
    arm(
        store,
        watcher_id="run-retry-wake",
        owner_token="owner-1",
        control_surface="surface:master",
    )
    reconcile_dispatch(
        store,
        node="n1",
        lane="worker-1",
        attempt=1,
        outcome="worker_terminal",
    )
    requests = []

    def flaky(request):
        requests.append(request)
        if len(requests) == 1:
            raise subprocess.TimeoutExpired("cmux", 10)

    timestamps = iter(
        [
            "2026-07-19T10:00:00.000000Z",
            "2026-07-19T10:00:00.250000Z",
        ]
    )
    sleeps = []
    result = run(
        store,
        watcher_id="run-retry-wake",
        owner_token="owner-1",
        nudger=flaky,
        sleep=sleeps.append,
        clock=lambda: next(timestamps),
        max_polls=2,
        min_backoff_seconds=0.25,
        max_backoff_seconds=1.0,
    )

    assert result.action is PollAction.WOKE
    assert sleeps == [0.25]
    assert len(requests) == 2
    assert requests[0].wake_id == requests[1].wake_id
    assert load(store, "run-retry-wake").pending_wake is None


def test_concurrent_same_owner_runners_are_delivery_fenced(store):
    _open_worker(store)
    arm(
        store,
        watcher_id="fenced-wake",
        owner_token="shared-owner",
        control_surface="surface:master",
    )
    reconcile_dispatch(
        store,
        node="n1",
        lane="worker-1",
        attempt=1,
        outcome="worker_terminal",
    )
    entered = threading.Event()
    release = threading.Event()
    requests = []

    def blocking_nudge(request):
        requests.append(request)
        entered.set()
        assert release.wait(timeout=5)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(
            poll,
            store,
            watcher_id="fenced-wake",
            owner_token="shared-owner",
            nudger=blocking_nudge,
            now="2026-07-19T10:00:00.000000Z",
        )
        assert entered.wait(timeout=5)
        second = poll(
            store,
            watcher_id="fenced-wake",
            owner_token="shared-owner",
            nudger=blocking_nudge,
            now="2026-07-19T10:00:00.100000Z",
        )
        release.set()
        delivered = first.result(timeout=5)

    assert delivered.action is PollAction.WOKE
    assert second.action is PollAction.WAIT
    assert "fenced" in second.reason
    assert len(requests) == 1


def test_pause_and_cancel_stop_without_nudging(store):
    _open_worker(store)
    recorder = NudgeRecorder()
    arm(
        store,
        watcher_id="pause-wake",
        owner_token="owner-1",
        control_surface="surface:master",
    )
    pause(store, reason="operator halt")

    paused = poll(
        store,
        watcher_id="pause-wake",
        owner_token="owner-1",
        nudger=recorder,
    )
    assert paused.action is PollAction.STOPPED
    assert paused.record.phase is WatcherPhase.PAUSED

    arm(
        store,
        watcher_id="cancel-wake",
        owner_token="owner-1",
        control_surface="surface:master",
    )
    cancelled = cancel(store, watcher_id="cancel-wake", owner_token="owner-1")
    stopped = poll(
        store,
        watcher_id="cancel-wake",
        owner_token="owner-1",
        nudger=recorder,
    )
    assert cancelled.phase is WatcherPhase.CANCELLED
    assert stopped.action is PollAction.STOPPED
    assert recorder.requests == []


def test_no_open_or_actionable_work_completes_immediately(store):
    recorder = NudgeRecorder()
    record = arm(
        store,
        watcher_id="empty-wake",
        owner_token="owner-1",
        control_surface="surface:master",
    )
    result = run(
        store,
        watcher_id="empty-wake",
        owner_token="owner-1",
        nudger=recorder,
        sleep=lambda _: pytest.fail("a completed watcher must not sleep"),
    )

    assert record.phase is WatcherPhase.COMPLETE
    assert result.action is PollAction.STOPPED
    assert recorder.requests == []


def test_live_and_stale_foreign_owners_are_never_implicitly_stolen(store):
    _open_worker(store)
    arm(
        store,
        watcher_id="owned-wake",
        owner_token="owner-1",
        control_surface="surface:master",
        now="2026-07-19T10:00:00.000000Z",
    )

    with pytest.raises(WatcherLeaseConflict, match="owner-1"):
        arm(
            store,
            watcher_id="owned-wake",
            owner_token="owner-2",
            control_surface="surface:master",
            now="2026-07-19T10:00:01.000000Z",
            stale_after_seconds=30,
        )
    with pytest.raises(StaleWatcherOwnerError, match="explicit supersede"):
        arm(
            store,
            watcher_id="owned-wake",
            owner_token="owner-2",
            control_surface="surface:master",
            now="2026-07-19T10:01:00.000000Z",
            stale_after_seconds=30,
        )

    assert load(store, "owned-wake").owner_token == "owner-1"


def test_explicit_supersede_stops_old_owner_and_preserves_cursor(store):
    _open_worker(store)
    recorder = NudgeRecorder()
    original = arm(
        store,
        watcher_id="superseded-wake",
        owner_token="owner-1",
        control_surface="surface:master",
    )
    replacement = supersede(
        store,
        watcher_id="superseded-wake",
        expected_owner_token="owner-1",
        new_owner_token="owner-2",
        control_surface="surface:replacement",
    )
    old = poll(
        store,
        watcher_id="superseded-wake",
        owner_token="owner-1",
        nudger=recorder,
    )

    assert replacement.owner_token == "owner-2"
    assert replacement.cursor == original.cursor
    assert old.action is PollAction.STOPPED
    assert "superseded" in old.reason
    assert recorder.requests == []


def test_run_uses_exponential_backoff_bounded_by_configured_max(store):
    _open_worker(store)
    recorder = NudgeRecorder()
    sleeps = []
    arm(
        store,
        watcher_id="backoff-wake",
        owner_token="owner-1",
        control_surface="surface:master",
    )

    result = run(
        store,
        watcher_id="backoff-wake",
        owner_token="owner-1",
        nudger=recorder,
        sleep=sleeps.append,
        max_polls=5,
        min_backoff_seconds=0.25,
        max_backoff_seconds=1.0,
    )

    assert result.action is PollAction.WAIT
    assert sleeps == [0.25, 0.5, 1.0, 1.0]
    assert recorder.requests == []


def test_cmux_nudger_sends_one_prompt_to_exact_bound_surface():
    calls = []

    def runner(*args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args[0], 0, "", "")

    nudger = CmuxNudger(runner=runner)
    from orch.watcher import WakeRequest

    nudger(
        WakeRequest(
            wake_id="wake-123",
            watcher_id="master-wake",
            control_surface="surface:9",
            reason="worker terminal evidence",
        )
    )

    assert len(calls) == 1
    assert calls[0][0][0] == [
        "cmux",
        "send-key",
        "--surface",
        "surface:9",
        "enter",
    ]
    assert calls[0][1]["check"] is True
