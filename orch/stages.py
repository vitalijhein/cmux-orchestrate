"""Stage templates as data files; stage completion gated on evidence.

``stage complete`` is serialized through the store lock (P16): evidence
evaluation, idempotency check, and the completion append are one
serialized operation, keyed on ``(node, stage, epoch)``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from orch.evidence import (
    KNOWN_PREDICATE_TYPES,
    EvidenceStatus,
    JobReader,
    effective_stage_status,
)
from orch.dispatch_policy import PolicyViolation, validate_completion_evidence
from orch.lifecycle import project_lifecycle
from orch.producers import (
    has_trusted_producer,
    latest_trusted_stage_lease_id,
    trusted_completion_lease,
)
from orch.schema import Authority, Event, OrchError
from orch.stage_vocab import REVIEW_DISPATCH_STAGES
from orch.store import Store

TEMPLATES_DIR = Path(__file__).parent / "templates"

DEFAULT_TEMPLATES = ("tier1-impl", "tier2-impl", "measurement", "docs", "gate-only")


class TemplateError(OrchError):
    pass


class StageEvidenceError(OrchError):
    pass


class StageSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    predicate: dict[str, Any]

    @field_validator("predicate")
    @classmethod
    def _predicate_type_is_known(cls, value: dict[str, Any]) -> dict[str, Any]:
        if "type" not in value:
            raise ValueError("predicate needs a 'type'")
        if value["type"] not in KNOWN_PREDICATE_TYPES:
            raise ValueError(
                f"unknown predicate type {value['type']!r};"
                f" known: {sorted(KNOWN_PREDICATE_TYPES)}"
            )
        return value


class Template(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    stages: tuple[StageSpec, ...]

    def stage(self, name: str) -> StageSpec:
        for spec in self.stages:
            if spec.name == name:
                return spec
        raise TemplateError(
            f"unknown stage {name!r} in template {self.name!r};"
            f" stages: {[s.name for s in self.stages]}"
        )


def load_template(name: str) -> Template:
    path = TEMPLATES_DIR / f"{name}.json"
    if not path.is_file():
        raise TemplateError(
            f"unknown template {name!r}; known: {sorted(DEFAULT_TEMPLATES)}"
        )
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise TemplateError(f"template {name!r} is not valid JSON: {exc}") from exc
    try:
        return Template.model_validate(doc)
    except ValidationError as exc:
        raise TemplateError(f"template {name!r} is invalid: {exc}") from exc


def assign_template(
    store: Store,
    node: str,
    template_name: str,
    *,
    overrides: dict[str, dict[str, Any]] | None = None,
    author: str = "orchestrator",
) -> Event:
    template = load_template(template_name)
    if overrides:
        for stage_name in overrides:
            template.stage(stage_name)  # refuse overrides for unknown stages
    data: dict[str, Any] = {"template": template_name}
    if overrides:
        data["overrides"] = overrides
    return store.append(
        node=node,
        event_type="template_assigned",
        author=author,
        authority=Authority.CLAIM,
        data=data,
    )


def _latest_assignment(events: tuple[Event, ...]) -> dict[str, Any] | None:
    for event in reversed(events):
        if event.type == "template_assigned":
            data = event.data
            if data is None or "template" not in data:
                raise TemplateError(
                    "template_assigned event without a template name (corrupt writer?)"
                )
            return data
    return None


def _resolved_spec(assignment: dict[str, Any], stage: str) -> dict[str, Any]:
    template = load_template(assignment["template"])
    spec = dict(template.stage(stage).predicate)
    overrides = assignment.get("overrides")
    if overrides and stage in overrides:
        spec.update(overrides[stage])
    return spec


def gate_record(
    store: Store,
    node: str,
    stage: str,
    *,
    reader: JobReader | None,
    author: str = "orchestrator",
) -> Event:
    """Evaluate the stage predicate now and record a verified gate_result.

    This is the `orch gate` verifying verb (P16): the outcome — pass or
    fail — is recorded loudly with the evidence reason.
    """
    with store._lock():
        proj = store.project_node(node)
        assignment = _latest_assignment(proj.events)
        if assignment is None:
            raise TemplateError(
                f"node {node!r} has no template assigned (run `orch template assign`)"
            )
        spec = _resolved_spec(assignment, stage)
        result = effective_stage_status(
            spec, proj.events, node=node, stage=stage, reader=reader
        )
        binding: dict[str, object] = {}
        epoch = project_lifecycle(proj.events).epoch
        latest_impl_lease_id = latest_trusted_stage_lease_id(
            proj.events, node=node, stage="impl", epoch=epoch
        )
        if latest_impl_lease_id is not None:
            from orch.leases import LeaseError, verified_stage_completion

            try:
                event, _lease = verified_stage_completion(
                    store, lease_id=latest_impl_lease_id, stage="impl"
                )
            except LeaseError:
                pass
            else:
                data = event.data or {}
                binding = {
                    "implementation_lease_id": data["lease_id"],
                    "subject_revision": data["subject_revision"],
                    "epoch": data.get("epoch"),
                }
        return store.append(
            node=node,
            event_type="gate_result",
            author=author,
            authority=Authority.VERIFIED,
            emitter_verb="orch gate",
            data={
                "stage": stage,
                "outcome": result.status.value,
                "reason": result.reason,
                "predicate": result.predicate,
                **binding,
            },
        )


def stage_complete(
    store: Store,
    node: str,
    stage: str,
    *,
    reader: JobReader | None = None,
    author: str = "orchestrator",
) -> Event | None:
    """Complete a stage iff its evidence predicate allows it.

    Returns the completion event, or None when the stage is already
    complete in the current lifecycle epoch (idempotent). Raises
    StageEvidenceError when the evidence does not support completion.
    """
    with store._lock():
        proj = store.project_node(node)
        assignment = _latest_assignment(proj.events)
        if assignment is None:
            raise TemplateError(
                f"node {node!r} has no template assigned (run `orch template assign`)"
            )
        spec = _resolved_spec(assignment, stage)
        epoch = project_lifecycle(proj.events).epoch
        trusted_stage_leases = [
            event
            for event in proj.events
            if event.type == "execution_lease"
            and has_trusted_producer(event)
            and (event.data or {}).get("node") == node
            and (event.data or {}).get("stage") == stage
            and (event.data or {}).get("epoch") == epoch
        ]
        latest_stage_lease_id = latest_trusted_stage_lease_id(
            proj.events, node=node, stage=stage, epoch=epoch
        )
        for event in proj.events:
            if (
                event.type == "stage_completed"
                and has_trusted_producer(event)
                and event.data is not None
                and event.data.get("stage") == stage
                and event.data.get("epoch") == epoch
                and (
                    not trusted_stage_leases
                    or (
                        (event.data or {}).get("lease_id")
                        == latest_stage_lease_id
                        and trusted_completion_lease(
                            store, event, stage=stage, epoch=epoch
                        )
                        is not None
                    )
                )
            ):
                return None  # already completed in this epoch

        result = effective_stage_status(
            spec, proj.events, node=node, stage=stage, reader=reader
        )
        if result.status not in (
            EvidenceStatus.SATISFIED,
            EvidenceStatus.UNMET_BUT_WAIVED,
        ):
            raise StageEvidenceError(
                f"stage {stage!r} of {node!r} cannot complete:"
                f" [{result.predicate}] {result.reason}"
            )
        completion_source: Event | None = None
        completion_lease = None
        for event in reversed(proj.events):
            lease = trusted_completion_lease(
                store, event, stage=stage, epoch=epoch
            )
            if lease is not None:
                completion_source = event
                completion_lease = lease
                break

        if completion_source is None and stage in REVIEW_DISPATCH_STAGES:
            from orch.leases import LeaseError, lease_by_id

            for event in reversed(proj.events):
                data = event.data or {}
                if (
                    event.type != "verdict"
                    or not has_trusted_producer(event)
                    or data.get("stage") != stage
                    or data.get("epoch") != epoch
                    or not data.get("reviewer_lease_id")
                ):
                    continue
                try:
                    lease = lease_by_id(store, data["reviewer_lease_id"])
                except LeaseError:
                    continue
                if (
                    lease.stage == stage
                    and lease.epoch == epoch
                    and lease.node == node
                    and data.get("actor") == lease.actor
                    and data.get("lane") == lease.lane
                    and data.get("session_id") == lease.session_id
                    and data.get("launch_id") == lease.launch_id
                    and data.get("project") == lease.project
                    and data.get("attempt") == lease.attempt
                ):
                    completion_source = event
                    completion_lease = lease
                    break

        requires_worker_completion = (
            spec.get("type") == "claim_present"
            and spec.get("event_type") == "work_done"
        )
        if requires_worker_completion and completion_source is None:
            raise StageEvidenceError(
                f"stage {stage!r} of {node!r} requires trusted lease-bound"
                " work_done evidence for the exact stage and epoch"
            )
        if trusted_stage_leases and completion_source is None:
            raise StageEvidenceError(
                f"stage {stage!r} of {node!r} has an execution lease but no"
                " trusted lease-bound completion evidence"
            )
        if (
            trusted_stage_leases
            and completion_lease is not None
            and completion_lease.lease_id != latest_stage_lease_id
        ):
            raise StageEvidenceError(
                f"stage {stage!r} of {node!r} has no trusted completion for its"
                " latest exact-stage execution lease"
            )

        completion_binding: dict[str, object] = {}
        if completion_source is not None and completion_lease is not None:
            data = completion_source.data or {}
            lease = completion_lease
            subject = data["subject_revision"]
            policy_evidence = None
            variant_guard = None
            if completion_source.type == "work_done":
                from orch.leases import LeaseError
                from orch.leases import _git as lease_git
                from orch.leases import validate_implementation_guard_packet

                try:
                    if (
                        lease_git(lease.checkout_path, "rev-parse", "HEAD").lower()
                        != subject
                    ):
                        raise StageEvidenceError(
                            "leased checkout changed after its completion claim;"
                            " record a fresh immutable revision"
                        )
                    raw = lease_git(
                        lease.checkout_path,
                        "diff",
                        "--name-only",
                        f"{lease.base_revision}..{subject}",
                    )
                    changed = [
                        lease.checkout_path / item
                        for item in raw.splitlines()
                        if item
                    ]
                    generated = [
                        lease.checkout_path / item
                        for item in data.get("generated_paths", [])
                    ]
                    policy_evidence = validate_completion_evidence(
                        lease.policy,
                        changed_paths=changed,
                        generated_paths=generated,
                        cwd=lease.checkout_path,
                    )
                    if stage == "impl":
                        variant_guard = validate_implementation_guard_packet(
                            lease,
                            subject_revision=subject,
                            packet=data.get("variant_guard"),
                        )
                except (LeaseError, PolicyViolation, KeyError) as exc:
                    raise StageEvidenceError(
                        f"lease-bound completion violates dispatch policy: {exc}"
                    ) from exc
            completion_binding = {
                "lease_id": lease.lease_id,
                "actor": lease.actor,
                "lane": lease.lane,
                "session_id": lease.session_id,
                "launch_id": lease.launch_id,
                "project": lease.project,
                "attempt": lease.attempt,
                "subject_revision": subject,
            }
            if policy_evidence is not None:
                completion_binding.update(
                    {
                        "counted_source_paths": [
                            str(path.relative_to(lease.checkout_path))
                            for path in policy_evidence.counted_source_paths
                        ],
                        "excluded_generated_paths": [
                            str(path.relative_to(lease.checkout_path))
                            for path in policy_evidence.excluded_generated_paths
                        ],
                    }
                )
            if (
                completion_source.type == "work_done"
                and stage == "impl"
                and variant_guard is not None
            ):
                completion_binding["variant_guard"] = variant_guard
        return store.append(
            node=node,
            event_type="stage_completed",
            author=author,
            authority=Authority.VERIFIED,
            emitter_verb="orch stage complete",
            data={
                "stage": stage,
                "epoch": epoch,
                "evidence_status": result.status.value,
                "reason": result.reason,
                **completion_binding,
            },
        )
