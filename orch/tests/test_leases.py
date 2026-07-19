"""Execution leases bind workers, claims, revisions, and independent reviews."""

from __future__ import annotations

import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from orch.dispatch_policy import DispatchPolicy
from orch.capture import capture_dispatch_attempted, reconcile_dispatch
from orch.evidence import VerdictError, record_verdict
from orch.graph import spawn
from orch.leases import (
    LeaseError,
    execution_leases,
    lease_payload,
    prepare_execution_lease,
    record_worker_claim,
)
from orch.lifecycle import NodeState
from orch.schema import Authority, Event
from orch.session_bindings import bind_worker_session, resolve_session_binding
from orch.stages import assign_template, stage_complete
from orch.store import Store


def _git(path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(path), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def repository(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    _git(repo, "config", "user.email", "leases@example.invalid")
    _git(repo, "config", "user.name", "Lease Tests")
    (repo / "tracked.txt").write_text("base\n", encoding="utf-8")
    _git(repo, "add", "tracked.txt")
    _git(repo, "commit", "-qm", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def store(tmp_path: Path) -> Store:
    result = Store.init("project-one", root_base=tmp_path / "stores")
    spawn(result, "n1", initial_state=NodeState.DISPATCHABLE)
    return result


def _worker(
    repo: Path,
    tmp_path: Path,
    *,
    session: str,
    surface: str,
    mode: str = "writable",
) -> dict:
    execution = {
        "mode": mode,
        "repository_root": str(repo),
        "orch_executable": str(repo / "bin" / "orch"),
    }
    if mode == "writable":
        execution["worktree_root"] = str(tmp_path / f"worktrees-{session}")
    return {
        "workspace": "workspace:77",
        "surface": surface,
        "pane": "",
        "role": "worker",
        "session": {"id": session, "launch_id": f"launch-{session}"},
        "execution": execution,
    }


def _policy() -> DispatchPolicy:
    return DispatchPolicy(source_file_ceiling=5, browser_authority="deny")


def _env(store: Store, lease) -> dict[str, str]:
    return {
        "ORCH_STORE": str(store.root),
        "ORCH_LEASE_ID": lease.lease_id,
        "ORCH_LANE": lease.lane,
        "ORCH_SESSION_ID": lease.session_id,
        "CMUX_WORKSPACE_ID": lease.workspace,
        "CMUX_SURFACE_ID": lease.surface,
    }


def _complete_implementation(store: Store, lease):
    if not any(
        event.type == "template_assigned"
        for event in store.project_node(lease.node).events
    ):
        assign_template(store, lease.node, "tier2-impl")
    claim = record_worker_claim(
        store,
        node=lease.node,
        event_type="work_done",
        data={"stage": "impl"},
        environ=_env(store, lease),
    )
    completion = stage_complete(store, lease.node, "impl")
    assert completion is not None
    return claim, completion


def test_prepare_records_complete_immutable_worker_lease(
    store, repository, tmp_path
):
    repo, base = repository
    lease = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=_worker(repo, tmp_path, session="impl", surface="surface:241"),
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )

    assert lease.project == "project-one"
    assert lease.base_revision == base
    assert lease.attempt == 1
    assert lease.epoch == 0
    assert lease.checkout_path != repo
    assert lease.checkout_path.parent == tmp_path / "worktrees-impl"
    event = store.project_node("n1").events[-1]
    assert event.type == "execution_lease"
    assert event.data["session_id"] == "impl"
    assert event.data["policy"]["source_file_ceiling"] == 5


def test_worker_claim_requires_exact_runtime_binding(store, repository, tmp_path):
    repo, base = repository
    lease = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=_worker(repo, tmp_path, session="impl", surface="surface:241"),
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    with pytest.raises(LeaseError, match="ORCH_LEASE_ID"):
        record_worker_claim(
            store, node="n1", event_type="work_done", data={"stage": "impl"},
            environ={},
        )

    wrong = _env(store, lease) | {"ORCH_LANE": "copied-lane"}
    with pytest.raises(LeaseError, match="lane binding"):
        record_worker_claim(
            store, node="n1", event_type="work_done", data={"stage": "impl"},
            environ=wrong,
        )

    event = record_worker_claim(
        store,
        node="n1",
        event_type="work_done",
        data={"stage": "impl"},
        environ=_env(store, lease),
    )
    assert event.author == "lane:241/session:impl"
    assert event.data["lease_id"] == lease.lease_id
    assert event.data["lane"] == "241"
    assert event.data["session_id"] == "impl"
    assert event.data["project"] == "project-one"
    assert event.data["subject_revision"] == base
    assert event.data["stage"] == "impl"


def test_worker_claim_cannot_masquerade_as_another_stage(
    store, repository, tmp_path
):
    repo, base = repository
    implementation = prepare_execution_lease(
        store,
        node="n1",
        lane="240",
        lane_entry=_worker(repo, tmp_path, session="impl", surface="surface:240"),
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    _complete_implementation(store, implementation)
    lease = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=_worker(
            repo, tmp_path, session="review", surface="surface:241", mode="read-only"
        ),
        stage="review",
        base_revision=base,
        policy=_policy(),
        reviewed_lease_id=implementation.lease_id,
    )

    with pytest.raises(LeaseError, match="does not match leased stage"):
        record_worker_claim(
            store,
            node="n1",
            event_type="work_done",
            data={"stage": "impl"},
            environ=_env(store, lease),
        )


def test_variant_analysis_is_an_independent_read_only_review(
    store, repository, tmp_path
):
    repo, base = repository
    implementation = prepare_execution_lease(
        store,
        node="n1",
        lane="240",
        lane_entry=_worker(repo, tmp_path, session="impl", surface="surface:240"),
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    _complete_implementation(store, implementation)
    variant = prepare_execution_lease(
        store,
        node="n1",
        lane="341",
        lane_entry=_worker(
            repo,
            tmp_path,
            session="variant",
            surface="surface:341",
            mode="read-only",
        ),
        stage="variant-analysis",
        base_revision=base,
        policy=_policy(),
        reviewed_lease_id=implementation.lease_id,
    )

    verdict = record_verdict(
        store,
        "n1",
        stage="variant-analysis",
        verdict="approve",
        reason="enumerated every match and pinned the class guard",
        reviewer_lease_id=variant.lease_id,
        implementation_lease_id=implementation.lease_id,
        subject_revision=base,
    )
    completion = stage_complete(store, "n1", "variant-analysis")

    assert variant.stage == "variant-analysis"
    assert variant.branch is None
    assert verdict.data["stage"] == "variant-analysis"
    assert completion is not None
    assert completion.data["lease_id"] == variant.lease_id

    with pytest.raises(VerdictError, match="matching review and impl leases"):
        record_verdict(
            store,
            "n1",
            stage="review",
            verdict="approve",
            reason="a variant lease cannot certify ordinary review",
            reviewer_lease_id=variant.lease_id,
            implementation_lease_id=implementation.lease_id,
            subject_revision=base,
        )


def test_prepared_retry_reuses_dispatch_attempt_and_lease(
    store, repository, tmp_path
):
    repo, base = repository
    worker = _worker(repo, tmp_path, session="impl", surface="surface:241")
    first = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=worker,
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    retry = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=worker,
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )

    assert retry == first
    assert len(execution_leases(store.project_node("n1").events)) == 1
    captured = capture_dispatch_attempted(
        store,
        node="n1",
        lane="241",
        prompt="p",
        lease_id=first.lease_id,
    )
    reconcile_dispatch(
        store,
        node="n1",
        lane="241",
        attempt=captured.data["attempt"],
        outcome="positively_unsent",
    )
    second_attempt = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=worker,
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    assert second_attempt.attempt == 2
    assert second_attempt.lease_id != first.lease_id


def test_concurrent_same_key_preparation_publishes_one_lease(
    store, repository, tmp_path
):
    repo, base = repository
    worker = _worker(repo, tmp_path, session="impl", surface="surface:241")

    def prepare():
        independent_store = Store.open(store.root)
        return prepare_execution_lease(
            independent_store,
            node="n1",
            lane="241",
            lane_entry=worker,
            stage="impl",
            base_revision=base,
            policy=_policy(),
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        leases = tuple(executor.map(lambda _index: prepare(), range(2)))

    assert leases[0] == leases[1]
    assert len(execution_leases(store.project_node("n1").events)) == 1


def test_reconstructed_execution_lease_is_audit_only(
    store, repository, tmp_path
):
    repo, base = repository
    live = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=_worker(repo, tmp_path, session="impl", surface="surface:241"),
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    reconstructed = Event(
        v=1,
        ts="2026-07-19T00:00:00.000000Z",
        ordinal=999,
        node="n1",
        type="execution_lease",
        author="reconstruction",
        authority=Authority.CLAIM,
        emitter_verb="orch reconstruct ingest",
        reconstructed=True,
        data=lease_payload(live) | {"lease_id": "lease-reconstructed"},
    )

    assert execution_leases((reconstructed,)) == ()


def test_terminal_result_revokes_exact_hook_binding(
    store, repository, tmp_path, monkeypatch
):
    repo, base = repository
    monkeypatch.setenv(
        "ORCH_SESSION_BINDINGS_DIR", str(tmp_path / "session-bindings")
    )
    lease = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=_worker(repo, tmp_path, session="impl", surface="surface:241"),
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    bind_worker_session(store, lease)
    capture_dispatch_attempted(
        store,
        node="n1",
        lane="241",
        prompt="p",
        lease_id=lease.lease_id,
    )

    assert resolve_session_binding(
        {
            "ORCH_SESSION_BINDINGS_DIR": str(tmp_path / "session-bindings"),
            "CMUX_WORKSPACE_ID": lease.workspace,
            "CMUX_SURFACE_ID": lease.surface,
        }
    ) is not None
    reconcile_dispatch(
        store,
        node="n1",
        lane="241",
        attempt=1,
        outcome="worker_terminal",
    )
    assert resolve_session_binding(
        {
            "ORCH_SESSION_BINDINGS_DIR": str(tmp_path / "session-bindings"),
            "CMUX_WORKSPACE_ID": lease.workspace,
            "CMUX_SURFACE_ID": lease.surface,
        }
    ) is None


def test_review_rejects_same_identity_and_accepts_independent_pinned_revision(
    store, repository, tmp_path
):
    repo, base = repository
    impl = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=_worker(repo, tmp_path, session="impl", surface="surface:241"),
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    _claim, completion = _complete_implementation(store, impl)
    with pytest.raises(VerdictError, match="independent"):
        record_verdict(
            store,
            "n1",
            stage="review",
            verdict="approve",
            reason="self review",
            reviewer_lease_id=impl.lease_id,
            implementation_lease_id=impl.lease_id,
            subject_revision=base,
        )

    review = prepare_execution_lease(
        store,
        node="n1",
        lane="346",
        lane_entry=_worker(
            repo, tmp_path, session="review", surface="surface:346", mode="read-only"
        ),
        stage="review",
        base_revision=base,
        policy=_policy(),
        reviewed_lease_id=impl.lease_id,
    )
    verdict = record_verdict(
        store,
        "n1",
        stage="review",
        verdict="approve",
        reason="independent review",
        reviewer_lease_id=review.lease_id,
        implementation_lease_id=impl.lease_id,
        subject_revision=base,
    )
    assert verdict.author == "lane:346/session:review"
    assert verdict.data["implementation_lease_id"] == impl.lease_id
    assert verdict.data["subject_revision"] == base
    assert review.checkout_path != repo
    assert review.policy.permitted_checkout_paths == (review.checkout_path,)
    assert _git(review.checkout_path, "rev-parse", "HEAD") == completion.data[
        "subject_revision"
    ]
    assert _git(review.checkout_path, "branch", "--show-current") == ""


def test_review_lease_rejects_raw_work_done_without_stage_completion(
    store, repository, tmp_path
):
    repo, base = repository
    impl = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=_worker(repo, tmp_path, session="impl", surface="surface:241"),
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    record_worker_claim(
        store,
        node="n1",
        event_type="work_done",
        data={"stage": "impl"},
        environ=_env(store, impl),
    )

    with pytest.raises(LeaseError, match="verifying-stage completion"):
        prepare_execution_lease(
            store,
            node="n1",
            lane="346",
            lane_entry=_worker(
                repo,
                tmp_path,
                session="review",
                surface="surface:346",
                mode="read-only",
            ),
            stage="review",
            base_revision=base,
            policy=_policy(),
            reviewed_lease_id=impl.lease_id,
        )


def test_review_rejects_changed_subject_revision(store, repository, tmp_path):
    repo, base = repository
    impl = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=_worker(repo, tmp_path, session="impl", surface="surface:241"),
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    _complete_implementation(store, impl)
    review = prepare_execution_lease(
        store,
        node="n1",
        lane="346",
        lane_entry=_worker(
            repo, tmp_path, session="review", surface="surface:346", mode="read-only"
        ),
        stage="review",
        base_revision=base,
        policy=_policy(),
        reviewed_lease_id=impl.lease_id,
    )
    with pytest.raises(VerdictError, match="subject revision"):
        record_verdict(
            store,
            "n1",
            stage="review",
            verdict="approve",
            reason="wrong tip",
            reviewer_lease_id=review.lease_id,
            implementation_lease_id=impl.lease_id,
            subject_revision="f" * 40,
        )


def test_review_subject_ignores_generic_lease_id_event_poison(
    store, repository, tmp_path
):
    repo, base = repository
    impl = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=_worker(repo, tmp_path, session="impl", surface="surface:241"),
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    _claim, completion = _complete_implementation(store, impl)
    store.append(
        node="n1",
        event_type="worker_note",
        author="worker",
        authority=Authority.CLAIM,
        data={"lease_id": impl.lease_id, "subject_revision": "f" * 40},
    )

    review = prepare_execution_lease(
        store,
        node="n1",
        lane="346",
        lane_entry=_worker(
            repo, tmp_path, session="review", surface="surface:346", mode="read-only"
        ),
        stage="review",
        base_revision=base,
        policy=_policy(),
        reviewed_lease_id=impl.lease_id,
    )

    assert review.base_revision == completion.data["subject_revision"] == base


@pytest.mark.parametrize("mutation", ["modified", "moved", "replaced"])
def test_verdict_revalidates_exact_clean_detached_review_checkout(
    store, repository, tmp_path, mutation
):
    repo, base = repository
    impl = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=_worker(repo, tmp_path, session="impl", surface="surface:241"),
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    _complete_implementation(store, impl)
    review = prepare_execution_lease(
        store,
        node="n1",
        lane="346",
        lane_entry=_worker(
            repo, tmp_path, session="review", surface="surface:346", mode="read-only"
        ),
        stage="review",
        base_revision=base,
        policy=_policy(),
        reviewed_lease_id=impl.lease_id,
    )
    if mutation == "modified":
        (review.checkout_path / "untracked.txt").write_text(
            "mutation\n", encoding="utf-8"
        )
    elif mutation == "moved":
        _git(review.checkout_path, "switch", "-c", "review-tampered")
    else:
        original = review.checkout_path.with_name(review.checkout_path.name + "-original")
        review.checkout_path.rename(original)
        review.checkout_path.mkdir()

    with pytest.raises(VerdictError, match="review checkout validation failed"):
        record_verdict(
            store,
            "n1",
            stage="review",
            verdict="approve",
            reason="must reject mutated checkout",
            reviewer_lease_id=review.lease_id,
            implementation_lease_id=impl.lease_id,
            subject_revision=base,
        )
