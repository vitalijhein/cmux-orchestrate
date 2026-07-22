"""Immutable execution leases and runtime-bound worker claims."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import subprocess
from typing import Any, Iterable

from orch.dispatch_policy import DispatchPolicy
from orch.lifecycle import DEAD_STATES, NodeState, project_lifecycle
from orch.producers import has_trusted_producer, trusted_completion_lease
from orch.schema import Authority, Event, OrchError
from orch.stage_vocab import REVIEW_DISPATCH_STAGES
from orch.store import Store
from orch.worktrees import (
    DetachedWorktreeRecord,
    WorktreeError,
    WorktreeRecord,
    prepare_detached_worktree,
    prepare_worktree,
    remove_inactive_worktree,
    validate_detached_worktree,
)


class LeaseError(OrchError):
    """A dispatch or runtime does not match its immutable execution lease."""


BOUND_WORKER_CLAIM_TYPES = frozenset({"work_done", "stage_completed", "lane_outcome"})


@dataclass(frozen=True)
class ExecutionLease:
    lease_id: str
    node: str
    lane: str
    session_id: str
    launch_id: str
    workspace: str
    surface: str
    project: str
    stage: str
    epoch: int
    attempt: int
    base_revision: str
    repository_root: Path
    checkout_path: Path
    branch: str | None
    checkout_device: int
    checkout_inode: int
    orch_executable: Path
    policy: DispatchPolicy
    reviewed_lease_id: str | None = None

    @property
    def actor(self) -> str:
        return f"lane:{self.lane}/session:{self.session_id}"


_RUNTIME_KEYS = (
    "ORCH_STORE",
    "ORCH_LEASE_ID",
    "ORCH_LANE",
    "ORCH_SESSION_ID",
    "CMUX_WORKSPACE_ID",
    "CMUX_SURFACE_ID",
)


def _project_name(store: Store) -> str:
    try:
        meta = json.loads(store.meta_path.read_text(encoding="utf-8"))
        project = meta["project"]
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        raise LeaseError(
            f"cannot read project identity from {store.meta_path}: {exc}"
        ) from exc
    if not isinstance(project, str) or not project:
        raise LeaseError("store project identity is missing")
    return project


def _git(repository: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repository), *args],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise LeaseError(f"cannot inspect lease checkout {repository}: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise LeaseError(f"git inspection failed for {repository}: {detail}")
    return result.stdout.strip()


def lease_payload(lease: ExecutionLease) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "lease_id": lease.lease_id,
        "node": lease.node,
        "lane": lease.lane,
        "session_id": lease.session_id,
        "launch_id": lease.launch_id,
        "workspace": lease.workspace,
        "surface": lease.surface,
        "project": lease.project,
        "stage": lease.stage,
        "epoch": lease.epoch,
        "attempt": lease.attempt,
        "base_revision": lease.base_revision,
        "repository_root": str(lease.repository_root),
        "checkout_path": str(lease.checkout_path),
        "branch": lease.branch,
        "checkout_device": lease.checkout_device,
        "checkout_inode": lease.checkout_inode,
        "orch_executable": str(lease.orch_executable),
        "policy": lease.policy.to_mapping(),
    }
    if lease.reviewed_lease_id is not None:
        payload["reviewed_lease_id"] = lease.reviewed_lease_id
    return payload


def _lease_from_event(event: Event) -> ExecutionLease:
    data = event.data or {}
    try:
        return ExecutionLease(
            lease_id=data["lease_id"],
            node=data["node"],
            lane=data["lane"],
            session_id=data["session_id"],
            launch_id=data["launch_id"],
            workspace=data["workspace"],
            surface=data["surface"],
            project=data["project"],
            stage=data["stage"],
            epoch=data["epoch"],
            attempt=data["attempt"],
            base_revision=data["base_revision"],
            repository_root=Path(data["repository_root"]),
            checkout_path=Path(data["checkout_path"]),
            branch=data.get("branch"),
            checkout_device=data["checkout_device"],
            checkout_inode=data["checkout_inode"],
            orch_executable=Path(data["orch_executable"]),
            policy=DispatchPolicy.from_mapping(data["policy"]),
            reviewed_lease_id=data.get("reviewed_lease_id"),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise LeaseError(
            f"execution lease event ordinal {event.ordinal} has invalid payload: {exc}"
        ) from exc


def execution_leases(events: Iterable[Event]) -> tuple[ExecutionLease, ...]:
    return tuple(
        _lease_from_event(event)
        for event in events
        if event.type == "execution_lease" and has_trusted_producer(event)
    )


def superseded_execution_lease_ids(events: Iterable[Event]) -> frozenset[str]:
    """Prepared leases explicitly retired before a worker dispatch bound them."""
    return frozenset(
        lease_id
        for event in events
        if event.type == "execution_lease_superseded"
        and has_trusted_producer(event)
        and isinstance((event.data or {}).get("lease_id"), str)
        for lease_id in ((event.data or {})["lease_id"],)
    )


def lease_by_id(store: Store, lease_id: str) -> ExecutionLease:
    found = [
        lease
        for lease in execution_leases(store.project_all().events)
        if lease.lease_id == lease_id
    ]
    if len(found) != 1:
        raise LeaseError(
            f"execution lease {lease_id!r} resolved to {len(found)} records; expected one"
        )
    return found[0]


def verified_stage_completion(
    store: Store,
    *,
    lease_id: str,
    stage: str,
) -> tuple[Event, ExecutionLease]:
    """Resolve one exact verifying-stage completion, never a raw worker claim."""

    lease = lease_by_id(store, lease_id)
    if lease.stage != stage:
        raise LeaseError(
            f"execution lease {lease_id!r} is for {lease.stage!r}, not {stage!r}"
        )
    matches: list[Event] = []
    for event in store.project_node(lease.node).events:
        if (
            event.type == "stage_completed"
            and (event.data or {}).get("lease_id") == lease_id
            and trusted_completion_lease(store, event, stage=stage, epoch=lease.epoch)
            is not None
        ):
            matches.append(event)
    if len(matches) != 1:
        raise LeaseError(
            f"execution lease {lease_id!r} resolved to {len(matches)} trusted"
            f" {stage!r} stage completions; expected one"
        )
    return matches[0], lease


def _active_lease_ids(events: Iterable[Event]) -> frozenset[str]:
    """Lease ids selected by the shared newest-open attempt projection."""
    materialized = tuple(events)
    from orch.capture import _OPEN_OUTCOMES, logical_dispatches

    selected = {
        (dispatch.node, dispatch.lane, dispatch.attempts)
        for dispatch in logical_dispatches(materialized)
        if dispatch.latest_outcome in _OPEN_OUTCOMES
    }
    return frozenset(
        lease_id
        for event in materialized
        if event.type == "dispatch_attempted" and has_trusted_producer(event)
        for data in (event.data or {},)
        for lease_id in (data.get("lease_id"),)
        if isinstance(lease_id, str)
        and (event.node, data.get("lane"), data.get("attempt")) in selected
    )


def _active_worktree_records(store: Store) -> tuple[WorktreeRecord, ...]:
    records: list[WorktreeRecord] = []
    events = store.project_all().events
    active_ids = _active_lease_ids(events)
    for lease in execution_leases(events):
        if lease.lease_id not in active_ids:
            continue
        if lease.branch is None:
            continue
        records.append(
            WorktreeRecord(
                lease_id=lease.lease_id,
                node=lease.node,
                repository_root=lease.repository_root,
                operator_root=lease.checkout_path.parent,
                base=lease.base_revision,
                branch=lease.branch,
                path=lease.checkout_path,
                device=lease.checkout_device,
                inode=lease.checkout_inode,
            )
        )
    return tuple(records)


def collect_terminal_worktrees(store: Store) -> tuple[Path, ...]:
    """Collect clean inactive lease checkouts for terminal lifecycle nodes.

    A solved node may later reopen, so current projected state is authoritative.
    Any validation or removal failure is retained for operator inspection; GC
    must never turn uncertainty into deletion or block unrelated dispatch.
    """

    events = store.project_all().events
    active_ids = _active_lease_ids(events)
    terminal = {NodeState.SOLVED, *DEAD_STATES}
    states = {
        node: project_lifecycle(store.project_node(node).events).state
        for node in store.registered_nodes()
    }
    removed: list[Path] = []
    seen: set[Path] = set()
    for lease in reversed(execution_leases(events)):
        if (
            lease.lease_id in active_ids
            or lease.checkout_path in seen
            or states.get(lease.node) not in terminal
        ):
            continue
        seen.add(lease.checkout_path)
        if lease.branch is None:
            record: WorktreeRecord | DetachedWorktreeRecord = DetachedWorktreeRecord(
                lease_id=lease.lease_id,
                node=lease.node,
                repository_root=lease.repository_root,
                operator_root=lease.checkout_path.parent,
                subject_revision=lease.base_revision,
                path=lease.checkout_path,
                device=lease.checkout_device,
                inode=lease.checkout_inode,
            )
        else:
            record = WorktreeRecord(
                lease_id=lease.lease_id,
                node=lease.node,
                repository_root=lease.repository_root,
                operator_root=lease.checkout_path.parent,
                base=lease.base_revision,
                branch=lease.branch,
                path=lease.checkout_path,
                device=lease.checkout_device,
                inode=lease.checkout_inode,
            )
        try:
            removed.append(remove_inactive_worktree(record))
        except WorktreeError:
            continue
    return tuple(removed)


def prepare_execution_lease(
    store: Store,
    *,
    node: str,
    lane: str,
    lane_entry: Mapping[str, Any],
    stage: str,
    base_revision: str,
    policy: DispatchPolicy,
    reviewed_lease_id: str | None = None,
) -> ExecutionLease:
    """Prepare one exact worker checkout and publish its immutable lease."""
    if lane_entry.get("role") != "worker":
        raise LeaseError(f"control lane {lane!r} cannot hold an execution lease")
    try:
        session = lane_entry["session"]
        execution = lane_entry["execution"]
        session_id = session["id"]
        launch_id = session["launch_id"]
        workspace = lane_entry["workspace"]
        surface = lane_entry["surface"]
        repository = Path(execution["repository_root"])
        orch_executable = Path(execution["orch_executable"])
        mode = execution["mode"]
    except (KeyError, TypeError) as exc:
        raise LeaseError(
            f"worker lane {lane!r} has incomplete identity: {exc}"
        ) from exc

    is_review_stage = stage in REVIEW_DISPATCH_STAGES
    if is_review_stage and not reviewed_lease_id:
        raise LeaseError(f"{stage} lease requires the exact implementation lease")
    if not is_review_stage and reviewed_lease_id is not None:
        raise LeaseError("only a review-class lease may bind an implementation lease")
    if is_review_stage and mode != "read-only":
        raise LeaseError(f"{stage} leases require an isolated read-only checkout")
    if mode == "read-only" and not is_review_stage:
        raise LeaseError("read-only execution mode is reserved for review-class leases")

    # Reclaim only after the requested lane/stage identity is known-valid.  An
    # invalid dispatch must remain side-effect free.
    collect_terminal_worktrees(store)

    project = _project_name(store)
    normalized_base = base_revision.lower()
    # The attempt/lease id and append are one locked reservation.  Attempts
    # advance from dispatch history, not from unactivated preparations, so a
    # pre-send retry reuses the same immutable lease instead of diverging from
    # capture's attempt counter.
    with store._lock():
        if node not in store.registered_nodes():
            raise LeaseError(f"node {node!r} is not registered")
        events = store.project_node(node).events
        epoch = project_lifecycle(events).epoch
        dispatch_attempts = [
            (event.data or {}).get("attempt")
            for event in events
            if event.type == "dispatch_attempted"
            and has_trusted_producer(event)
            and (event.data or {}).get("lane") == lane
            and isinstance((event.data or {}).get("attempt"), int)
        ]
        attempt = 1 + max(dispatch_attempts, default=0)
        identity_material = "\0".join(
            (
                project,
                node,
                lane,
                session_id,
                launch_id,
                stage,
                str(epoch),
                str(attempt),
                normalized_base,
                workspace,
                surface,
                str(repository),
                str(orch_executable),
                json.dumps(policy.to_mapping(), sort_keys=True, separators=(",", ":")),
                reviewed_lease_id or "",
            )
        )
        lease_id = (
            "lease-" + hashlib.sha256(identity_material.encode()).hexdigest()[:24]
        )

        if reviewed_lease_id is not None:
            implementation = lease_by_id(store, reviewed_lease_id)
            if implementation.node != node or implementation.project != project:
                raise LeaseError(
                    "review and implementation leases bind different subjects"
                )
            if implementation.stage != "impl":
                raise LeaseError("reviewed lease is not an implementation lease")
            try:
                completion, _implementation = verified_stage_completion(
                    store, lease_id=implementation.lease_id, stage="impl"
                )
            except LeaseError as exc:
                raise LeaseError(
                    "review requires the trusted verifying-stage completion of its"
                    f" implementation lease: {exc}"
                ) from exc
            subject = (completion.data or {})["subject_revision"]
            if normalized_base != subject.lower():
                raise LeaseError(
                    f"review base {normalized_base!r} is not implementation subject"
                    f" revision {subject.lower()!r}"
                )
            if subject.lower() != implementation.base_revision.lower() and not (
                completion.data or {}
            ).get("variant_guard"):
                raise LeaseError(
                    "review requires exact-commit variant_guard evidence from implementation completion"
                )
            if stage != "variant-analysis":
                from orch.evidence import passing_variant_report_event

                implementation_data = completion.data or {}
                if (
                    passing_variant_report_event(
                        store, events, implementation=implementation_data
                    )
                    is None
                ):
                    raise LeaseError(
                        "ordinary review requires a still-valid sealed"
                        " variant-analysis approval for the exact implementation tip"
                    )

        superseded_ids = superseded_execution_lease_ids(events)
        same_attempt = [
            item
            for item in execution_leases(events)
            if item.lane == lane
            and item.attempt == attempt
            and item.lease_id not in superseded_ids
        ]
        if same_attempt:
            if len(same_attempt) != 1:
                raise LeaseError(
                    f"{node}/{lane} attempt {attempt} has duplicate execution leases"
                )
            existing = same_attempt[0]
            requested_policy = (
                replace(policy, permitted_checkout_paths=(existing.checkout_path,))
                if is_review_stage or not policy.permitted_checkout_paths
                else policy
            )
            exact = (
                existing.lease_id == lease_id
                and existing.session_id == session_id
                and existing.launch_id == launch_id
                and existing.workspace == workspace
                and existing.surface == surface
                and existing.project == project
                and existing.stage == stage
                and existing.epoch == epoch
                and existing.base_revision == normalized_base
                and existing.repository_root == repository
                and existing.orch_executable == orch_executable
                and existing.policy == requested_policy
                and existing.reviewed_lease_id == reviewed_lease_id
            )
            if not exact:
                raise LeaseError(
                    f"{node}/{lane} attempt {attempt} is already prepared with"
                    " a different immutable identity"
                )
            return existing

        branch: str | None = None
        active_lease_ids = _active_lease_ids(events)
        if mode == "writable":
            reusable = [
                item
                for item in execution_leases(events)
                if item.node == node
                and item.lane == lane
                and item.epoch == epoch
                and item.stage == stage
                and item.lease_id not in active_lease_ids
                and item.branch is not None
                and item.repository_root == repository
                and item.checkout_path.parent == Path(execution["worktree_root"])
            ]
            if reusable:
                prior = reusable[-1]
                record = WorktreeRecord(
                    lease_id=lease_id,
                    node=node,
                    repository_root=repository,
                    operator_root=prior.checkout_path.parent,
                    base=normalized_base,
                    branch=prior.branch or "",
                    path=prior.checkout_path,
                    device=prior.checkout_device,
                    inode=prior.checkout_inode,
                )
                from orch.worktrees import validate_writable_worktree

                record = validate_writable_worktree(
                    record, active_records=_active_worktree_records(store)
                )
            else:
                record = prepare_worktree(
                    repository_root=repository,
                    operator_root=Path(execution["worktree_root"]),
                    node=node,
                    lease_id=lease_id,
                    base=normalized_base,
                    active_records=_active_worktree_records(store),
                )
            checkout = record.path
            branch = record.branch
            device, inode = record.device, record.inode
        elif mode == "read-only":
            reusable = [
                item
                for item in execution_leases(events)
                if item.node == node
                and item.lane == lane
                and item.epoch == epoch
                and item.lease_id not in active_lease_ids
                and item.repository_root == repository
                and item.branch is None
                and item.base_revision == normalized_base
                and item.checkout_path.parent == store.root / "review-worktrees"
            ]
            try:
                if reusable:
                    prior = reusable[-1]
                    record = validate_detached_worktree(
                        DetachedWorktreeRecord(
                            lease_id=lease_id,
                            node=node,
                            repository_root=repository,
                            operator_root=prior.checkout_path.parent,
                            subject_revision=normalized_base,
                            path=prior.checkout_path,
                            device=prior.checkout_device,
                            inode=prior.checkout_inode,
                        )
                    )
                else:
                    record = prepare_detached_worktree(
                        repository_root=repository,
                        operator_root=store.root / "review-worktrees",
                        node=node,
                        lease_id=lease_id,
                        subject_revision=normalized_base,
                    )
            except WorktreeError as exc:
                raise LeaseError(str(exc)) from exc
            checkout = record.path
            device, inode = record.device, record.inode
        else:
            raise LeaseError(f"unsupported execution mode {mode!r}")

        if mode == "read-only":
            policy = replace(policy, permitted_checkout_paths=(checkout,))
        elif not policy.permitted_checkout_paths:
            policy = replace(policy, permitted_checkout_paths=(checkout,))
        elif checkout not in policy.permitted_checkout_paths:
            raise LeaseError(
                f"dispatch policy does not permit its leased checkout {checkout}"
            )

        lease = ExecutionLease(
            lease_id=lease_id,
            node=node,
            lane=lane,
            session_id=session_id,
            launch_id=launch_id,
            workspace=workspace,
            surface=surface,
            project=project,
            stage=stage,
            epoch=epoch,
            attempt=attempt,
            base_revision=normalized_base,
            repository_root=repository,
            checkout_path=checkout,
            branch=branch,
            checkout_device=device,
            checkout_inode=inode,
            orch_executable=orch_executable,
            policy=policy,
            reviewed_lease_id=reviewed_lease_id,
        )
        store.append(
            node=node,
            event_type="execution_lease",
            author="orchestrator",
            authority=Authority.VERIFIED,
            emitter_verb="orch lease prepare",
            data=lease_payload(lease),
        )
        return lease


def runtime_lease(store: Store, *, environ: Mapping[str, str]) -> ExecutionLease:
    missing = [key for key in _RUNTIME_KEYS if not environ.get(key)]
    if missing:
        raise LeaseError("worker runtime lacks required binding " + ", ".join(missing))
    lease = lease_by_id(store, environ["ORCH_LEASE_ID"])
    try:
        store_match = os.path.samefile(environ["ORCH_STORE"], store.root)
    except OSError:
        store_match = False
    if not store_match:
        raise LeaseError("worker store binding does not match its execution lease")
    comparisons = {
        "lane binding": (environ["ORCH_LANE"], lease.lane),
        "session binding": (environ["ORCH_SESSION_ID"], lease.session_id),
        "workspace binding": (environ["CMUX_WORKSPACE_ID"], lease.workspace),
        "surface binding": (environ["CMUX_SURFACE_ID"], lease.surface),
    }
    for label, (actual, expected) in comparisons.items():
        if actual != expected:
            raise LeaseError(f"{label} mismatch: got {actual!r}, expected {expected!r}")
    return lease


def record_worker_claim(
    store: Store,
    *,
    node: str,
    event_type: str,
    data: Mapping[str, Any] | None,
    environ: Mapping[str, str],
) -> Event:
    lease = runtime_lease(store, environ=environ)
    if node != lease.node:
        raise LeaseError(
            f"claim node {node!r} does not match leased node {lease.node!r}"
        )
    subject_revision = _git(lease.checkout_path, "rev-parse", "HEAD").lower()
    payload = dict(data or {})
    claimed_stage = payload.pop("stage", lease.stage)
    if claimed_stage != lease.stage:
        raise LeaseError(
            f"claim stage {claimed_stage!r} does not match leased stage {lease.stage!r}"
        )
    if event_type == "work_done" and lease.stage == "impl":
        validate_implementation_guard_packet(
            lease,
            subject_revision=subject_revision,
            packet=payload.get("variant_guard"),
        )
    protected = {
        "lease_id": lease.lease_id,
        "actor": lease.actor,
        "lane": lease.lane,
        "session_id": lease.session_id,
        "launch_id": lease.launch_id,
        "project": lease.project,
        "attempt": lease.attempt,
        "epoch": lease.epoch,
        "subject_revision": subject_revision,
        "checkout_path": str(lease.checkout_path),
        "stage": lease.stage,
    }
    collisions = sorted(set(payload) & set(protected))
    if collisions:
        raise LeaseError(f"claim cannot override lease-bound fields: {collisions}")
    payload.update(protected)
    return store.append(
        node=node,
        event_type=event_type,
        author=lease.actor,
        authority=Authority.CLAIM,
        emitter_verb="orch claim worker" if event_type == "work_done" else None,
        data=payload,
    )


def validate_implementation_guard_packet(
    lease: ExecutionLease,
    *,
    subject_revision: str,
    packet: Any,
) -> dict[str, Any] | None:
    """Validate explicit class-guard evidence against exact committed bytes."""
    changed = subject_revision.lower() != lease.base_revision.lower()
    if packet is None:
        if changed:
            raise LeaseError(
                "changed implementation requires an exact-commit variant_guard packet"
            )
        return None
    if not isinstance(packet, dict):
        raise LeaseError("variant_guard must be a JSON object")
    guards = packet.get("guards")
    if not isinstance(guards, list) or not guards:
        raise LeaseError("variant_guard must name at least one defect-class guard")
    try:
        guard_ids = tuple(item["id"] for item in guards)
    except (KeyError, TypeError) as exc:
        raise LeaseError("variant_guard contains an invalid guard list") from exc
    if not all(isinstance(item, str) and item for item in guard_ids):
        raise LeaseError("variant_guard guard ids must be non-empty strings")
    from orch.variant_rules import VariantRuleError, committed_guard_packet

    try:
        expected = committed_guard_packet(
            lease.checkout_path, guard_ids, revision=subject_revision
        )
    except VariantRuleError as exc:
        raise LeaseError(f"variant_guard is invalid: {exc}") from exc
    if packet != expected:
        raise LeaseError(
            "variant_guard does not match the exact committed guard packet"
        )
    return expected


def validate_independent_review(
    store: Store,
    *,
    reviewer_lease_id: str,
    implementation_lease_id: str,
    subject_revision: str,
    review_stage: str,
) -> tuple[ExecutionLease, ExecutionLease]:
    reviewer = lease_by_id(store, reviewer_lease_id)
    implementation = lease_by_id(store, implementation_lease_id)
    if review_stage not in REVIEW_DISPATCH_STAGES:
        raise LeaseError(f"{review_stage!r} is not a review-class stage")
    if reviewer.stage != review_stage or implementation.stage != "impl":
        raise LeaseError(
            f"independent {review_stage} requires matching review and impl leases"
        )
    if (
        reviewer.node != implementation.node
        or reviewer.project != implementation.project
    ):
        raise LeaseError("review and implementation leases bind different subjects")
    if reviewer.epoch != implementation.epoch:
        raise LeaseError(
            "review and implementation leases bind different lifecycle epochs"
        )
    if reviewer.reviewed_lease_id != implementation.lease_id:
        raise LeaseError("review lease is not pinned to the implementation lease")
    if (
        reviewer.lane == implementation.lane
        or reviewer.session_id == implementation.session_id
        or reviewer.launch_id == implementation.launch_id
        or reviewer.actor == implementation.actor
    ):
        raise LeaseError("reviewer is not independent from the implementation actor")
    completion, _lease = verified_stage_completion(
        store, lease_id=implementation.lease_id, stage="impl"
    )
    expected = (completion.data or {})["subject_revision"]
    if subject_revision.lower() != expected.lower():
        raise LeaseError(
            f"review subject revision {subject_revision!r} does not match"
            f" implementation revision {expected!r}"
        )
    if reviewer.base_revision.lower() != subject_revision.lower():
        raise LeaseError("review checkout is not pinned to the subject revision")
    record = DetachedWorktreeRecord(
        lease_id=reviewer.lease_id,
        node=reviewer.node,
        repository_root=reviewer.repository_root,
        operator_root=reviewer.checkout_path.parent,
        subject_revision=subject_revision.lower(),
        path=reviewer.checkout_path,
        device=reviewer.checkout_device,
        inode=reviewer.checkout_inode,
    )
    try:
        validate_detached_worktree(record)
    except WorktreeError as exc:
        raise LeaseError(f"review checkout validation failed: {exc}") from exc
    if review_stage == "variant-analysis":
        from orch.serena_mcp_proxy import (
            ProxyError,
            lease_nonce,
            lease_receipt_path,
            validate_live_receipt,
        )

        receipt_path = lease_receipt_path(store.root, reviewer.lease_id)
        try:
            raw = json.loads(receipt_path.read_text(encoding="utf-8"))
            generation = raw["registration_generation"]
            expected = {
                "ORCH_LEASE_ID": reviewer.lease_id,
                "ORCH_SERENA_NONCE": lease_nonce(reviewer.lease_id, reviewer.launch_id),
                "ORCH_SUBJECT_REVISION": subject_revision.lower(),
                "ORCH_ANALYSIS_ROOT": str(reviewer.checkout_path),
                "ORCH_SERENA_REGISTRATION_GENERATION": str(generation),
                "ORCH_SERENA_RECEIPT": str(receipt_path),
            }
            validate_live_receipt(receipt_path, expected)
        except (OSError, KeyError, json.JSONDecodeError, ProxyError) as exc:
            raise LeaseError(f"variant Serena live receipt is invalid: {exc}") from exc
    return reviewer, implementation
