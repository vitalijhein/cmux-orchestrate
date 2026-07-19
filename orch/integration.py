"""Integration status: the observed git fact of whether a unit is on main.

Decoupled from the ``solved`` lifecycle judgment: a unit can be solved
with its work in an open PR, on main, or with no PR at all. The status is
OBSERVED via a git-ancestry check, so it holds regardless of who merged
(the master, GitHub auto-merge, or a human). RULE 1: absent integration
projects ``on_main=False`` and a failed git check returns False, never a
fabricated true.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Protocol

from orch.evidence import GitRunner, MergeEvidenceError, validate_tip_sha
from orch.producers import has_trusted_producer
from orch.lifecycle import NodeState, current_epoch_events, project_lifecycle
from orch.schema import Authority, Event, OrchError
from orch.store import Store


class IntegrationError(OrchError):
    pass


class IntegrationRunner(GitRunner, Protocol):
    """A runner that can also actively integrate a tip to main.

    Observation only needs ``commits_ahead`` (the plain GitRunner). Active
    integration (the master pushing to main) is a deliberate extra
    capability, so it lives on a distinct protocol; the default
    SubprocessGit intentionally does not provide it.
    """

    def merge_to_main(self, base: str, tip: str) -> None: ...


@dataclass(frozen=True)
class IntegrationStatus:
    on_main: bool
    pr_url: str | None = None
    pr_state: str | None = None
    target: str | None = None
    sha: str | None = None


# RULE 1 default: nothing recorded means not on main, never fabricated true.
ABSENT = IntegrationStatus(on_main=False)


def record_integration(
    store: Store,
    node: str,
    *,
    on_main: bool,
    pr_url: str | None = None,
    pr_state: str | None = None,
    target: str | None = None,
    sha: str | None = None,
    author: str = "orchestrator",
    emitter_verb: str = "orch integration",
) -> Event:
    """Append an observed integration status for a node.

    Authority is VERIFIED because the status is a git-observed fact (an
    ancestry check), not a bare claim; the emitter_verb carries provenance.
    """
    data: dict[str, object] = {"on_main": bool(on_main)}
    if pr_url is not None:
        data["pr_url"] = pr_url
    if pr_state is not None:
        data["pr_state"] = pr_state
    if target is not None:
        data["target"] = target
    if sha is not None:
        data["sha"] = sha
    return store.append(
        node=node,
        event_type="integration",
        author=author,
        authority=Authority.VERIFIED,
        data=data,
        emitter_verb=emitter_verb,
    )


def is_legacy_integration_history(event: Event) -> bool:
    """Whether ``event`` is an emitterless pre-policy integration CLAIM."""
    return (
        event.type == "integration"
        and event.authority is Authority.CLAIM
        and event.emitter_verb is None
    )


def _status_from_data(latest: dict | None) -> IntegrationStatus:
    if latest is None:
        return ABSENT
    return IntegrationStatus(
        on_main=bool(latest.get("on_main", False)),
        pr_url=latest.get("pr_url"),
        pr_state=latest.get("pr_state"),
        target=latest.get("target"),
        sha=latest.get("sha"),
    )


def _project_trusted_integration(events: Iterable[Event]) -> IntegrationStatus:
    """Project only integration facts carrying current producer authority."""
    latest: dict | None = None
    for event in events:
        if event.type == "integration" and has_trusted_producer(event):
            latest = event.data or {}
    return _status_from_data(latest)


def _has_trusted_current_completion(events: Iterable[Event]) -> bool:
    """Whether the current epoch ended through the dedicated state producer."""
    return any(
        event.type == "state"
        and has_trusted_producer(event)
        and (event.data or {}).get("to") == NodeState.SOLVED.value
        for event in current_epoch_events(events)
    )


def project_integration(events: Iterable[Event]) -> IntegrationStatus:
    """Project trusted status, or legacy CLAIM history when no trusted fact exists.

    Legacy projection keeps old stores inspectable.  It is deliberately not
    used by the current unblock/reconcile authority paths below.
    """
    trusted: dict | None = None
    legacy: dict | None = None
    for event in events:
        if event.type != "integration":
            continue
        if has_trusted_producer(event):
            trusted = event.data or {}
        elif trusted is None and is_legacy_integration_history(event):
            legacy = event.data or {}
    return _status_from_data(trusted if trusted is not None else legacy)


def effective_on_main(events: Iterable[Event]) -> bool:
    """on_main used by the unblock gate: observed integration, OR the
    non-destructive migration default.

    A pre-rename node completed as the legacy ``merged`` string, with no
    integration event, is treated as on main: historical completions were
    already integrated, so the new two-part gate must not re-block their
    running successors. A FRESH ``solved`` with no integration stays False
    (fail-closed): its on_main must come from real detection.
    """
    events = tuple(events)
    if _project_trusted_integration(events).on_main:
        return True
    has_integration = any(
        e.type == "integration"
        and (has_trusted_producer(e) or is_legacy_integration_history(e))
        for e in events
    )
    if has_integration:
        return False  # integration was observed and it was not on main
    legacy_merged = any(
        e.type == "state" and (e.data or {}).get("to") == "merged" for e in events
    )
    if not legacy_merged:
        return False
    # Only the ORIGINAL legacy completion is assumed integrated. If the node
    # was reopened and re-solved after the legacy merge, its reworked commits
    # are not guaranteed on main, so fail closed until real detection. A
    # reopen bumps the lifecycle epoch, so epoch > 0 means "not the original".
    return project_lifecycle(events).epoch == 0


def detect_on_main(runner: GitRunner, tip: str, *, main: str = "main") -> bool:
    """Observed on_main: the unit's tip is fully contained in main.

    ``commits_ahead(main, tip) == 0`` means main contains every commit of
    tip (merged or ancestor). RULE 1: a bad SHA or a failed git check
    returns False (not on main), never a fabricated true.
    """
    try:
        tip = validate_tip_sha(tip)
        return runner.commits_ahead(main, tip) == 0
    except (MergeEvidenceError, OSError, ValueError):
        return False


def latest_tip(events: Iterable[Event]) -> str | None:
    """Latest known tip SHA for a node, from merge or integration events."""
    tip: str | None = None
    for event in events:
        data = event.data or {}
        if (
            event.type == "merge"
            and has_trusted_producer(event)
            and "tip_sha" in data
        ):
            tip = data["tip_sha"]
        elif (
            event.type == "integration"
            and has_trusted_producer(event)
            and data.get("sha")
        ):
            tip = data["sha"]
    return tip


def record_observed_integration(
    store: Store,
    node: str,
    *,
    tip: str,
    runner: GitRunner,
    base: str = "main",
    author: str = "cmux-fleet-sweep",
) -> IntegrationStatus:
    """Observe on_main via git ancestry and record the status. No merge.

    Works regardless of who merged (master, GitHub auto-merge, human).
    """
    on_main = detect_on_main(runner, tip, main=base)
    record_integration(
        store, node, on_main=on_main, target=base, sha=tip, author=author,
        emitter_verb="orch integration-detect",
    )
    return project_integration(store.project_node(node).events)


def integrate(
    store: Store,
    node: str,
    *,
    tip: str,
    runner: IntegrationRunner,
    base: str = "main",
    author: str = "orchestrator",
) -> IntegrationStatus:
    """Evidence-gated active integration: the master merges to main.

    Fail-closed: refuses to integrate work that is not SOLVED (the master
    must have judged it complete first). On the green path it asks the
    injectable runner to merge, then records the observed on_main status.
    Tests inject a fake runner, so the build never pushes to a real remote.
    """
    events = store.project_node(node).events
    state = project_lifecycle(events).state
    if state != NodeState.SOLVED:
        raise IntegrationError(
            f"cannot integrate {node!r}: state is {state}, not solved"
            " (only solved work is merged to main)"
        )
    if not _has_trusted_current_completion(events):
        raise IntegrationError(
            f"cannot integrate {node!r}: solved is legacy history, not a"
            " current producer-authorized completion"
        )
    runner.merge_to_main(base, tip)
    return record_observed_integration(
        store, node, tip=tip, runner=runner, base=base, author=author
    )


def reconcile_integration(
    store: Store,
    runner: GitRunner,
    *,
    base: str = "main",
    author: str = "cmux-fleet-sweep",
) -> list[tuple[str, bool]]:
    """Sweep step: refresh on_main for solved nodes with a known tip.

    For every solved node not yet observed on main whose tip is known
    (from a merge/integration event), observe and record. Picks up
    external merges without the master merging. Returns (node, on_main).
    """
    updated: list[tuple[str, bool]] = []
    for node in sorted(store.registered_nodes()):
        events = store.project_node(node).events
        if project_lifecycle(events).state != NodeState.SOLVED:
            continue
        if not _has_trusted_current_completion(events):
            continue
        if _project_trusted_integration(events).on_main:
            continue  # already observed on main
        tip = latest_tip(events)
        if tip is None:
            continue  # no tip to check against
        status = record_observed_integration(
            store, node, tip=tip, runner=runner, base=base, author=author
        )
        updated.append((node, status.on_main))
    return updated
