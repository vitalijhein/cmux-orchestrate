"""orch solve: record the master's completion judgment, evidence-gated.

`solved` is the master's judgment that a unit is complete (not a git
merge). This gate is fail-closed: solved is recorded only when a PASSING
review verdict AND a green gate result are already on the node's log. The
master's confirmation is the act of invoking solve; the evidence floor is
enforced here so an empty or failing review can never auto-solve (RULE 1).
"""

from __future__ import annotations

from typing import Iterable

from orch.evidence import EvidenceStatus
from orch.graph import record_transition
from orch.lifecycle import NodeState, current_epoch_events, project_lifecycle
from orch.schema import Authority, Event, OrchError
from orch.store import Store

# Passing review verdicts. A missing verdict, or any value outside this set
# (a rejection, an unknown string), fails the gate: fail-closed by design.
PASSING_VERDICTS = frozenset(
    {"approve", "accept", "pass", "green", "lgtm", "upheld"}
)

# The stages the solve gate reads. The review verdict must be for the review
# stage and the green gate for the gate stage (template stages are
# impl/review/gate/merge), so a stale verdict from an earlier stage cannot
# stand in for the final review.
REVIEW_STAGE = "review"
GATE_STAGE = "gate"


class SolveError(OrchError):
    pass


def solve_evidence(events: Iterable[Event]) -> tuple[bool, str]:
    """(ok, reason): the fail-closed evidence gate for solve.

    Requires a latest VERIFIED review verdict that is passing AND a latest
    gate result that is green (satisfied). Anything missing or not-green
    blocks. Evidence is scoped to the CURRENT epoch: after a reopen, stale
    pre-reopen evidence no longer counts, so reworked work must be
    re-reviewed rather than re-solved on old facts (RULE 1).
    """
    verdict: str | None = None
    gate: str | None = None
    for event in current_epoch_events(events):
        data = event.data or {}
        if (
            event.type == "verdict"
            and event.authority is Authority.VERIFIED
            and data.get("stage") == REVIEW_STAGE
        ):
            verdict = data.get("verdict")
        elif event.type == "gate_result" and data.get("stage") == GATE_STAGE:
            gate = data.get("outcome")

    if verdict is None:
        return False, f"no verified {REVIEW_STAGE!r} verdict this epoch (run `orch verdict`)"
    if str(verdict).lower() not in PASSING_VERDICTS:
        return False, f"review verdict {verdict!r} is not a passing verdict"
    if gate is None:
        return False, f"no {GATE_STAGE!r} result this epoch (run `orch gate`)"
    if gate != EvidenceStatus.SATISFIED.value:
        return False, f"gate result is {gate!r}, not green (satisfied)"
    return True, "passing review verdict and green gate recorded this epoch"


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
    ok, why = solve_evidence(events)
    if not ok:
        raise SolveError(f"cannot solve {node!r}: {why}")
    if tip is not None:
        from orch.evidence import MergeEvidenceError, validate_tip_sha

        try:
            tip = validate_tip_sha(tip)
        except MergeEvidenceError as exc:
            raise SolveError(f"invalid --tip for {node!r}: {exc}") from exc
    record_transition(store, node, to=NodeState.SOLVED, reason=reason, author=author)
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
        ok, _why = solve_evidence(events)
        if ok:
            solve(store, node, reason="auto-solved: evidence gate green")
            solved.append(node)
    return solved
