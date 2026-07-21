import subprocess
from pathlib import Path

import pytest

from orch import cli
from orch.graph import spawn
from orch.historical_completion import (
    HistoricalCompletionError,
    apply_historical_completion,
    request_historical_completion,
)
from orch.lifecycle import NodeState, project_lifecycle
from orch.operator_actions import approve_operator_request
from orch.store import Store


@pytest.fixture
def store(tmp_path):
    return Store.init("proj", root_base=tmp_path / "stores")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def repository(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / "tracked.txt").write_text("base\n", encoding="utf-8")
    _git(repo, "add", "tracked.txt")
    _git(repo, "commit", "-m", "base")
    tip = _git(repo, "rev-parse", "HEAD")
    return repo, tip


def _approve(store, request):
    return approve_operator_request(
        store,
        nonce=request.data["nonce"],
        control_lane="control",
        control_entry={
            "role": "control",
            "session": {"id": "s1", "launch_id": "launch-1"},
        },
        control_session_id="s1",
        confirmation=f"APPROVE {request.data['nonce']}",
        interactive=True,
    )


def test_operator_approved_historical_completion_solves_merged_backlog(store, repository):
    repo, tip = repository
    spawn(store, "historic", initial_state=NodeState.BACKLOG)

    request = request_historical_completion(
        store,
        node="historic",
        tip=tip,
        base="main",
        repo=repo,
        reason="work predates lease-bound orchestration",
    )

    assert project_lifecycle(store.project_node("historic").events).state == NodeState.BACKLOG
    _approve(store, request)

    events = store.project_node("historic").events
    assert project_lifecycle(events).state == NodeState.SOLVED
    completion = [event for event in events if event.type == "historical_completion"]
    assert len(completion) == 1
    assert completion[0].data["tip_sha"] == tip
    assert completion[0].data["requested_base_sha"] == tip
    assert completion[0].data["observed_base_sha"] == tip
    assert completion[0].data["base_ref"] == "main"
    assert completion[0].data["review_floor"] == "not-asserted-historical"
    integration = [event for event in events if event.type == "integration"][-1]
    assert integration.data == {
        "on_main": True,
        "target": tip,
        "sha": tip,
    }


def test_cli_creates_pending_request_without_changing_lifecycle(
    store, repository, capsys
):
    repo, tip = repository
    spawn(store, "historic", initial_state=NodeState.BACKLOG)

    assert cli.main(
        [
            "reconcile", "historical-completion", "historic",
            "--tip", tip,
            "--base", "main",
            "--repo", str(repo),
            "--reason", "old union merge",
            "--store", str(store.root),
        ]
    ) == 0

    assert "historical-completion request pending" in capsys.readouterr().out
    events = store.project_node("historic").events
    assert project_lifecycle(events).state == NodeState.BACKLOG
    assert [event for event in events if event.type == "operator_request"]


def test_historical_completion_requires_operator_approval(store, repository):
    repo, tip = repository
    spawn(store, "historic", initial_state=NodeState.BACKLOG)
    request = request_historical_completion(
        store, node="historic", tip=tip, base="main", repo=repo, reason="old merge"
    )

    with pytest.raises(HistoricalCompletionError, match="trusted approvals"):
        apply_historical_completion(
            store, node="historic", approval_nonce=request.data["nonce"]
        )


def test_request_refuses_tip_not_contained_in_base(store, repository):
    repo, _tip = repository
    _git(repo, "switch", "-c", "unmerged")
    (repo / "unmerged.txt").write_text("no\n", encoding="utf-8")
    _git(repo, "add", "unmerged.txt")
    _git(repo, "commit", "-m", "unmerged")
    unmerged = _git(repo, "rev-parse", "HEAD")
    spawn(store, "historic", initial_state=NodeState.BACKLOG)

    with pytest.raises(HistoricalCompletionError, match="not an ancestor"):
        request_historical_completion(
            store,
            node="historic",
            tip=unmerged,
            base="main",
            repo=repo,
            reason="not actually merged",
        )


def test_approval_rechecks_repository_identity(store, repository, monkeypatch):
    repo, tip = repository
    spawn(store, "historic", initial_state=NodeState.BACKLOG)
    request = request_historical_completion(
        store, node="historic", tip=tip, base="main", repo=repo, reason="old merge"
    )
    original_stat = Path.stat
    expected_repo = repo.resolve()

    def changed_stat(path, *args, **kwargs):
        result = original_stat(path, *args, **kwargs)
        if Path(path) == expected_repo:
            class Changed:
                st_dev = result.st_dev
                st_ino = result.st_ino + 1
            return Changed()
        return result

    monkeypatch.setattr(Path, "stat", changed_stat)
    with pytest.raises(HistoricalCompletionError, match="repository identity changed"):
        _approve(store, request)


def test_approval_accepts_canonical_advance_that_still_contains_tip(store, repository):
    repo, tip = repository
    spawn(store, "historic", initial_state=NodeState.BACKLOG)
    request = request_historical_completion(
        store, node="historic", tip=tip, base="main", repo=repo, reason="old merge"
    )
    (repo / "later.txt").write_text("later\n", encoding="utf-8")
    _git(repo, "add", "later.txt")
    _git(repo, "commit", "-m", "canon moved")

    advanced = _git(repo, "rev-parse", "main")
    _approve(store, request)
    events = store.project_node("historic").events
    completion = [event for event in events if event.type == "historical_completion"][0]
    assert completion.data["requested_base_sha"] == tip
    assert completion.data["observed_base_sha"] == advanced


def test_approval_refuses_canonical_ref_that_no_longer_contains_tip(store, repository):
    repo, root = repository
    _git(repo, "switch", "-c", "feature")
    (repo / "feature.txt").write_text("feature\n", encoding="utf-8")
    _git(repo, "add", "feature.txt")
    _git(repo, "commit", "-m", "feature")
    tip = _git(repo, "rev-parse", "HEAD")
    _git(repo, "switch", "main")
    _git(repo, "merge", "--no-ff", "feature", "-m", "merge feature")
    spawn(store, "historic", initial_state=NodeState.BACKLOG)
    request = request_historical_completion(
        store, node="historic", tip=tip, base="main", repo=repo, reason="old merge"
    )
    _git(repo, "reset", "--hard", root)

    with pytest.raises(HistoricalCompletionError, match="not an ancestor"):
        _approve(store, request)


def test_historical_completion_is_idempotent_for_same_approval(store, repository):
    repo, tip = repository
    spawn(store, "historic", initial_state=NodeState.BACKLOG)
    request = request_historical_completion(
        store, node="historic", tip=tip, base="main", repo=repo, reason="old merge"
    )
    _approve(store, request)
    apply_historical_completion(
        store, node="historic", approval_nonce=request.data["nonce"]
    )
    events = store.project_node("historic").events
    assert len([event for event in events if event.type == "historical_completion"]) == 1


def test_historical_completion_refuses_terminal_non_solved_state(store, repository):
    repo, tip = repository
    spawn(store, "historic", initial_state=NodeState.BACKLOG)
    from orch.graph import record_transition
    record_transition(store, "historic", to=NodeState.ABANDONED, reason="old decision")
    request = request_historical_completion(
        store, node="historic", tip=tip, base="main", repo=repo, reason="old merge"
    )
    with pytest.raises(HistoricalCompletionError, match="terminal state abandoned"):
        _approve(store, request)
    assert not [
        event
        for event in store.project_node("historic").events
        if event.type == "historical_completion"
    ]
