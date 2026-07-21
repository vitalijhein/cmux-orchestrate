"""Operator-approved reconciliation for work completed before live leases.

This path records a historical fact; it never fabricates an implementation
lease or claims that the current review floor ran.  Both request and apply
verify that the exact work tip is contained in the exact canonical commit.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from orch.graph import record_transition
from orch.integration import project_integration, record_integration
from orch.lifecycle import DEAD_STATES, NodeState, project_lifecycle
from orch.operator_actions import (
    OperatorActionError,
    request_operator_action,
    require_operator_approval,
)
from orch.schema import Authority, Event, OrchError
from orch.store import Store


class HistoricalCompletionError(OrchError):
    pass


def _git(repo: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
        detail = getattr(exc, "stderr", None) or str(exc)
        raise HistoricalCompletionError(f"git verification failed: {detail.strip()}") from exc
    return result.stdout.strip()


def _resolve_repository(repo: Path) -> tuple[Path, int, int]:
    root = Path(repo).expanduser().resolve(strict=True)
    top = Path(_git(root, "rev-parse", "--show-toplevel")).resolve(strict=True)
    if top != root:
        raise HistoricalCompletionError(
            f"--repo must be the repository top level: expected {top}, got {root}"
        )
    stat = root.stat()
    return root, stat.st_dev, stat.st_ino


def _commit(repo: Path, revision: str) -> str:
    resolved = _git(repo, "rev-parse", f"{revision}^{{commit}}").lower()
    if len(resolved) != 40:
        raise HistoricalCompletionError(f"git returned a non-full commit id: {resolved!r}")
    return resolved


def _require_ancestor(repo: Path, tip_sha: str, base_sha: str) -> None:
    completed = subprocess.run(
        ["git", "-C", str(repo), "merge-base", "--is-ancestor", tip_sha, base_sha],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if completed.returncode == 1:
        raise HistoricalCompletionError(
            f"tip {tip_sha} is not an ancestor of canonical commit {base_sha}"
        )
    if completed.returncode != 0:
        raise HistoricalCompletionError(
            "git ancestry check failed: "
            + (completed.stderr.strip() or f"exit {completed.returncode}")
        )


def request_historical_completion(
    store: Store,
    *,
    node: str,
    tip: str,
    base: str,
    repo: Path,
    reason: str,
) -> Event:
    """Verify current git truth and create an exact operator request."""
    root, device, inode = _resolve_repository(repo)
    tip_sha = _commit(root, tip)
    base_sha = _commit(root, base)
    _require_ancestor(root, tip_sha, base_sha)
    return request_operator_action(
        store,
        node=node,
        action="historical-completion",
        payload={
            "tip_sha": tip_sha,
            "base_ref": base,
            "base_sha": base_sha,
            "repo_root": str(root),
            "repo_device": str(device),
            "repo_inode": str(inode),
        },
        reason=reason,
    )


def _path_to_solved(store: Store, node: str) -> tuple[NodeState, ...]:
    state = project_lifecycle(store.project_node(node).events).state
    if state in DEAD_STATES:
        raise HistoricalCompletionError(
            f"cannot reconcile {node!r} from terminal state {state.value}"
        )
    if not isinstance(state, NodeState):
        raise HistoricalCompletionError(f"cannot reconcile {node!r}: state is {state}")
    return {
        NodeState.DRAFT: (NodeState.DISPATCHABLE, NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED),
        NodeState.BACKLOG: (NodeState.DISPATCHABLE, NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED),
        NodeState.DISPATCHABLE: (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED),
        NodeState.BLOCKED: (NodeState.DISPATCHABLE, NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED),
        NodeState.IN_STAGE: (NodeState.IN_ACCEPTANCE, NodeState.SOLVED),
        NodeState.IN_ACCEPTANCE: (NodeState.SOLVED,),
        NodeState.HELD: (NodeState.SOLVED,),
        NodeState.SOLVED: (),
    }[state]


def _advance_to_solved(store: Store, node: str, *, reason: str, author: str) -> None:
    for target in _path_to_solved(store, node):
        record_transition(
            store,
            node,
            to=target,
            reason=reason,
            author=author,
            emitter_verb="orch reconcile historical-completion",
        )


def apply_historical_completion(
    store: Store, *, node: str, approval_nonce: str
) -> Event:
    """Re-verify an approved request, record history, and close the node."""
    try:
        request, approval = require_operator_approval(
            store, nonce=approval_nonce, action="historical-completion", node=node
        )
    except OperatorActionError as exc:
        raise HistoricalCompletionError(str(exc)) from exc
    data = request.data or {}
    payload = data["payload"]
    existing = [
        event
        for event in store.project_node(node).events
        if event.type == "historical_completion"
        and (event.data or {}).get("approval_nonce") == approval_nonce
    ]
    if len(existing) > 1:
        raise HistoricalCompletionError("invalid duplicate historical completion history")

    root, device, inode = _resolve_repository(Path(payload["repo_root"]))
    if device != int(payload["repo_device"]) or inode != int(payload["repo_inode"]):
        raise HistoricalCompletionError("repository identity changed since operator request")
    tip_sha = _commit(root, payload["tip_sha"])
    base_sha = _commit(root, payload["base_sha"])
    if tip_sha != payload["tip_sha"] or base_sha != payload["base_sha"]:
        raise HistoricalCompletionError("approved exact commit binding changed")
    current_base_sha = _commit(root, payload["base_ref"])
    _require_ancestor(root, tip_sha, current_base_sha)

    reason = data["reason"]
    author = approval.author
    # Validate the entire lifecycle route before writing the authorization
    # marker.  If a later append is interrupted, a retry resumes from the
    # marker and the current legal state instead of duplicating it.
    _path_to_solved(store, node)
    if existing:
        event = existing[0]
    else:
        event = store.append(
            node=node,
            event_type="historical_completion",
            author=author,
            authority=Authority.VERIFIED,
            emitter_verb="orch reconcile historical-completion",
            data={
                "tip_sha": tip_sha,
                "requested_base_sha": base_sha,
                "observed_base_sha": current_base_sha,
                "base_ref": payload["base_ref"],
                "repo_root": str(root),
                "reason": reason,
                "approval_nonce": approval_nonce,
                "review_floor": "not-asserted-historical",
            },
        )
    _advance_to_solved(store, node, reason=f"historical completion: {reason}", author=author)
    integration = project_integration(store.project_node(node).events)
    if not (
        integration.on_main
        and integration.sha == tip_sha
        and integration.target == current_base_sha
    ):
        record_integration(
            store,
            node,
            on_main=True,
            target=current_base_sha,
            sha=tip_sha,
            author=author,
            emitter_verb="orch integration-detect",
        )
    return event
