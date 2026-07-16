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
from orch.lifecycle import project_lifecycle
from orch.schema import Authority, Event, OrchError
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
        for event in proj.events:
            if (
                event.type == "stage_completed"
                and event.data is not None
                and event.data.get("stage") == stage
                and event.data.get("epoch") == epoch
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
        return store.append(
            node=node,
            event_type="stage_completed",
            author=author,
            authority=Authority.CLAIM,
            data={
                "stage": stage,
                "epoch": epoch,
                "evidence_status": result.status.value,
                "reason": result.reason,
            },
        )
