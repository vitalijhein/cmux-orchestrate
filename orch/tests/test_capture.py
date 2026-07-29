"""Dispatch capture: capture-before-dispatch fail-closed, claim verb.

The cmux seam is tested end-to-end through cmux-fleet.py with a fake
`cmux` binary on PATH that logs every invocation.
"""

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from orch import cli
from orch.capture import (
    UNATTRIBUTED_NODE,
    CaptureError,
    capture_dispatch_attempted,
    logical_dispatches,
    open_dispatches_for_lane,
    reconcile_dispatch,
    reconcile_observed,
    record_lane_outcome,
)
from orch.graph import spawn
from orch.lifecycle import NodeState, project_lifecycle
from orch.store import Store
from orch.session_bindings import resolve_session_binding

SKILL_DIR = Path(__file__).resolve().parents[2]
FLEET = SKILL_DIR / "cmux-fleet.py"

PROMPT = "Test prompt for capture seam ABC123XYZ end-of-prompt-anchor"


@pytest.fixture
def store(tmp_path) -> Store:
    s = Store.init("proj", root_base=tmp_path / "orchestrate")
    spawn(s, "n1", initial_state=NodeState.DISPATCHABLE)
    return s


@pytest.fixture
def fleet_env(tmp_path, store):
    """Fake cmux on PATH + lanes.json config + screen/log plumbing."""
    repository = tmp_path / "worker-repository"
    subprocess.run(
        ["git", "clone", "-q", "--no-hardlinks", str(SKILL_DIR), str(repository)],
        check=True,
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "cmux"
    fake.write_text(
        "#!/bin/sh\n"
        'printf \'%s\\n\' "$*" >> "$CMUX_LOG"\n'
        'if [ "$1" = "read-screen" ]; then\n'
        '  if [ -f "$CMUX_AGENT_READY" ]; then printf ">_ OpenAI Codex\\n› Explain this codebase\\n"; /bin/cat "$CMUX_BUFFER" 2>/dev/null; elif [ -f "$CMUX_SHELL" ]; then printf "worker %%\\n"; else /bin/cat "$CMUX_SCREEN" 2>/dev/null; fi\n'
        "fi\n"
        'if [ "$1" = "set-buffer" ]; then\n'
        '  eval "command=\\${$#}"\n'
        '  printf "%s" "$command" > "$CMUX_BUFFER"\n'
        "fi\n"
        'if [ "$1" = "paste-buffer" ]; then\n'
        '  command=$(/bin/cat "$CMUX_BUFFER")\n'
        '  if [ "$command" = "/exit" ]; then : > "$CMUX_SHELL"; fi\n'
        '  case "$command" in\n'
        '    printf\\ %s\\ *|cd\\ *) /bin/sh -c "$command" >/dev/null 2>&1 || true ;;\n'
        '    exec\\ *) /bin/sh -c "$command" >/dev/null 2>&1 || true; : > "$CMUX_AGENT_READY" ;;\n'
        "  esac\n"
        "fi\n"
        'if [ "$1" = "send" ]; then\n'
        '  eval "command=\\${$#}"\n'
        '  case "$command" in\n'
        '    exec\\ *) /bin/sh -c "$command" >/dev/null 2>&1 || true; : > "$CMUX_AGENT_READY" ;;\n'
        "  esac\n"
        "fi\n"
        "exit 0\n"
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    fake_codex = bin_dir / "codex"
    fake_codex.write_text(
        "#!/bin/sh\n"
        'if [ "$1 $2 $3" = "plugin list --json" ]; then\n'
        "  printf '%s\\n' "
        '\'{"installed":[{"name":"cmux-orchestrate",'
        f'"version":"0.10.23","installed":true,"enabled":true,'
        f'"source":{{"path":"{SKILL_DIR}"}}}}]}}\'\n'
        "else /bin/sleep 1\n"
        "fi\n"
        "exit 0\n"
    )
    fake_codex.chmod(fake_codex.stat().st_mode | stat.S_IEXEC)

    config = tmp_path / "lanes.json"
    config.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "lanes": {
                    "241": {
                        "workspace": "workspace:66",
                        "surface": "surface:241",
                        "pane": "",
                        "role": "worker",
                        "session": {"id": "session-241", "launch_id": "launch-241"},
                        "execution": {
                            "mode": "writable",
                            "repository_root": str(repository),
                            "worktree_root": str(tmp_path / "worker-worktrees"),
                            "orch_executable": str(SKILL_DIR / "bin" / "orch"),
                        },
                    }
                },
                "groups": {},
            }
        )
    )
    screen = tmp_path / "screen.txt"
    log = tmp_path / "cmux.log"
    shell = tmp_path / "cmux.shell"
    agent_ready = tmp_path / "cmux.agent-ready"
    log.touch()
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "CMUX_SCREEN": str(screen),
        "CMUX_LOG": str(log),
        "CMUX_SHELL": str(shell),
        "CMUX_AGENT_READY": str(agent_ready),
        "CMUX_BUFFER": str(tmp_path / "cmux.buffer"),
        "ORCH_SESSION_BINDINGS_DIR": str(tmp_path / "session-bindings"),
    }
    return {"config": config, "screen": screen, "log": log, "env": env}


def run_fleet(fleet_env, store, *extra, node_arg=("--node", "241=n1")):
    return subprocess.run(
        [
            sys.executable,
            str(FLEET),
            "--config",
            str(fleet_env["config"]),
            "send",
            "--lanes",
            "241",
            "--prompt",
            PROMPT,
            "--settle",
            "0",
            "--tries",
            "1",
            "--orch-store",
            str(store.root),
            *node_arg,
            *extra,
        ],
        capture_output=True,
        text=True,
        env=fleet_env["env"],
        timeout=60,
    )


def run_notify(fleet_env, prompt="Stand down after the current tool call."):
    return subprocess.run(
        [
            sys.executable,
            str(FLEET),
            "--config",
            str(fleet_env["config"]),
            "notify",
            "--lanes",
            "241",
            "--prompt",
            prompt,
        ],
        capture_output=True,
        text=True,
        env=fleet_env["env"],
        timeout=60,
    )


class TestFleetSeam:
    def test_notify_messages_active_lane_without_new_lease_or_capture(
        self, fleet_env, store
    ):
        proc = run_notify(fleet_env)

        assert proc.returncode == 0, proc.stderr
        assert store.project_node("n1").events[-1].type == "spawned"
        calls = fleet_env["log"].read_text().splitlines()
        assert sum(line.startswith("set-buffer --name") for line in calls) == 1
        assert sum(line.startswith("paste-buffer --name") for line in calls) == 1
        assert sum(line.startswith("send-key --workspace") for line in calls) == 1

    def test_interrupt_uses_sanctioned_escape_without_closing_lease(
        self, fleet_env, store
    ):
        proc = subprocess.run(
            [
                sys.executable,
                str(FLEET),
                "--config",
                str(fleet_env["config"]),
                "interrupt",
                "--lanes",
                "241",
            ],
            capture_output=True,
            text=True,
            env=fleet_env["env"],
            timeout=60,
        )

        assert proc.returncode == 0, proc.stderr
        assert store.project_node("n1").events[-1].type == "spawned"
        assert "send-key --workspace workspace:66 --surface surface:241 escape" in (
            fleet_env["log"].read_text()
        )

    def test_spinner_is_diagnostic_and_transport_delivery_is_recorded(
        self, fleet_env, store
    ):
        fleet_env["screen"].write_text(f"{PROMPT}\nWorking (0m 5s) esc to interrupt\n")
        proc = run_fleet(fleet_env, store)
        assert proc.returncode == 0, proc.stderr
        events = store.project_node("n1").events
        attempted = [e for e in events if e.type == "dispatch_attempted"]
        assert len(attempted) == 1
        assert attempted[0].data["lane"] == "241"
        assert attempted[0].data["attempt"] == 1
        assert attempted[0].data["prompt"].startswith(PROMPT)
        assert attempted[0].data["lease_id"]
        assert attempted[0].data["session_id"] == "session-241"
        results = [e for e in events if e.type == "dispatch_result"]
        assert results[-1].data["outcome"] == "dispatch_delivered"
        binding = resolve_session_binding(
            {
                "CMUX_WORKSPACE_ID": "workspace:66",
                "CMUX_SURFACE_ID": "surface:241",
                "ORCH_SESSION_BINDINGS_DIR": fleet_env["env"][
                    "ORCH_SESSION_BINDINGS_DIR"
                ],
            }
        )
        assert binding is not None
        assert binding.lease_id == attempted[0].data["lease_id"]
        lease_event = next(event for event in events if event.type == "execution_lease")
        assert binding.policy["permitted_checkout_paths"] == [
            lease_event.data["checkout_path"]
        ]
        assert fleet_env["log"].read_text().strip()  # cmux was actually driven

    def test_store_append_failure_aborts_before_any_cmux_call(self, fleet_env, store):
        os.chmod(store.root, 0o555)
        try:
            proc = run_fleet(fleet_env, store)
        finally:
            os.chmod(store.root, 0o755)
        assert proc.returncode != 0
        assert "lease preflight" in (proc.stderr + proc.stdout).lower()
        assert "dispatching " not in proc.stdout
        assert fleet_env["log"].read_text() == ""  # no cmux call was made

    def test_missing_spinner_is_unknown_not_failed_and_node_stays_dispatchable(
        self, fleet_env, store
    ):
        fleet_env["screen"].write_text(f"{PROMPT}\n")  # landed but never Working
        proc = run_fleet(fleet_env, store)
        assert proc.returncode == 0
        events = store.project_node("n1").events
        results = [e for e in events if e.type == "dispatch_result"]
        assert results[-1].data["outcome"] == "verification_unknown"
        assert project_lifecycle(events).state is NodeState.DISPATCHABLE

    def test_long_prompt_is_not_resent_when_screen_tail_is_truncated(
        self, fleet_env, store
    ):
        fleet_env["screen"].write_text("composer viewport omitted the prompt tail\n")

        proc = run_fleet(fleet_env, store)

        assert proc.returncode == 0, proc.stderr
        sends = [
            line
            for line in fleet_env["log"].read_text().splitlines()
            if line.startswith("set-buffer --name")
        ]
        assert len(sends) == 1
        assert PROMPT in sends[0]

    def test_missing_node_mapping_refuses_without_unattributed_product_node(
        self, fleet_env, store
    ):
        fleet_env["screen"].write_text(f"{PROMPT}\nWorking (0m 5s)\n")
        proc = run_fleet(fleet_env, store, node_arg=())
        assert proc.returncode == 2
        assert "node mapping" in (proc.stderr + proc.stdout)
        assert UNATTRIBUTED_NODE not in store.registered_nodes()


class TestCaptureModule:
    def test_retry_is_one_logical_dispatch_with_attempt_2(self, store):
        capture_dispatch_attempted(store, node="n1", lane="241", prompt="p1")
        second = capture_dispatch_attempted(
            store, node="n1", lane="241", prompt="p1 again"
        )
        assert second.data["attempt"] == 2
        reconcile_dispatch(store, node="n1", lane="241", attempt=2, outcome="WORKING")
        dispatches = logical_dispatches(store.project_node("n1").events)
        assert len(dispatches) == 1
        assert dispatches[0].attempts == 2
        assert dispatches[0].latest_outcome == "WORKING"

    def test_snapshot_ref_is_carried(self, store):
        event = capture_dispatch_attempted(
            store, node="n1", lane="241", prompt="p", snapshot_ref="cafebabe"
        )
        assert event.data["snapshot_ref"] == "cafebabe"

    def test_session_id_is_carried_and_optional(self, store):
        with_sid = capture_dispatch_attempted(
            store,
            node="n1",
            lane="241",
            prompt="p",
            session_id="019f554a-50f8-7cd1-8d7c-96b1253c8f81",
        )
        assert with_sid.data["session_id"] == "019f554a-50f8-7cd1-8d7c-96b1253c8f81"
        without = capture_dispatch_attempted(store, node="n1", lane="242", prompt="p")
        assert "session_id" not in without.data

    def test_stage_is_carried_and_optional(self, store):
        with_stage = capture_dispatch_attempted(
            store, node="n1", lane="241", prompt="p", stage="impl"
        )
        assert with_stage.data["stage"] == "impl"
        without = capture_dispatch_attempted(store, node="n1", lane="242", prompt="p")
        assert "stage" not in without.data

    def test_logical_dispatch_carries_latest_stage(self, store):
        capture_dispatch_attempted(
            store, node="n1", lane="241", prompt="p", stage="impl"
        )
        capture_dispatch_attempted(
            store, node="n1", lane="241", prompt="p2", stage="review"
        )
        dispatch = logical_dispatches(store.project_node("n1").events)[0]
        assert dispatch.attempts == 2
        assert dispatch.stage == "review"  # latest attempt wins

    def test_logical_dispatch_stage_none_when_unstaged(self, store):
        capture_dispatch_attempted(store, node="n1", lane="241", prompt="p")
        assert logical_dispatches(store.project_node("n1").events)[0].stage is None

    def test_redispatch_reopens_terminal_outcome(self, store):
        # A new attempt reopens the dispatch: a re-dispatch after RELEASED reads
        # open again (matches frontier._dispatch_state), so both projections
        # agree on the open/closed split.
        capture_dispatch_attempted(
            store, node="n1", lane="241", prompt="p", stage="impl"
        )
        reconcile_dispatch(store, node="n1", lane="241", attempt=1, outcome="RELEASED")
        assert (
            logical_dispatches(store.project_node("n1").events)[0].latest_outcome
            == "RELEASED"
        )
        capture_dispatch_attempted(
            store, node="n1", lane="241", prompt="p2", stage="impl"
        )
        assert (
            logical_dispatches(store.project_node("n1").events)[0].latest_outcome
            is None
        )  # reopened

    def test_reconcile_rejects_result_for_older_attempt(self, store):
        capture_dispatch_attempted(store, node="n1", lane="241", prompt="p1")
        reconcile_dispatch(
            store, node="n1", lane="241", attempt=1, outcome="worker_terminal"
        )
        capture_dispatch_attempted(store, node="n1", lane="241", prompt="p2")

        with pytest.raises(CaptureError, match="stale dispatch result"):
            reconcile_dispatch(
                store,
                node="n1",
                lane="241",
                attempt=1,
                outcome="worker_terminal",
            )

        dispatch = logical_dispatches(store.project_node("n1").events)[0]
        assert dispatch.attempts == 2
        assert dispatch.latest_outcome is None

    def test_unsent_retry_does_not_hide_and_terminal_old_delivery_can_close(
        self, store
    ):
        capture_dispatch_attempted(store, node="n1", lane="241", prompt="p1")
        reconcile_dispatch(
            store,
            node="n1",
            lane="241",
            attempt=1,
            outcome="dispatch_delivered",
        )
        capture_dispatch_attempted(store, node="n1", lane="241", prompt="p2")
        reconcile_dispatch(
            store,
            node="n1",
            lane="241",
            attempt=2,
            outcome="positively_unsent",
        )

        dispatch = logical_dispatches(store.project_node("n1").events)[0]
        assert dispatch.attempts == 1
        assert dispatch.latest_outcome == "dispatch_delivered"
        assert [item.node for item in open_dispatches_for_lane(store, "241")] == ["n1"]

        with pytest.raises(CaptureError, match="stale dispatch result"):
            reconcile_dispatch(
                store,
                node="n1",
                lane="241",
                attempt=1,
                outcome="positively_unsent",
            )
        reconcile_dispatch(
            store,
            node="n1",
            lane="241",
            attempt=1,
            outcome="worker_terminal",
        )
        dispatch = logical_dispatches(store.project_node("n1").events)[0]
        assert dispatch.attempts == 2
        assert dispatch.latest_outcome == "positively_unsent"
        assert open_dispatches_for_lane(store, "241") == ()

    def test_open_dispatches_for_lane_tracks_open_closed(self, store):
        from orch.capture import open_dispatches_for_lane

        capture_dispatch_attempted(
            store, node="n1", lane="cm", prompt="p", stage="impl"
        )
        assert [d.node for d in open_dispatches_for_lane(store, "cm")] == ["n1"]
        reconcile_dispatch(store, node="n1", lane="cm", attempt=1, outcome="RELEASED")
        assert open_dispatches_for_lane(store, "cm") == ()  # closed drops out
        capture_dispatch_attempted(
            store, node="n1", lane="cm", prompt="p2", stage="impl"
        )
        assert [d.node for d in open_dispatches_for_lane(store, "cm")] == [
            "n1"
        ]  # reopened

    def test_unattributed_refused_in_binding_mode(self, store):
        graph = json.loads(store.graph_path.read_text())
        graph["authority"] = {"binding": True}
        store.graph_path.write_text(json.dumps(graph, sort_keys=True))
        with pytest.raises(CaptureError, match="binding"):
            capture_dispatch_attempted(
                store, node=UNATTRIBUTED_NODE, lane="241", prompt="p"
            )

    def test_reconcile_validates_outcome(self, store):
        with pytest.raises(CaptureError):
            reconcile_dispatch(store, node="n1", lane="241", attempt=1, outcome="MAYBE")


class TestClaimVerb:
    def test_copied_author_cannot_replace_missing_runtime_lease(
        self, store, monkeypatch, tmp_path
    ):
        monkeypatch.chdir(tmp_path)
        rc = cli.main(
            [
                "claim",
                "n1",
                "--type",
                "work_done",
                "--author",
                "lane-241",
                "--data",
                '{"stage": "impl", "commits": ["deadbeef"]}',
                "--store",
                str(store.root),
            ]
        )
        assert rc == 2
        assert all(e.type != "work_done" for e in store.project_node("n1").events)

    def test_claim_to_unregistered_node_fails_closed(self, store):
        rc = cli.main(
            [
                "claim",
                "ghost",
                "--type",
                "work_done",
                "--author",
                "lane-241",
                "--store",
                str(store.root),
            ]
        )
        assert rc == 2


class TestSliceCapture:
    """Slice membership on dispatch captures (self-steering U2)."""

    def test_slice_nodes_carried_on_dispatch(self, store):
        spawn(store, "n2", initial_state=NodeState.DISPATCHABLE)
        event = capture_dispatch_attempted(
            store, node="n1", lane="241", prompt="p", slice_nodes=["n1", "n2"]
        )
        assert event.data["slice"] == ["n1", "n2"]

    def test_slice_absent_when_not_passed(self, store):
        event = capture_dispatch_attempted(store, node="n1", lane="241", prompt="p")
        assert "slice" not in event.data

    def test_slice_must_contain_its_own_node(self, store):
        # a capture whose slice omits its node is a wiring bug, refuse (RULE 1)
        with pytest.raises(CaptureError):
            capture_dispatch_attempted(
                store, node="n1", lane="241", prompt="p", slice_nodes=["n2"]
            )

    def test_fleet_multi_node_slice_refuses_ambiguous_runtime_binding(
        self, fleet_env, store
    ):
        spawn(store, "n2", initial_state=NodeState.DISPATCHABLE)
        fleet_env["screen"].write_text(f"{PROMPT}\nWorking (0m 5s) esc to interrupt\n")
        proc = run_fleet(fleet_env, store, node_arg=("--node", "241=n1,n2"))
        assert proc.returncode == 2
        assert "exactly one leased checkout" in proc.stderr
        for node in ("n1", "n2"):
            events = store.project_node(node).events
            attempted = [e for e in events if e.type == "dispatch_attempted"]
            assert attempted == []
        assert fleet_env["log"].read_text() == ""

    def test_fleet_single_node_records_singleton_slice(self, fleet_env, store):
        fleet_env["screen"].write_text(f"{PROMPT}\nWorking (0m 5s) esc to interrupt\n")
        proc = run_fleet(fleet_env, store)
        assert proc.returncode == 0, proc.stderr
        attempted = [
            e for e in store.project_node("n1").events if e.type == "dispatch_attempted"
        ]
        assert attempted[0].data["slice"] == ["n1"]

    def test_fleet_empty_node_list_refused(self, fleet_env, store):
        proc = run_fleet(fleet_env, store, node_arg=("--node", "241="))
        assert proc.returncode != 0


class TestStageDispatch:
    """--stage: render + route + capture through the real fleet seam (U9)."""

    def _assign(self, store, template="docs"):
        from orch.stages import assign_template

        assign_template(store, "n1", template)

    def test_stage_dispatch_renders_routes_and_captures(self, fleet_env, store):
        self._assign(store)
        proc = run_fleet(
            fleet_env,
            store,
            "--stage",
            "impl",
            "--no-verify",
        )
        assert proc.returncode == 0, proc.stderr
        events = store.project_node("n1").events
        attempted = [e for e in events if e.type == "dispatch_attempted"][-1]
        assert attempted.data["prompt"].startswith("# Implementation dispatch")
        assert PROMPT in attempted.data["prompt"]  # context slot carries it
        assert f"Store: {store.root}" in attempted.data["prompt"]  # literal path
        assert attempted.data["slice"] == ["n1"]
        assert attempted.data["stage"] == "impl"  # dispatch stage captured (U1)
        version = attempted.data["template_version"]
        assert len(version) == 64
        source = (SKILL_DIR / "prompts" / "impl.md").read_bytes()
        import hashlib

        assert version == hashlib.sha256(source).hexdigest()

    def test_in_flight_release_refuses_before_execution_lease(self, fleet_env, store):
        self._assign(store)
        codex = Path(fleet_env["env"]["PATH"].split(os.pathsep)[0]) / "codex"
        codex.write_text(
            codex.read_text(encoding="utf-8").replace(
                '"version":"0.10.23"', '"version":"0.0.1"'
            ),
            encoding="utf-8",
        )

        proc = run_fleet(fleet_env, store, "--stage", "impl", "--no-verify")

        assert proc.returncode == 2
        assert "release in flight:" in proc.stderr
        assert "before lease creation" in proc.stderr
        assert not any(
            event.type == "execution_lease" for event in store.project_node("n1").events
        )

    def test_routed_profile_is_advisory_not_a_lane_gate(self, fleet_env, store):
        # cmux-fleet cannot know which launcher lane 241 runs, so a routed
        # group of 'cm' does NOT gate the send -- not in shadow, not post-bind.
        self._assign(store)
        from orch.tests.operator_helpers import approve_authority_bind

        approve_authority_bind(store, proof_report="docs/proof.md")
        proc = run_fleet(fleet_env, store, "--stage", "impl", "--no-verify")
        assert proc.returncode == 0, proc.stderr
        assert "refused" not in proc.stderr.lower()

    def test_stage_without_route_aborts_before_any_capture(self, fleet_env, store):
        # n1 has no class template assigned -> routing refuses -> no capture,
        # no cmux call (fail-closed ahead of the seam)
        proc = run_fleet(fleet_env, store, "--stage", "impl", "--no-verify")
        assert proc.returncode == 2
        assert "routing refused" in proc.stderr
        events = store.project_node("n1").events
        assert not any(e.type == "dispatch_attempted" for e in events)
        assert fleet_env["log"].read_text() == ""

    def test_stage_lane_without_node_mapping_aborts(self, fleet_env, store):
        # --stage set but the targeted lane carries no --node: fail closed
        # before any capture rather than an unrouted 'unattributed' send.
        self._assign(store)
        proc = run_fleet(
            fleet_env, store, "--stage", "impl", "--no-verify", node_arg=()
        )
        assert proc.returncode == 2
        assert "no --node mapping" in proc.stderr
        assert fleet_env["log"].read_text() == ""

    def test_stage_requires_orch_store(self, fleet_env, store):
        import subprocess as sp

        proc = sp.run(
            [
                sys.executable,
                str(FLEET),
                "--config",
                str(fleet_env["config"]),
                "send",
                "--lanes",
                "241",
                "--prompt",
                PROMPT,
                "--settle",
                "0",
                "--tries",
                "1",
                "--stage",
                "impl",
                "--no-verify",
                "--node",
                "241=n1",
            ],
            capture_output=True,
            text=True,
            env=fleet_env["env"],
            timeout=60,
        )
        assert proc.returncode == 2
        assert "--orch-store" in proc.stderr


OLD_TS = "2020-01-01T00:00:00.000000Z"


def _stale_dispatch(store, node, lane):
    from unittest.mock import patch

    with patch("orch.store.now_ts", return_value=OLD_TS):
        capture_dispatch_attempted(store, node=node, lane=lane, prompt="stale")


class TestReconcileObserved:
    """Screen idleness is diagnostic and never releases capacity by itself."""

    def test_stale_idle_lane_is_recorded_but_remains_open(self, store):
        spawn(store, "n2", initial_state=NodeState.DISPATCHABLE)
        _stale_dispatch(store, "n1", "cm")  # dead lane
        capture_dispatch_attempted(store, node="n2", lane="cy", prompt="p")  # fresh
        observed = reconcile_observed(store, idle_lanes=["cm", "cy"])
        assert observed == [("n1", "cm")]  # only the stale one
        from orch.capture import logical_dispatches

        assert (
            logical_dispatches(store.project_node("n1").events)[0].latest_outcome
            == "worker_idle"
        )
        assert open_dispatches_for_lane(store, "cm")
        assert (
            logical_dispatches(store.project_node("n2").events)[0].latest_outcome
            is None
        )

    def test_include_fresh_records_idle_but_does_not_release(self, store):
        capture_dispatch_attempted(store, node="n1", lane="cm", prompt="p")
        assert reconcile_observed(store, idle_lanes=["cm"]) == []
        observed = reconcile_observed(store, idle_lanes=["cm"], require_stale=False)
        assert observed == [("n1", "cm")]
        assert open_dispatches_for_lane(store, "cm")

    def test_observation_ignores_already_terminal_dispatch(self, store):
        _stale_dispatch(store, "n1", "cm")
        reconcile_dispatch(
            store, node="n1", lane="cm", attempt=1, outcome="NOT-WORKING"
        )
        assert reconcile_observed(store, idle_lanes=["cm"]) == []

    def test_lane_not_observed_idle_is_left(self, store):
        _stale_dispatch(store, "n1", "cm")  # stale but NOT in the idle list
        assert reconcile_observed(store, idle_lanes=["cy"]) == []

    def test_cli_reconcile_observed_records_idle_without_release(self, store):
        capture_dispatch_attempted(store, node="n1", lane="cm", prompt="p")
        rc = cli.main(
            [
                "reconcile-observed",
                "--idle",
                "cm",
                "--include-fresh",
                "--store",
                str(store.root),
            ]
        )
        assert rc == 0
        from orch.capture import logical_dispatches

        assert (
            logical_dispatches(store.project_node("n1").events)[0].latest_outcome
            == "worker_idle"
        )
        assert open_dispatches_for_lane(store, "cm")

    def test_fleet_sweep_reconcile_does_not_release_screen_idle_lane(
        self, fleet_env, store
    ):
        _stale_dispatch(store, "n1", "241")
        fleet_env["screen"].write_text("")  # not Working -> IDLE
        proc = subprocess.run(
            [
                sys.executable,
                str(FLEET),
                "--config",
                str(fleet_env["config"]),
                "sweep",
                "241",
                "--reconcile",
                "--orch-store",
                str(store.root),
            ],
            capture_output=True,
            text=True,
            env=fleet_env["env"],
            timeout=60,
        )
        assert proc.returncode != 0  # a lane was idle
        assert "IDLE" in proc.stdout
        from orch.capture import logical_dispatches

        assert (
            logical_dispatches(store.project_node("n1").events)[0].latest_outcome
            == "worker_idle"
        )
        assert open_dispatches_for_lane(store, "241")

    def test_only_explicit_terminal_state_releases_capacity(self, store):
        capture_dispatch_attempted(store, node="n1", lane="cm", prompt="p")
        reconcile_dispatch(
            store, node="n1", lane="cm", attempt=1, outcome="worker_started"
        )
        assert open_dispatches_for_lane(store, "cm")
        reconcile_dispatch(
            store, node="n1", lane="cm", attempt=1, outcome="worker_terminal"
        )
        assert open_dispatches_for_lane(store, "cm") == ()


class TestLaneOutcome:
    """A lane's explicit non-completion claim (blocked/transferred/cancelled)."""

    def test_records_outcome_with_reason(self, store):
        event = record_lane_outcome(
            store, node="n1", outcome="blocked", reason="waiting on U1"
        )
        assert event.type == "lane_outcome"
        assert event.data["outcome"] == "blocked"
        assert event.data["reason"] == "waiting on U1"
        assert event.authority.value == "claim"

    def test_all_known_outcomes_accepted(self, store):
        for outcome in ("blocked", "transferred", "cancelled"):
            event = record_lane_outcome(store, node="n1", outcome=outcome, reason="r")
            assert event.data["outcome"] == outcome

    def test_empty_reason_fails_closed(self, store):
        with pytest.raises(CaptureError, match="non-empty reason"):
            record_lane_outcome(store, node="n1", outcome="blocked", reason="  ")

    def test_unknown_outcome_fails_closed(self, store):
        with pytest.raises(CaptureError, match="unknown lane outcome"):
            record_lane_outcome(store, node="n1", outcome="done", reason="r")

    def test_cli_lane_outcome_verb(self, store):
        rc = cli.main(
            [
                "lane-outcome",
                "n1",
                "--outcome",
                "transferred",
                "--reason",
                "handed to cy",
                "--store",
                str(store.root),
            ]
        )
        assert rc == 0
        events = store.project_node("n1").events
        outcome = [e for e in events if e.type == "lane_outcome"][-1]
        assert outcome.data["outcome"] == "transferred"

    def test_cli_lane_outcome_requires_reason(self, store):
        with pytest.raises(SystemExit):  # argparse rejects missing --reason
            cli.main(
                [
                    "lane-outcome",
                    "n1",
                    "--outcome",
                    "blocked",
                    "--store",
                    str(store.root),
                ]
            )
