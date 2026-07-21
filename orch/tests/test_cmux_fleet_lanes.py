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
    assert fleet._resolve_discovery_config(
        cwd="/unused", env={"CMUX_LANES": default}
    ) == default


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
    assert Path(fleet._resolve_lanes_config(cwd=str(deep), env={})) == resolve_project_file(
        deep, "lanes.json"
    ) == target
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
            "lanes": {
                "1": {"workspace": "workspace:66", "surface": "surface:1"}
            },
            "groups": {"all": ["missing"]},
        },
    ],
)
def test_load_cfg_rejects_contract_violations(fleet, tmp_path, document):
    path = tmp_path / "lanes.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(fleet.LanesConfigError, match=str(path)):
        fleet.load_cfg(str(path))


def test_save_cfg_rejects_invalid_candidate_without_changing_bytes(
    fleet, tmp_path
):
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
        fleet.save_cfg(
            {"schema_version": 1, "lanes": {}, "groups": {}}, str(path)
        )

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
        lambda *args, **kwargs: (_ for _ in ()).throw(
            OSError("interrupted publish")
        ),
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


def test_default_registry_is_non_dispatchable_even_for_inline_lane(
    fleet, monkeypatch
):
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
    monkeypatch.setattr(fleet, "read_screen", lambda *args: "idle")

    assert (
        fleet.main(
            ["--config", str(config), "sweep", "1", "--reconcile"]
        )
        == 1
    )
    assert calls.count(["resolve-store", "--json"]) == 1
    reconciliation = [args for args in calls[1:] if args[0] != "resolve-store"]
    assert reconciliation
    assert all(args[-2:] == ["--store", "/shared"] for args in reconciliation)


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
    screens = iter([
        "Workingl(1m 00s", "Workingt(1m 01s",
        "prompt", "prompt",
    ])
    tips = iter([
        ("orch/unit", "111111111"), ("orch/unit", "222222222"),
        ("orch/unit", "222222222"), ("orch/unit", "222222222"),
    ])
    monkeypatch.setattr(
        fleet, "_cmux", lambda *args: subprocess.CompletedProcess(
            args, 0, next(screens), ""
        )
    )
    monkeypatch.setattr(
        fleet, "_lane_branch_tip", lambda entry, **kwargs: next(tips)
    )
    monkeypatch.setattr(fleet, "_frontier_capacity", lambda store: None)

    assert fleet.monitor(
        cfg, [], orch_store=None, interval=0, max_polls=4
    ) == 0
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [event["event"] for event in events] == [
        "branch_tip", "pane_transition"
    ]
    assert events[0]["tip"] == "222222222"
    assert events[1]["previous"] == "working"
    assert events[1]["state"] == "idle"


def test_monitor_reports_debounced_physical_vs_dag_divergence_once(
    fleet, tmp_path, monkeypatch, capsys
):
    cfg = _monitor_cfg(tmp_path)
    monkeypatch.setattr(
        fleet, "_cmux", lambda *args: subprocess.CompletedProcess(
            args, 0, "Workingx(2m 00s", ""
        )
    )
    monkeypatch.setattr(fleet, "_lane_branch_tip", lambda entry, **kwargs: None)
    monkeypatch.setattr(fleet, "_frontier_capacity", lambda store: (0, 5))

    assert fleet.monitor(
        cfg, [], orch_store="/store", interval=0, max_polls=3
    ) == 0
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert len(events) == 1
    assert events[0] | {
        "event": "capacity_divergence",
        "physical_working": 1,
        "dag_busy": 0,
    } == events[0]


def test_monitor_branch_tip_prefers_active_lease_checkout(
    fleet, tmp_path, monkeypatch
):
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

    assert fleet._lane_branch_tip(
        entry, orch_store="/store", lane="387"
    ) == ("orch/node-lease", "abcdef123")
    assert all(argv[2] == str(leased_root) for argv in calls)


def test_monitor_surfaces_read_failure_without_false_idle(
    fleet, tmp_path, monkeypatch, capsys
):
    cfg = _monitor_cfg(tmp_path)
    reads = iter([
        subprocess.CompletedProcess([], 2, "", "surface missing"),
        subprocess.CompletedProcess([], 2, "", "surface missing"),
        subprocess.CompletedProcess([], 0, "Workingx(1m 00s", ""),
        subprocess.CompletedProcess([], 0, "Workingx(1m 01s", ""),
    ])
    monkeypatch.setattr(fleet, "_cmux", lambda *args: next(reads))
    monkeypatch.setattr(fleet, "_lane_branch_tip", lambda entry, **kwargs: None)
    monkeypatch.setattr(fleet, "_frontier_capacity", lambda store: None)

    assert fleet.monitor(
        cfg, [], orch_store=None, interval=0, max_polls=4
    ) == 0
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [event["event"] for event in events] == [
        "monitor_error", "monitor_recovered"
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


def test_partial_capture_abort_closes_attempt_and_revokes_all_bindings(
    fleet, monkeypatch
):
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
    assert revocations == [
        ({("1", "n1")}, "positively_unsent"),
        ({("2", "n2")}, "pre_dispatch_abort"),
    ]


def test_hook_binding_is_published_before_capture_and_first_transport(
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
        lambda *a, **k: order.append("send")
        or subprocess.CompletedProcess([], 0, "", ""),
    )
    monkeypatch.setattr(fleet, "send_enter", lambda *a, **k: order.append("enter"))
    monkeypatch.setattr(fleet.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(
        fleet,
        "_reconcile_all",
        lambda *a, **k: order.append("reconcile") or {("1", "n1")},
    )
    monkeypatch.setattr(fleet, "_revoke_worker_sessions", lambda *a, **k: None)

    assert fleet._dispatch(
        cfg,
        {"1": "one"},
        False,
        0,
        1,
        False,
        orch_store="/store",
        node_map={"1": ["n1"]},
    ) == 0
    assert order.index("bind") < order.index("capture") < order.index("send")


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
        "lease_id": "lease-impl", "session_id": "session-impl",
        "workspace": "workspace:77", "surface": "surface:240",
        "checkout_path": "/repo-impl", "branch": "impl/n1",
        "orch_executable": "/plugin/bin/orch",
        "policy": {"schema_version": 1, "source_file_ceiling": 5,
                   "generated_artifact_treatment": "count",
                   "permitted_checkout_paths": ["/repo-impl"],
                   "browser_authority": "deny", "local_renderer_authority": []},
        "stage": "impl", "reviewed_lease_id": None, "base_revision": "a" * 40,
    }
    attached = fleet._attach_lease_context(
        [("240", "workspace:77", "surface:240", "", "implement")],
        {"240": ["n1"]}, {("240", "n1"): lease}, "/store",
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

    assert fleet.main(
        [
            "--config", str(config), "send", "--lanes", "1", "--prompt", "review",
            "--orch-store", "/store", "--node", "1=n1", "--stage", "review",
            "--base-revision", "a" * 40, "--reviewed-lease", "lease-impl",
        ]
    ) == 0
    assert received[0]["reviewed_lease_id"] == "lease-impl"


def test_variant_launch_respawns_full_routed_agent_in_exact_checkout(fleet, tmp_path, monkeypatch):
    data = tmp_path / "analysis"
    data.mkdir()
    (data / "mcp-hosts.json").write_text(
        json.dumps({"schema_version":1, "generation":4, "hosts":{}}), encoding="utf-8"
    )
    checkout = tmp_path / "exact-tree"
    checkout.mkdir()
    receipt_store = tmp_path / "store"
    calls = []
    monkeypatch.setattr(fleet, "default_data_root", lambda: data)
    monkeypatch.setattr(fleet, "_orch", lambda *a, **k: subprocess.CompletedProcess(
        a, 0, json.dumps({"agent_invocation":"codex --model gpt-5.6-sol -c model_reasoning_effort=high"}), ""
    ))
    monkeypatch.setattr(fleet, "_cmux", lambda *args, **kwargs: calls.append(args) or subprocess.CompletedProcess(args, 0, "", ""))
    lease = {
        "stage":"variant-analysis", "lease_id":"lease-v", "launch_id":"launch-v",
        "base_revision":"a" * 40, "checkout_path":str(checkout),
        "workspace":"workspace:1", "surface":"surface:2",
    }
    assert fleet._launch_fresh_variant_sessions({("341", "n1"):lease}, str(receipt_store))
    command = calls[0][-1]
    assert "cd " + str(checkout) in command
    assert "exec env " in command
    assert " codex --model gpt-5.6-sol " in command
    assert "ORCH_SERENA_REGISTRATION_GENERATION=4" in command


def test_variant_launch_refuses_agent_alias(fleet, tmp_path, monkeypatch):
    data = tmp_path / "analysis"
    data.mkdir()
    (data / "mcp-hosts.json").write_text(json.dumps({"schema_version":1,"generation":1,"hosts":{}}))
    monkeypatch.setattr(fleet, "default_data_root", lambda: data)
    monkeypatch.setattr(fleet, "_orch", lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps({"agent_invocation":"cy"}), ""))
    monkeypatch.setattr(fleet, "_cmux", lambda *a, **k: pytest.fail("must not launch"))
    lease = {"stage":"variant-analysis", "lease_id":"l", "launch_id":"x", "base_revision":"a"*40, "checkout_path":str(tmp_path), "workspace":"w", "surface":"s"}
    assert not fleet._launch_fresh_variant_sessions({("1", "n"):lease}, str(tmp_path / "store"))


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
