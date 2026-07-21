"""Test helpers that exercise the real two-phase operator path."""

from orch.operator_actions import (
    OPERATOR_NODE,
    approve_operator_request,
    request_operator_action,
)


CONTROL_LANE = "master"
CONTROL_SESSION = "test-control-session"


def _control_entry() -> dict:
    return {
        "workspace": "workspace:77",
        "surface": "surface:345",
        "pane": "",
        "role": "control",
        "session": {"id": CONTROL_SESSION, "launch_id": "test-control-launch"},
    }


def approve_override(
    store,
    node: str,
    *,
    stage: str,
    override_class: str,
    reason: str,
):
    request = request_operator_action(
        store,
        node=node,
        action="override",
        payload={"stage": stage, "class": override_class},
        reason=reason,
    )
    nonce = request.data["nonce"]
    approve_operator_request(
        store,
        nonce=nonce,
        control_lane=CONTROL_LANE,
        control_entry=_control_entry(),
        control_session_id=CONTROL_SESSION,
        confirmation=f"APPROVE {nonce}",
        interactive=True,
    )
    return nonce


def approve_authority_bind(store, *, proof_report: str, reason: str = "test bind"):
    if OPERATOR_NODE not in store.registered_nodes():
        store.register_node(OPERATOR_NODE, title="operator authority requests")
    request = request_operator_action(
        store,
        node=OPERATOR_NODE,
        action="authority-bind",
        payload={"proof_report": proof_report},
        reason=reason,
    )
    nonce = request.data["nonce"]
    approve_operator_request(
        store,
        nonce=nonce,
        control_lane=CONTROL_LANE,
        control_entry=_control_entry(),
        control_session_id=CONTROL_SESSION,
        confirmation=f"APPROVE {nonce}",
        interactive=True,
    )
    return nonce
