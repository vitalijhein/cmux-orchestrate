"""orch solve: record the master's completion judgment, evidence-gated.

`solved` is the master's judgment that a unit is complete (not a git
merge). This gate is fail-closed: solved is recorded only when a PASSING
variant-analysis verdict, final review verdict, AND a green gate result are
already on the node's log. The
master's confirmation is the act of invoking solve; the evidence floor is
enforced here so an empty or failing review can never auto-solve (RULE 1).
"""

from __future__ import annotations

from dataclasses import dataclass
import shlex
from typing import Iterable

from orch.evidence import EvidenceStatus, passing_variant_report_event
from orch.graph import record_transition
from orch.lifecycle import NodeState, current_epoch_events, project_lifecycle
from orch.schema import Authority, Event, OrchError
from orch.producers import (
    has_trusted_producer,
    latest_trusted_stage_lease_id,
    trusted_completion_lease,
)
from orch.store import Store
from orch.stage_vocab import (
    REVIEW_PIPELINE_STAGES,
    REVIEW_STAGE,
    VARIANT_ANALYSIS_STAGE,
)

# Passing review verdicts. A missing verdict, or any value outside this set
# (a rejection, an unknown string), fails the gate: fail-closed by design.
PASSING_VERDICTS = frozenset(
    {"approve", "accept", "pass", "green", "lgtm", "upheld"}
)

# The stages the solve gate reads. Both review-class verdicts and the green gate
# are exact-stage and exact-implementation-tip bound, so one cannot substitute
# for another.
GATE_STAGE = "gate"


class SolveError(OrchError):
    pass


@dataclass(frozen=True)
class AdvanceResult:
    advanced: tuple[NodeState, ...]
    next_command: str
    reason: str
    done: bool = False


def _implementation_event(store: Store, events: Iterable[Event]) -> Event | None:
    from orch.leases import LeaseError, verified_stage_completion

    events = tuple(events)
    epoch = project_lifecycle(events).epoch
    node = events[0].node if events else ""
    latest_lease_id = latest_trusted_stage_lease_id(
        events, node=node, stage="impl", epoch=epoch
    )
    if latest_lease_id is None:
        return None
    try:
        completion, _lease = verified_stage_completion(
            store, lease_id=latest_lease_id, stage="impl"
        )
    except LeaseError:
        return None
    return completion


def _has_implementation(store: Store, events: Iterable[Event]) -> bool:
    return _implementation_event(store, tuple(events)) is not None


def _implementation_next(store: Store, node: str, events: tuple[Event, ...]) -> str:
    epoch = project_lifecycle(events).epoch
    latest_lease_id = latest_trusted_stage_lease_id(
        events, node=node, stage="impl", epoch=epoch
    )
    for event in reversed(current_epoch_events(events)):
        if (
            event.type == "work_done"
            and (event.data or {}).get("lease_id") == latest_lease_id
            and trusted_completion_lease(
                store, event, stage="impl", epoch=epoch
            )
            is not None
        ):
            return shlex.join(
                ["orch", "stage", "complete", node, "impl", "--store", str(store.root)]
            )
    return f"orch claim {node} --type work_done --data '{{\"stage\":\"impl\"}}'"


def _review_lease_id(
    store: Store,
    events: tuple[Event, ...],
    implementation: Event,
    *,
    stage: str,
) -> str | None:
    from orch.leases import LeaseError, validate_independent_review

    implementation_data = implementation.data or {}
    for event in reversed(events):
        data = event.data or {}
        if (
            event.type != "execution_lease"
            or not has_trusted_producer(event)
            or data.get("stage") != stage
            or data.get("reviewed_lease_id") != implementation_data.get("lease_id")
            or data.get("base_revision")
            != implementation_data.get("subject_revision")
        ):
            continue
        try:
            validate_independent_review(
                store,
                reviewer_lease_id=data["lease_id"],
                implementation_lease_id=implementation_data["lease_id"],
                subject_revision=implementation_data["subject_revision"],
                review_stage=stage,
            )
        except (KeyError, LeaseError):
            continue
        return data["lease_id"]
    return None


def _review_dispatch_command(
    store: Store, node: str, implementation: Event, *, stage: str
) -> str:
    data = implementation.data or {}
    lane = "<independent-review-lane>"
    return shlex.join(
        [
            "cmux-fleet",
            "send",
            "--lanes",
            lane,
            "--node",
            f"{lane}={node}",
            "--stage",
            stage,
            "--base-revision",
            data["subject_revision"],
            "--reviewed-lease",
            data["lease_id"],
            "--orch-store",
            str(store.root),
        ]
    )


def _evidence_next(
    store: Store, node: str, reason: str, events: tuple[Event, ...]
) -> str:
    if "gate" in reason:
        return shlex.join(
            ["orch", "gate", node, "gate", "--store", str(store.root)]
        )
    if "verdict" in reason:
        stage = next(
            (
                candidate
                for candidate in REVIEW_PIPELINE_STAGES
                if reason.startswith(f"{candidate} verdict")
                or f"{candidate!r} verdict" in reason
            ),
            REVIEW_STAGE,
        )
        implementation = _implementation_event(store, events)
        if implementation is None:
            return shlex.join(
                ["orch", "accept-and-solve", node, "--store", str(store.root)]
            )
        reviewer_lease = _review_lease_id(
            store, events, implementation, stage=stage
        )
        if reviewer_lease is None:
            return _review_dispatch_command(
                store, node, implementation, stage=stage
            )
        data = implementation.data or {}
        if stage == VARIANT_ANALYSIS_STAGE:
            from orch.leases import lease_by_id

            reviewer = lease_by_id(store, reviewer_lease)
            return shlex.join(
                [
                    "orch", "variant-analysis", "prepare",
                    "--node", node,
                    "--reviewer-lease", reviewer.lease_id,
                    "--implementation-lease", data["lease_id"],
                    "--root", str(reviewer.checkout_path),
                    "--subject-revision", data["subject_revision"],
                    "--launch-id", reviewer.launch_id,
                    "--epoch", str(reviewer.epoch),
                    "--registration-generation", "<generation>",
                    "--store", str(store.root),
                ]
            )
        return shlex.join(
            [
                "orch",
                "verdict",
                node,
                "--stage",
                stage,
                "--verdict",
                "approve",
                "--reason",
                f"<independent {stage} review>",
                "--reviewer-lease",
                reviewer_lease,
                "--implementation-lease",
                data["lease_id"],
                "--subject-revision",
                data["subject_revision"],
                "--store",
                str(store.root),
            ]
        )
    return shlex.join(["orch", "solve", node, "--store", str(store.root)])


def next_admissible_action(
    events: Iterable[Event], *, node: str, store: Store
) -> AdvanceResult:
    events = tuple(events)
    state = project_lifecycle(events).state
    if state == NodeState.SOLVED:
        return AdvanceResult((), "", "already solved", done=True)
    if state == NodeState.DISPATCHABLE:
        if not _has_implementation(store, events):
            return AdvanceResult(
                (),
                _implementation_next(store, node, events),
                "implementation completion is missing",
            )
        return AdvanceResult((), f"orch accept-and-solve {node}", "advance to in-stage")
    if state == NodeState.IN_STAGE:
        if not _has_implementation(store, events):
            return AdvanceResult(
                (),
                _implementation_next(store, node, events),
                "implementation completion is missing",
            )
        return AdvanceResult(
            (), f"orch accept-and-solve {node}", "advance to in-acceptance"
        )
    if state in {NodeState.IN_ACCEPTANCE, NodeState.HELD}:
        ok, reason = solve_evidence(events, store=store)
        return AdvanceResult(
            (),
            f"orch accept-and-solve {node}"
            if ok
            else _evidence_next(store, node, reason, events),
            reason,
        )
    return AdvanceResult(
        (),
        f"orch state {node} --to dispatchable --reason '<reason>'",
        f"state {state} is not on the accept/solve path",
    )


def accept_and_solve(store: Store, node: str) -> AdvanceResult:
    """Atomically take every currently legal evidence-backed next step."""
    advanced: list[NodeState] = []
    with store._lock():
        while True:
            events = store.project_node(node).events
            state = project_lifecycle(events).state
            if state == NodeState.SOLVED:
                return AdvanceResult(
                    tuple(advanced), "", "already solved", done=True
                )
            if state == NodeState.DISPATCHABLE and _has_implementation(store, events):
                record_transition(
                    store,
                    node,
                    to=NodeState.IN_STAGE,
                    reason="accept-and-solve: implementation recorded",
                    emitter_verb="orch accept-and-solve",
                )
                advanced.append(NodeState.IN_STAGE)
                continue
            if state == NodeState.IN_STAGE and _has_implementation(store, events):
                record_transition(
                    store,
                    node,
                    to=NodeState.IN_ACCEPTANCE,
                    reason="accept-and-solve: implementation accepted for review",
                    emitter_verb="orch accept-and-solve",
                )
                advanced.append(NodeState.IN_ACCEPTANCE)
                continue
            if state in {NodeState.IN_ACCEPTANCE, NodeState.HELD}:
                ok, reason = solve_evidence(events, store=store)
                if ok:
                    solve(
                        store,
                        node,
                        reason="accept-and-solve: independent evidence gate green",
                    )
                    advanced.append(NodeState.SOLVED)
                    continue
                return AdvanceResult(
                    tuple(advanced), _evidence_next(store, node, reason, events), reason
                )
            pending = next_admissible_action(events, node=node, store=store)
            return AdvanceResult(
                tuple(advanced), pending.next_command, pending.reason, pending.done
            )


def solve_evidence(
    events: Iterable[Event], *, store: Store | None = None
) -> tuple[bool, str]:
    """(ok, reason): the fail-closed evidence gate for solve.

    Requires passing VERIFIED variant-analysis and final-review verdicts plus a
    latest green (satisfied) gate result. Anything missing or not-green blocks.
    Evidence is scoped to the CURRENT epoch and exact implementation tip: after
    a reopen, stale pre-reopen evidence cannot certify reworked work (RULE 1).
    """
    events = tuple(events)
    verdicts: dict[str, object] = {}
    gate: object | None = None
    epoch_events = current_epoch_events(events)
    implementation: dict | None = None
    if store is not None:
        implementation_event = _implementation_event(store, tuple(events))
        if implementation_event is None:
            return False, "no trusted lease-bound 'impl' completion this epoch"
        implementation = implementation_event.data
    passing_variant = (
        passing_variant_report_event(store, epoch_events, implementation=implementation)
        if store is not None and implementation is not None
        else None
    )
    for event in epoch_events:
        data = event.data or {}
        if (
            event.type == "verdict"
            and event.authority is Authority.VERIFIED
            and has_trusted_producer(event)
            and data.get("stage") in {VARIANT_ANALYSIS_STAGE, REVIEW_STAGE}
            and (
                implementation is None
                or (
                    data.get("implementation_lease_id")
                    == implementation.get("lease_id")
                    and data.get("subject_revision")
                    == implementation.get("subject_revision")
                    and data.get("epoch") == implementation.get("epoch")
                    and data.get("lane") != implementation.get("lane")
                    and data.get("session_id") != implementation.get("session_id")
                    and data.get("actor") != implementation.get("actor")
                )
            )
        ):
            if (
                data.get("stage") == VARIANT_ANALYSIS_STAGE
                and implementation is not None
                and passing_variant is None
            ):
                continue
            verdicts[data["stage"]] = data.get("verdict")
        elif (
            event.type == "gate_result"
            and event.authority is Authority.VERIFIED
            and has_trusted_producer(event)
            and data.get("stage") == GATE_STAGE
            and (
                implementation is None
                or (
                    data.get("implementation_lease_id")
                    == implementation.get("lease_id")
                    and data.get("subject_revision")
                    == implementation.get("subject_revision")
                    and data.get("epoch") == implementation.get("epoch")
                )
            )
        ):
            gate = data.get("outcome")

    for stage in REVIEW_PIPELINE_STAGES:
        verdict = verdicts.get(stage)
        if verdict is None:
            return (
                False,
                f"no verified {stage!r} verdict this epoch (run `orch verdict`)",
            )
        if str(verdict).lower() not in PASSING_VERDICTS:
            return False, f"{stage} verdict {verdict!r} is not a passing verdict"
    if gate is None:
        return False, f"no {GATE_STAGE!r} result this epoch (run `orch gate`)"
    if gate != EvidenceStatus.SATISFIED.value:
        return False, f"gate result is {gate!r}, not green (satisfied)"
    return (
        True,
        "passing variant-analysis and review verdicts plus green gate recorded"
        " this epoch",
    )


def solve(
    store: Store,
    node: str,
    *,
    reason: str = "master judged complete",
    author: str = "orchestrator",
    tip: str | None = None,
) -> None:
    """Record SOLVED, but only past the evidence gate.

    The lifecycle transition (in-acceptance -> solved) is validated by
    record_transition, so an illegal source state is refused there. An
    optional ``tip`` seeds the node's work-head SHA (as an integration
    event with on_main=False), so the reconciling sweep can later observe
    when that tip lands on main. Without a tip the node stays not-on-main
    (fail-closed) until a merge is otherwise recorded.
    """
    events = store.project_node(node).events
    ok, why = solve_evidence(events, store=store)
    if not ok:
        raise SolveError(f"cannot solve {node!r}: {why}")
    if tip is not None:
        from orch.evidence import MergeEvidenceError, validate_tip_sha

        try:
            tip = validate_tip_sha(tip)
        except MergeEvidenceError as exc:
            raise SolveError(f"invalid --tip for {node!r}: {exc}") from exc
    record_transition(
        store,
        node,
        to=NodeState.SOLVED,
        reason=reason,
        author=author,
        emitter_verb="orch solve",
    )
    if tip is not None:
        from orch.integration import record_integration

        record_integration(store, node, on_main=False, sha=tip, author=author)


def auto_solve_ready(store: Store) -> list[str]:
    """Auto-record solve for every in-acceptance node whose gate is green.

    This is the master's automatic completion: no manual step. Run on the
    orchestrator's wake cadence (the reconciling sweep). A node without a
    green evidence gate is left untouched (fail-closed), so only genuinely
    reviewed-and-passing work auto-solves. Returns the solved node ids.
    """
    solved: list[str] = []
    for node in sorted(store.registered_nodes()):
        events = store.project_node(node).events
        if project_lifecycle(events).state != NodeState.IN_ACCEPTANCE:
            continue
        ok, _why = solve_evidence(events, store=store)
        if ok:
            solve(store, node, reason="auto-solved: evidence gate green")
            solved.append(node)
    return solved
