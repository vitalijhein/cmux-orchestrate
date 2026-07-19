"""Lane-stop evidence gate: may this dispatched lane stop yet?

The pure, env-free core of the lane Stop hook. Given a store and a lane
token, decide whether the lane may stop, and if not, name exactly which of
its open dispatches recorded no evidence for the current attempt.

Fail-closed, direction-aware (RULE 1): every uncertainty routes to the SAFE
side. No open dispatch -> inert (a normal session, or a released lane, is
never trapped). A pre-change dispatch with no recorded stage -> skipped (we
cannot enforce what we cannot determine) and surfaced via ``stageless`` so
the caller can warn loudly rather than fall silently inert. A block fires
only when we are certain: a real open dispatch whose dispatch stage recorded
neither a stage-completion nor an explicit non-completion SINCE the lane's
latest dispatch of that node.

Evidence is scoped to events after the lane's latest ``dispatch_attempted``
of the node, not merely to the lifecycle epoch. A re-dispatch (attempt bump)
does NOT bump the epoch -- only a lifecycle reopen does -- so epoch scoping
alone would let a prior attempt's evidence satisfy a fresh dispatch of the
same node (a same-epoch silent walk-away). Attempt scoping closes that and,
symmetrically, does not trap a lane whose completed dispatch was later
reopened by someone else (its completion still predates any new dispatch).
Mirrors ``frontier._claimed_after_dispatch``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from orch.capture import NON_COMPLETION_OUTCOMES, open_dispatches_for_lane
from orch.producers import has_trusted_producer
from orch.schema import Event
from orch.store import Store


@dataclass(frozen=True)
class MissingEvidence:
    node: str
    stage: str


@dataclass(frozen=True)
class LaneStopEvidence:
    verdict: str  # "allow" | "block" | "inert"
    missing: tuple[MissingEvidence, ...] = ()
    reason: str = ""
    stageless: tuple[str, ...] = ()  # open-dispatch nodes skipped for no stage


def _events_since_latest_lane_dispatch(
    events: tuple[Event, ...], lane: str
) -> tuple[Event, ...]:
    """The node's events after the lane's most recent ``dispatch_attempted``.

    Evidence must be recorded for the CURRENT attempt, not an earlier one.
    open_dispatches_for_lane guarantees the lane has at least one
    dispatch_attempted on this node, so ``latest`` is found; the -1 fallback
    (all events) is unreachable but harmless.
    """
    latest = -1
    for index, event in enumerate(events):
        if (
            event.type == "dispatch_attempted"
            and has_trusted_producer(event)
            and (event.data or {}).get("lane") == lane
        ):
            latest = index
    return events[latest + 1:]


def _has_stage_completion(events: Iterable[Event], stage: str) -> bool:
    return any(
        e.type == "stage_completed" and (e.data or {}).get("stage") == stage
        for e in events
    )


def _has_non_completion(events: Iterable[Event]) -> bool:
    return any(
        e.type == "lane_outcome"
        and (e.data or {}).get("outcome") in NON_COMPLETION_OUTCOMES
        for e in events
    )


def _render_missing(missing: tuple[MissingEvidence, ...]) -> str:
    parts = "; ".join(f"{m.node} (stage {m.stage})" for m in missing)
    return (
        "you dispatched work that recorded no evidence for the current"
        f" attempt: {parts}. Before stopping, for each node either record the"
        " stage's evidence -- 'orch stage complete <node> <stage> --store"
        " \"$ORCH_STORE\"' -- or an explicit non-completion -- 'orch"
        " lane-outcome <node> --outcome blocked|transferred|cancelled"
        " --reason ... --store \"$ORCH_STORE\"'. Then stop."
    )


def lane_stop_evidence(store: Store, *, lane: str) -> LaneStopEvidence:
    """Whether ``lane`` may stop, per its open dispatches' recorded evidence.

    - inert: the lane holds no open dispatch (not a real dispatched lane, or
      every dispatch is closed/released). The stop is allowed by the caller.
    - allow: every open dispatch either recorded stage-completion for its
      dispatch stage or an explicit non-completion since the lane's latest
      dispatch of that node, or is a pre-change dispatch with no recorded
      stage (fail-safe; also reported in ``stageless``).
    - block: at least one open dispatch recorded neither. ``missing`` names
      each offending (node, stage); ``reason`` renders what to record.
    """
    open_dispatches = open_dispatches_for_lane(store, lane)
    if not open_dispatches:
        return LaneStopEvidence(verdict="inert")

    missing: list[MissingEvidence] = []
    stageless: list[str] = []
    for dispatch in open_dispatches:
        if dispatch.stage is None:
            stageless.append(dispatch.node)  # cannot enforce an unknown stage
            continue
        events = _events_since_latest_lane_dispatch(
            store.project_node(dispatch.node).events, lane
        )
        if _has_stage_completion(events, dispatch.stage):
            continue
        if _has_non_completion(events):
            continue
        missing.append(MissingEvidence(node=dispatch.node, stage=dispatch.stage))

    stageless_t = tuple(stageless)
    if not missing:
        return LaneStopEvidence(verdict="allow", stageless=stageless_t)
    frozen = tuple(missing)
    return LaneStopEvidence(
        verdict="block", missing=frozen, reason=_render_missing(frozen),
        stageless=stageless_t,
    )
