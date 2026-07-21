"""Operator authority is a two-phase, control-session-bound action."""

import io
import json
import subprocess
import sys

import pytest

from orch import cli
from orch.evidence import (
    EvidenceStatus,
    OverrideError,
    effective_stage_status,
    record_override,
)
from orch.frontier import AuthorityError, authority_bind
from orch.graph import is_binding, spawn
from orch.lifecycle import NodeState
from orch.operator_actions import (
    OperatorActionError,
    approve_operator_request,
    request_operator_action,
)
from orch.store import Store


@pytest.fixture
def store(tmp_path):
    result = Store.init("proj", root_base=tmp_path / "stores")
    spawn(result, "n1", initial_state=NodeState.DISPATCHABLE)
    return result


def _control():
    return {
        "workspace": "workspace:77",
        "surface": "surface:345",
        "pane": "",
        "role": "control",
        "session": {"id": "operator-session", "launch_id": "control-launch"},
    }


def _status(store):
    return effective_stage_status(
        {"type": "claim_present", "event_type": "required_fact"},
        store.project_node("n1").events,
        node="n1",
        stage="gate",
        reader=None,
    ).status


def test_pending_override_is_not_an_authorized_waiver(store):
    request = request_operator_action(
        store,
        node="n1",
        action="override",
        payload={"stage": "gate", "class": "evidence-waiver"},
        reason="operator decision needed",
    )
    assert request.authority.value == "claim"
    assert _status(store) is EvidenceStatus.FAILED


@pytest.mark.parametrize(
    ("action", "payload"),
    [
        ("override", {"stage": "gate"}),
        (
            "override",
            {"stage": "gate", "class": "evidence-waiver", "extra": "open"},
        ),
        ("override", {"stage": "", "class": "evidence-waiver"}),
        ("override", {"stage": "gate", "class": "invented"}),
        ("authority-bind", {"proof_report": ""}),
    ],
)
def test_malformed_action_payload_is_rejected_before_request(store, action, payload):
    with pytest.raises(OperatorActionError):
        request_operator_action(
            store,
            node="n1",
            action=action,
            payload=payload,
            reason="must not enter the approval queue",
        )
    assert not any(
        event.type == "operator_request"
        for event in store.project_node("n1").events
    )


def test_privileged_effects_reject_invented_approval_nonces(store):
    with pytest.raises(OverrideError, match="resolved to 0 records"):
        record_override(
            store,
            "n1",
            stage="gate",
            override_class="evidence-waiver",
            reason="invented approval",
            approval_nonce="op-invented",
        )
    with pytest.raises(AuthorityError, match="resolved to 0 records"):
        authority_bind(
            store,
            proof_report="proof.md",
            approval_nonce="op-invented",
        )


def test_approval_requires_interactive_exact_control_session(store):
    request = request_operator_action(
        store,
        node="n1",
        action="override",
        payload={"stage": "gate", "class": "evidence-waiver"},
        reason="accepted risk",
    )
    nonce = request.data["nonce"]
    with pytest.raises(OperatorActionError, match="interactive"):
        approve_operator_request(
            store,
            nonce=nonce,
            control_lane="master",
            control_entry=_control(),
            control_session_id="operator-session",
            confirmation=f"APPROVE {nonce}",
            interactive=False,
        )
    with pytest.raises(OperatorActionError, match="session"):
        approve_operator_request(
            store,
            nonce=nonce,
            control_lane="master",
            control_entry=_control(),
            control_session_id="copied-session",
            confirmation=f"APPROVE {nonce}",
            interactive=True,
        )
    assert _status(store) is EvidenceStatus.FAILED


def test_interactive_control_approval_applies_exact_override(store):
    request = request_operator_action(
        store,
        node="n1",
        action="override",
        payload={"stage": "gate", "class": "evidence-waiver"},
        reason="accepted risk",
    )
    nonce = request.data["nonce"]
    approval = approve_operator_request(
        store,
        nonce=nonce,
        control_lane="master",
        control_entry=_control(),
        control_session_id="operator-session",
        confirmation=f"APPROVE {nonce}",
        interactive=True,
    )
    assert approval.authority.value == "verified"
    assert approval.data["control_session_id"] == "operator-session"
    assert _status(store) is EvidenceStatus.UNMET_BUT_WAIVED

    for altered in (
        {"stage": "impl"},
        {"override_class": "rule-defect"},
        {"reason": "different risk"},
        {"author": "orchestrator"},
    ):
        arguments = {
            "stage": "gate",
            "override_class": "evidence-waiver",
            "reason": "accepted risk",
            "author": approval.author,
        }
        arguments.update(altered)
        with pytest.raises(OverrideError, match="does not authorize altered"):
            record_override(
                store,
                "n1",
                approval_nonce=nonce,
                **arguments,
            )

    replay = record_override(
        store,
        "n1",
        stage="gate",
        override_class="evidence-waiver",
        reason="accepted risk",
        author=approval.author,
        approval_nonce=nonce,
    )
    assert replay.data["approval_nonce"] == nonce


def test_concurrent_operator_approvals_converge_to_one_record(store):
    request = request_operator_action(
        store,
        node="n1",
        action="override",
        payload={"stage": "gate", "class": "evidence-waiver"},
        reason="accepted once",
    )
    nonce = request.data["nonce"]
    worker = """
import sys
from pathlib import Path
from orch.operator_actions import approve_operator_request
from orch.store import Store

store = Store.open(Path(sys.argv[1]))
nonce = sys.argv[2]
entry = {
    "workspace": "workspace:77",
    "surface": "surface:345",
    "pane": "",
    "role": "control",
    "session": {"id": "operator-session", "launch_id": "control-launch"},
}
approve_operator_request(
    store,
    nonce=nonce,
    control_lane="master",
    control_entry=entry,
    control_session_id="operator-session",
    confirmation=f"APPROVE {nonce}",
    interactive=True,
)
"""
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", worker, str(store.root), nonce],
            stderr=subprocess.PIPE,
        )
        for _ in range(2)
    ]
    for process in processes:
        _, stderr = process.communicate(timeout=30)
        assert process.returncode == 0, stderr.decode()
    events = store.project_node("n1").events
    assert sum(event.type == "operator_approval" for event in events) == 1
    assert sum(event.type == "override" for event in events) == 1


def test_authority_bind_is_pending_until_interactive_approval(store):
    request = request_operator_action(
        store,
        node="n1",
        action="authority-bind",
        payload={"proof_report": "proof.md"},
        reason="promote shadow mode",
    )
    assert is_binding(store) is False
    nonce = request.data["nonce"]
    approve_operator_request(
        store,
        nonce=nonce,
        control_lane="master",
        control_entry=_control(),
        control_session_id="operator-session",
        confirmation=f"APPROVE {nonce}",
        interactive=True,
    )
    assert is_binding(store) is True


class _TtyInput(io.StringIO):
    def isatty(self):
        return True


def test_cli_approval_loads_registered_control_lane_and_requires_tty(
    store, tmp_path, monkeypatch, capsys
):
    request = request_operator_action(
        store,
        node="n1",
        action="override",
        payload={"stage": "gate", "class": "evidence-waiver"},
        reason="accepted risk",
    )
    nonce = request.data["nonce"]
    lanes = tmp_path / "lanes.json"
    lanes.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "lanes": {"master": _control()},
                "groups": {},
            }
        ),
        encoding="utf-8",
    )
    argv = [
        "operator",
        "approve",
        nonce,
        "--lane",
        "master",
        "--session",
        "operator-session",
        "--lanes-config",
        str(lanes),
        "--store",
        str(store.root),
    ]
    assert cli.main(argv) == 2
    assert "interactive terminal" in capsys.readouterr().err

    monkeypatch.setattr(sys, "stdin", _TtyInput(f"APPROVE {nonce}\n"))
    assert cli.main(argv) == 0
    assert _status(store) is EvidenceStatus.UNMET_BUT_WAIVED
