"""Hermetic first-value journey through an extracted installed plugin."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import textwrap
import time


ROOT = Path(__file__).resolve().parents[2]
PLUGIN_ID = "cmux-orchestrate@cmux-orchestrate"
COMPOUND_ID = "compound-engineering@compound-engineering-plugin"


def _copy_installed_plugin(destination: Path) -> Path:
    inventory = json.loads(
        (ROOT / ".claude-plugin" / "runtime.json").read_text(encoding="utf-8")
    )
    destination.mkdir(parents=True)
    for relative in inventory["required_files"]:
        source = ROOT / relative
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    return destination


def _write_fake_claude(fake_bin: Path) -> Path:
    claude = fake_bin / "claude"
    claude.write_text(
        f"#!{sys.executable}\n"
        + textwrap.dedent(
            """\
            import json
            import os
            from pathlib import Path
            import subprocess
            import sys
            import time

            state_path = Path(os.environ["FAKE_CLAUDE_STATE"])
            calls_path = Path(os.environ["FAKE_CLAUDE_CALLS"])
            plugin_root = Path(os.environ["FAKE_PLUGIN_ROOT"])
            args = sys.argv[1:]
            with calls_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(args) + "\\n")
            state = json.loads(state_path.read_text(encoding="utf-8"))

            if args[:3] == ["plugin", "marketplace", "add"] and len(args) == 4:
                if Path(args[3]).resolve() != plugin_root:
                    raise SystemExit("unexpected marketplace root")
                state["marketplace_added"] = True
                state_path.write_text(json.dumps(state), encoding="utf-8")
                raise SystemExit(0)

            if args[:2] == ["plugin", "install"]:
                if not state.get("marketplace_added"):
                    raise SystemExit("marketplace was not added")
                if args[3:] != ["--scope", "user"]:
                    raise SystemExit("unexpected install request")
                if args[2] == "cmux-orchestrate@cmux-orchestrate":
                    manifest = json.loads(
                        (plugin_root / ".claude-plugin" / "plugin.json").read_text()
                    )
                    record = {
                        "id": "cmux-orchestrate@cmux-orchestrate",
                        "version": manifest["version"],
                        "scope": "user",
                        "enabled": False,
                        "installPath": str(plugin_root),
                    }
                elif args[2] == "compound-engineering@compound-engineering-plugin":
                    record = {
                        "id": "compound-engineering@compound-engineering-plugin",
                        "version": "3.19.0",
                        "scope": "user",
                        "enabled": False,
                        "installPath": "/unused/compound",
                    }
                else:
                    raise SystemExit("unexpected install request")
                state["plugins"].append(record)
                state_path.write_text(json.dumps(state), encoding="utf-8")
                raise SystemExit(0)

            if args == ["plugin", "list", "--json"]:
                print(json.dumps(state["plugins"]))
                raise SystemExit(0)

            if args[:1] == ["--settings"]:
                payload = json.dumps(
                    {
                        "cwd": os.environ["FAKE_PROJECT"],
                        "session_id": "installed-session-1",
                    }
                )
                completed = subprocess.run(
                    [str(plugin_root / "scripts" / "session-start.sh")],
                    input=payload,
                    text=True,
                    capture_output=True,
                    env=os.environ.copy(),
                    timeout=20,
                )
                Path(os.environ["FAKE_SESSION_STDOUT"]).write_text(
                    completed.stdout, encoding="utf-8"
                )
                Path(os.environ["FAKE_SESSION_STDERR"]).write_text(
                    completed.stderr, encoding="utf-8"
                )
                sys.stdout.write(completed.stdout)
                sys.stderr.write(completed.stderr)
                hook_calls = os.environ.get("FAKE_HOOK_CALLS")
                if hook_calls:
                    probes = [
                        (
                            "PreToolUse",
                            [str(plugin_root / "bin" / "orch"), "hook", "pretool"],
                            {"tool_name": "Bash", "tool_input": {"command": "pwd"}, "cwd": os.environ["FAKE_PROJECT"]},
                        ),
                        (
                            "Stop",
                            [str(plugin_root / "bin" / "orch"), "hook", "stop"],
                            {"cwd": os.environ["FAKE_PROJECT"]},
                        ),
                    ]
                    with Path(hook_calls).open("a", encoding="utf-8") as stream:
                        stream.write(json.dumps({"event": "SessionStart", "returncode": completed.returncode}) + "\\n")
                        for event, command, body in probes:
                            probe = subprocess.run(
                                command,
                                input=json.dumps(body),
                                text=True,
                                capture_output=True,
                                env=os.environ.copy(),
                                timeout=20,
                            )
                            stream.write(json.dumps({"event": event, "returncode": probe.returncode}) + "\\n")
                if os.environ.get("FAKE_LIVE_READY"):
                    Path(os.environ["FAKE_LIVE_SETTINGS"]).write_text(
                        args[1], encoding="utf-8"
                    )
                    Path(os.environ["FAKE_LIVE_READY"]).write_text(
                        "ready", encoding="utf-8"
                    )
                    release = Path(os.environ["FAKE_LIVE_RELEASE"])
                    while not release.exists():
                        time.sleep(0.01)
                raise SystemExit(completed.returncode)

            raise SystemExit("unexpected fake Claude invocation: " + repr(args))
            """
        ),
        encoding="utf-8",
    )
    claude.chmod(0o755)
    return claude


def _write_fake_cmux(fake_bin: Path) -> Path:
    cmux = fake_bin / "cmux"
    cmux.write_text(
        f"#!{sys.executable}\n"
        + textwrap.dedent(
            """\
            import json
            import os
            from pathlib import Path
            import subprocess
            import sys

            state_path = Path(os.environ["FAKE_CMUX_STATE"])
            state = json.loads(state_path.read_text(encoding="utf-8"))
            args = sys.argv[1:]
            if args[:2] == ["tree", "--workspace"] and len(args) == 3:
                state.setdefault("tree_calls", []).append(args[2])
                state_path.write_text(json.dumps(state), encoding="utf-8")
                print('pane pane:1')
                print('surface surface:1 [terminal] "lane"')
                raise SystemExit(0)
            if args[:1] == ["read-screen"]:
                if state.get("agent_ready") and state.get("composer", "").startswith("exec "):
                    print(">_ OpenAI Codex")
                    print("› Explain this codebase")
                elif state.get("shell"):
                    print("worker %")
                elif state.get("working"):
                    print("Working (0s)")
                else:
                    print(state.get("composer", ""))
                raise SystemExit(0)
            if args[:1] == ["send"]:
                state["composer"] = args[-1]
                state["working"] = False
                state_path.write_text(json.dumps(state), encoding="utf-8")
                if args[-1].startswith(("printf %s ", "cd ", "exec ")):
                    subprocess.run(args[-1], shell=True, check=False)
                if args[-1].startswith("exec "):
                    state["agent_ready"] = True
                    state_path.write_text(json.dumps(state), encoding="utf-8")
                raise SystemExit(0)
            if args[:1] == ["set-buffer"]:
                state["buffer"] = args[-1]
                state_path.write_text(json.dumps(state), encoding="utf-8")
                raise SystemExit(0)
            if args[:1] == ["paste-buffer"]:
                state["composer"] = state.get("buffer", "")
                state["working"] = False
                state_path.write_text(json.dumps(state), encoding="utf-8")
                if state["composer"].startswith(("printf %s ", "cd ")):
                    subprocess.run(state["composer"], shell=True, check=False)
                raise SystemExit(0)
            if args[:1] == ["send-key"] and args[-1:] == ["enter"]:
                if state.get("composer") == "/exit":
                    state["shell"] = True
                    state["working"] = False
                elif state.get("composer", "").startswith(("printf %s ", "cd ")):
                    state["shell"] = True
                    state["working"] = False
                elif state.get("composer", "").startswith("exec "):
                    state["shell"] = False
                    state["working"] = False
                else:
                    state["shell"] = False
                    state["working"] = True
                state_path.write_text(json.dumps(state), encoding="utf-8")
                raise SystemExit(0)
            if args[:1] == ["focus-pane"]:
                raise SystemExit(0)
            raise SystemExit("unexpected fake cmux invocation: " + repr(args))
            """
        ),
        encoding="utf-8",
    )
    cmux.chmod(0o755)
    return cmux


def _run(
    argv: list[str], *, cwd: Path, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )


def _write_fake_bootstrap_python(fake_bin: Path, log_path: Path) -> Path:
    """Provide deterministic CPython/venv/pip seams without network access."""

    python = fake_bin / "bootstrap-python"
    python.write_text(
        f"#!{sys.executable}\n"
        + textwrap.dedent(
            f"""\
            import json
            import os
            from pathlib import Path
            import sys

            REAL_PYTHON = {sys.executable!r}
            LOG_PATH = Path({str(log_path)!r})

            def log(*parts):
                with LOG_PATH.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(list(parts)) + "\\n")

            args = sys.argv[1:]
            safe_args = args[1:] if args[:1] == ["-P"] else args
            if (
                len(safe_args) == 4
                and Path(safe_args[0]).name == "bootstrap-fingerprint.py"
            ):
                log("fingerprint", *safe_args[1:])
                print("a" * 64)
                raise SystemExit(0)
            if safe_args[:1] == ["-"]:
                sys.stdin.read()
                log("fingerprint", *safe_args[1:])
                print("a" * 64)
                raise SystemExit(0)

            if safe_args[:1] == ["-c"] and len(safe_args) >= 3:
                log("signal-exec", safe_args[2], *safe_args[3:])
                os.execv(safe_args[2], safe_args[2:])

            if safe_args[:2] == ["-m", "venv"] and len(safe_args) == 3:
                target = Path(safe_args[2])
                (target / "bin").mkdir(parents=True)
                prepared = target / "bin" / "python"
                prepared.write_text(
                    "#!" + REAL_PYTHON + "\\n" + {
                textwrap.dedent('''\
                        import json
                        import os
                        from pathlib import Path
                        import sys

                        REAL_PYTHON = __REAL_PYTHON__
                        LOG_PATH = Path(__LOG_PATH__)
                        args = sys.argv[1:]
                        safe_args = args[1:] if args[:1] == ["-P"] else args
                        with LOG_PATH.open("a", encoding="utf-8") as stream:
                            stream.write(json.dumps(["prepared-python", *args]) + "\\n")
                        if safe_args[:3] == ["-m", "pip", "install"]:
                            raise SystemExit(0)
                        os.execv(REAL_PYTHON, [REAL_PYTHON, *args])
                        ''')!r
            }.replace("__REAL_PYTHON__", repr(REAL_PYTHON)).replace(
                            "__LOG_PATH__", repr(str(LOG_PATH))
                        ),
                        encoding="utf-8",
                )
                prepared.chmod(0o755)
                log("venv", str(target))
                raise SystemExit(0)

            raise SystemExit("unexpected fake bootstrap Python invocation: " + repr(args))
            """
        ),
        encoding="utf-8",
    )
    python.chmod(0o755)
    return python


def test_clean_installed_first_value_workflow_is_isolated(tmp_path: Path) -> None:
    plugin_root = _copy_installed_plugin(tmp_path / "cache" / "0.10.21")
    home = tmp_path / "home"
    claude_config = tmp_path / "claude-config"
    plugin_data = claude_config / "plugin-data" / PLUGIN_ID
    fake_bin = tmp_path / "fake-bin"
    project = tmp_path / "project"
    lane_cwd = project / "lane-worktree"
    store_base = tmp_path / "stores"
    external_bin = home / ".local" / "bin"
    profile = claude_config / "profiles" / "orchestration.json"
    launcher = external_bin / "corch"
    for directory in (home, claude_config, plugin_data, fake_bin, lane_cwd):
        directory.mkdir(parents=True, exist_ok=True)

    python3 = fake_bin / "python3"
    python3.symlink_to(sys.executable)
    fake_claude = _write_fake_claude(fake_bin)
    fake_codex = fake_bin / "codex"
    fake_codex.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "if sys.argv[1:4] == ['plugin', 'list', '--json']:\n"
        "    print(json.dumps({'installed': [{'name': 'cmux-orchestrate',"
        " 'version': '0.10.21', 'installed': True, 'enabled': True,"
        " 'source': {'path': __import__('os').environ['FAKE_PLUGIN_ROOT']}}]}))\n"
        "else:\n"
        "    import time; time.sleep(1)\n"
    )
    fake_codex.chmod(0o755)
    _write_fake_cmux(fake_bin)
    state_path = tmp_path / "claude-state.json"
    calls_path = tmp_path / "claude-calls.jsonl"
    session_stdout = tmp_path / "session-start.stdout"
    session_stderr = tmp_path / "session-start.stderr"
    bootstrap_log = tmp_path / "bootstrap.jsonl"
    hook_calls = tmp_path / "hook-calls.jsonl"
    cmux_state = tmp_path / "cmux-state.json"
    state_path.write_text(
        json.dumps(
            {
                "marketplace_added": False,
                "plugins": [
                    {
                        "id": "other@example",
                        "version": "1.0.0",
                        "enabled": True,
                        "installPath": "/unused/other",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    calls_path.write_text("", encoding="utf-8")
    bootstrap_log.write_text("", encoding="utf-8")
    hook_calls.write_text("", encoding="utf-8")
    cmux_state.write_text("{}", encoding="utf-8")
    bootstrap_python = _write_fake_bootstrap_python(fake_bin, bootstrap_log)

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "CLAUDE_CONFIG_DIR": str(claude_config),
            "CLAUDE_PLUGIN_ROOT": str(plugin_root),
            "CLAUDE_PLUGIN_DATA": str(plugin_data),
            "ORCH_BOOTSTRAP_PYTHON": str(bootstrap_python),
            "CORCH_PYTHON": sys.executable,
            "CORCH_CLAUDE_BIN": str(fake_claude),
            "CORCH_INSTALL_PATH": str(launcher),
            "CORCH_PROFILE_PATH": str(profile),
            "FAKE_CLAUDE_STATE": str(state_path),
            "FAKE_CLAUDE_CALLS": str(calls_path),
            "FAKE_PLUGIN_ROOT": str(plugin_root),
            "FAKE_PROJECT": str(project),
            "FAKE_SESSION_STDOUT": str(session_stdout),
            "FAKE_SESSION_STDERR": str(session_stderr),
            "FAKE_HOOK_CALLS": str(hook_calls),
            "FAKE_CMUX_STATE": str(cmux_state),
            "PATH": f"{external_bin}:{fake_bin}:{plugin_root / 'bin'}:/usr/bin:/bin",
        }
    )

    assert not (plugin_data / "envs").exists()

    added = _run(
        [str(fake_claude), "plugin", "marketplace", "add", str(plugin_root)],
        cwd=project,
        env=env,
    )
    companion_installed = _run(
        [str(fake_claude), "plugin", "install", COMPOUND_ID, "--scope", "user"],
        cwd=project,
        env=env,
    )
    installed = _run(
        [str(fake_claude), "plugin", "install", PLUGIN_ID, "--scope", "user"],
        cwd=project,
        env=env,
    )
    assert (
        added.returncode == companion_installed.returncode == installed.returncode == 0
    )
    listing = json.loads(
        _run(
            [str(fake_claude), "plugin", "list", "--json"],
            cwd=project,
            env=env,
        ).stdout
    )
    plugin_records = [item for item in listing if item.get("id") == PLUGIN_ID]
    assert len(plugin_records) == 1
    assert plugin_records[0]["enabled"] is False
    assert plugin_records[0]["installPath"] == str(plugin_root)
    assert (
        json.loads((plugin_root / ".claude-plugin" / "plugin.json").read_text())[
            "defaultEnabled"
        ]
        is False
    )

    launcher_install = _run(
        ["/bin/sh", str(plugin_root / "scripts" / "install-corch-launcher.sh")],
        cwd=project,
        env=env,
    )
    assert launcher_install.returncode == 0, launcher_install.stderr
    assert launcher.is_file() and launcher.stat().st_mode & 0o111
    assert not profile.exists(), "installing the launcher must not activate a profile"

    # The first real SessionStart owns bootstrap, venv creation, dependency
    # installation, readiness, and atomic publication.  There is deliberately
    # no store binding yet, so the hook itself returns an empty context.
    corch = _run([str(launcher), "--model", "test-model"], cwd=project, env=env)
    assert corch.returncode == 0, corch.stderr
    profile_payload = json.loads(profile.read_text(encoding="utf-8"))
    assert profile_payload == {
        "enabledPlugins": {
            PLUGIN_ID: True,
            COMPOUND_ID: True,
            "other@example": False,
        }
    }
    assert json.loads(session_stdout.read_text(encoding="utf-8")) == {}
    first_session_stderr = session_stderr.read_text(encoding="utf-8")
    assert "orch bootstrap: prepared" in first_session_stderr
    observed_hooks = [
        json.loads(line) for line in hook_calls.read_text(encoding="utf-8").splitlines()
    ]
    assert observed_hooks == [
        {"event": "SessionStart", "returncode": 0},
        {"event": "PreToolUse", "returncode": 0},
        {"event": "Stop", "returncode": 0},
    ]

    # A real installed shim hands its profile lease through both Python
    # launchers into the long-lived Claude process. Explicit cleanup must skip
    # that stale-but-live inode, then reclaim it after Claude exits.
    live_ready = tmp_path / "live.ready"
    live_release = tmp_path / "live.release"
    live_settings = tmp_path / "live.settings"
    live_env = env | {
        "FAKE_LIVE_READY": str(live_ready),
        "FAKE_LIVE_RELEASE": str(live_release),
        "FAKE_LIVE_SETTINGS": str(live_settings),
    }
    live = subprocess.Popen(
        [str(launcher), "--model", "live-lease"],
        cwd=project,
        env=live_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    live_profile: Path | None = None
    try:
        deadline = time.monotonic() + 10
        while not live_ready.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert live_ready.exists()
        live_profile = Path(live_settings.read_text(encoding="utf-8"))
        stale = time.time() - 90_000
        os.utime(live_profile, (stale, stale))

        while_live = _run(
            [str(launcher), "--corch-profile-cleanup"],
            cwd=project,
            env=env,
        )
        assert while_live.returncode == 0, while_live.stderr
        assert live_profile.exists()
    finally:
        live_release.write_text("release", encoding="utf-8")
        _, live_stderr = live.communicate(timeout=20)
    assert live.returncode == 0, live_stderr
    assert live_profile is not None
    preview = _run(
        [str(launcher), "--corch-profile-cleanup-dry-run"],
        cwd=project,
        env=env,
    )
    assert preview.returncode == 0, preview.stderr
    assert f"would remove {live_profile}" in preview.stdout
    removed = _run(
        [str(launcher), "--corch-profile-cleanup"],
        cwd=project,
        env=env,
    )
    assert removed.returncode == 0, removed.stderr
    assert f"removed {live_profile}" in removed.stdout
    assert not live_profile.exists()

    ready_envs = list((plugin_data / "envs").iterdir())
    assert len(ready_envs) == 1
    ready_env = ready_envs[0]
    assert ready_env.name == "a" * 64
    assert (ready_env / ".orch-ready").read_text(encoding="utf-8").strip() == ("a" * 64)
    assert (ready_env / "bin" / "python").stat().st_mode & 0o111
    assert not (plugin_data / "bootstrap.lock").exists()
    assert not list((plugin_data / "staging").iterdir())

    bootstrap_calls = [
        json.loads(line) for line in bootstrap_log.read_text().splitlines()
    ]
    assert any(call[0] == "fingerprint" for call in bootstrap_calls)
    assert len([call for call in bootstrap_calls if call[0] == "venv"]) == 1
    assert (
        len(
            [
                call
                for call in bootstrap_calls
                if call[:5] == ["prepared-python", "-P", "-m", "pip", "install"]
            ]
        )
        == 1
    )
    assert any(call[:3] == ["prepared-python", "-P", "-c"] for call in bootstrap_calls)

    initialized = _run(
        ["orch", "init", "demo", "--root-base", str(store_base)],
        cwd=project,
        env=env,
    )
    assert initialized.returncode == 0, initialized.stderr
    store = store_base / "demo"
    bound = _run(["orch", "use", str(store)], cwd=project, env=env)
    assert bound.returncode == 0, bound.stderr
    lanes_path = project / ".orchestration" / "lanes.json"
    assert not lanes_path.exists()
    discovered = _run(["cmux-fleet", "discover", "workspace:1"], cwd=project, env=env)
    assert discovered.returncode == 0, discovered.stderr
    assert "workspace:1: 1 lanes -> 1" in discovered.stdout
    lanes = json.loads(lanes_path.read_text(encoding="utf-8"))
    assert lanes == {
        "schema_version": 2,
        "lanes": {
            "1": {
                "workspace": "workspace:1",
                "surface": "surface:1",
                "pane": "pane:1",
                "role": "control",
            }
        },
        "groups": {"all": ["1"], "workspace1": ["1"]},
    }
    assert json.loads(cmux_state.read_text())["tree_calls"] == ["workspace:1"]

    # Discovery is deliberately control-only. The operator must publish the
    # complete worker identity/execution envelope before product dispatch.
    lanes["lanes"]["1"].update(
        {
            "role": "worker",
            "session": {"id": "installed-worker-1", "launch_id": "launch-1"},
            "execution": {
                "mode": "writable",
                "repository_root": str(project),
                "worktree_root": str(tmp_path / "worker-worktrees"),
                "orch_executable": str(plugin_root / "bin" / "orch"),
            },
        }
    )
    lanes_path.write_text(json.dumps(lanes), encoding="utf-8")
    (project / "tracked.txt").write_text("installed base\n", encoding="utf-8")
    _run(["git", "init", "-q"], cwd=project, env=env)
    _run(
        ["git", "config", "user.email", "installed@example.invalid"],
        cwd=project,
        env=env,
    )
    _run(["git", "config", "user.name", "Installed Test"], cwd=project, env=env)
    _run(["git", "add", "-A"], cwd=project, env=env)
    committed = _run(["git", "commit", "-qm", "installed base"], cwd=project, env=env)
    assert committed.returncode == 0, committed.stderr

    spawned = _run(
        ["orch", "spawn", "unit-1", "--state", "dispatchable"],
        cwd=lane_cwd,
        env=env,
    )
    assert spawned.returncode == 0, spawned.stderr
    assigned = _run(
        ["orch", "template", "assign", "unit-1", "tier1-impl"],
        cwd=project,
        env=env,
    )
    assert assigned.returncode == 0, assigned.stderr

    session_after_binding = subprocess.run(
        [str(plugin_root / "scripts" / "session-start.sh")],
        cwd=project,
        env=env | {"ORCH_MASTER": "1"},
        input=json.dumps({"cwd": str(project), "session_id": "installed-session-2"}),
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert session_after_binding.returncode == 0, session_after_binding.stderr
    assert "variant-analysis toolchain is not ready" in session_after_binding.stderr
    assert "analysis-tools setup --json" in session_after_binding.stderr
    second_context = json.loads(session_after_binding.stdout)
    assert second_context["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert "unit-1" in second_context["hookSpecificOutput"]["additionalContext"]

    before = _run(["orch", "brief"], cwd=project, env=env)
    assert before.returncode == 0, before.stderr
    assert "unit-1" in before.stdout
    dispatched = _run(
        [
            "cmux-fleet",
            "send",
            "--lanes",
            "1",
            "--prompt",
            "Implement the smallest controlled unit.",
            "--node",
            "1=unit-1",
            "--stage",
            "impl",
            "--settle",
            "0",
            "--tries",
            "1",
        ],
        cwd=lane_cwd,
        env=env,
    )
    assert dispatched.returncode == 0, dispatched.stderr
    assert "1" in dispatched.stdout

    lane_view = _run(["orch", "show", "unit-1", "--json"], cwd=lane_cwd, env=env)
    assert lane_view.returncode == 0, lane_view.stderr
    lane_events = json.loads(lane_view.stdout)["events"]
    dispatches = [
        event for event in lane_events if event["type"] == "dispatch_attempted"
    ]
    results = [event for event in lane_events if event["type"] == "dispatch_result"]
    assert len(dispatches) == 1
    assert results[-1]["data"] == {
        "attempt": dispatches[0]["data"]["attempt"],
        "lane": "1",
        "outcome": "dispatch_delivered",
    }
    execution_lease = next(
        event for event in lane_events if event["type"] == "execution_lease"
    )["data"]
    worker_env = env | {
        "ORCH_STORE": str(store),
        "ORCH_LEASE_ID": execution_lease["lease_id"],
        "ORCH_LANE": "1",
        "ORCH_SESSION_ID": execution_lease["session_id"],
        "CMUX_WORKSPACE_ID": execution_lease["workspace"],
        "CMUX_SURFACE_ID": execution_lease["surface"],
    }
    worker_checkout = Path(execution_lease["checkout_path"])

    # SessionStart ran before fleet could publish the binding to this already
    # running worker.  Its first real installed PreToolUse is the bounded
    # bootstrap acknowledgement and must record worker_started exactly once.
    pretool_payload = json.dumps(
        {
            "tool_name": "Bash",
            "tool_input": {"command": "git status --short"},
            "cwd": str(worker_checkout),
        }
    )
    for _ in range(2):
        pretool = subprocess.run(
            [str(plugin_root / "bin" / "orch"), "hook", "pretool"],
            cwd=worker_checkout,
            env=worker_env,
            input=pretool_payload,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert pretool.returncode == 0, pretool.stderr
        assert json.loads(pretool.stdout) == {}
    lane_view = _run(["orch", "show", "unit-1", "--json"], cwd=lane_cwd, env=env)
    lane_events = json.loads(lane_view.stdout)["events"]
    started = [
        event
        for event in lane_events
        if event["type"] == "dispatch_result"
        and event["data"].get("outcome") == "worker_started"
    ]
    assert len(started) == 1
    assert started[0]["data"]["attempt"] == dispatches[0]["data"]["attempt"]

    lane_next = _run(
        ["orch", "next", "--lane", "1", "--json"],
        cwd=lane_cwd,
        env=env,
    )
    assert lane_next.returncode == 0, lane_next.stderr
    assert json.loads(lane_next.stdout)["node"] == "unit-1"
    lane_env = dict(env, ORCH_LANE="1")
    # The hook receives its cwd from the harness payload, just as Claude does.
    blocked_stop = subprocess.run(
        ["orch", "hook", "lane-stop"],
        cwd=lane_cwd,
        env=lane_env,
        input=json.dumps({"cwd": str(lane_cwd)}),
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert blocked_stop.returncode == 0, blocked_stop.stderr
    assert json.loads(blocked_stop.stdout)["decision"] == "block"

    claimed = _run(
        [
            "orch",
            "claim",
            "unit-1",
            "--type",
            "work_done",
            "--data",
            '{"stage":"impl"}',
        ],
        cwd=worker_checkout,
        env=worker_env,
    )
    assert claimed.returncode == 0, claimed.stderr
    completed = _run(
        ["orch", "stage", "complete", "unit-1", "impl"],
        cwd=worker_checkout,
        env=worker_env,
    )
    assert completed.returncode == 0, completed.stderr
    lane_view = _run(["orch", "show", "unit-1", "--json"], cwd=lane_cwd, env=env)
    lane_events = json.loads(lane_view.stdout)["events"]
    worker_claim = next(event for event in lane_events if event["type"] == "work_done")
    stage_completion = next(
        event for event in lane_events if event["type"] == "stage_completed"
    )
    assert worker_claim["data"]["lease_id"] == execution_lease["lease_id"]
    assert stage_completion["data"]["lease_id"] == execution_lease["lease_id"]
    completed_stop = subprocess.run(
        ["orch", "hook", "lane-stop"],
        cwd=worker_checkout,
        env=worker_env,
        input=json.dumps({"cwd": str(worker_checkout)}),
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert completed_stop.returncode == 0, completed_stop.stderr
    assert json.loads(completed_stop.stdout) == {}

    closed = _run(
        [
            "orch",
            "capture",
            "result",
            "--node",
            "unit-1",
            "--lane",
            "1",
            "--attempt",
            str(dispatches[0]["data"]["attempt"]),
            "--outcome",
            "worker_terminal",
        ],
        cwd=project,
        env=env,
    )
    assert closed.returncode == 0, closed.stderr
    after = _run(["orch", "brief"], cwd=lane_cwd, env=env)
    assert after.returncode == 0, after.stderr
    assert "1 -> unit-1 attempt 1 worker_terminal" in after.stdout
    allowed_stop = subprocess.run(
        ["orch", "hook", "lane-stop"],
        cwd=lane_cwd,
        env=lane_env,
        input=json.dumps({"cwd": str(lane_cwd)}),
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert allowed_stop.returncode == 0, allowed_stop.stderr
    assert json.loads(allowed_stop.stdout) == {}
    assert str(store) in bound.stdout

    calls = [json.loads(line) for line in calls_path.read_text().splitlines()]
    assert ["plugin", "marketplace", "add", str(plugin_root)] in calls
    assert ["plugin", "install", COMPOUND_ID, "--scope", "user"] in calls
    assert ["plugin", "install", PLUGIN_ID, "--scope", "user"] in calls
    launch_call = next(
        call
        for call in calls
        if call[:1] == ["--settings"] and call[2:] == ["--model", "test-model"]
    )
    launch_profile = Path(launch_call[1])
    assert launch_profile != profile
    assert launch_profile.parent == profile.parent
    assert launch_profile.name.startswith("orchestration.launch-")
    assert launch_profile.stat().st_mode & 0o777 == 0o600
    assert json.loads(launch_profile.read_text(encoding="utf-8")) == profile_payload
    assert not any(
        str(path).startswith(str(Path.home()))
        for path in (profile, launch_profile, store, launcher)
    )
