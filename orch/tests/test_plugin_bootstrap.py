"""Installed-plugin dependency bootstrap contracts (packaging U3).

The shell bootstrap is exercised through copied plugin roots and a tiny fake
Python executable.  That keeps concurrency and failure tests deterministic and
offline while still driving the real shell scripts and filesystem publication
seam.
"""

from __future__ import annotations

import os
from pathlib import Path
import signal
import shutil
import subprocess
import sys
import textwrap
import time

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP = REPO_ROOT / "scripts" / "bootstrap-venv.sh"
BIN_ORCH = REPO_ROOT / "bin" / "orch"
REQUIREMENTS = REPO_ROOT / "scripts" / "requirements.lock"
FINGERPRINT = REPO_ROOT / "scripts" / "bootstrap-fingerprint.py"


def _make_plugin_root(path: Path, requirements: str = "dep==1\n") -> Path:
    (path / "scripts").mkdir(parents=True)
    (path / "bin").mkdir()
    shutil.copy2(BOOTSTRAP, path / "scripts" / "bootstrap-venv.sh")
    shutil.copy2(FINGERPRINT, path / "scripts" / "bootstrap-fingerprint.py")
    shutil.copy2(BIN_ORCH, path / "bin" / "orch")
    (path / "scripts" / "requirements.lock").write_text(
        requirements, encoding="utf-8"
    )
    return path


def _fake_python(tmp_path: Path) -> tuple[Path, Path]:
    """Return a fake CPython executable and its append-only operation log."""
    fake_dir = tmp_path / "fake-bin"
    fake_dir.mkdir()
    fake = fake_dir / "python3"
    log = tmp_path / "fake-python.log"
    fake.write_text(
        textwrap.dedent(
            f"""\
            #!{sys.executable}
            import hashlib
            import os
            from pathlib import Path
            import signal
            import sys
            import time

            args = sys.argv[1:]
            safe_args = args[1:] if args[:1] == ["-P"] else args
            log = Path(os.environ["FAKE_LOG"])

            def record(message):
                with log.open("a", encoding="utf-8") as stream:
                    stream.write(message + "\\n")

            def record_signal(signum, _frame):
                record("signal:" + str(signum))
                raise SystemExit(128 + signum)

            for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGQUIT, signal.SIGTERM):
                signal.signal(signum, record_signal)

            if safe_args and safe_args[0] == "-c":
                os.execv(safe_args[2], safe_args[2:])

            if safe_args and safe_args[0].endswith("bootstrap-fingerprint.py"):
                requirements = Path(safe_args[1]).read_bytes()
                identity = "|".join(
                    (
                        os.environ.get("FAKE_PYTHON_ID", "cpython-3.12-test"),
                        str(Path(sys.argv[0]).resolve()),
                        str(Path(safe_args[3]).resolve()),
                    )
                )
                bootstrap_format = safe_args[2]
                payload = b"\\0".join(
                    (requirements, identity.encode(), bootstrap_format.encode())
                )
                print(hashlib.sha256(payload).hexdigest())
                raise SystemExit(0)

            if safe_args and safe_args[0] == "-":
                requirements = Path(safe_args[1]).read_bytes()
                identity = "|".join(
                    (
                        os.environ.get("FAKE_PYTHON_ID", "cpython-3.12-test"),
                        str(Path(sys.argv[0]).resolve()),
                        str(Path(safe_args[3]).resolve()),
                    )
                )
                bootstrap_format = safe_args[2]
                payload = b"\\0".join((requirements, identity.encode(), bootstrap_format.encode()))
                print(hashlib.sha256(payload).hexdigest())
                raise SystemExit(0)

            if safe_args[:2] == ["-m", "venv"]:
                target = Path(safe_args[2])
                record("venv:" + target.name)
                delay = float(os.environ.get("FAKE_VENV_DELAY", "0"))
                if delay:
                    time.sleep(delay)
                (target / "bin").mkdir(parents=True)
                env_python = target / "bin" / "python"
                env_python.write_text(
                    "#!{sys.executable}\\n"
                    "import os\\n"
                    "from pathlib import Path\\n"
                    "import sys\\n"
                    "args = sys.argv[1:]\\n"
                    "args = args[1:] if args[:1] == ['-P'] else args\\n"
                    "log = Path(os.environ['FAKE_LOG'])\\n"
                    "with log.open('a', encoding='utf-8') as stream:\\n"
                    "    stream.write(('pip:' if args[:3] == ['-m', 'pip', 'install'] else 'exec:') + Path(__file__).resolve().parents[1].name + '\\\\n')\\n"
                    "    if args[:1] == ['-c']:\\n"
                    "        stream.write('ready-safe:' + os.environ.get('PYTHONPATH', '') + ':' + os.environ.get('PYTHONSAFEPATH', '') + '\\\\n')\\n"
                    "if args[:3] == ['-m', 'pip', 'install'] and os.environ.get('FAKE_INSTALL_FAIL'):\\n"
                    "    raise SystemExit(23)\\n"
                    "if args[:1] == ['-c'] and os.environ.get('FAKE_READY_FAIL'):\\n"
                    "    raise SystemExit(24)\\n"
                    "if args[:2] == ['-m', 'orch']:\\n"
                    "    print('fake-orch:' + Path(__file__).resolve().parents[1].name)\\n",
                    encoding="utf-8",
                )
                env_python.chmod(0o755)
                raise SystemExit(0)

            raise SystemExit("unexpected fake python invocation: " + repr(args))
            """
        ),
        encoding="utf-8",
    )
    fake.chmod(0o755)
    return fake, log


def _env(root: Path, data: Path, fake_python: Path, log: Path, **extra: str) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "CLAUDE_PLUGIN_ROOT": str(root),
            "CLAUDE_PLUGIN_DATA": str(data),
            "ORCH_BOOTSTRAP_PYTHON": str(fake_python),
            "FAKE_LOG": str(log),
            # Deliberately exclude Homebrew's bin so runtime coverage proves
            # the fallback has no global-uv dependency.
            "PATH": f"{fake_python.parent}:/usr/bin:/bin",
        }
    )
    env.update(extra)
    return env


def _run_bootstrap(
    root: Path, data: Path, fake_python: Path, log: Path, **extra: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(root / "scripts" / "bootstrap-venv.sh")],
        env=_env(root, data, fake_python, log, **extra),
        text=True,
        capture_output=True,
        timeout=10,
    )


def _ready_dirs(data: Path) -> list[Path]:
    envs = data / "envs"
    if not envs.is_dir():
        return []
    return sorted(path for path in envs.iterdir() if (path / ".orch-ready").is_file())


def test_fresh_bootstrap_without_global_uv_publishes_ready_env(tmp_path):
    root = _make_plugin_root(tmp_path / "plugin")
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)

    result = _run_bootstrap(root, data, fake, log)

    assert result.returncode == 0, result.stderr
    ready = _ready_dirs(data)
    assert len(ready) == 1
    assert (ready[0] / "bin" / "python").is_file()
    assert "pip:" in log.read_text(encoding="utf-8")
    assert "uv" not in result.stderr.lower()


def test_managed_bootstrap_without_plugin_data_fails_closed(tmp_path):
    root = _make_plugin_root(tmp_path / "plugin")
    fake, log = _fake_python(tmp_path)
    env = _env(root, tmp_path / "unused-data", fake, log)
    env.pop("CLAUDE_PLUGIN_DATA")

    result = subprocess.run(
        [str(root / "scripts" / "bootstrap-venv.sh")],
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert result.returncode == 2
    assert "CLAUDE_PLUGIN_DATA" in result.stderr


def test_unchanged_fingerprint_is_a_fast_noop(tmp_path):
    root = _make_plugin_root(tmp_path / "plugin")
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)
    assert _run_bootstrap(root, data, fake, log).returncode == 0

    before = log.read_text(encoding="utf-8")
    result = _run_bootstrap(root, data, fake, log)

    assert result.returncode == 0, result.stderr
    assert log.read_text(encoding="utf-8") == before
    assert len(_ready_dirs(data)) == 1


def test_concurrent_starts_build_once_and_never_publish_partial_env(tmp_path):
    root = _make_plugin_root(tmp_path / "plugin")
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)
    env = _env(root, data, fake, log, FAKE_VENV_DELAY="0.3")

    first = subprocess.Popen(
        [str(root / "scripts" / "bootstrap-venv.sh")],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    second = subprocess.Popen(
        [str(root / "scripts" / "bootstrap-venv.sh")],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    first_out = first.communicate(timeout=10)
    second_out = second.communicate(timeout=10)

    assert first.returncode == second.returncode == 0, (first_out, second_out)
    operations = log.read_text(encoding="utf-8").splitlines()
    assert sum(line.startswith("venv:") for line in operations) == 1
    assert sum(line.startswith("pip:") for line in operations) == 1
    assert len(_ready_dirs(data)) == 1
    assert not list((data / "staging").glob("*"))


def test_signal_cleanup_runs_once_and_successor_can_acquire_lock(tmp_path):
    root = _make_plugin_root(tmp_path / "plugin")
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)
    env = _env(root, data, fake, log, FAKE_VENV_DELAY="1")
    first = subprocess.Popen(
        [str(root / "scripts" / "bootstrap-venv.sh")],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    deadline = time.monotonic() + 5
    while not (data / "bootstrap.lock").is_dir():
        assert time.monotonic() < deadline
        time.sleep(0.01)

    first.terminate()
    first.communicate(timeout=3)
    successor = _run_bootstrap(root, data, fake, log)

    script = (root / "scripts" / "bootstrap-venv.sh").read_text()
    assert "trap 'cleanup; exit 130'" not in script
    assert successor.returncode == 0, successor.stderr
    assert len(_ready_dirs(data)) == 1
    assert not (data / "bootstrap.lock").exists()


@pytest.mark.parametrize(
    "signum", [signal.SIGHUP, signal.SIGINT, signal.SIGQUIT, signal.SIGTERM]
)
def test_bootstrap_forwards_signal_identity_and_conventional_status(
    tmp_path, signum
):
    root = _make_plugin_root(tmp_path / "plugin")
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)
    env = _env(root, data, fake, log, FAKE_VENV_DELAY="30")
    process = subprocess.Popen(
        [str(root / "scripts" / "bootstrap-venv.sh")],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 5
        while not (data / "bootstrap.lock").is_dir() or not log.is_file():
            assert time.monotonic() < deadline
            time.sleep(0.01)

        process.send_signal(signum)
        process.communicate(timeout=5)

        assert process.returncode == 128 + signum
        assert f"signal:{signum}" in log.read_text(encoding="utf-8").splitlines()
        assert not (data / "bootstrap.lock").exists()
        assert not list((data / "staging").glob("*"))
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        if process.poll() is None:
            process.communicate(timeout=2)


def test_failed_new_root_keeps_old_root_environment_usable(tmp_path):
    old_root = _make_plugin_root(tmp_path / "old", "dep==1\n")
    new_root = _make_plugin_root(tmp_path / "new", "dep==2\n")
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)
    assert _run_bootstrap(old_root, data, fake, log).returncode == 0
    old_ready = _ready_dirs(data)[0]

    failed = _run_bootstrap(
        new_root, data, fake, log, FAKE_INSTALL_FAIL="1"
    )
    old_env = _env(old_root, data, fake, log)
    # bin/orch must key from its own cache root even if a stale caller leaks a
    # different CLAUDE_PLUGIN_ROOT value into the shell environment.
    old_env["CLAUDE_PLUGIN_ROOT"] = str(new_root)
    old_cli = subprocess.run(
        [str(old_root / "bin" / "orch"), "--help"],
        env=old_env,
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert failed.returncode != 0
    assert "install" in failed.stderr.lower()
    assert old_ready in _ready_dirs(data)
    assert old_cli.returncode == 0, old_cli.stderr
    assert old_ready.name in old_cli.stdout


def test_installed_launcher_never_falls_back_to_global_uv_when_unready(tmp_path):
    root = _make_plugin_root(tmp_path / "plugin")
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)
    uv_log = tmp_path / "uv.log"
    fake_uv = fake.parent / "uv"
    fake_uv.write_text(
        "#!/bin/sh\necho invoked >>\"$FAKE_UV_LOG\"\nexit 0\n",
        encoding="utf-8",
    )
    fake_uv.chmod(0o755)
    env = _env(root, data, fake, log, FAKE_UV_LOG=str(uv_log))

    result = subprocess.run(
        [str(root / "bin" / "orch"), "--help"],
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert result.returncode == 2
    assert "prepared environment is unavailable" in result.stderr
    assert not uv_log.exists()


def test_hook_entry_fails_open_loudly_when_prepared_environment_is_unavailable(
    tmp_path,
):
    root = _make_plugin_root(tmp_path / "plugin")
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)
    env = _env(root, data, fake, log)

    result = subprocess.run(
        [str(root / "bin" / "orch"), "hook", "pretool"],
        env=env,
        input='{"tool_name":"Bash","tool_input":{"command":"df -h"}}',
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert result.returncode == 0
    assert result.stdout == "{}\n"
    assert "policy was not evaluated (fail-open)" in result.stderr
    assert "prepared plugin environment is unavailable" in result.stderr


def test_bootstrap_fingerprint_path_does_not_require_a_shell_heredoc():
    script = BOOTSTRAP.read_text(encoding="utf-8")

    assert "bootstrap-fingerprint.py" in script
    assert "<<" not in script


def test_managed_launcher_without_plugin_data_never_uses_global_uv(tmp_path):
    root = _make_plugin_root(tmp_path / "plugin")
    fake, log = _fake_python(tmp_path)
    uv_log = tmp_path / "uv.log"
    fake_uv = fake.parent / "uv"
    fake_uv.write_text(
        "#!/bin/sh\necho invoked >>\"$FAKE_UV_LOG\"\nexit 0\n",
        encoding="utf-8",
    )
    fake_uv.chmod(0o755)
    env = _env(
        root,
        tmp_path / "unused-data",
        fake,
        log,
        FAKE_UV_LOG=str(uv_log),
    )
    env.pop("CLAUDE_PLUGIN_DATA")

    result = subprocess.run(
        [str(root / "bin" / "orch"), "--help"],
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert result.returncode == 2
    assert "CLAUDE_PLUGIN_DATA" in result.stderr
    assert not uv_log.exists()


def test_failed_readiness_import_never_publishes_staged_env(tmp_path):
    root = _make_plugin_root(tmp_path / "plugin")
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)

    result = _run_bootstrap(root, data, fake, log, FAKE_READY_FAIL="1")

    assert result.returncode != 0
    assert "readiness import failed" in result.stderr
    assert _ready_dirs(data) == []
    assert not list((data / "staging").glob("*"))


def test_old_and_new_roots_select_their_own_dependency_environments(tmp_path):
    old_root = _make_plugin_root(tmp_path / "old", "dep==1\n")
    new_root = _make_plugin_root(tmp_path / "new", "dep==2\n")
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)
    old_process = subprocess.Popen(
        [str(old_root / "scripts" / "bootstrap-venv.sh")],
        env=_env(old_root, data, fake, log, FAKE_VENV_DELAY="0.3"),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    time.sleep(0.05)
    new_process = subprocess.Popen(
        [str(new_root / "scripts" / "bootstrap-venv.sh")],
        env=_env(new_root, data, fake, log),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    old_stdout, old_stderr = old_process.communicate(timeout=10)
    new_stdout, new_stderr = new_process.communicate(timeout=10)
    assert old_process.returncode == 0, old_stdout + old_stderr
    assert new_process.returncode == 0, new_stdout + new_stderr
    ready_names = {path.name for path in _ready_dirs(data)}
    assert len(ready_names) == 2

    old_cli = subprocess.run(
        [str(old_root / "bin" / "orch"), "--help"],
        env=_env(old_root, data, fake, log),
        text=True,
        capture_output=True,
        timeout=10,
    )
    new_cli = subprocess.run(
        [str(new_root / "bin" / "orch"), "--help"],
        env=_env(new_root, data, fake, log),
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert old_cli.returncode == new_cli.returncode == 0
    old_key = old_cli.stdout.strip().removeprefix("fake-orch:")
    new_key = new_cli.stdout.strip().removeprefix("fake-orch:")
    assert {old_key, new_key} == ready_names


def test_equal_locks_in_distinct_plugin_roots_never_share_readiness(tmp_path):
    old_root = _make_plugin_root(tmp_path / "old", "dep==1\n")
    new_root = _make_plugin_root(tmp_path / "new", "dep==1\n")
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)

    assert _run_bootstrap(old_root, data, fake, log).returncode == 0
    assert _run_bootstrap(new_root, data, fake, log).returncode == 0

    assert len(_ready_dirs(data)) == 2


def test_python_identity_change_selects_new_environment(tmp_path):
    root = _make_plugin_root(tmp_path / "plugin")
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)

    assert _run_bootstrap(
        root, data, fake, log, FAKE_PYTHON_ID="cpython-3.12-platform-a"
    ).returncode == 0
    assert _run_bootstrap(
        root, data, fake, log, FAKE_PYTHON_ID="cpython-3.13-platform-a"
    ).returncode == 0

    assert len(_ready_dirs(data)) == 2


def test_in_place_python_patch_change_selects_new_fingerprint(tmp_path):
    root = _make_plugin_root(tmp_path / "plugin")
    data = tmp_path / "data"
    wrapper = tmp_path / "patch-python"
    wrapper.write_text(
        f"#!{sys.executable}\n"
        "import collections, os, sys\n"
        "Version = collections.namedtuple("
        "'Version', 'major minor micro releaselevel serial')\n"
        "sys.version_info = Version(3, 12, int(os.environ['FAKE_PATCH']), 'final', 0)\n"
        "args = sys.argv[1:]\n"
        "args = args[1:] if args[:1] == ['-P'] else args\n"
        "source = open(args[0], encoding='utf-8').read()\n"
        "sys.argv = args\n"
        "exec(compile(source, '<fingerprint>', 'exec'), {'__name__': '__main__'})\n",
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    env = os.environ.copy()
    env.update(
        {
            "CLAUDE_PLUGIN_ROOT": str(root),
            "CLAUDE_PLUGIN_DATA": str(data),
            "ORCH_BOOTSTRAP_PYTHON": str(wrapper),
        }
    )

    env["FAKE_PATCH"] = "1"
    first = subprocess.run(
        [str(root / "scripts" / "bootstrap-venv.sh"), "--fingerprint"],
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )
    env["FAKE_PATCH"] = "2"
    second = subprocess.run(
        [str(root / "scripts" / "bootstrap-venv.sh"), "--fingerprint"],
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert first.returncode == second.returncode == 0
    assert first.stdout.strip() != second.stdout.strip()


def test_managed_launcher_uses_plugin_code_not_cwd_or_inherited_pythonpath(
    tmp_path,
):
    root = _make_plugin_root(tmp_path / "plugin")
    package = root / "orch"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "__main__.py").write_text(
        "print('PLUGIN_ORCH')\n", encoding="utf-8"
    )
    cwd = tmp_path / "project"
    (cwd / "orch").mkdir(parents=True)
    (cwd / "orch" / "__init__.py").write_text("", encoding="utf-8")
    (cwd / "orch" / "__main__.py").write_text(
        "print('PROJECT_ORCH')\n", encoding="utf-8"
    )
    inherited = tmp_path / "inherited"
    (inherited / "orch").mkdir(parents=True)
    (inherited / "orch" / "__init__.py").write_text("", encoding="utf-8")
    (inherited / "orch" / "__main__.py").write_text(
        "print('INHERITED_ORCH')\n", encoding="utf-8"
    )
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)
    env = _env(root, data, fake, log)
    env["PYTHONPATH"] = str(inherited)
    located = subprocess.run(
        [str(root / "scripts" / "bootstrap-venv.sh"), "--env-dir"],
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
        check=True,
    )
    env_dir = Path(located.stdout.strip())
    (env_dir / "bin").mkdir(parents=True)
    (env_dir / "bin" / "python").symlink_to(sys.executable)
    (env_dir / ".orch-ready").write_text(env_dir.name + "\n", encoding="utf-8")

    result = subprocess.run(
        [str(root / "bin" / "orch")],
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "PLUGIN_ORCH"


def test_readiness_import_uses_only_safe_plugin_pythonpath(tmp_path):
    root = _make_plugin_root(tmp_path / "plugin")
    cwd = tmp_path / "project"
    (cwd / "orch").mkdir(parents=True)
    (cwd / "orch" / "__init__.py").write_text(
        "raise AssertionError('project package must not be imported')\n",
        encoding="utf-8",
    )
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)
    env = _env(root, data, fake, log)
    env["PYTHONPATH"] = str(tmp_path / "inherited")

    result = subprocess.run(
        [str(root / "scripts" / "bootstrap-venv.sh")],
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert result.returncode == 0, result.stderr
    assert f"ready-safe:{root}:1" in log.read_text(encoding="utf-8").splitlines()


def test_fingerprint_ignores_cwd_and_inherited_pythonpath_modules(tmp_path):
    root = _make_plugin_root(tmp_path / "plugin")
    hostile = tmp_path / "project"
    hostile.mkdir()
    for module in ("hashlib", "pathlib", "platform", "sysconfig"):
        (hostile / f"{module}.py").write_text(
            "raise AssertionError('host module must not load')\n",
            encoding="utf-8",
        )
    env = os.environ.copy()
    env.update(
        {
            "CLAUDE_PLUGIN_ROOT": str(root),
            "CLAUDE_PLUGIN_DATA": str(tmp_path / "data"),
            "ORCH_BOOTSTRAP_PYTHON": sys.executable,
            "PYTHONPATH": str(hostile),
        }
    )

    result = subprocess.run(
        [str(root / "scripts" / "bootstrap-venv.sh"), "--fingerprint"],
        cwd=hostile,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert result.returncode == 0, result.stderr
    assert len(result.stdout.strip()) == 64


def test_base_interpreter_path_change_selects_new_environment(tmp_path):
    root = _make_plugin_root(tmp_path / "plugin")
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)
    assert _run_bootstrap(root, data, fake, log).returncode == 0

    relocated_dir = tmp_path / "relocated-bin"
    relocated_dir.mkdir()
    relocated = relocated_dir / "python3"
    shutil.copy2(fake, relocated)
    second = _run_bootstrap(root, data, relocated, log)

    assert second.returncode == 0, second.stderr
    assert len(_ready_dirs(data)) == 2
    script = (root / "scripts" / "bootstrap-fingerprint.py").read_text()
    assert "Path(sys.executable).resolve()" in script


def test_bootstrap_format_change_selects_new_environment(tmp_path):
    old_root = _make_plugin_root(tmp_path / "old")
    new_root = _make_plugin_root(tmp_path / "new")
    script = new_root / "scripts" / "bootstrap-venv.sh"
    script.write_text(
        script.read_text(encoding="utf-8").replace(
            "BOOTSTRAP_FORMAT=4", "BOOTSTRAP_FORMAT=5"
        ),
        encoding="utf-8",
    )
    script.chmod(0o755)
    data = tmp_path / "data"
    fake, log = _fake_python(tmp_path)

    assert _run_bootstrap(old_root, data, fake, log).returncode == 0
    assert _run_bootstrap(new_root, data, fake, log).returncode == 0

    assert len(_ready_dirs(data)) == 2


def test_lock_timeout_is_bounded_and_actionable(tmp_path):
    root = _make_plugin_root(tmp_path / "plugin")
    data = tmp_path / "data"
    (data / "bootstrap.lock").mkdir(parents=True)
    fake, log = _fake_python(tmp_path)

    started = time.monotonic()
    result = _run_bootstrap(
        root,
        data,
        fake,
        log,
        ORCH_BOOTSTRAP_LOCK_TIMEOUT_SECONDS="1",
    )

    assert result.returncode != 0
    assert time.monotonic() - started < 4
    assert "lock" in result.stderr.lower()
    assert "remove" in result.stderr.lower()


def test_python_older_than_312_fails_before_creating_environment(tmp_path):
    old_python = tmp_path / "python-old"
    old_python.write_text(
        textwrap.dedent(
            f"""\
            #!{sys.executable}
            import sys
            args = sys.argv[1:]
            args = args[1:] if args[:1] == ["-P"] else args
            source = open(args[0], encoding="utf-8").read()
            sys.argv = args
            sys.version_info = (3, 9, 0)
            exec(source)
            """
        ),
        encoding="utf-8",
    )
    old_python.chmod(0o755)
    root = _make_plugin_root(tmp_path / "plugin")
    data = tmp_path / "data"
    env = os.environ.copy()
    env.update(
        {
            "CLAUDE_PLUGIN_ROOT": str(root),
            "CLAUDE_PLUGIN_DATA": str(data),
            "ORCH_BOOTSTRAP_PYTHON": str(old_python),
            "PATH": "/usr/bin:/bin",
        }
    )

    result = subprocess.run(
        [str(root / "scripts" / "bootstrap-venv.sh")],
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert result.returncode != 0
    assert "requires CPython >=3.12" in result.stderr
    assert not (data / "envs").exists()


def test_requirements_export_matches_uv_lock():
    assert REQUIREMENTS.is_file()
    uv = shutil.which("uv")
    assert uv is not None, "uv is a maintainer dependency for the lock-parity gate"
    exported = subprocess.run(
        [
            uv,
            "export",
            "--frozen",
            "--no-dev",
            "--no-emit-project",
            "--no-annotate",
            "--no-header",
            "--format",
            "requirements.txt",
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=True,
    ).stdout
    assert REQUIREMENTS.read_text(encoding="utf-8") == exported
    assert "--hash=sha256:" in exported


def test_current_environment_can_import_runtime_surface():
    result = subprocess.run(
        [sys.executable, "-c", "import orch, pydantic, textual"],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
