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
from typing import Iterable

from orch.evidence import GitRunner, MergeEvidenceError, validate_tip_sha
from orch.schema import Authority, Event, OrchError
from orch.store import Store


class IntegrationError(OrchError):
    pass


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


def project_integration(events: Iterable[Event]) -> IntegrationStatus:
    """Latest integration event -> status; none -> ABSENT (on_main=False)."""
    latest: dict | None = None
    for event in events:
        if event.type == "integration":
            latest = event.data or {}
    if latest is None:
        return ABSENT
    return IntegrationStatus(
        on_main=bool(latest.get("on_main", False)),
        pr_url=latest.get("pr_url"),
        pr_state=latest.get("pr_state"),
        target=latest.get("target"),
        sha=latest.get("sha"),
    )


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
