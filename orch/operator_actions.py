"""Auditable operator requests, cancellation, and control-session approval."""

from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Mapping
from typing import Any

from orch.schema import Authority, Event, OrchError
from orch.producers import has_trusted_producer
from orch.store import Store


class OperatorActionError(OrchError):
    pass


_ACTIONS = frozenset({"override", "authority-bind", "historical-completion"})
OPERATOR_NODE = "orch-operator"


def _validated_payload(action: str, payload: Mapping[str, Any]) -> dict[str, str]:
    if not isinstance(payload, Mapping):
        raise OperatorActionError("operator action payload must be an object")
    expected = {
        "override": frozenset({"stage", "class"}),
        "authority-bind": frozenset({"proof_report"}),
        "historical-completion": frozenset(
            {
                "tip_sha",
                "base_ref",
                "base_sha",
                "repo_root",
                "repo_device",
                "repo_inode",
            }
        ),
    }[action]
    if set(payload) != expected:
        raise OperatorActionError(
            f"operator action {action!r} payload requires exactly {sorted(expected)}"
        )
    canonical: dict[str, str] = {}
    for field in expected:
        value = payload[field]
        if not isinstance(value, str) or not value.strip():
            raise OperatorActionError(
                f"operator action {action!r} field {field!r} must be a non-empty string"
            )
        canonical[field] = value
    if action == "override":
        from orch.evidence import OVERRIDE_CLASSES

        if canonical["class"] not in OVERRIDE_CLASSES:
            raise OperatorActionError(
                f"unknown override class {canonical['class']!r};"
                f" known: {sorted(OVERRIDE_CLASSES)}"
            )
    return canonical


def request_operator_action(
    store: Store,
    *,
    node: str,
    action: str,
    payload: Mapping[str, Any],
    reason: str,
) -> Event:
    if action not in _ACTIONS:
        raise OperatorActionError(
            f"unknown operator action {action!r}; known: {sorted(_ACTIONS)}"
        )
    if not reason or not reason.strip():
        raise OperatorActionError("operator request requires a non-empty reason")
    if node not in store.registered_nodes():
        raise OperatorActionError(f"operator request node {node!r} is not registered")
    validated_payload = _validated_payload(action, payload)
    canonical = json.dumps(validated_payload, sort_keys=True, separators=(",", ":"))
    nonce = (
        "op-"
        + hashlib.sha256(
            f"{node}\0{action}\0{canonical}\0{secrets.token_hex(16)}".encode()
        ).hexdigest()[:24]
    )
    return store.append(
        node=node,
        event_type="operator_request",
        author="orchestrator",
        authority=Authority.CLAIM,
        emitter_verb="orch operator request",
        data={
            "nonce": nonce,
            "action": action,
            "payload": validated_payload,
            "reason": reason,
            "status": "pending",
        },
    )


def _request_by_nonce(store: Store, nonce: str) -> Event:
    requests = [
        event
        for event in store.project_all().events
        if event.type == "operator_request"
        and (event.data or {}).get("nonce") == nonce
        and has_trusted_producer(event)
    ]
    if len(requests) != 1:
        raise OperatorActionError(
            f"operator request nonce {nonce!r} resolved to {len(requests)} records"
        )
    return requests[0]


def _terminal_events(store: Store, request: Event) -> tuple[list[Event], list[Event]]:
    matching = [
        event
        for event in store.project_node(request.node).events
        if event.type in {"operator_approval", "operator_cancellation"}
        and (event.data or {}).get("nonce") == (request.data or {}).get("nonce")
    ]
    if any(not has_trusted_producer(event) for event in matching):
        raise OperatorActionError(
            f"operator request {(request.data or {}).get('nonce')!r} has an"
            " untrusted terminal history"
        )
    approvals = [event for event in matching if event.type == "operator_approval"]
    cancellations = [
        event for event in matching if event.type == "operator_cancellation"
    ]
    if len(approvals) > 1 or len(cancellations) > 1 or (approvals and cancellations):
        raise OperatorActionError(
            f"operator request {(request.data or {}).get('nonce')!r} has an invalid"
            " terminal history"
        )
    return approvals, cancellations


def list_operator_requests(
    store: Store, *, status: str | None = None
) -> list[dict[str, Any]]:
    """Project trusted requests to their authoritative lifecycle status."""
    if status not in {None, "pending", "approved", "cancelled"}:
        raise OperatorActionError(f"unknown operator request status {status!r}")
    rows: list[dict[str, Any]] = []
    requests = [
        event
        for event in store.project_all().events
        if event.type == "operator_request" and has_trusted_producer(event)
    ]
    for request in requests:
        approvals, cancellations = _terminal_events(store, request)
        projected = (
            "approved" if approvals else "cancelled" if cancellations else "pending"
        )
        if status is not None and projected != status:
            continue
        terminal = approvals or cancellations
        data = request.data or {}
        rows.append(
            {
                "nonce": data.get("nonce"),
                "node": request.node,
                "action": data.get("action"),
                "reason": data.get("reason"),
                "status": projected,
                "request_ordinal": request.ordinal,
                "terminal_ordinal": terminal[0].ordinal if terminal else None,
            }
        )
    return rows


def cancel_operator_request(store: Store, *, nonce: str, reason: str) -> Event:
    """Append a trusted terminal cancellation without deleting audit history."""
    if not reason or not reason.strip():
        raise OperatorActionError("operator cancellation requires a non-empty reason")
    request = _request_by_nonce(store, nonce)
    data = request.data or {}
    with store._lock():
        approvals, cancellations = _terminal_events(store, request)
        if approvals:
            raise OperatorActionError(f"operator request {nonce!r} is already approved")
        if cancellations:
            cancellation = cancellations[0]
            if (cancellation.data or {}).get("reason") != reason:
                raise OperatorActionError(
                    f"operator request {nonce!r} was already cancelled with a different reason"
                )
            return cancellation
        return store.append(
            node=request.node,
            event_type="operator_cancellation",
            author="orchestrator",
            authority=Authority.VERIFIED,
            emitter_verb="orch operator cancel",
            data={
                "nonce": nonce,
                "action": data.get("action"),
                "request_ordinal": request.ordinal,
                "reason": reason,
            },
        )


def require_operator_approval(
    store: Store,
    *,
    nonce: str,
    action: str,
    node: str | None = None,
) -> tuple[Event, Event]:
    """Return the exact request and its one trusted matching approval."""
    request = _request_by_nonce(store, nonce)
    _, cancellations = _terminal_events(store, request)
    if cancellations:
        raise OperatorActionError(f"operator request {nonce!r} is cancelled")
    data = request.data or {}
    payload = data.get("payload")
    if not isinstance(payload, Mapping):
        raise OperatorActionError(
            f"operator request {nonce!r} carries a malformed payload"
        )
    _validated_payload(action, payload)
    if data.get("action") != action:
        raise OperatorActionError(
            f"operator approval {nonce!r} is for {data.get('action')!r}, not {action!r}"
        )
    if node is not None and request.node != node:
        raise OperatorActionError(
            f"operator approval {nonce!r} is bound to {request.node!r}, not {node!r}"
        )
    approvals = [
        event
        for event in store.project_node(request.node).events
        if event.type == "operator_approval"
        and (event.data or {}).get("nonce") == nonce
        and (event.data or {}).get("action") == action
        and has_trusted_producer(event)
    ]
    if len(approvals) != 1:
        raise OperatorActionError(
            f"operator request {nonce!r} has {len(approvals)} trusted approvals"
        )
    return request, approvals[0]


def _apply_approved_request(store: Store, request: Event) -> None:
    data = request.data or {}
    payload = data["payload"]
    nonce = data["nonce"]
    _, approval = require_operator_approval(
        store,
        nonce=nonce,
        action=data["action"],
        node=request.node,
    )
    if data["action"] == "override":
        from orch.evidence import record_override

        record_override(
            store,
            request.node,
            stage=payload["stage"],
            override_class=payload["class"],
            reason=data["reason"],
            author=approval.author,
            approval_nonce=nonce,
        )
    elif data["action"] == "authority-bind":
        from orch.frontier import authority_bind

        authority_bind(
            store,
            proof_report=payload["proof_report"],
            approval_nonce=nonce,
        )
    elif data["action"] == "historical-completion":
        from orch.historical_completion import apply_historical_completion

        apply_historical_completion(store, node=request.node, approval_nonce=nonce)


def approve_operator_request(
    store: Store,
    *,
    nonce: str,
    control_lane: str,
    control_entry: Mapping[str, Any],
    control_session_id: str,
    confirmation: str,
    interactive: bool,
) -> Event:
    """Approve and apply exactly one pending request from an interactive TTY."""
    if not interactive:
        raise OperatorActionError(
            "operator approval requires a real TTY outside worker tools"
        )
    if confirmation != f"APPROVE {nonce}":
        raise OperatorActionError(f"confirmation must be exactly 'APPROVE {nonce}'")
    if control_entry.get("role") != "control":
        raise OperatorActionError(
            "operator approval requires a registered control lane"
        )
    session = control_entry.get("session")
    if session is None:
        raise OperatorActionError(
            f"control lane {control_lane!r} is not approval-capable;"
            " session metadata is missing"
        )
    if (
        not isinstance(session, Mapping)
        or set(session) != {"id", "launch_id"}
        or not all(isinstance(value, str) and value for value in session.values())
    ):
        raise OperatorActionError(
            f"control lane {control_lane!r} has malformed session metadata"
        )
    if session.get("id") != control_session_id:
        raise OperatorActionError(
            f"control session id {control_session_id!r} does not match registered"
            f" id {session.get('id')!r} for lane {control_lane!r}"
        )
    request = _request_by_nonce(store, nonce)
    data = request.data or {}
    actor = f"control:{control_lane}/session:{control_session_id}"
    with store._lock():
        trusted_existing, cancellations = _terminal_events(store, request)
        if cancellations:
            raise OperatorActionError(f"operator request {nonce!r} is cancelled")
        existing = trusted_existing
        if existing:
            approval = trusted_existing[0]
            approval_data = approval.data or {}
            expected = {
                "action": data["action"],
                "request_ordinal": request.ordinal,
                "control_lane": control_lane,
                "control_session_id": control_session_id,
                "control_launch_id": session.get("launch_id"),
                "reason": data["reason"],
            }
            if approval.author != actor or any(
                approval_data.get(key) != value for key, value in expected.items()
            ):
                raise OperatorActionError(
                    f"operator request {nonce!r} was already approved by a different"
                    " exact control identity"
                )
        else:
            approval = store.append(
                node=request.node,
                event_type="operator_approval",
                author=actor,
                authority=Authority.VERIFIED,
                emitter_verb="orch operator approve",
                data={
                    "nonce": nonce,
                    "action": data["action"],
                    "request_ordinal": request.ordinal,
                    "control_lane": control_lane,
                    "control_session_id": control_session_id,
                    "control_launch_id": session.get("launch_id"),
                    "reason": data["reason"],
                },
            )
        _apply_approved_request(store, request)
        return approval
