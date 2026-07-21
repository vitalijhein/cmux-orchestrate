"""Trusted producers for event names that change orchestration truth.

Event labels are not authority.  A small reserved namespace is therefore
bound to both an authority level and the package verb that is allowed to
emit it.  The store enforces this on every write path and consumers verify
the binding again before using a privileged event.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import TYPE_CHECKING

from orch.schema import Authority, Event, VerifiedEmissionError

if TYPE_CHECKING:
    from orch.leases import ExecutionLease
    from orch.store import Store


@dataclass(frozen=True)
class ProducerRule:
    authority: Authority
    emitter_verbs: frozenset[str]
    producer_modules: frozenset[str]


RESERVED_PRODUCERS: dict[str, ProducerRule] = {
    "execution_lease": ProducerRule(
        Authority.VERIFIED,
        frozenset({"orch lease prepare"}),
        frozenset({"orch.leases"}),
    ),
    "dispatch_attempted": ProducerRule(
        Authority.VERIFIED,
        frozenset({"orch capture dispatch"}),
        frozenset({"orch.capture"}),
    ),
    "dispatch_result": ProducerRule(
        Authority.VERIFIED,
        frozenset({"orch capture result", "orch dispatch supersede"}),
        frozenset({"orch.capture"}),
    ),
    "spawned": ProducerRule(
        Authority.VERIFIED,
        frozenset({"orch spawn"}),
        frozenset({"orch.graph"}),
    ),
    "state": ProducerRule(
        Authority.VERIFIED,
        frozenset(
            {
                "orch state",
                "orch solve",
                "orch accept-and-solve",
                "orch reconcile historical-completion",
            }
        ),
        frozenset({"orch.graph", "orch.solve"}),
    ),
    "historical_completion": ProducerRule(
        Authority.VERIFIED,
        frozenset({"orch reconcile historical-completion"}),
        frozenset({"orch.historical_completion"}),
    ),
    "work_done": ProducerRule(
        Authority.CLAIM,
        frozenset({"orch claim worker"}),
        frozenset({"orch.leases"}),
    ),
    "stage_completed": ProducerRule(
        Authority.VERIFIED,
        frozenset({"orch stage complete"}),
        frozenset({"orch.stages"}),
    ),
    "gate_result": ProducerRule(
        Authority.VERIFIED,
        frozenset({"orch gate"}),
        frozenset({"orch.stages"}),
    ),
    "verdict": ProducerRule(
        Authority.VERIFIED,
        frozenset({"orch verdict"}),
        frozenset({"orch.evidence"}),
    ),
    "adjudication": ProducerRule(
        Authority.VERIFIED,
        frozenset({"orch adjudicate"}),
        frozenset({"orch.evidence"}),
    ),
    "integration": ProducerRule(
        Authority.VERIFIED,
        frozenset({"orch integration", "orch integration-detect"}),
        frozenset({"orch.integration"}),
    ),
    "merge": ProducerRule(
        Authority.VERIFIED,
        frozenset({"orch merge-record"}),
        frozenset({"orch.evidence"}),
    ),
    "operator_request": ProducerRule(
        Authority.CLAIM,
        frozenset({"orch operator request"}),
        frozenset({"orch.operator_actions"}),
    ),
    "operator_approval": ProducerRule(
        Authority.VERIFIED,
        frozenset({"orch operator approve"}),
        frozenset({"orch.operator_actions"}),
    ),
    "operator_cancellation": ProducerRule(
        Authority.VERIFIED,
        frozenset({"orch operator cancel"}),
        frozenset({"orch.operator_actions"}),
    ),
    "override": ProducerRule(
        Authority.VERIFIED,
        frozenset({"orch operator approve"}),
        frozenset({"orch.evidence"}),
    ),
}

_HISTORICAL_EMITTER = "orch reconstruct ingest"
_SHA40 = re.compile(r"^[0-9a-f]{40}$")


def validate_reserved_emission(
    event_type: str,
    authority: Authority | str,
    emitter_verb: str | None,
    *,
    producer_module: str | None,
) -> None:
    """Reject a write that impersonates a reserved semantic producer."""
    rule = RESERVED_PRODUCERS.get(event_type)
    if rule is None:
        return
    actual = Authority(authority)
    # Reconstruction may preserve a historical label for audit/export, but
    # consumers never trust this producer as live orchestration authority.
    if (
        actual is Authority.CLAIM
        and emitter_verb == _HISTORICAL_EMITTER
        and producer_module == "orch.reconstruct.ledger"
    ):
        return
    if (
        actual is rule.authority
        and emitter_verb in rule.emitter_verbs
        and producer_module in rule.producer_modules
    ):
        return
    expected = " / ".join(sorted(rule.emitter_verbs))
    raise VerifiedEmissionError(
        f"reserved event type {event_type!r} requires authority="
        f"{rule.authority.value} from verifying verb {expected};"
        f" got authority={actual.value}"
        f" emitter_verb={emitter_verb!r}"
        f" producer_module={producer_module!r}"
    )


def has_trusted_producer(event: Event) -> bool:
    """Whether a privileged event has its exact authority/producer binding.

    Unreserved event types are outside this predicate's policy and return
    True. Historical claims remain readable as events but never become live
    trusted producers. The module attestation is enforced at append time,
    before the exact emitter verb can enter the durable log.
    """
    rule = RESERVED_PRODUCERS.get(event.type)
    if rule is None:
        return True
    return (
        event.authority is rule.authority and event.emitter_verb in rule.emitter_verbs
    )


def latest_trusted_stage_lease_id(
    events: tuple[Event, ...], *, node: str, stage: str, epoch: int
) -> str | None:
    """Return the latest activated or completion-bearing exact-stage lease.

    Preparation is audit history, not worker authority.  A lease only becomes
    completion-current after its exact captured attempt records ``worker_started``
    or after a trusted completion is already bound to it.  This prevents a
    prepared-but-never-bound retry from stranding verified predecessor work.
    """

    completion_ids = {
        data["lease_id"]
        for event in events
        if event.node == node
        and event.type in {"work_done", "stage_completed"}
        and has_trusted_producer(event)
        and (data := event.data or {}).get("stage") == stage
        and data.get("epoch") == epoch
        and isinstance(data.get("lease_id"), str)
    }
    completion_ids.update(
        data["reviewer_lease_id"]
        for event in events
        if event.node == node
        and event.type == "verdict"
        and has_trusted_producer(event)
        and (data := event.data or {}).get("stage") == stage
        and data.get("epoch") == epoch
        and isinstance(data.get("reviewer_lease_id"), str)
    )
    captured: dict[tuple[str, int], str] = {}
    started: set[tuple[str, int]] = set()
    for event in events:
        if event.node != node or not has_trusted_producer(event):
            continue
        data = event.data or {}
        lane = data.get("lane")
        attempt = data.get("attempt")
        if not isinstance(lane, str) or not isinstance(attempt, int):
            continue
        key = (lane, attempt)
        if event.type == "dispatch_attempted" and isinstance(data.get("lease_id"), str):
            captured[key] = data["lease_id"]
        elif (
            event.type == "dispatch_result" and data.get("outcome") == "worker_started"
        ):
            started.add(key)
    activated_ids = {captured[key] for key in started if key in captured}

    for event in reversed(events):
        data = event.data or {}
        if (
            event.type == "execution_lease"
            and has_trusted_producer(event)
            and event.node == node
            and data.get("node") == node
            and data.get("stage") == stage
            and data.get("epoch") == epoch
            and isinstance(data.get("lease_id"), str)
            and data["lease_id"] in completion_ids | activated_ids
        ):
            return data["lease_id"]
    return None


def trusted_completion_lease(
    store: Store,
    event: Event,
    *,
    stage: str,
    epoch: int,
) -> ExecutionLease | None:
    """Return the exact lease only for a trusted, fully bound completion fact."""

    if event.type not in {"work_done", "stage_completed"}:
        return None
    if not has_trusted_producer(event):
        return None
    data = event.data or {}
    lease_id = data.get("lease_id")
    subject_revision = data.get("subject_revision")
    if (
        not isinstance(lease_id, str)
        or not isinstance(subject_revision, str)
        or _SHA40.fullmatch(subject_revision) is None
        or data.get("stage") != stage
        or data.get("epoch") != epoch
    ):
        return None

    from orch.leases import LeaseError, lease_by_id

    trusted_lease_events = [
        candidate
        for candidate in store.project_node(event.node).events
        if candidate.type == "execution_lease"
        and (candidate.data or {}).get("lease_id") == lease_id
        and has_trusted_producer(candidate)
    ]
    if len(trusted_lease_events) != 1:
        return None
    try:
        lease = lease_by_id(store, lease_id)
    except LeaseError:
        return None
    expected = {
        "actor": lease.actor,
        "lane": lease.lane,
        "session_id": lease.session_id,
        "launch_id": lease.launch_id,
        "project": lease.project,
        "attempt": lease.attempt,
        "epoch": lease.epoch,
        "stage": lease.stage,
    }
    if (
        lease.node != event.node
        or lease.stage != stage
        or lease.epoch != epoch
        or any(data.get(field) != value for field, value in expected.items())
    ):
        return None
    return lease
