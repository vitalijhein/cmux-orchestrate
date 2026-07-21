"""Frontier oracle: ranked startable nodes with explanations and snapshots.

Every computation is content-addressed: the snapshot id hashes the graph
state and node lifecycles, and the full frontier is persisted under
``frontier/<snapshot_id>.json`` so a ``dispatched`` event carrying an old
snapshot ref stays evaluable as conformant-at-its-time (G9).

Binding mode defaults to off (shadow, P21); U11 flips it via
``orch authority bind``.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any, Iterable

from orch.config import load_config
from orch.capture import CLOSED_DISPATCH_OUTCOMES
from orch.graph import ORDERING_KINDS, is_binding
from orch.integration import effective_on_main
from orch.lifecycle import (
    DEAD_STATES,
    UNKNOWN_INCOMPLETE,
    LifecycleView,
    NodeState,
    project_lifecycle,
)
from orch.producers import has_trusted_producer
from orch.schema import Authority, Event, OrchError, age_seconds, now_ts
from orch.store import Store, _atomic_write_text

_TIER_RANK = {"tier1-impl": 0, "tier2-impl": 1}
_TIER_RANK_UNKNOWN_TEMPLATE = 2
_TIER_RANK_NO_TEMPLATE = 3


class FrontierSnapshotError(OrchError):
    pass


class AuthorityError(OrchError):
    pass


class CapacityInvariantError(OrchError):
    pass


@dataclass(frozen=True)
class Candidate:
    node: str
    fan_out: int
    critical_path: int
    tier_rank: int
    warmth: float
    in_flight: bool
    why: str


@dataclass(frozen=True)
class Excluded:
    node: str
    reason: str


@dataclass(frozen=True)
class FrontierView:
    snapshot_id: str
    computed_at: str
    binding: bool
    wip: int
    max_lanes: int
    occupied_lanes: int
    stale_lanes: int
    candidates: tuple[Candidate, ...]
    excluded: tuple[Excluded, ...]

    @property
    def free_lanes(self) -> int:
        return max(0, self.max_lanes - self.occupied_lanes)


def liveness_candidates(view: FrontierView) -> tuple[Candidate, ...]:
    """The action set for the Stop hook: startable and NOT already in flight.

    An in-flight node (open dispatch) is being handled; re-injecting it
    would recreate the micro-dispatch loop. It stays visible in
    ``candidates`` marked ``in_flight`` for the human view.
    """
    return tuple(c for c in view.candidates if not c.in_flight)


# _open_dispatch_lanes was folded into _dispatch_state (occupying set);
# _age_seconds moved to orch.schema.age_seconds (shared with capture).


def _dispatch_state(
    events: Iterable[Event], now: str, stale_seconds: int
) -> tuple[frozenset[str], frozenset[str]]:
    """Per-node dispatch capacity state -> (occupying, stale).

    A lane OCCUPIES this node's slot (marks it in-flight) while its latest
    dispatch is open, including diagnostic unknown/idle observations.
    Positive non-delivery, an explicit worker terminal event, and legacy
    terminal outcomes free the slot.
    Staleness is a SURFACING signal only, never a capacity decision: a lane
    with no recorded activity past the bound is reported stale so the Stop
    hook nudges a sweep, but the slot is only ever freed by a real terminal
    outcome (a NOT-WORKING send result or a RELEASED sweep observation),
    never by the clock -- so the wall-clock guess can never double-dispatch
    a lane that is actually alive.
    """
    attempts: dict[str, int] = {}
    latest_outcome: dict[str, str | None] = {}
    activity: dict[str, str] = {}
    for event in events:
        if event.type in {
            "dispatch_attempted",
            "dispatch_result",
        } and not has_trusted_producer(event):
            continue
        data = event.data or {}
        lane = data.get("lane")
        accepted_dispatch_event = False
        if event.type == "dispatch_attempted":
            attempt = data.get("attempt")
            if not isinstance(lane, str) or not isinstance(attempt, int):
                continue
            if attempt > attempts.get(lane, 0):
                attempts[lane] = attempt
                latest_outcome[lane] = None
                accepted_dispatch_event = True
        elif event.type == "dispatch_result":
            attempt = data.get("attempt")
            if (
                isinstance(lane, str)
                and isinstance(attempt, int)
                and attempt == attempts.get(lane, 0)
                and "outcome" in data
            ):
                latest_outcome[lane] = data["outcome"]
                accepted_dispatch_event = True
        touched = lane if isinstance(lane, str) else None
        if (
            touched is None
            and isinstance(event.author, str)
            and event.author.startswith("lane-")
        ):
            touched = event.author[len("lane-") :]
        if touched is not None and (
            event.type not in {"dispatch_attempted", "dispatch_result"}
            or accepted_dispatch_event
        ):
            prev = activity.get(touched)
            if prev is None or event.ts > prev:
                activity[touched] = event.ts
    occupying: set[str] = set()
    stale: set[str] = set()
    for lane, outcome in latest_outcome.items():
        if outcome in CLOSED_DISPATCH_OUTCOMES:
            continue
        occupying.add(lane)
        seen = activity.get(lane)
        if seen and age_seconds(seen, now) > stale_seconds:
            stale.add(lane)
    return frozenset(occupying), frozenset(stale)


def _successors(edges: list[dict[str, Any]]) -> dict[str, list[str]]:
    adjacency: dict[str, list[str]] = {}
    for edge in edges:
        if edge["kind"] in ORDERING_KINDS:
            adjacency.setdefault(edge["src"], []).append(edge["dst"])
    return adjacency


def _transitive_fan_out(node: str, adjacency: dict[str, list[str]]) -> int:
    seen: set[str] = set()
    stack = list(adjacency.get(node, []))
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(adjacency.get(current, []))
    return len(seen)


def _critical_path(
    node: str, adjacency: dict[str, list[str]], memo: dict[str, int]
) -> int:
    if node in memo:
        return memo[node]
    successors = adjacency.get(node, [])
    depth = (
        0
        if not successors
        else 1 + max(_critical_path(s, adjacency, memo) for s in successors)
    )
    memo[node] = depth
    return depth


def _tier_rank(store: Store, node: str) -> int:
    for event in reversed(store.project_node(node).events):
        if event.type == "template_assigned":
            data = event.data or {}
            if "template" not in data:
                return _TIER_RANK_UNKNOWN_TEMPLATE
            return _TIER_RANK.get(data["template"], _TIER_RANK_UNKNOWN_TEMPLATE)
    return _TIER_RANK_NO_TEMPLATE


def compute_frontier(
    store: Store,
    *,
    lane_warmth: dict[str, float] | None = None,
    persist: bool = True,
) -> FrontierView:
    graph = store._read_graph()
    warmth = lane_warmth or {}
    config = load_config(store)
    now = now_ts()
    events_by_node = {node: store.project_node(node).events for node in graph["nodes"]}
    dispatch_state = {
        node: _dispatch_state(events, now, config.lane_stale_seconds)
        for node, events in events_by_node.items()
    }
    views: dict[str, LifecycleView] = {
        node: project_lifecycle(events) for node, events in events_by_node.items()
    }
    on_main = {
        node: effective_on_main(events) for node, events in events_by_node.items()
    }
    adjacency = _successors(graph["edges"])
    open_blockers: dict[str, list[str]] = {}
    for edge in graph["edges"]:
        if edge["kind"] != "hard-blocker":
            continue
        src_view = views.get(edge["src"])
        if src_view is None:
            continue  # dangling edge; surfaced by graph findings
        # Two-part gate: a blocker is satisfied only when the master judged it
        # solved AND its work is observed on main. Unknown integration ->
        # not on main -> stays an open blocker (RULE 1, fail-closed).
        satisfied = src_view.state == NodeState.SOLVED and on_main.get(
            edge["src"], False
        )
        if not satisfied:
            open_blockers.setdefault(edge["dst"], []).append(edge["src"])

    candidates: list[Candidate] = []
    excluded: list[Excluded] = []
    memo: dict[str, int] = {}
    for node, view in sorted(views.items()):
        state = view.state
        if state == UNKNOWN_INCOMPLETE:
            excluded.append(Excluded(node, "unknown/incomplete: no lifecycle events"))
            continue
        if state is NodeState.BACKLOG:
            excluded.append(Excluded(node, "backlog: needs a positive pin"))
            continue
        if state is NodeState.DRAFT:
            excluded.append(Excluded(node, "draft: not yet dispatchable"))
            continue
        if state is NodeState.BLOCKED:
            excluded.append(
                Excluded(node, "state blocked (blocker discovered in-stage)")
            )
            continue
        if state is not NodeState.DISPATCHABLE:
            continue  # running, in acceptance, or retired: not frontier material
        blockers = open_blockers.get(node)
        if blockers:
            named = ", ".join(
                f"hard-blocker {src} -> {node} (src state {views[src].state})"
                for src in sorted(blockers)
            )
            dead = [src for src in sorted(blockers) if views[src].state in DEAD_STATES]
            if dead:
                # A dead blocker never solves; surface loudly for a decision
                # rather than silently unblocking or cascade-cancelling.
                reason = (
                    f"BLOCKED BY DEAD NODE(S) {', '.join(dead)} (terminal, never"
                    f" solves) -- needs a master decision; blocked by {named}"
                )
            else:
                reason = f"blocked by {named}"
            excluded.append(Excluded(node, reason))
            continue
        fan_out = _transitive_fan_out(node, adjacency)
        depth = _critical_path(node, adjacency, memo)
        in_flight = bool(dispatch_state[node][0])  # occupying lanes
        candidates.append(
            Candidate(
                node=node,
                fan_out=fan_out,
                critical_path=depth,
                tier_rank=_tier_rank(store, node),
                warmth=warmth.get(node, 0.0),
                in_flight=in_flight,
                why=(
                    f"unblocks {fan_out} transitive successors"
                    f" (fan-out over known edges only), critical path {depth}"
                    + (" [in flight]" if in_flight else "")
                ),
            )
        )

    candidates.sort(
        key=lambda c: (-c.fan_out, -c.critical_path, c.tier_rank, -c.warmth, c.node)
    )
    # Capacity: a lane holding an occupying dispatch (on any node, frontier
    # or not) is busy and cannot take new work. WIP is what can actually
    # start right now = min(free lanes, queued non-in-flight nodes), so the
    # Stop hook gates on real capacity instead of blocking at the cap.
    occupied: set[str] = set()
    stale: set[str] = set()
    for occ, stale_working in dispatch_state.values():
        occupied |= occ
        stale |= stale_working
    max_lanes = config.max_lanes
    # Keep recovery reads available even for legacy/corrupt over-capacity
    # history or after an operator lowers max_lanes.  New capture writes enforce
    # the ceiling before append; the read model reports the actual occupied
    # count and clamps free/WIP to zero so the operator can still reconcile it.
    free = max(0, max_lanes - len(occupied))
    startable_now = sum(1 for c in candidates if not c.in_flight)
    view = FrontierView(
        snapshot_id=_snapshot_id(graph, views),
        computed_at=now,
        binding=is_binding(store),
        wip=min(free, startable_now),
        max_lanes=max_lanes,
        occupied_lanes=len(occupied),
        stale_lanes=len(stale),
        candidates=tuple(candidates),
        excluded=tuple(sorted(excluded, key=lambda e: e.node)),
    )
    if persist:
        _persist_snapshot(store, view)
    return view


def _snapshot_id(graph: dict[str, Any], views: dict[str, LifecycleView]) -> str:
    content = {
        "nodes": {
            node: {"state": str(view.state), "epoch": view.epoch}
            for node, view in views.items()
        },
        "edges": sorted(graph["edges"], key=lambda e: (e["kind"], e["src"], e["dst"])),
    }
    canonical = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _persist_snapshot(store: Store, view: FrontierView) -> None:
    directory = store.root / "frontier"
    directory.mkdir(exist_ok=True)
    path = directory / f"{view.snapshot_id}.json"
    if path.exists():
        return  # content-addressed: same id means same frontier
    _atomic_write_text(path, json.dumps(asdict(view), sort_keys=True, indent=2) + "\n")


def load_snapshot(store: Store, snapshot_id: str) -> dict[str, Any]:
    path = store.root / "frontier" / f"{snapshot_id}.json"
    if not path.is_file():
        raise FrontierSnapshotError(
            f"frontier snapshot {snapshot_id!r} is not persisted; cannot evaluate"
            " conformance (fail closed)"
        )
    return json.loads(path.read_text(encoding="utf-8"))


def was_conformant(store: Store, snapshot_id: str, node: str) -> bool:
    """Was dispatching ``node`` conformant with the given frontier snapshot?"""
    snapshot = load_snapshot(store, snapshot_id)
    return any(c["node"] == node for c in snapshot["candidates"])


# ---- same-slice pull (self-steering U3) ------------------------------------------


class NextError(OrchError):
    pass


@dataclass(frozen=True)
class NextResult:
    lane: str
    node: str | None
    slice: tuple[str, ...]
    reason: str


def _claimed_after_dispatch(events: tuple[Event, ...], lane: str) -> bool:
    """Has the node seen lane progress since this lane's latest dispatch?

    Any claim-authority event other than the dispatch pair after the
    dispatch means the lane already started (or finished) it; serving it
    again would double-work the node.
    """
    latest_index = -1
    for index, event in enumerate(events):
        if (
            event.type == "dispatch_attempted"
            and has_trusted_producer(event)
            and (event.data or {}).get("lane") == lane
        ):
            latest_index = index
    if latest_index < 0:
        return False
    for event in events[latest_index + 1 :]:
        if event.type in ("dispatch_attempted", "dispatch_result"):
            continue
        if event.authority is Authority.CLAIM:
            return True
    return False


def next_for_lane(store: Store, *, lane: str) -> NextResult:
    """The lane's next startable node across ALL its dispatched slices.

    Pull scope is the union of every slice this lane was dispatched, not
    just its latest dispatch: re-dispatching a lane to a new slice must not
    orphan an unclaimed node from an earlier slice. An open dispatch from
    ANOTHER lane, or a claim this lane already recorded on the node,
    excludes it; the lane's own open dispatch is the assignment. Nodes the
    lane was never dispatched are never returned: cross-plan pull stays
    structurally impossible.
    """
    now = now_ts()
    stale_seconds = load_config(store).lane_stale_seconds
    pool: list[str] = []
    seen: set[str] = set()
    for event in store.project_all().events:  # sorted by (ts, ordinal)
        if event.type != "dispatch_attempted" or not has_trusted_producer(event):
            continue
        data = event.data or {}
        if data.get("lane") != lane:
            continue
        for node in data.get("slice") or [event.node]:
            if node not in seen:
                seen.add(node)
                pool.append(node)
    if not pool:
        raise NextError(
            f"lane {lane!r} has no dispatch capture in this store; nothing to"
            " pull -- dispatch through cmux-fleet first"
        )
    slice_nodes = tuple(pool)
    view = compute_frontier(store, persist=False)
    for candidate in view.candidates:  # ranked order
        if candidate.node not in seen:
            continue
        events = store.project_node(candidate.node).events
        occupying, _ = _dispatch_state(events, now, stale_seconds)
        if occupying - {lane}:
            continue  # another lane holds it
        if _claimed_after_dispatch(events, lane):
            continue  # already started or finished by this lane
        return NextResult(
            lane=lane,
            node=candidate.node,
            slice=slice_nodes,
            reason="next startable node in this lane's slice union",
        )
    return NextResult(
        lane=lane,
        node=None,
        slice=slice_nodes,
        reason="slice exhausted: no startable unclaimed node remains",
    )


# ---- authority flip (U11) -------------------------------------------------------

_AUTHORITY_NODE = "orch-authority"


def _record_authority_event(store: Store, data: dict[str, Any]) -> None:
    if _AUTHORITY_NODE not in store.registered_nodes():
        store.register_node(_AUTHORITY_NODE, title="authority flip trail")
    store.append(
        node=_AUTHORITY_NODE,
        event_type="authority",
        author="orchestrator",
        authority="claim",
        data=data,
    )


def authority_bind(
    store: Store,
    *,
    proof_report: str | None,
    approval_nonce: str | None = None,
) -> None:
    """Flip the frontier to binding; refused without the proof-report ref."""
    if not proof_report or not proof_report.strip():
        raise AuthorityError(
            "binding requires the proof-report ref (U10); shadow stays in"
            " force until the reconstruction proof passed"
        )
    if not approval_nonce:
        raise AuthorityError(
            "binding requires an interactive operator approval nonce;"
            " create an operator request first"
        )
    from orch.operator_actions import OperatorActionError, require_operator_approval

    try:
        request, _ = require_operator_approval(
            store,
            nonce=approval_nonce,
            action="authority-bind",
        )
    except OperatorActionError as exc:
        raise AuthorityError(str(exc)) from exc
    requested_proof = ((request.data or {}).get("payload") or {}).get("proof_report")
    if requested_proof != proof_report:
        raise AuthorityError(
            f"operator approval {approval_nonce!r} binds proof {requested_proof!r},"
            f" not {proof_report!r}"
        )
    with store._lock():
        graph = store._read_graph()
        current = graph.get("authority") or {}
        if (
            current.get("binding") is True
            and current.get("approval_nonce") == approval_nonce
        ):
            return
        graph["authority"] = {
            "binding": True,
            "proof_report": proof_report,
            "approval_nonce": approval_nonce,
            "bound_at": now_ts(),
        }
        store._write_graph(graph)
        _record_authority_event(
            store,
            {
                "action": "bind",
                "proof_report": proof_report,
                "approval_nonce": approval_nonce,
            },
        )


def authority_unbind(store: Store, *, reason: str) -> None:
    """Rollback to shadow; the reason is mandatory and recorded."""
    if not reason or not reason.strip():
        raise AuthorityError("unbind requires a non-empty reason")
    with store._lock():
        graph = store._read_graph()
        graph["authority"] = {"binding": False, "unbound_at": now_ts()}
        store._write_graph(graph)
        _record_authority_event(store, {"action": "unbind", "reason": reason})


# ---- conformance (binding mode) --------------------------------------------------


@dataclass(frozen=True)
class Deviation:
    kind: str
    detail: str


@dataclass(frozen=True)
class ConformanceReport:
    binding: bool
    conformant: int
    overridden: int
    deviations: tuple[Deviation, ...]


def conformance_report(
    store: Store, *, observed_working_lanes: list[str] | None = None
) -> ConformanceReport:
    """Deviations of instrumented dispatches from the binding frontier.

    Scoped honestly to instrumented dispatches (P14/U11); the blind spot
    gets a compensating detector: observed WORKING lanes with no
    dispatch_attempted event surface as unattributed activity.
    """
    binding = is_binding(store)
    if not binding:
        return ConformanceReport(
            binding=False, conformant=0, overridden=0, deviations=()
        )
    events = store.project_all().events
    dispatch_override_nodes = {
        e.node
        for e in events
        if e.type == "override"
        and e.data is not None
        and e.data.get("stage") == "dispatch"
    }
    deviations: list[Deviation] = []
    conformant = 0
    overridden = 0
    seen_lanes: set[str] = set()
    for event in events:
        if event.type != "dispatch_attempted" or not has_trusted_producer(event):
            continue
        data = event.data or {}
        if "lane" in data:
            seen_lanes.add(data["lane"])
        if event.node == "unattributed":
            deviations.append(
                Deviation(
                    kind="unattributed-dispatch",
                    detail=f"lane {data.get('lane')!r} dispatched without a node"
                    " mapping in binding mode (deviation-by-default, needs override)",
                )
            )
            continue
        if event.node in dispatch_override_nodes:
            overridden += 1
            continue
        if "snapshot_ref" not in data:
            deviations.append(
                Deviation(
                    kind="no-snapshot-ref",
                    detail=f"dispatch of {event.node!r} (lane {data.get('lane')!r})"
                    " carries no frontier snapshot ref",
                )
            )
            continue
        if was_conformant(store, data["snapshot_ref"], event.node):
            conformant += 1
        else:
            deviations.append(
                Deviation(
                    kind="non-frontier-dispatch",
                    detail=f"dispatch of {event.node!r} was not in frontier"
                    f" snapshot {data['snapshot_ref']} and carries no override",
                )
            )
    for lane in observed_working_lanes or []:
        if lane not in seen_lanes:
            deviations.append(
                Deviation(
                    kind="unattributed-activity",
                    detail=f"lane {lane!r} observed WORKING with no"
                    " dispatch_attempted event (uninstrumented dispatch path)",
                )
            )
    return ConformanceReport(
        binding=True,
        conformant=conformant,
        overridden=overridden,
        deviations=tuple(deviations),
    )
