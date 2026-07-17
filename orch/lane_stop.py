"""Lane-stop evidence gate: may this dispatched lane stop yet?

The pure, env-free core of the lane Stop hook. Given a store and a lane
token, decide whether the lane may stop, and if not, name exactly which of
its open dispatches recorded no evidence this epoch.

Fail-closed, direction-aware (RULE 1): every uncertainty routes to the SAFE
side. No open dispatch -> inert (a normal session, or a released lane, is
never trapped). A pre-change dispatch with no recorded stage -> skipped (we
cannot enforce what we cannot determine). A block fires only when we are
certain: a real open dispatch whose dispatch stage recorded neither a
stage-completion nor an explicit non-completion in the current epoch.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from orch.capture import NON_COMPLETION_OUTCOMES, open_dispatches_for_lane
from orch.lifecycle import current_epoch_events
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
        "you dispatched work that recorded no evidence in this epoch:"
        f" {parts}. Before stopping, for each node either record the stage's"
        " evidence -- 'orch stage complete <node> <stage> --store"
        " \"$ORCH_STORE\"' -- or an explicit non-completion -- 'orch"
        " lane-outcome <node> --outcome blocked|transferred|cancelled"
        " --reason ... --store \"$ORCH_STORE\"'. Then stop."
    )


def lane_stop_evidence(store: Store, *, lane: str) -> LaneStopEvidence:
    """Whether ``lane`` may stop, per its open dispatches' recorded evidence.

    - inert: the lane holds no open dispatch (not a real dispatched lane, or
      every dispatch is closed/released). The stop is allowed by the caller.
    - allow: every open dispatch either recorded stage-completion for its
      dispatch stage or an explicit non-completion this epoch, or is a
      pre-change dispatch with no recorded stage (fail-safe).
    - block: at least one open dispatch recorded neither. ``missing`` names
      each offending (node, stage); ``reason`` renders what to record.
    """
    open_dispatches = open_dispatches_for_lane(store, lane)
    if not open_dispatches:
        return LaneStopEvidence(verdict="inert")

    missing: list[MissingEvidence] = []
    for dispatch in open_dispatches:
        if dispatch.stage is None:
            continue  # pre-change dispatch: cannot enforce an unknown stage
        events = current_epoch_events(store.project_node(dispatch.node).events)
        if _has_stage_completion(events, dispatch.stage):
            continue
        if _has_non_completion(events):
            continue
        missing.append(MissingEvidence(node=dispatch.node, stage=dispatch.stage))

    if not missing:
        return LaneStopEvidence(verdict="allow")
    frozen = tuple(missing)
    return LaneStopEvidence(
        verdict="block", missing=frozen, reason=_render_missing(frozen)
    )
