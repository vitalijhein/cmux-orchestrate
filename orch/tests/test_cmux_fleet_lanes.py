"""Lane-registry resolution, mutation, and store propagation (U6).

Precedence: CMUX_LANES env > project .orchestration/lanes.json (cwd walk) >
the plugin default next to the script. cmux-fleet imports only its stdlib-only
lane contract; its resolver is the self-contained twin of
orch.store_resolve.resolve_project_file, so this test loads the script by path
and exercises the resolver with injected cwd/env.
"""

import importlib.util
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time

import pytest

FLEET_PATH = Path(__file__).resolve().parents[2] / "cmux-fleet.py"


@pytest.fixture(scope="module")
def fleet():
    spec = importlib.util.spec_from_file_location("cmux_fleet", FLEET_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_lanes(cwd: Path) -> Path:
    d = cwd / ".orchestration"
    d.mkdir(parents=True, exist_ok=True)
    target = d / "lanes.json"
    target.write_text(
        json.dumps({"schema_version": 1, "lanes": {}, "groups": {}}),
        encoding="utf-8",
    )
    return target


def _runtime_lanes(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "lanes": {
                    "1": {
                        "workspace": "workspace:66",
                        "surface": "surface:1",
                        "pane": "",
                    }
                },
                "groups": {"all": ["1"]},
            }
        ),
        encoding="utf-8",
    )
    return path


def test_env_override_wins(fleet, tmp_path):
    proj = tmp_path / "repo"
    _write_lanes(proj)
    result = fleet._resolve_lanes_config(
        cwd=str(proj), env={"CMUX_LANES": "/env/lanes.json"}
    )
    assert result == "/env/lanes.json"


def test_project_lanes_in_cwd(fleet, tmp_path):
    proj = tmp_path / "repo"
    target = _write_lanes(proj)
    result = fleet._resolve_lanes_config(cwd=str(proj), env={})
    assert result == str(target)


def test_project_lanes_in_ancestor(fleet, tmp_path):
    proj = tmp_path / "repo"
    deep = proj / "src" / "pkg"
    deep.mkdir(parents=True)
    target = _write_lanes(proj)
    result = fleet._resolve_lanes_config(cwd=str(deep), env={})
    assert result == str(target)


def test_falls_to_plugin_default(fleet, tmp_path):
    work = tmp_path / "nowhere"
    work.mkdir()
    result = fleet._resolve_lanes_config(cwd=str(work), env={})
    assert result == str(FLEET_PATH.parent / "lanes.default.json")


def test_discovery_does_not_override_explicit_default_destination(fleet):
    default = str(FLEET_PATH.parent / "lanes.default.json")
    assert (
        fleet._resolve_discovery_config(cwd="/unused", env={"CMUX_LANES": default})
        == default
    )


def test_malformed_lanes_registry_fails_closed(fleet, tmp_path):
    # Resolution finds the file; the parser (load_cfg) must fail closed on torn
    # content with a typed error, parity with routing/prompts/job-api.
    bad = tmp_path / "lanes.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(fleet.LanesConfigError):
        fleet.load_cfg(str(bad))


def test_deleted_cwd_falls_to_plugin_default(fleet, monkeypatch):
    # cwd removed out from under the process: os.getcwd() raises; resolution must
    # fall to the shipped default rather than crash the import.
    def boom():
        raise FileNotFoundError("cwd gone")

    monkeypatch.setattr(fleet.os, "getcwd", boom)
    assert fleet._resolve_lanes_config(env={}) == str(
        FLEET_PATH.parent / "lanes.default.json"
    )


def test_walk_parity_with_resolve_project_file(fleet, tmp_path):
    # The cmux-fleet stdlib walk is a hand-maintained twin of
    # orch.store_resolve.resolve_project_file; pin that they agree so the two
    # cannot silently drift.
    from orch.store_resolve import resolve_project_file

    proj = tmp_path / "repo"
    deep = proj / "src" / "pkg"
    deep.mkdir(parents=True)
    target = _write_lanes(proj)
    assert (
        Path(fleet._resolve_lanes_config(cwd=str(deep), env={}))
        == resolve_project_file(deep, "lanes.json")
        == target
    )
    # absence: fleet -> plugin default, resolve_project_file -> None (both "no override")
    empty = tmp_path / "nowhere"
    empty.mkdir()
    assert fleet._resolve_lanes_config(cwd=str(empty), env={}) == str(
        FLEET_PATH.parent / "lanes.default.json"
    )
    assert resolve_project_file(empty, "lanes.json") is None


@pytest.mark.parametrize(
    "document",
    [
        {"schema_version": 1, "lanes": [], "groups": {}},
        {"schema_version": 1, "lanes": {}, "groups": {}, "extra": True},
        {
            "schema_version": 1,
            "lanes": {"1": {"workspace": "workspace:66", "surface": "surface:1"}},
            "groups": {"all": ["missing"]},
        },
    ],
)
def test_load_cfg_rejects_contract_violations(fleet, tmp_path, document):
    path = tmp_path / "lanes.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(fleet.LanesConfigError, match=str(path)):
        fleet.load_cfg(str(path))


def test_duplicate_transport_coordinates_fail_before_cmux_mutation(
    fleet, tmp_path, monkeypatch
):
    path = tmp_path / "lanes.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "lanes": {
                    "first": {
                        "workspace": "workspace:66",
                        "surface": "surface:1",
                        "role": "control",
                    },
                    "alias": {
                        "workspace": "workspace:66",
                        "surface": "surface:1",
                        "role": "control",
                    },
                },
                "groups": {"all": ["first", "alias"]},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        fleet,
        "_cmux",
        lambda *args, **kwargs: pytest.fail("duplicate registry must not touch cmux"),
    )

    with pytest.raises(fleet.LanesConfigError, match="share transport coordinate"):
        fleet.main(
            [
                "--config",
                str(path),
                "notify",
                "--lanes",
                "first",
                "--prompt",
                "must not send",
            ]
        )


def test_save_cfg_rejects_invalid_candidate_without_changing_bytes(fleet, tmp_path):
    path = _runtime_lanes(tmp_path / "lanes.json")
    before = path.read_bytes()

    with pytest.raises(fleet.LanesConfigError):
        fleet.save_cfg({"schema_version": 1, "lanes": [], "groups": {}}, str(path))

    assert path.read_bytes() == before


def test_save_cfg_rejects_malformed_existing_bytes_even_for_valid_candidate(
    fleet, tmp_path
):
    path = tmp_path / "lanes.json"
    before = b"{torn existing registry"
    path.write_bytes(before)

    with pytest.raises(fleet.LanesConfigError, match=str(path)):
        fleet.save_cfg({"schema_version": 1, "lanes": {}, "groups": {}}, str(path))

    assert path.read_bytes() == before


def test_atomic_publish_failure_preserves_prior_bytes_and_releases_lock(
    fleet, tmp_path, monkeypatch
):
    path = _runtime_lanes(tmp_path / "lanes.json")
    before = path.read_bytes()
    candidate = fleet.load_cfg(str(path))
    candidate["groups"]["workspace66"] = ["1"]
    monkeypatch.setattr(
        fleet.os,
        "replace",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("interrupted publish")),
    )

    with pytest.raises(OSError, match="interrupted publish"):
        fleet.save_cfg(candidate, str(path))

    assert path.read_bytes() == before
    assert not Path(f"{path}.lock").exists()


def test_discovery_rejects_any_destination_inside_plugin_root(fleet):
    with pytest.raises(fleet.LanesConfigError, match="plugin/cache"):
        fleet.discover(
            ["workspace:66"], str(FLEET_PATH.parent / "private-lanes.json"), True
        )


def test_discover_refuses_malformed_existing_registry_without_cmux_or_write(
    fleet, tmp_path, monkeypatch
):
    path = tmp_path / "lanes.json"
    original = b"{torn registry"
    path.write_bytes(original)
    monkeypatch.setattr(
        fleet,
        "_cmux",
        lambda *args, **kwargs: pytest.fail("cmux must not run before validation"),
    )

    with pytest.raises(fleet.LanesConfigError):
        fleet.discover(["workspace:66"], str(path), merge=False)

    assert path.read_bytes() == original


def test_discover_refuses_symlink_destination_without_changing_target(
    fleet, tmp_path, monkeypatch
):
    actual = _runtime_lanes(tmp_path / "actual.json")
    link = tmp_path / "lanes.json"
    link.symlink_to(actual)
    before = actual.read_bytes()
    monkeypatch.setattr(
        fleet,
        "_cmux",
        lambda *args, **kwargs: pytest.fail("cmux must not run for unsafe target"),
    )

    with pytest.raises(fleet.LanesConfigError, match="symlink"):
        fleet.discover(["workspace:66"], str(link), merge=True)

    assert actual.read_bytes() == before


def test_discover_refuses_unowned_lock_without_changing_bytes(
    fleet, tmp_path, monkeypatch
):
    path = _runtime_lanes(tmp_path / "lanes.json")
    before = path.read_bytes()
    Path(f"{path}.lock").mkdir()
    monkeypatch.setattr(
        fleet,
        "_cmux",
        lambda *args, **kwargs: pytest.fail("cmux must not run without the lock"),
    )

    with pytest.raises(fleet.LanesConfigError, match="ownership"):
        fleet.discover(["workspace:66"], str(path), merge=True)

    assert path.read_bytes() == before


def test_discover_atomically_writes_valid_registry(fleet, tmp_path, monkeypatch):
    path = tmp_path / "project" / ".orchestration" / "lanes.json"
    tree = subprocess.CompletedProcess(
        ["cmux", "tree"],
        0,
        'pane pane:7\n  surface surface:11 [terminal] "Codex"\n',
        "",
    )
    monkeypatch.setattr(fleet, "_cmux", lambda *args, **kwargs: tree)

    fleet.discover(["workspace:66"], str(path), merge=True)

    assert fleet.load_cfg(str(path)) == {
        "schema_version": 2,
        "lanes": {
            "11": {
                "workspace": "workspace:66",
                "surface": "surface:11",
                "pane": "pane:7",
                "role": "control",
            }
        },
        "groups": {"workspace66": ["11"], "all": ["11"]},
    }


def test_checked_parent_replacement_cannot_redirect_publish(
    fleet, tmp_path, monkeypatch
):
    parent = tmp_path / "project"
    parked_parent = tmp_path / "project-before-race"
    outside = tmp_path / "outside"
    outside.mkdir()
    path = _runtime_lanes(parent / "lanes.json")
    outside_target = _runtime_lanes(outside / "lanes.json")
    outside_before = outside_target.read_bytes()
    candidate = fleet.load_cfg(str(path))
    candidate["groups"]["workspace66"] = ["1"]
    real_replace = fleet.os.replace
    raced = False

    def replace_after_parent_swap(src, dst, *args, **kwargs):
        nonlocal raced
        if not raced:
            raced = True
            parent.rename(parked_parent)
            parent.symlink_to(outside, target_is_directory=True)
            # The old path-based implementation can now be redirected if an
            # attacker supplies a staging entry with the observed basename.
            if not kwargs.get("src_dir_fd"):
                Path(src).write_text("{}\n", encoding="utf-8")
        return real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(fleet.os, "replace", replace_after_parent_swap)

    with pytest.raises(fleet.LanesConfigError, match="parent.*changed"):
        fleet.save_cfg(candidate, str(path))

    assert outside_target.read_bytes() == outside_before


def test_live_lock_is_diagnosable_and_crashed_owner_is_safely_reclaimed(
    fleet, tmp_path
):
    path = _runtime_lanes(tmp_path / "lanes.json")
    ready = tmp_path / "lock-held"
    child = r"""
import importlib.util
from pathlib import Path
import sys
import time

spec = importlib.util.spec_from_file_location("fleet_lock_child", sys.argv[1])
fleet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fleet)

def hold_publish(*args, **kwargs):
    Path(sys.argv[3]).write_text("ready", encoding="utf-8")
    time.sleep(60)

fleet._atomic_replace_cfg = hold_publish
fleet.save_cfg(fleet.load_cfg(sys.argv[2]), sys.argv[2])
"""
    proc = subprocess.Popen(
        [sys.executable, "-c", child, str(FLEET_PATH), str(path), str(ready)]
    )
    try:
        deadline = time.monotonic() + 5
        while not ready.exists() and proc.poll() is None:
            if time.monotonic() >= deadline:
                pytest.fail("lock-owning subprocess did not become ready")
            time.sleep(0.02)

        with pytest.raises(fleet.LanesConfigError, match=r"live.*pid=.*\d+"):
            fleet.save_cfg(fleet.load_cfg(str(path)), str(path))

        proc.kill()
        proc.wait(timeout=5)
        assert Path(f"{path}.lock").exists()

        candidate = fleet.load_cfg(str(path))
        candidate["groups"]["workspace66"] = ["1"]
        fleet.save_cfg(candidate, str(path))
        assert fleet.load_cfg(str(path))["groups"]["workspace66"] == ["1"]
        assert not Path(f"{path}.lock").exists()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_default_registry_is_non_dispatchable_even_for_inline_lane(fleet, monkeypatch):
    monkeypatch.setattr(
        fleet,
        "_dispatch",
        lambda *args, **kwargs: pytest.fail("immutable default must not dispatch"),
    )
    with pytest.raises(fleet.LanesConfigError, match="read-only"):
        fleet.main(
            [
                "--config",
                str(FLEET_PATH.parent / "lanes.default.json"),
                "send",
                "--lanes",
                "66:241",
                "--prompt",
                "hello",
                "--no-verify",
            ]
        )


def test_default_registry_is_not_a_discovery_destination(fleet, monkeypatch):
    monkeypatch.setattr(
        fleet,
        "_cmux",
        lambda *args, **kwargs: pytest.fail("immutable default must not discover"),
    )
    with pytest.raises(fleet.LanesConfigError, match="read-only"):
        fleet.main(
            [
                "--config",
                str(FLEET_PATH.parent / "lanes.default.json"),
                "discover",
                "workspace:66",
            ]
        )


def test_first_discover_creates_safe_project_owned_registry(
    fleet, tmp_path, monkeypatch
):
    project = tmp_path / "clean-project"
    project.mkdir()
    monkeypatch.chdir(project)
    monkeypatch.delenv("CMUX_LANES", raising=False)
    tree = subprocess.CompletedProcess(
        ["cmux", "tree"],
        0,
        'pane pane:7\n  surface surface:11 [terminal] "Codex"\n',
        "",
    )
    monkeypatch.setattr(fleet, "_cmux", lambda *args, **kwargs: tree)

    assert fleet.main(["discover", "workspace:66"]) == 0

    target = project / ".orchestration" / "lanes.json"
    assert target.is_file()
    assert fleet.load_cfg(str(target))["groups"]["all"] == ["11"]
    assert (FLEET_PATH.parent / "lanes.default.json").read_text() == (
        '{\n  "schema_version": 2,\n  "lanes": {},\n  "groups": {}\n}\n'
    )


@pytest.mark.parametrize(
    ("state", "payload_store", "expected"),
    [
        ("resolved", "/tmp/orch-store", "/tmp/orch-store"),
        ("absent", None, None),
        ("parked", None, None),
    ],
)
def test_send_resolves_orch_store_once_and_propagates_state(
    fleet, tmp_path, monkeypatch, state, payload_store, expected
):
    config = _runtime_lanes(tmp_path / ".orchestration" / "lanes.json")
    calls = []
    payload = {"state": state, "source": "test"}
    if payload_store is not None:
        payload["store"] = payload_store

    def fake_orch(args, stdin_text=None):
        calls.append((args, stdin_text))
        return subprocess.CompletedProcess(args, 0, json.dumps(payload), "")

    dispatched = []
    monkeypatch.setattr(fleet, "_orch", fake_orch)
    monkeypatch.setattr(
        fleet,
        "_dispatch",
        lambda *args, **kwargs: dispatched.append(kwargs) or 0,
    )

    assert (
        fleet.main(
            [
                "--config",
                str(config),
                "send",
                "--lanes",
                "1",
                "--prompt",
                "hello",
                "--no-verify",
            ]
        )
        == 0
    )
    assert calls == [(["resolve-store", "--json"], None)]
    assert dispatched[0]["orch_store"] == expected


def test_broken_orch_store_resolution_fails_before_dispatch(
    fleet, tmp_path, monkeypatch
):
    config = _runtime_lanes(tmp_path / ".orchestration" / "lanes.json")
    calls = []

    def fake_orch(args, stdin_text=None):
        calls.append(args)
        return subprocess.CompletedProcess(
            args,
            0,
            json.dumps(
                {"state": "broken", "source": "project", "error": "bad binding"}
            ),
            "",
        )

    monkeypatch.setattr(fleet, "_orch", fake_orch)
    monkeypatch.setattr(
        fleet,
        "_dispatch",
        lambda *args, **kwargs: pytest.fail("broken binding must fail closed"),
    )

    with pytest.raises(fleet.LanesConfigError, match="bad binding"):
        fleet.main(
            [
                "--config",
                str(config),
                "send",
                "--lanes",
                "1",
                "--prompt",
                "hello",
                "--no-verify",
            ]
        )

    assert calls == [["resolve-store", "--json"]]


def test_sweep_resolves_once_and_propagates_store_to_reconciliation(
    fleet, tmp_path, monkeypatch
):
    config = _runtime_lanes(tmp_path / ".orchestration" / "lanes.json")
    calls = []

    def fake_orch(args, stdin_text=None):
        calls.append(args)
        if args == ["resolve-store", "--json"]:
            return subprocess.CompletedProcess(
                args,
                0,
                json.dumps(
                    {"state": "resolved", "source": "project", "store": "/shared"}
                ),
                "",
            )
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(fleet, "_orch", fake_orch)
    monkeypatch.setattr(
        fleet,
        "observe_screen",
        lambda *args: ("idle", subprocess.CompletedProcess(args, 0, "idle", "")),
    )

    assert fleet.main(["--config", str(config), "sweep", "1", "--reconcile"]) == 1
    assert calls.count(["resolve-store", "--json"]) == 1
    reconciliation = [args for args in calls[1:] if args[0] != "resolve-store"]
    assert reconciliation
    assert all(args[-2:] == ["--store", "/shared"] for args in reconciliation)


def test_sweep_reports_failed_screen_read_as_unknown(fleet, tmp_path, monkeypatch, capsys):
    cfg = json.loads(_runtime_lanes(tmp_path / "lanes.json").read_text())
    monkeypatch.setattr(
        fleet,
        "_cmux",
        lambda *args: subprocess.CompletedProcess(args, 124, "", "read timed out"),
    )

    assert fleet.sweep(cfg, ["1"]) == 2
    output = capsys.readouterr().out
    assert "1: UNKNOWN (read timed out)" in output
    assert "1: IDLE" not in output


def test_fleet_help_keeps_idle_and_default_policy_fail_closed(fleet, capsys):
    with pytest.raises(SystemExit) as stopped:
        fleet.main(["sweep", "--help"])
    assert stopped.value.code == 0
    sweep_help = capsys.readouterr().out
    assert "worker_idle without releasing capacity" in sweep_help
    assert "worker_terminal or positively_unsent" in sweep_help

    with pytest.raises(SystemExit) as stopped:
        fleet.main(["send", "--help"])
    assert stopped.value.code == 0
    send_help = " ".join(capsys.readouterr().out.split())
    assert "changed-file cardinality is unlimited" in send_help
    assert "permitted_checkout_paths attaches the leased checkout" in send_help


def _monitor_cfg(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "monitor@test.invalid"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.name", "Monitor Tests"],
        check=True,
    )
    (repo / "tracked.txt").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "tracked.txt"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "base"], check=True)
    worker = {
        "workspace": "workspace:84",
        "surface": "surface:387",
        "pane": "",
        "role": "worker",
        "session": {"id": "worker-387", "launch_id": "launch-387"},
        "execution": {
            "mode": "writable",
            "repository_root": str(repo),
            "worktree_root": str(repo),
            "orch_executable": "/plugin/bin/orch",
        },
    }
    control = {
        "workspace": "workspace:84",
        "surface": "surface:397",
        "pane": "",
        "role": "control",
    }
    return {
        "schema_version": 2,
        "lanes": {"387": worker, "397": control},
        "groups": {"workspace84": ["387", "397"], "all": ["387", "397"]},
    }


@pytest.mark.parametrize(
    "screen",
    ["esc to interrupt", "Workingl(6m 07s", "Workingt(6m 54s"],
)
def test_monitor_working_detection_survives_spinner_frames(fleet, screen):
    assert fleet.is_working(screen)


def test_monitor_discovers_workers_only_across_registry(fleet, tmp_path):
    cfg = _monitor_cfg(tmp_path)
    assert fleet._worker_lanes(cfg) == ["387"]
    assert fleet._worker_lanes(cfg, ["workspace84"]) == ["387"]


def test_monitor_debounces_transition_and_emits_branch_tip_independently(
    fleet, tmp_path, monkeypatch, capsys
):
    cfg = _monitor_cfg(tmp_path)
    screens = iter(
        [
            "Workingl(1m 00s",
            "Workingt(1m 01s",
            "prompt",
            "prompt",
        ]
    )
    tips = iter(
        [
            ("orch/unit", "111111111"),
            ("orch/unit", "222222222"),
            ("orch/unit", "222222222"),
            ("orch/unit", "222222222"),
        ]
    )
    monkeypatch.setattr(
        fleet,
        "_cmux",
        lambda *args: subprocess.CompletedProcess(args, 0, next(screens), ""),
    )
    monkeypatch.setattr(fleet, "_lane_branch_tip", lambda entry, **kwargs: next(tips))
    monkeypatch.setattr(fleet, "_frontier_capacity", lambda store: None)

    assert fleet.monitor(cfg, [], orch_store=None, interval=0, max_polls=4) == 0
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [event["event"] for event in events] == ["branch_tip", "pane_transition"]
    assert events[0]["tip"] == "222222222"
    assert events[1]["previous"] == "working"
    assert events[1]["state"] == "idle"


def test_monitor_reports_debounced_physical_vs_dag_divergence_once(
    fleet, tmp_path, monkeypatch, capsys
):
    cfg = _monitor_cfg(tmp_path)
    monkeypatch.setattr(
        fleet,
        "_cmux",
        lambda *args: subprocess.CompletedProcess(args, 0, "Workingx(2m 00s", ""),
    )
    monkeypatch.setattr(fleet, "_lane_branch_tip", lambda entry, **kwargs: None)
    monkeypatch.setattr(fleet, "_frontier_capacity", lambda store: (0, 5))
    monkeypatch.setattr(fleet, "_publish_fleet_observation", lambda *a, **k: None)

    assert fleet.monitor(cfg, [], orch_store="/store", interval=0, max_polls=3) == 0
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert len(events) == 1
    assert (
        events[0]
        | {
            "event": "capacity_divergence",
            "physical_working": 1,
            "dag_busy": 0,
        }
        == events[0]
    )


def test_monitor_branch_tip_prefers_active_lease_checkout(fleet, tmp_path, monkeypatch):
    registry_root = tmp_path / "shared"
    leased_root = tmp_path / "lease"
    registry_root.mkdir()
    leased_root.mkdir()
    entry = {
        "execution": {
            "repository_root": str(registry_root),
            "worktree_root": str(registry_root),
        }
    }
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        if argv[-2:] == ["branch", "--show-current"]:
            return subprocess.CompletedProcess(argv, 0, "ignored-shared\n", "")
        return subprocess.CompletedProcess(argv, 0, "abcdef123\n", "")

    monkeypatch.setattr(
        fleet,
        "_active_lane_checkout",
        lambda store, lane: (str(leased_root), "orch/node-lease"),
    )
    monkeypatch.setattr(fleet.subprocess, "run", fake_run)

    assert fleet._lane_branch_tip(entry, orch_store="/store", lane="387") == (
        "orch/node-lease",
        "abcdef123",
    )
    assert all(argv[2] == str(leased_root) for argv in calls)


def test_monitor_surfaces_read_failure_without_false_idle(
    fleet, tmp_path, monkeypatch, capsys
):
    cfg = _monitor_cfg(tmp_path)
    reads = iter(
        [
            subprocess.CompletedProcess([], 2, "", "surface missing"),
            subprocess.CompletedProcess([], 2, "", "surface missing"),
            subprocess.CompletedProcess([], 0, "Workingx(1m 00s", ""),
            subprocess.CompletedProcess([], 0, "Workingx(1m 01s", ""),
        ]
    )
    monkeypatch.setattr(fleet, "_cmux", lambda *args: next(reads))
    monkeypatch.setattr(fleet, "_lane_branch_tip", lambda entry, **kwargs: None)
    monkeypatch.setattr(fleet, "_frontier_capacity", lambda store: None)

    assert fleet.monitor(cfg, [], orch_store=None, interval=0, max_polls=4) == 0
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [event["event"] for event in events] == [
        "monitor_error",
        "monitor_recovered",
    ]


def test_monitor_publishes_current_read_failure_as_per_lane_unknown(
    fleet, tmp_path, monkeypatch
):
    cfg = _monitor_cfg(tmp_path)
    store = tmp_path / "store"
    failed = subprocess.CompletedProcess([], 2, "", "surface missing")
    monkeypatch.setattr(fleet, "_cmux", lambda *args: failed)
    monkeypatch.setattr(fleet, "_lane_branch_tip", lambda entry, **kwargs: None)
    monkeypatch.setattr(fleet, "_frontier_capacity", lambda store: None)
    monkeypatch.setattr(fleet, "_shared_root_integrity", lambda cfg: {})

    assert fleet.monitor(cfg, [], orch_store=str(store), interval=0, max_polls=1) == 0

    payload = json.loads(
        (store / "runtime" / "fleet-observation.json").read_text(encoding="utf-8")
    )
    assert payload["schema_version"] == 2
    assert payload["lanes"]["387"]["state"] == "unknown"
    assert payload["lanes"]["387"]["observed_at"] <= payload["observed_at"]


def test_monitor_reports_shared_root_breach_once_and_recovery(
    fleet, tmp_path, monkeypatch, capsys
):
    cfg = _monitor_cfg(tmp_path)
    root = cfg["lanes"]["387"]["execution"]["repository_root"]
    observations = iter(
        [
            {root: ("main", ())},
            {root: ("other", (" M shared.py",))},
            {root: ("other", (" M shared.py",))},
            {root: ("main", ())},
        ]
    )
    monkeypatch.setattr(
        fleet,
        "_cmux",
        lambda *args: subprocess.CompletedProcess(args, 0, "Workingx(1m 00s", ""),
    )
    monkeypatch.setattr(fleet, "_lane_branch_tip", lambda *a, **k: None)
    monkeypatch.setattr(fleet, "_frontier_capacity", lambda *a: None)
    monkeypatch.setattr(fleet, "_shared_root_integrity", lambda cfg: next(observations))

    assert fleet.monitor(cfg, [], orch_store=None, interval=0, max_polls=4) == 0
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [event["event"] for event in events] == [
        "shared_root_breach",
        "shared_root_recovered",
    ]
    assert events[0]["root"] == root
    assert events[0]["expected_branch"] == "main"


def test_monitor_does_not_translate_shared_root_probe_failure_to_clean(
    fleet, tmp_path, monkeypatch, capsys
):
    cfg = _monitor_cfg(tmp_path)
    outcomes = iter([OSError("probe unavailable"), OSError("probe unavailable"), {}])

    def probe(_cfg):
        result = next(outcomes)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(
        fleet,
        "_cmux",
        lambda *args: subprocess.CompletedProcess(args, 0, "Workingx(1m 00s", ""),
    )
    monkeypatch.setattr(fleet, "_lane_branch_tip", lambda *a, **k: None)
    monkeypatch.setattr(fleet, "_frontier_capacity", lambda *a: None)
    monkeypatch.setattr(fleet, "_shared_root_integrity", probe)

    assert fleet.monitor(cfg, [], orch_store=None, interval=0, max_polls=3) == 0
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [event["event"] for event in events] == [
        "shared_root_probe_error",
        "shared_root_probe_recovered",
    ]


def test_explicit_orch_store_skips_resolution(fleet, tmp_path, monkeypatch):
    config = _runtime_lanes(tmp_path / ".orchestration" / "lanes.json")
    monkeypatch.setattr(
        fleet,
        "_orch",
        lambda *args, **kwargs: pytest.fail("explicit store must skip resolution"),
    )
    dispatched = []
    monkeypatch.setattr(
        fleet,
        "_dispatch",
        lambda *args, **kwargs: dispatched.append(kwargs) or 0,
    )

    assert (
        fleet.main(
            [
                "--config",
                str(config),
                "send",
                "--lanes",
                "1",
                "--prompt",
                "hello",
                "--no-verify",
                "--orch-store",
                "/explicit/store",
            ]
        )
        == 0
    )
    assert dispatched[0]["orch_store"] == "/explicit/store"


def test_cmux_fleet_launcher_is_executable():
    launcher = FLEET_PATH.parent / "bin" / "cmux-fleet"
    assert launcher.is_file()
    assert launcher.stat().st_mode & os.X_OK


def test_partial_capture_abort_closes_attempt_before_any_binding(fleet, monkeypatch):
    cfg = {
        "schema_version": 2,
        "lanes": {
            "1": {
                "workspace": "workspace:66",
                "surface": "surface:1",
                "role": "control",
            },
            "2": {
                "workspace": "workspace:66",
                "surface": "surface:2",
                "role": "control",
            },
        },
        "groups": {},
    }
    leases = {
        ("1", "n1"): {"lease_id": "lease-1"},
        ("2", "n2"): {"lease_id": "lease-2"},
    }
    first = {("1", "n1"): 1}
    revocations = []
    monkeypatch.setattr(fleet, "_prepare_execution_leases", lambda *a, **k: leases)
    monkeypatch.setattr(fleet, "_bind_worker_sessions", lambda *a, **k: set(leases))
    monkeypatch.setattr(fleet, "_attach_lease_context", lambda targets, *a: targets)
    monkeypatch.setattr(fleet, "_capture_all", lambda *a, **k: (first, False))
    monkeypatch.setattr(fleet, "_abort_captured", lambda *a, **k: set(first))
    monkeypatch.setattr(
        fleet,
        "_revoke_worker_sessions",
        lambda _leases, keys, *, reason, **kwargs: revocations.append(
            (set(keys), reason)
        ),
    )
    monkeypatch.setattr(
        fleet,
        "send_text",
        lambda *args: pytest.fail("cmux transport must not run after partial capture"),
    )

    rc = fleet._dispatch(
        cfg,
        {"1": "one", "2": "two"},
        False,
        0,
        1,
        False,
        orch_store="/store",
        node_map={"1": ["n1"], "2": ["n2"]},
    )

    assert rc == 2
    assert revocations == []


def test_capture_completes_before_binding_and_first_transport(fleet, monkeypatch):
    cfg = {
        "schema_version": 2,
        "lanes": {
            "1": {
                "workspace": "workspace:66",
                "surface": "surface:1",
                "role": "control",
            }
        },
        "groups": {},
    }
    leases = {("1", "n1"): {"lease_id": "lease-1"}}
    order = []
    monkeypatch.setattr(fleet, "_prepare_execution_leases", lambda *a, **k: leases)
    monkeypatch.setattr(
        fleet,
        "_bind_worker_sessions",
        lambda *a, **k: order.append("bind") or set(leases),
    )
    monkeypatch.setattr(fleet, "_attach_lease_context", lambda targets, *a: targets)
    monkeypatch.setattr(
        fleet,
        "_capture_all",
        lambda *a, **k: (order.append("capture") or {("1", "n1"): 1}, True),
    )
    monkeypatch.setattr(
        fleet,
        "send_text",
        lambda *a, **k: (
            order.append("send") or subprocess.CompletedProcess([], 0, "", "")
        ),
    )
    monkeypatch.setattr(
        fleet,
        "send_enter",
        lambda *a, **k: (
            order.append("enter") or subprocess.CompletedProcess([], 0, "", "")
        ),
    )
    monkeypatch.setattr(fleet.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(
        fleet,
        "_reconcile_all",
        lambda *a, **k: order.append("reconcile") or {("1", "n1")},
    )
    monkeypatch.setattr(fleet, "_revoke_worker_sessions", lambda *a, **k: None)

    assert (
        fleet._dispatch(
            cfg,
            {"1": "one"},
            False,
            0,
            1,
            False,
            orch_store="/store",
            node_map={"1": ["n1"]},
        )
        == 0
    )
    assert order.index("capture") < order.index("bind") < order.index("send")


def test_staged_capture_completes_before_fresh_launch_mutation(fleet, monkeypatch):
    cfg = {
        "schema_version": 2,
        "lanes": {
            "1": {
                "workspace": "workspace:66",
                "surface": "surface:1",
                "role": "control",
            }
        },
        "groups": {},
    }
    leases = {("1", "n1"): {"lease_id": "lease-1"}}
    order = []
    monkeypatch.setattr(
        fleet,
        "observe_screen",
        lambda *_args: ("idle", subprocess.CompletedProcess([], 0, "", "")),
    )
    monkeypatch.setattr(
        fleet,
        "_stage_dispatch_prep",
        lambda _nodes, _stage, prompts, _store: (prompts, {}),
    )
    monkeypatch.setattr(fleet, "require_current_orch_executable", lambda *a, **k: None)
    monkeypatch.setattr(fleet, "_prepare_execution_leases", lambda *a, **k: leases)
    monkeypatch.setattr(fleet, "_preflight_stage_hook_carriers", lambda **k: True)
    monkeypatch.setattr(fleet, "_attach_lease_context", lambda targets, *a: targets)
    monkeypatch.setattr(
        fleet,
        "_capture_all",
        lambda *a, **k: (order.append("capture") or {("1", "n1"): 1}, True),
    )
    monkeypatch.setattr(
        fleet,
        "_launch_fresh_worker_sessions",
        lambda *a, **k: order.append("launch") or True,
    )
    monkeypatch.setattr(
        fleet,
        "_bind_worker_sessions",
        lambda *a, **k: order.append("bind") or set(leases),
    )
    monkeypatch.setattr(
        fleet,
        "send_text",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""),
    )
    monkeypatch.setattr(
        fleet,
        "send_enter",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""),
    )
    monkeypatch.setattr(fleet, "landed", lambda *a, **k: True)
    monkeypatch.setattr(
        fleet,
        "observe_screen",
        lambda *args: ("idle", subprocess.CompletedProcess(args, 0, "", "")),
    )
    monkeypatch.setattr(fleet.time, "sleep", lambda *_: None)
    monkeypatch.setattr(fleet, "_reconcile_all", lambda *a, **k: set(leases))
    monkeypatch.setattr(fleet, "_revoke_worker_sessions", lambda *a, **k: None)

    assert (
        fleet._dispatch(
            cfg,
            {"1": "task"},
            False,
            0,
            1,
            False,
            orch_store="/store",
            node_map={"1": ["n1"]},
            stage="impl",
        )
        == 0
    )
    assert order == ["capture", "launch", "bind"]


def test_staged_busy_preflight_leaves_no_lease_or_capture_debris(fleet, monkeypatch):
    cfg = {
        "schema_version": 2,
        "lanes": {
            "1": {
                "workspace": "workspace:66",
                "surface": "surface:1",
                "role": "worker",
            }
        },
        "groups": {},
    }
    monkeypatch.setattr(
        fleet, "_stage_dispatch_prep", lambda *a, **k: ({"1": "task"}, {})
    )
    monkeypatch.setattr(fleet, "require_current_orch_executable", lambda *a, **k: None)
    monkeypatch.setattr(
        fleet,
        "observe_screen",
        lambda *_args: (
            "working",
            subprocess.CompletedProcess([], 0, "Working (2m)", ""),
        ),
    )
    monkeypatch.setattr(
        fleet,
        "_prepare_execution_leases",
        lambda *a, **k: pytest.fail("busy preflight must precede lease preparation"),
    )

    assert (
        fleet._dispatch(
            cfg,
            {"1": "task"},
            False,
            0,
            1,
            True,
            orch_store="/store",
            node_map={"1": ["n1"]},
            stage="impl",
        )
        == 2
    )


def test_staged_dispatch_never_enters_after_unknown_screen_observation(
    fleet, monkeypatch
):
    cfg = {
        "schema_version": 2,
        "lanes": {
            "1": {
                "workspace": "workspace:66",
                "surface": "surface:1",
                "role": "control",
            }
        },
        "groups": {},
    }
    leases = {("1", "n1"): {"lease_id": "lease-1"}}
    monkeypatch.setattr(
        fleet,
        "_stage_dispatch_prep",
        lambda _nodes, _stage, prompts, _store: (prompts, {}),
    )
    monkeypatch.setattr(fleet, "require_current_orch_executable", lambda *a, **k: None)
    monkeypatch.setattr(fleet, "_prepare_execution_leases", lambda *a, **k: leases)
    monkeypatch.setattr(fleet, "_preflight_stage_hook_carriers", lambda **k: True)
    monkeypatch.setattr(fleet, "_attach_lease_context", lambda targets, *a: targets)
    monkeypatch.setattr(
        fleet, "_capture_all", lambda *a, **k: ({("1", "n1"): 1}, True)
    )
    monkeypatch.setattr(fleet, "_launch_fresh_worker_sessions", lambda *a, **k: True)
    monkeypatch.setattr(fleet, "_bind_worker_sessions", lambda *a, **k: set(leases))
    monkeypatch.setattr(
        fleet,
        "send_text",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""),
    )
    monkeypatch.setattr(
        fleet,
        "send_enter",
        lambda *a, **k: pytest.fail("Enter is forbidden after an unknown read"),
    )
    monkeypatch.setattr(
        fleet,
        "observe_screen",
        lambda *args: (
            "unknown",
            subprocess.CompletedProcess(args, 124, "", "read timed out"),
        ),
    )
    monkeypatch.setattr(fleet.time, "sleep", lambda *_: None)
    monkeypatch.setattr(fleet, "_reconcile_all", lambda *a, **k: set(leases))
    monkeypatch.setattr(fleet, "_revoke_worker_sessions", lambda *a, **k: None)

    assert (
        fleet._dispatch(
            cfg,
            {"1": "task"},
            False,
            0,
            1,
            False,
            orch_store="/store",
            node_map={"1": ["n1"]},
            stage="impl",
        )
        == 2
    )


def test_positive_enter_failure_is_non_delivered(fleet, monkeypatch):
    cfg = {
        "schema_version": 2,
        "lanes": {
            "1": {
                "workspace": "workspace:66",
                "surface": "surface:1",
                "role": "control",
            }
        },
        "groups": {},
    }
    monkeypatch.setattr(
        fleet,
        "send_text",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""),
    )
    monkeypatch.setattr(
        fleet,
        "send_enter",
        lambda *a, **k: subprocess.CompletedProcess(a, 7, "", "submit failed"),
    )
    monkeypatch.setattr(fleet.time, "sleep", lambda *_: None)

    assert fleet._dispatch(cfg, {"1": "task"}, False, 0, 1, False) == 1


def test_multiline_text_uses_atomic_buffer_paste_never_cmux_send(fleet, monkeypatch):
    calls = []

    def fake_cmux(*args, **_kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(fleet, "_cmux", fake_cmux)
    assert fleet.send_text("workspace:1", "surface:2", "first\nsecond").returncode == 0
    assert [call[0] for call in calls] == ["set-buffer", "paste-buffer"]
    assert calls[0][-1] == "first\nsecond"
    assert all(call[0] != "send" for call in calls)


def test_staged_packet_requires_its_exact_terminal_marker(fleet):
    packet = fleet._anchored_prompt("first\nsecond", "412")
    assert packet.count("ORCH_DISPATCH_END_") == 1
    assert fleet.landed("workspace:1", "surface:2", packet, screen=packet)
    assert not fleet.landed(
        "workspace:1", "surface:2", packet, screen=packet.rsplit("_", 1)[0]
    )


def test_failed_new_submit_never_pastes_task(fleet, monkeypatch):
    cfg = {
        "schema_version": 2,
        "lanes": {
            "1": {
                "workspace": "workspace:66",
                "surface": "surface:1",
                "role": "control",
            }
        },
        "groups": {},
    }
    sent = []
    monkeypatch.setattr(
        fleet,
        "send_text",
        lambda _ws, _surf, text: (
            sent.append(text) or subprocess.CompletedProcess([], 0, "", "")
        ),
    )
    monkeypatch.setattr(
        fleet,
        "send_enter",
        lambda *a, **k: subprocess.CompletedProcess(a, 7, "", "submit failed"),
    )
    monkeypatch.setattr(fleet.time, "sleep", lambda *_: None)

    assert fleet._dispatch(cfg, {"1": "task"}, True, 0, 1, False) == 1
    assert sent == ["/new"]


def test_notify_reports_failed_enter(fleet, monkeypatch):
    cfg = {
        "schema_version": 2,
        "lanes": {
            "1": {
                "workspace": "workspace:66",
                "surface": "surface:1",
                "role": "control",
            }
        },
        "groups": {},
    }
    monkeypatch.setattr(
        fleet,
        "send_text",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""),
    )
    monkeypatch.setattr(
        fleet,
        "send_enter",
        lambda *a, **k: subprocess.CompletedProcess(a, 7, "", "submit failed"),
    )

    assert fleet.notify_cmd(cfg, ["1"], "steer") == 2


def test_variant_launch_context_is_prepared_before_prompt_capture_and_launch(
    fleet, monkeypatch
):
    cfg = {
        "schema_version": 2,
        "lanes": {
            "1": {
                "workspace": "workspace:66",
                "surface": "surface:1",
                "role": "review",
            }
        },
        "groups": {},
    }
    leases = {
        ("1", "n1"): {
            "lease_id": "lease-1",
            "stage": "variant-analysis",
        }
    }
    order = []
    monkeypatch.setattr(
        fleet,
        "observe_screen",
        lambda *_args: ("idle", subprocess.CompletedProcess([], 0, "", "")),
    )
    monkeypatch.setattr(
        fleet, "_stage_dispatch_prep", lambda *a, **k: ({"1": "sweep"}, {})
    )
    monkeypatch.setattr(fleet, "require_current_orch_executable", lambda *a, **k: None)
    monkeypatch.setattr(fleet, "_prepare_execution_leases", lambda *a, **k: leases)
    monkeypatch.setattr(fleet, "_preflight_stage_hook_carriers", lambda **k: True)

    def prepare(current):
        order.append("prepare")
        current[("1", "n1")]["serena_registration_generation"] = 7
        return True

    def attach(targets, _node_map, current, _store):
        order.append("attach")
        assert current[("1", "n1")]["serena_registration_generation"] == 7
        return targets

    monkeypatch.setattr(fleet, "_prepare_fresh_worker_launch_context", prepare)
    monkeypatch.setattr(fleet, "_attach_lease_context", attach)
    monkeypatch.setattr(
        fleet,
        "_capture_all",
        lambda *a, **k: (order.append("capture") or {("1", "n1"): 1}, True),
    )
    monkeypatch.setattr(
        fleet,
        "_launch_fresh_worker_sessions",
        lambda current, store: order.append("launch") or True,
    )
    monkeypatch.setattr(
        fleet,
        "_bind_worker_sessions",
        lambda *a, **k: order.append("bind") or set(leases),
    )
    monkeypatch.setattr(
        fleet,
        "send_text",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""),
    )
    monkeypatch.setattr(
        fleet,
        "send_enter",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""),
    )
    monkeypatch.setattr(fleet, "landed", lambda *a, **k: True)
    monkeypatch.setattr(
        fleet,
        "observe_screen",
        lambda *args: ("idle", subprocess.CompletedProcess(args, 0, "", "")),
    )
    monkeypatch.setattr(fleet.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(fleet, "_reconcile_all", lambda *a, **k: set(leases))
    monkeypatch.setattr(fleet, "_revoke_worker_sessions", lambda *a, **k: None)

    assert (
        fleet._dispatch(
            cfg,
            {"1": "sweep"},
            False,
            0,
            1,
            False,
            orch_store="/store",
            node_map={"1": ["n1"]},
            stage="variant-analysis",
        )
        == 0
    )
    assert order[:5] == ["prepare", "attach", "capture", "launch", "bind"]


def test_completion_carrier_uses_actual_stage_and_review_contract(fleet):
    lease = {
        "lease_id": "lease-review",
        "session_id": "session-review",
        "workspace": "workspace:77",
        "surface": "surface:346",
        "checkout_path": "/repo-review",
        "branch": None,
        "orch_executable": "/plugin/bin/orch",
        "policy": {
            "schema_version": 1,
            "source_file_ceiling": 0,
            "generated_artifact_treatment": "count",
            "permitted_checkout_paths": ["/repo-review"],
            "browser_authority": "deny",
            "local_renderer_authority": [],
        },
        "stage": "review",
        "reviewed_lease_id": "lease-impl",
        "base_revision": "a" * 40,
    }
    targets = [("346", "workspace:77", "surface:346", "", "review it")]

    attached = fleet._attach_lease_context(
        targets,
        {"346": ["n1"]},
        {("346", "n1"): lease},
        "/store",
    )
    prompt = attached[0][-1]

    assert "--stage review --verdict approve" in prompt
    assert "stage complete n1 review" in prompt
    assert "--implementation-lease lease-impl" in prompt
    assert f"--subject-revision {'a' * 40}" in prompt
    assert '"stage":"review"' in prompt
    assert '"stage":"impl"' not in prompt


def test_impl_carrier_builds_exact_guard_packet_claim_data(fleet):
    lease = {
        "lease_id": "lease-impl",
        "session_id": "session-impl",
        "workspace": "workspace:77",
        "surface": "surface:240",
        "checkout_path": "/repo-impl",
        "branch": "impl/n1",
        "orch_executable": "/plugin/bin/orch",
        "policy": {
            "schema_version": 1,
            "source_file_ceiling": 5,
            "generated_artifact_treatment": "count",
            "permitted_checkout_paths": ["/repo-impl"],
            "browser_authority": "deny",
            "local_renderer_authority": [],
        },
        "stage": "impl",
        "reviewed_lease_id": None,
        "base_revision": "a" * 40,
    }
    attached = fleet._attach_lease_context(
        [("240", "workspace:77", "surface:240", "", "implement")],
        {"240": ["n1"]},
        {("240", "n1"): lease},
        "/store",
    )
    prompt = attached[0][-1]
    assert "variant-rules packet" in prompt
    assert "--guard <namespaced-guard-id>" in prompt
    assert "--claim-data" in prompt
    assert '--data "$(/plugin/bin/orch variant-rules packet' in prompt


def test_variant_analysis_carrier_uses_review_verdict_contract(fleet):
    lease = {
        "lease_id": "lease-variant",
        "session_id": "session-variant",
        "launch_id": "launch-variant",
        "epoch": 3,
        "serena_registration_generation": 4,
        "workspace": "workspace:77",
        "surface": "surface:341",
        "checkout_path": "/repo-variant",
        "branch": None,
        "orch_executable": "/plugin/bin/orch",
        "policy": {
            "schema_version": 1,
            "source_file_ceiling": 0,
            "generated_artifact_treatment": "count",
            "permitted_checkout_paths": ["/repo-variant"],
            "browser_authority": "deny",
            "local_renderer_authority": [],
        },
        "stage": "variant-analysis",
        "reviewed_lease_id": "lease-impl",
        "base_revision": "a" * 40,
    }
    targets = [("341", "workspace:77", "surface:341", "", "sweep it")]

    attached = fleet._attach_lease_context(
        targets,
        {"341": ["n1"]},
        {("341", "n1"): lease},
        "/store",
    )
    prompt = attached[0][-1]

    assert "variant-analysis prepare" in prompt
    assert "variant-analysis run" in prompt
    assert "variant-analysis disposition" in prompt
    assert "variant-analysis seal" in prompt
    assert "--stage variant-analysis --verdict <approve|findings>" in prompt
    assert "--report <sealed-evidence-path>" in prompt
    assert "--implementation-lease lease-impl" in prompt
    assert '"stage":"variant-analysis"' in prompt


def test_reviewed_lease_cli_option_reaches_dispatch(fleet, tmp_path, monkeypatch):
    config = _runtime_lanes(tmp_path / "lanes.json")
    received = []
    monkeypatch.setattr(
        fleet, "_dispatch", lambda *args, **kwargs: received.append(kwargs) or 0
    )

    assert (
        fleet.main(
            [
                "--config",
                str(config),
                "send",
                "--lanes",
                "1",
                "--prompt",
                "review",
                "--orch-store",
                "/store",
                "--node",
                "1=n1",
                "--stage",
                "review",
                "--base-revision",
                "a" * 40,
                "--reviewed-lease",
                "lease-impl",
            ]
        )
        == 0
    )
    assert received[0]["reviewed_lease_id"] == "lease-impl"


def test_variant_launch_respawns_full_routed_agent_in_exact_checkout(
    fleet, tmp_path, monkeypatch
):
    data = tmp_path / "analysis"
    data.mkdir()
    (data / "mcp-hosts.json").write_text(
        json.dumps({"schema_version": 1, "generation": 4, "hosts": {}}),
        encoding="utf-8",
    )
    checkout = tmp_path / "exact-tree"
    checkout.mkdir()
    receipt_store = tmp_path / "store"
    calls = []
    scripts = []
    monkeypatch.setattr(fleet, "default_data_root", lambda: data)
    monkeypatch.setattr(
        fleet,
        "_orch",
        lambda *a, **k: subprocess.CompletedProcess(
            a,
            0,
            json.dumps(
                {
                    "agent_invocation": "codex --model gpt-5.6-sol -c model_reasoning_effort=high"
                }
            ),
            "",
        ),
    )
    monkeypatch.setattr(fleet, "_await_launch_attestation", lambda *a, **k: True)
    monkeypatch.setattr(fleet, "_await_agent_ready", lambda *a, **k: True)
    monkeypatch.setattr(fleet, "_return_surface_to_shell", lambda *a, **k: True)
    monkeypatch.setattr(fleet, "_codex_hook_plugin_ready", lambda *a: (True, ""))

    def fake_cmux(*args, **kwargs):
        calls.append(args)
        if args[0] == "send" and args[-1].startswith("exec "):
            wrapper = Path(shlex.split(args[-1])[1])
            scripts.append(
                (
                    wrapper,
                    wrapper.read_text(encoding="utf-8"),
                    wrapper.stat().st_mode & 0o777,
                )
            )
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(fleet, "_cmux", fake_cmux)
    lease = {
        "stage": "variant-analysis",
        "lease_id": "lease-v",
        "session_id": "session-v",
        "launch_id": "launch-v",
        "base_revision": "a" * 40,
        "checkout_path": str(checkout),
        "workspace": "workspace:1",
        "surface": "surface:2",
    }
    assert fleet._prepare_fresh_worker_launch_context({("341", "n1"): lease})
    assert fleet._launch_fresh_variant_sessions(
        {("341", "n1"): lease}, str(receipt_store)
    )
    command = calls[0][-1]
    assert command.startswith("exec ")
    wrapper, script, wrapper_mode = scripts[0]
    assert "cd " + str(checkout) in script
    assert "exec " + fleet.sys.executable in script
    assert "codex" in script
    assert "gpt-5.6-sol" in script
    assert "ORCH_SERENA_REGISTRATION_GENERATION" in script
    assert str(checkout) in script
    assert "trust_level" in script
    assert "trusted" in script
    assert wrapper_mode == 0o700
    assert lease["serena_registration_generation"] == 4


@pytest.mark.parametrize("stage", ["impl", "review"])
def test_every_worker_stage_respawns_in_exact_checkout_before_capture(
    fleet, tmp_path, monkeypatch, stage
):
    checkout = tmp_path / f"{stage}-tree"
    checkout.mkdir()
    calls = []
    scripts = []
    monkeypatch.setattr(
        fleet,
        "_orch",
        lambda *a, **k: subprocess.CompletedProcess(
            a,
            0,
            json.dumps(
                {
                    "agent_invocation": "codex --model MiniMax-M3 -c model_reasoning_effort=high"
                }
            ),
            "",
        ),
    )

    def fake_cmux(*args, **kwargs):
        calls.append(args)
        if args[0] == "send" and args[-1].startswith("exec "):
            wrapper = Path(shlex.split(args[-1])[1])
            scripts.append(wrapper.read_text(encoding="utf-8"))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(fleet, "_cmux", fake_cmux)
    verified = []
    monkeypatch.setattr(
        fleet,
        "_await_launch_attestation",
        lambda path, **expected: verified.append((path, expected)) or True,
    )
    monkeypatch.setattr(fleet, "_await_agent_ready", lambda *a, **k: True)
    monkeypatch.setattr(fleet, "_return_surface_to_shell", lambda *a, **k: True)
    monkeypatch.setattr(fleet, "_codex_hook_plugin_ready", lambda *a: (True, ""))
    lease = {
        "stage": stage,
        "lease_id": f"lease-{stage}",
        "session_id": f"session-{stage}",
        "launch_id": f"launch-{stage}",
        "base_revision": "a" * 40,
        "checkout_path": str(checkout),
        "workspace": "workspace:1",
        "surface": "surface:2",
    }

    assert fleet._launch_fresh_worker_sessions(
        {("341", "n1"): lease}, str(tmp_path / "store")
    )
    command = calls[0][-1]
    assert command.startswith("exec ")
    script = scripts[0]
    assert script.startswith("#!/bin/sh\nset -eu\n")
    assert "cd " + str(checkout) in script
    assert "exec " + fleet.sys.executable in script
    assert "MiniMax-M3" in script
    assert "--dangerously-bypass-hook-trust" in script
    assert str(checkout) in script
    assert "trust_level" in script
    assert "trusted" in script
    assert verified[0][1] == {
        "checkout": str(checkout),
        "invocation": (
            "codex --model MiniMax-M3 -c model_reasoning_effort=high"
            " --dangerously-bypass-hook-trust --enable hooks -c"
            f" 'projects.{json.dumps(str(checkout))}.trust_level=\"trusted\"'"
        ),
        "lease_id": f"lease-{stage}",
        "session_id": f"session-{stage}",
        "nonce": verified[0][1]["nonce"],
    }


def test_worker_launch_attestation_mismatch_aborts(fleet, tmp_path, monkeypatch):
    checkout = tmp_path / "impl-tree"
    checkout.mkdir()
    monkeypatch.setattr(
        fleet,
        "_orch",
        lambda *a, **k: subprocess.CompletedProcess(
            a, 0, json.dumps({"agent_invocation": "claude --model x"}), ""
        ),
    )
    monkeypatch.setattr(
        fleet,
        "_cmux",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""),
    )
    monkeypatch.setattr(fleet, "_await_launch_attestation", lambda *a, **k: False)
    monkeypatch.setattr(fleet, "_return_surface_to_shell", lambda *a, **k: True)
    lease = {
        "stage": "impl",
        "lease_id": "lease-i",
        "session_id": "session-i",
        "launch_id": "launch-i",
        "base_revision": "a" * 40,
        "checkout_path": str(checkout),
        "workspace": "workspace:1",
        "surface": "surface:2",
    }

    assert not fleet._launch_fresh_worker_sessions(
        {("1", "n"): lease}, str(tmp_path / "store")
    )


def test_later_worker_launch_failure_rolls_back_prior_attested_launch(
    fleet, tmp_path, monkeypatch
):
    checkouts = [tmp_path / "impl-one", tmp_path / "impl-two"]
    for checkout in checkouts:
        checkout.mkdir()
    routes = iter(
        [
            subprocess.CompletedProcess(
                [], 0, json.dumps({"agent_invocation": "claude --model x"}), ""
            ),
            subprocess.CompletedProcess([], 2, "", "route unavailable"),
        ]
    )
    monkeypatch.setattr(fleet, "_orch", lambda *a, **k: next(routes))
    monkeypatch.setattr(
        fleet,
        "_cmux",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""),
    )
    monkeypatch.setattr(fleet, "_return_surface_to_shell", lambda *a, **k: True)
    monkeypatch.setattr(fleet, "_claude_hook_plugin_ready", lambda *a: (True, ""))
    monkeypatch.setattr(fleet, "_await_launch_attestation", lambda *a, **k: True)
    monkeypatch.setattr(fleet, "_await_agent_ready", lambda *a, **k: True)
    rolled_back = []
    monkeypatch.setattr(
        fleet,
        "_terminate_attested_launch",
        lambda path, expected: rolled_back.append((path, expected)) or True,
    )
    leases = {
        ("1", "n1"): {
            "stage": "impl",
            "lease_id": "lease-one",
            "session_id": "session-one",
            "launch_id": "launch-one",
            "base_revision": "a" * 40,
            "checkout_path": str(checkouts[0]),
            "workspace": "workspace:1",
            "surface": "surface:1",
        },
        ("2", "n2"): {
            "stage": "impl",
            "lease_id": "lease-two",
            "session_id": "session-two",
            "launch_id": "launch-two",
            "base_revision": "a" * 40,
            "checkout_path": str(checkouts[1]),
            "workspace": "workspace:1",
            "surface": "surface:2",
        },
    }

    store = tmp_path / "store"
    assert not fleet._launch_fresh_worker_sessions(leases, str(store))
    assert len(rolled_back) == 1
    path, expected = rolled_back[0]
    assert path == fleet._launch_attestation_path(store, "lease-one")
    assert expected["lease_id"] == "lease-one"
    assert expected["session_id"] == "session-one"
    assert len(expected["nonce"]) == 64


def test_attested_launch_termination_is_nonce_bound_and_removes_receipt(
    fleet, tmp_path, monkeypatch
):
    path = tmp_path / "launch.json"
    expected = {
        "checkout": "/checkout",
        "invocation": "claude --model x",
        "lease_id": "lease-one",
        "session_id": "session-one",
        "nonce": "nonce-one",
    }
    path.write_text(json.dumps({**expected, "pid": 4321}), encoding="utf-8")
    signals = []

    def kill(pid, signum):
        signals.append((pid, signum))
        if signum == 0:
            raise ProcessLookupError

    monkeypatch.setattr(fleet.os, "kill", kill)

    assert fleet._terminate_attested_launch(path, expected, attempts=1)
    assert signals == [(4321, fleet.signal.SIGTERM), (4321, 0)]
    assert not path.exists()


def test_pre_exec_marker_is_not_a_launch_attestation(fleet, tmp_path, monkeypatch):
    path = tmp_path / "launch.json"
    expected = {
        "checkout": "/checkout",
        "invocation": "codex --model x",
        "lease_id": "lease-1",
        "session_id": "session-1",
        "nonce": "nonce-1",
    }
    path.write_text(json.dumps(expected), encoding="utf-8")
    monkeypatch.setattr(fleet.time, "sleep", lambda *_: None)

    assert not fleet._await_launch_attestation(path, **expected, attempts=1)
    path.write_text(json.dumps({**expected, "pid": 123}), encoding="utf-8")
    assert fleet._await_launch_attestation(path, **expected, attempts=1)


def test_codex_readiness_requires_banner_and_live_composer(fleet, monkeypatch):
    screens = iter(
        [
            "worker % exec /tmp/launch.sh",
            ">_ OpenAI Codex (v0.144.6)\nstarting...",
            ">_ OpenAI Codex (v0.144.6)\n› Explain this codebase",
        ]
    )
    monkeypatch.setattr(
        fleet,
        "_cmux",
        lambda *args: subprocess.CompletedProcess(args, 0, next(screens), ""),
    )
    monkeypatch.setattr(fleet.time, "sleep", lambda *_: None)

    lease = {"workspace": "workspace:1", "surface": "surface:2"}
    assert fleet._await_agent_ready(lease, "codex", attempts=3)


def test_idle_agent_exits_to_verified_shell_before_relaunch(
    fleet, tmp_path, monkeypatch
):
    calls = []
    screens = iter(["idle agent prompt", "still exiting", "worker@host %"])

    def fake_cmux(*args):
        calls.append(args)
        stdout = next(screens) if args[0] == "read-screen" else ""
        return subprocess.CompletedProcess(args, 0, stdout, "")

    monkeypatch.setattr(fleet, "_cmux", fake_cmux)
    monkeypatch.setattr(fleet.time, "sleep", lambda *_: None)
    monkeypatch.setattr(fleet, "_await_shell_marker", lambda *a, **k: True)
    lease = {"workspace": "workspace:1", "surface": "surface:2"}

    assert fleet._return_surface_to_shell(lease, tmp_path / "shell.marker")
    assert calls[1][0] == "set-buffer"
    assert calls[1][-1] == "/exit"
    assert calls[2][0] == "paste-buffer"
    assert calls[3][-1] == "enter"
    assert calls[4][0] == "read-screen"
    assert calls[5][0] == "read-screen"
    assert calls[6][0] == "set-buffer"
    assert calls[7][0] == "paste-buffer"
    assert calls[8][-1] == "enter"


def test_working_agent_is_never_exited_for_relaunch(fleet, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        fleet,
        "_cmux",
        lambda *args: (
            calls.append(args)
            or subprocess.CompletedProcess(args, 0, "Workingx(3m 00s", "")
        ),
    )
    lease = {"workspace": "workspace:1", "surface": "surface:2"}

    assert not fleet._return_surface_to_shell(lease, tmp_path / "shell.marker")
    assert len(calls) == 1


def test_recover_shell_cancels_only_a_verified_continuation_prompt(
    fleet, tmp_path, monkeypatch
):
    cfg = json.loads(
        _runtime_lanes(tmp_path / "lanes.json").read_text(encoding="utf-8")
    )
    calls = []
    screens = iter(["> ", "host project % "])

    def fake_cmux(*args):
        calls.append(args)
        stdout = next(screens) if args[0] == "read-screen" else ""
        return subprocess.CompletedProcess(args, 0, stdout, "")

    monkeypatch.setattr(fleet, "_cmux", fake_cmux)
    monkeypatch.setattr(fleet.time, "sleep", lambda *_: None)

    assert fleet.recover_shell_cmd(cfg, ["1"]) == 0
    assert any(call[0] == "send-key" and call[-1] == "ctrl+c" for call in calls)


def test_recover_shell_refuses_to_interrupt_non_continuation_surface(
    fleet, tmp_path, monkeypatch
):
    cfg = json.loads(
        _runtime_lanes(tmp_path / "lanes.json").read_text(encoding="utf-8")
    )
    calls = []
    monkeypatch.setattr(
        fleet,
        "_cmux",
        lambda *args: (
            calls.append(args)
            or subprocess.CompletedProcess(args, 0, "idle codex composer", "")
        ),
    )

    assert fleet.recover_shell_cmd(cfg, ["1"]) == 2
    assert not any(call[0] == "send-key" for call in calls)


@pytest.mark.parametrize("prompt", ["bash-3.2$", "host:~ user%", "➜ proj git:(main) ✗"])
def test_common_glued_shell_prompts_are_recognized(fleet, prompt):
    assert fleet._SHELL_PROMPT_RE.search(prompt)


def test_codex_equals_form_hook_disable_is_rejected(fleet, tmp_path, monkeypatch):
    checkout = tmp_path / "impl-tree"
    checkout.mkdir()
    monkeypatch.setattr(
        fleet,
        "_orch",
        lambda *a, **k: subprocess.CompletedProcess(
            a,
            0,
            json.dumps({"agent_invocation": "codex --disable=hooks"}),
            "",
        ),
    )
    monkeypatch.setattr(fleet, "_codex_hook_plugin_ready", lambda *a: (True, ""))
    cmux_calls = []
    monkeypatch.setattr(fleet, "_cmux", lambda *a, **k: cmux_calls.append(a))
    lease = {
        "stage": "impl",
        "lease_id": "lease-i",
        "session_id": "session-i",
        "launch_id": "launch-i",
        "base_revision": "a" * 40,
        "checkout_path": str(checkout),
        "workspace": "workspace:1",
        "surface": "surface:2",
    }

    assert not fleet._launch_fresh_worker_sessions(
        {("1", "n"): lease}, str(tmp_path / "store")
    )
    assert not cmux_calls


def test_codex_hook_plugin_preflight_requires_current_enabled_release(
    fleet, monkeypatch, tmp_path
):
    monkeypatch.setattr(fleet.Path, "home", lambda: tmp_path)
    version = json.loads(
        (Path(fleet.PLUGIN_ROOT) / ".codex-plugin" / "plugin.json").read_text()
    )["version"]
    monkeypatch.setattr(
        fleet.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(
            a,
            0,
            json.dumps(
                {
                    "installed": [
                        {
                            "name": "cmux-orchestrate",
                            "version": version,
                            "installed": True,
                            "enabled": True,
                            "source": {"path": fleet.PLUGIN_ROOT},
                        }
                    ]
                }
            ),
            "",
        ),
    )
    published = []
    monkeypatch.setattr(
        fleet,
        "_publish_codex_hook_root",
        lambda release, digest: published.append((release, digest)),
    )
    assert fleet._codex_hook_plugin_ready("codex") == (True, "")
    assert published and published[0][0] == Path(fleet.PLUGIN_ROOT)


def test_codex_hook_root_is_exact_attested_release_symlink(
    fleet, tmp_path, monkeypatch
):
    monkeypatch.setattr(fleet.Path, "home", lambda: tmp_path)
    parent = tmp_path / ".codex/plugins/cache/cmux-orchestrate/cmux-orchestrate"
    release = parent / "1.2.3"
    release.mkdir(parents=True)
    verified = []
    monkeypatch.setattr(
        fleet,
        "verify_runtime_root",
        lambda root, expected_inventory_sha256=None: verified.append(
            (root, expected_inventory_sha256)
        ),
    )

    fleet._publish_codex_hook_root(release, "a" * 64)

    current = parent / "current"
    assert current.is_symlink()
    assert current.readlink() == release
    assert verified == [(release, "a" * 64)]


def test_codex_hook_plugin_preflight_fails_closed_when_probe_cannot_run(
    fleet, monkeypatch
):
    def fail(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], timeout=20)

    monkeypatch.setattr(fleet.subprocess, "run", fail)

    ready, reason = fleet._codex_hook_plugin_ready("codex")

    assert not ready
    assert "readiness probe failed" in reason


def test_codex_hook_plugin_preflight_names_in_flight_source_release(fleet, monkeypatch):
    monkeypatch.setattr(
        fleet.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args,
            0,
            json.dumps(
                {
                    "installed": [
                        {
                            "name": "cmux-orchestrate",
                            "version": "0.0.1",
                            "installed": True,
                            "enabled": True,
                            "source": {"path": fleet.PLUGIN_ROOT},
                        }
                    ]
                }
            ),
            "",
        ),
    )

    ready, reason = fleet._codex_hook_plugin_ready("codex")

    assert not ready
    assert reason.startswith("release in flight:")
    assert "wait for the release install to finish" in reason
    assert "do not rerun" in reason


def test_variant_launch_refuses_agent_alias(fleet, tmp_path, monkeypatch):
    data = tmp_path / "analysis"
    data.mkdir()
    (data / "mcp-hosts.json").write_text(
        json.dumps({"schema_version": 1, "generation": 1, "hosts": {}})
    )
    monkeypatch.setattr(fleet, "default_data_root", lambda: data)
    monkeypatch.setattr(
        fleet,
        "_orch",
        lambda *a, **k: subprocess.CompletedProcess(
            a, 0, json.dumps({"agent_invocation": "cy"}), ""
        ),
    )
    monkeypatch.setattr(fleet, "_cmux", lambda *a, **k: pytest.fail("must not launch"))
    lease = {
        "stage": "variant-analysis",
        "lease_id": "l",
        "launch_id": "x",
        "base_revision": "a" * 40,
        "checkout_path": str(tmp_path),
        "workspace": "w",
        "surface": "s",
    }
    assert not fleet._launch_fresh_variant_sessions(
        {("1", "n"): lease}, str(tmp_path / "store")
    )


def test_stage_prompt_error_names_context_inputs(fleet):
    with pytest.raises(SystemExit) as exc:
        fleet.read_prompt(None, None, stage="impl")
    assert str(exc.value) == (
        "--stage impl requires dispatch context via --prompt or --prompt-file;"
        " the context is rendered into the stage template"
    )


@pytest.mark.parametrize("stage", ["variant-analysis", "review"])
def test_review_lease_preflight_forwards_exact_implementation_binding(
    fleet, tmp_path, monkeypatch, stage
):
    repo = tmp_path / "repo"
    repo.mkdir()
    cfg = {
        "schema_version": 2,
        "lanes": {
            "346": {
                "workspace": "workspace:77",
                "surface": "surface:346",
                "role": "worker",
                "session": {"id": "review", "launch_id": "launch-review"},
                "execution": {
                    "mode": "read-only",
                    "repository_root": str(repo),
                    "orch_executable": "/plugin/bin/orch",
                },
            }
        },
        "groups": {},
    }
    calls = []

    def fake_orch(args, stdin_text=None):
        calls.append(args)
        return subprocess.CompletedProcess(
            args,
            0,
            json.dumps(
                {
                    "lease_id": "lease-review",
                    "reviewed_lease_id": "lease-impl",
                    "attempt": 1,
                }
            ),
            "",
        )

    monkeypatch.setattr(fleet, "_orch", fake_orch)
    prepared = fleet._prepare_execution_leases(
        [("346", "workspace:77", "surface:346", "", stage)],
        cfg,
        {"346": ["n1"]},
        "/store",
        stage,
        "{}",
        "a" * 40,
        "lease-impl",
    )

    assert prepared[("346", "n1")]["reviewed_lease_id"] == "lease-impl"
    assert calls[0][-2:] == ["--reviewed-lease", "lease-impl"]
