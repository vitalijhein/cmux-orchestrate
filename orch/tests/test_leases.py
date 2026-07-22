"""Execution leases bind workers, claims, revisions, and independent reviews."""

from __future__ import annotations

import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import orch.evidence as evidence_module
import orch.variant_analysis as variant_analysis
from orch import cli

from orch.dispatch_policy import DispatchPolicy
from orch.capture import (
    CaptureError,
    capture_dispatch_attempted,
    open_dispatches_for_lane,
    reconcile_dispatch,
    supersede_dispatch,
)
from orch.evidence import VerdictError, record_verdict
from orch.graph import spawn
from orch.graph import record_transition
from orch.leases import (
    LeaseError,
    _active_lease_ids,
    execution_leases,
    lease_payload,
    prepare_execution_lease,
    record_worker_claim,
)
from orch.lifecycle import NodeState, project_lifecycle
from orch.schema import Authority, Event
from orch.session_bindings import bind_worker_session, resolve_session_binding
from orch.serena_mcp_proxy import lease_nonce, lease_receipt_path, record_tool_receipt
from orch.stages import assign_template, stage_complete
from orch.store import Store
from orch.variant_rules import committed_guard_packet

_REAL_PASSING_VARIANT_REPORT_EVENT = evidence_module.passing_variant_report_event


@pytest.fixture(autouse=True)
def _preserve_pre_u5_review_unit_focus(monkeypatch: pytest.MonkeyPatch) -> None:
    """Older lease tests isolate their original contracts from the new gate."""
    monkeypatch.setattr(
        "orch.evidence.passing_variant_report_event",
        lambda store, events, implementation: Event(
            v=1,
            ts="2026-01-01T00:00:00.000000Z",
            ordinal=0,
            node="n1",
            type="verdict",
            author="orchestrator",
            authority=Authority.VERIFIED,
            emitter_verb="orch verdict",
            data={"stage": "variant-analysis", "verdict": "approve"},
        ),
    )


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


def _seal_variant_report(store: Store, variant, implementation, *, findings: bool):
    raw_root = store.root / "variant-test-raw" / variant.lease_id
    raw_root.mkdir(parents=True)
    runs = {}
    for tool in variant_analysis._TOOLS:
        raw = raw_root / tool
        raw.write_text(tool, encoding="utf-8")
        runs[tool] = {
            "status": "complete",
            "raw_path": str(raw),
            "raw_sha256": variant_analysis._sha_bytes(tool.encode()),
        }
    finding_map = (
        {
            "f1": {
                "id": "f1",
                "tool": "ripgrep",
                "path": "tracked.txt",
                "line": 1,
                "rule": "project.test",
                "message": "same class",
            }
        }
        if findings
        else {}
    )
    dispositions = (
        {"f1": {"value": "affected-unfixed", "rationale": "requires fix-forward"}}
        if findings
        else {}
    )
    inventory, inventory_sha256 = variant_analysis._inventory(variant.checkout_path)
    draft = {
        "schema_version": 1,
        "state": "ran",
        "status": "draft",
        "node": variant.node,
        "lease_id": variant.lease_id,
        "reviewer_lease_id": variant.lease_id,
        "implementation_lease_id": implementation.lease_id,
        "launch_id": variant.launch_id,
        "epoch": variant.epoch,
        "revision": variant.base_revision,
        "root": str(variant.checkout_path),
        "inventory": inventory,
        "inventory_sha256": inventory_sha256,
        "corpus_sha256": "c",
        "rule_tests": {},
        "toolchain_fingerprint": "t",
        "tool_paths": {},
        "registration_generation": 1,
        "serena_query": {
            "tool": "find_symbol",
            "arguments_sha256": "query",
            "receipt_sha256": variant_analysis._sha_bytes(
                lease_receipt_path(store.root, variant.lease_id).read_bytes()
            ),
        },
        "errors": [],
        "skips": [],
        "runs": runs,
        "findings": finding_map,
        "dispositions": dispositions,
        "coverage": {
            "complete": True,
            "tracked_inventory_total": len(inventory),
            "scanned_inventory_total": len(inventory),
            "skipped": [],
            "unsupported": [],
        },
    }
    variant_analysis._write(
        variant_analysis._draft_path(store, variant.lease_id), draft
    )
    return variant_analysis.seal(store, lease_id=variant.lease_id)


def _variant_receipt(store: Store, variant) -> None:
    receipt = lease_receipt_path(store.root, variant.lease_id)
    record_tool_receipt(
        "find_symbol",
        {
            "ORCH_LEASE_ID": variant.lease_id,
            "ORCH_SERENA_NONCE": lease_nonce(variant.lease_id, variant.launch_id),
            "ORCH_SUBJECT_REVISION": variant.base_revision,
            "ORCH_ANALYSIS_ROOT": str(variant.checkout_path),
            "ORCH_SERENA_REGISTRATION_GENERATION": "1",
            "ORCH_SERENA_RECEIPT": str(receipt),
        },
        arguments={"name_path_pattern": "Target"},
    )


def test_prepare_records_complete_immutable_worker_lease(store, repository, tmp_path):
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
            store,
            node="n1",
            event_type="work_done",
            data={"stage": "impl"},
            environ={},
        )

    wrong = _env(store, lease) | {"ORCH_LANE": "copied-lane"}
    with pytest.raises(LeaseError, match="lane binding"):
        record_worker_claim(
            store,
            node="n1",
            event_type="work_done",
            data={"stage": "impl"},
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


def test_changed_implementation_requires_exact_committed_guard_packet(
    store, repository, tmp_path
):
    repo, base = repository
    lease = prepare_execution_lease(
        store,
        node="n1",
        lane="guarded-impl",
        lane_entry=_worker(
            repo, tmp_path, session="guarded-impl", surface="surface:guard"
        ),
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    (lease.checkout_path / "tracked.txt").write_text("changed\n", encoding="utf-8")
    _git(lease.checkout_path, "add", "tracked.txt")
    _git(lease.checkout_path, "commit", "-qm", "change implementation")
    subject = _git(lease.checkout_path, "rev-parse", "HEAD")
    with pytest.raises(LeaseError, match="requires an exact-commit variant_guard"):
        record_worker_claim(
            store,
            node="n1",
            event_type="work_done",
            data={"stage": "impl"},
            environ=_env(store, lease),
        )
    packet = committed_guard_packet(
        lease.checkout_path, ("cmux.python.swallowed-exception",), revision=subject
    )
    stale = {**packet, "subject_revision": base}
    with pytest.raises(LeaseError, match="does not match"):
        record_worker_claim(
            store,
            node="n1",
            event_type="work_done",
            data={"stage": "impl", "variant_guard": stale},
            environ=_env(store, lease),
        )
    claim = record_worker_claim(
        store,
        node="n1",
        event_type="work_done",
        data={"stage": "impl", "variant_guard": packet},
        environ=_env(store, lease),
    )
    assign_template(store, "n1", "tier2-impl")
    completion = stage_complete(store, "n1", "impl")
    assert claim.data["variant_guard"] == packet
    assert completion is not None
    assert completion.data["variant_guard"] == packet


def test_worker_claim_cannot_masquerade_as_another_stage(store, repository, tmp_path):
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
    store, repository, tmp_path, monkeypatch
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

    receipt = lease_receipt_path(store.root, variant.lease_id)
    record_tool_receipt(
        "find_symbol",
        {
            "ORCH_LEASE_ID": variant.lease_id,
            "ORCH_SERENA_NONCE": lease_nonce(variant.lease_id, variant.launch_id),
            "ORCH_SUBJECT_REVISION": base,
            "ORCH_ANALYSIS_ROOT": str(variant.checkout_path),
            "ORCH_SERENA_REGISTRATION_GENERATION": "1",
            "ORCH_SERENA_RECEIPT": str(receipt),
        },
    )

    monkeypatch.setattr(
        "orch.evidence.validate_variant_report_reference", lambda *args, **kwargs: {}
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
        report_locator="evidence/variant-analysis/report.json",
        report_sha256="a" * 64,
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


def test_ordinary_review_refuses_missing_report_before_checkout_creation(
    store, repository, tmp_path, monkeypatch
):
    repo, base = repository
    implementation = prepare_execution_lease(
        store,
        node="n1",
        lane="impl-gate",
        lane_entry=_worker(repo, tmp_path, session="impl-gate", surface="surface:impl"),
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    _complete_implementation(store, implementation)
    monkeypatch.setattr(
        "orch.evidence.passing_variant_report_event",
        lambda store, events, implementation: None,
    )
    review_root = tmp_path / "review-must-not-exist"
    entry = _worker(
        repo,
        tmp_path,
        session="review-must-not-exist",
        surface="surface:review",
        mode="read-only",
    )
    entry["execution"]["worktree_root"] = str(review_root)
    with pytest.raises(LeaseError, match="sealed variant-analysis approval"):
        prepare_execution_lease(
            store,
            node="n1",
            lane="review-gate",
            lane_entry=entry,
            stage="review",
            base_revision=base,
            policy=_policy(),
            reviewed_lease_id=implementation.lease_id,
        )
    assert not review_root.exists()


def test_sealed_exact_tip_approval_admits_ordinary_review_and_corruption_refuses(
    store, repository, tmp_path, monkeypatch
):
    repo, base = repository
    implementation = prepare_execution_lease(
        store,
        node="n1",
        lane="impl-report",
        lane_entry=_worker(
            repo, tmp_path, session="impl-report", surface="surface:impl"
        ),
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    _complete_implementation(store, implementation)
    variant = prepare_execution_lease(
        store,
        node="n1",
        lane="variant-report",
        lane_entry=_worker(
            repo,
            tmp_path,
            session="variant-report",
            surface="surface:variant",
            mode="read-only",
        ),
        stage="variant-analysis",
        base_revision=base,
        policy=_policy(),
        reviewed_lease_id=implementation.lease_id,
    )
    _variant_receipt(store, variant)
    report = _seal_variant_report(store, variant, implementation, findings=False)
    record_verdict(
        store,
        "n1",
        stage="variant-analysis",
        verdict="approve",
        reason="complete sweep",
        reviewer_lease_id=variant.lease_id,
        implementation_lease_id=implementation.lease_id,
        subject_revision=base,
        report_locator=report["evidence_path"],
        report_sha256=report["report_sha256"],
    )
    monkeypatch.setattr(
        "orch.evidence.passing_variant_report_event", _REAL_PASSING_VARIANT_REPORT_EVENT
    )
    review = prepare_execution_lease(
        store,
        node="n1",
        lane="review-report",
        lane_entry=_worker(
            repo,
            tmp_path,
            session="review-report",
            surface="surface:review",
            mode="read-only",
        ),
        stage="review",
        base_revision=base,
        policy=_policy(),
        reviewed_lease_id=implementation.lease_id,
    )
    assert review.stage == "review"
    Path(report["evidence_path"], "ripgrep.raw").write_text("corrupt", encoding="utf-8")
    with pytest.raises(LeaseError, match="still-valid sealed"):
        prepare_execution_lease(
            store,
            node="n1",
            lane="review-corrupt",
            lane_entry=_worker(
                repo,
                tmp_path,
                session="review-corrupt",
                surface="surface:corrupt",
                mode="read-only",
            ),
            stage="review",
            base_revision=base,
            policy=_policy(),
            reviewed_lease_id=implementation.lease_id,
        )


def test_report_backed_findings_reopen_to_fresh_implementation_epoch(
    store, repository, tmp_path
):
    repo, base = repository
    implementation = prepare_execution_lease(
        store,
        node="n1",
        lane="impl-findings",
        lane_entry=_worker(
            repo, tmp_path, session="impl-findings", surface="surface:impl"
        ),
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    _complete_implementation(store, implementation)
    record_transition(store, "n1", to=NodeState.IN_STAGE, reason="implementation ready")
    record_transition(store, "n1", to=NodeState.IN_ACCEPTANCE, reason="reviewing")
    variant = prepare_execution_lease(
        store,
        node="n1",
        lane="variant-findings",
        lane_entry=_worker(
            repo,
            tmp_path,
            session="variant-findings",
            surface="surface:variant",
            mode="read-only",
        ),
        stage="variant-analysis",
        base_revision=base,
        policy=_policy(),
        reviewed_lease_id=implementation.lease_id,
    )
    _variant_receipt(store, variant)
    report = _seal_variant_report(store, variant, implementation, findings=True)
    verdict = record_verdict(
        store,
        "n1",
        stage="variant-analysis",
        verdict="findings",
        reason="same class elsewhere",
        reviewer_lease_id=variant.lease_id,
        implementation_lease_id=implementation.lease_id,
        subject_revision=base,
        report_locator=report["evidence_path"],
        report_sha256=report["report_sha256"],
    )
    lifecycle = project_lifecycle(store.project_node("n1").events)
    assert verdict.data["report_sha256"] == report["report_sha256"]
    assert lifecycle.state == NodeState.IN_STAGE
    assert lifecycle.epoch == 1


def test_prepared_retry_reuses_dispatch_attempt_and_lease(store, repository, tmp_path):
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


def test_reconstructed_execution_lease_is_audit_only(store, repository, tmp_path):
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
    monkeypatch.setenv("ORCH_SESSION_BINDINGS_DIR", str(tmp_path / "session-bindings"))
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

    assert (
        resolve_session_binding(
            {
                "ORCH_SESSION_BINDINGS_DIR": str(tmp_path / "session-bindings"),
                "CMUX_WORKSPACE_ID": lease.workspace,
                "CMUX_SURFACE_ID": lease.surface,
            }
        )
        is not None
    )
    reconcile_dispatch(
        store,
        node="n1",
        lane="241",
        attempt=1,
        outcome="worker_terminal",
    )
    assert (
        resolve_session_binding(
            {
                "ORCH_SESSION_BINDINGS_DIR": str(tmp_path / "session-bindings"),
                "CMUX_WORKSPACE_ID": lease.workspace,
                "CMUX_SURFACE_ID": lease.surface,
            }
        )
        is None
    )


def test_operator_supersede_records_truth_and_allows_corrected_redispatch(
    store, repository, tmp_path, monkeypatch
):
    repo, base = repository
    monkeypatch.setenv("ORCH_SESSION_BINDINGS_DIR", str(tmp_path / "session-bindings"))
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
        store, node="n1", lane="241", prompt="p", lease_id=lease.lease_id
    )

    event = supersede_dispatch(
        store, node="n1", lane="241", reason="correct browser authority"
    )

    assert event.data == {
        "lane": "241",
        "attempt": 1,
        "outcome": "operator_superseded",
        "lease_id": lease.lease_id,
        "reason": "correct browser authority",
    }
    assert open_dispatches_for_lane(store, "241") == ()
    assert (
        resolve_session_binding(
            {
                "ORCH_SESSION_BINDINGS_DIR": str(tmp_path / "session-bindings"),
                "CMUX_WORKSPACE_ID": lease.workspace,
                "CMUX_SURFACE_ID": lease.surface,
            }
        )
        is None
    )

    corrected = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=_worker(repo, tmp_path, session="impl", surface="surface:241"),
        stage="impl",
        base_revision=base,
        policy=DispatchPolicy(source_file_ceiling=5, browser_authority="allow"),
    )
    assert corrected.attempt == 2
    assert corrected.policy.browser_authority == "allow"


def test_operator_supersede_retires_prepared_unbound_lease_and_reuses_checkout(
    store, repository, tmp_path
):
    repo, base = repository
    worker = _worker(repo, tmp_path, session="impl", surface="surface:241")
    prepared = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=worker,
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )

    event = supersede_dispatch(
        store, node="n1", lane="241", reason="launch aborted before capture"
    )

    assert event.type == "execution_lease_superseded"
    assert event.data == {
        "lane": "241",
        "attempt": 1,
        "lease_id": prepared.lease_id,
        "reason": "launch aborted before capture",
    }
    corrected = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=worker,
        stage="impl",
        base_revision=base,
        policy=DispatchPolicy(browser_authority="allow"),
    )
    assert corrected.attempt == 1
    assert corrected.lease_id != prepared.lease_id
    assert corrected.checkout_path == prepared.checkout_path
    assert corrected.branch == prepared.branch


def test_redispatch_reuses_stable_node_lane_epoch_worktree(store, repository, tmp_path):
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
    captured = capture_dispatch_attempted(
        store, node="n1", lane="241", prompt="p", lease_id=first.lease_id
    )
    reconcile_dispatch(
        store,
        node="n1",
        lane="241",
        attempt=captured.data["attempt"],
        outcome="worker_terminal",
    )

    second = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=worker,
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )

    assert second.attempt == 2
    assert second.lease_id != first.lease_id
    assert second.checkout_path == first.checkout_path
    assert second.branch == first.branch


def test_active_lease_ids_preserve_older_delivered_worker_after_unsent_retry(
    store, repository, tmp_path
):
    repo, base = repository
    worker = _worker(repo, tmp_path, session="impl", surface="surface:241")
    live_lease = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=worker,
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    first = capture_dispatch_attempted(
        store, node="n1", lane="241", prompt="first", lease_id=live_lease.lease_id
    )
    reconcile_dispatch(
        store,
        node="n1",
        lane="241",
        attempt=first.data["attempt"],
        outcome="dispatch_delivered",
    )
    retry_lease = prepare_execution_lease(
        store,
        node="n1",
        lane="241",
        lane_entry=worker,
        stage="impl",
        base_revision=base,
        policy=_policy(),
    )
    retry = capture_dispatch_attempted(
        store, node="n1", lane="241", prompt="retry", lease_id=retry_lease.lease_id
    )
    reconcile_dispatch(
        store,
        node="n1",
        lane="241",
        attempt=retry.data["attempt"],
        outcome="positively_unsent",
    )

    active = _active_lease_ids(store.project_all().events)
    assert live_lease.lease_id in active
    assert retry_lease.lease_id not in active


def test_dispatch_supersede_cli_requires_active_exact_lease(
    store, repository, tmp_path, monkeypatch
):
    repo, base = repository
    monkeypatch.setenv("ORCH_SESSION_BINDINGS_DIR", str(tmp_path / "session-bindings"))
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
        store, node="n1", lane="241", prompt="p", lease_id=lease.lease_id
    )

    assert (
        cli.main(
            [
                "dispatch",
                "supersede",
                "--node",
                "n1",
                "--lane",
                "241",
                "--reason",
                "correct policy",
                "--store",
                str(store.root),
            ]
        )
        == 0
    )
    with pytest.raises(CaptureError, match="exactly one active dispatch or"):
        supersede_dispatch(store, node="n1", lane="241", reason="again")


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
    assert (
        _git(review.checkout_path, "rev-parse", "HEAD")
        == completion.data["subject_revision"]
    )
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
        original = review.checkout_path.with_name(
            review.checkout_path.name + "-original"
        )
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
