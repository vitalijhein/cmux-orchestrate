"""Ownership-aware Codex and Claude Code Serena registration adapters."""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import subprocess
from typing import Callable

from orch.private_files import atomic_write_text
from orch.profile import ProfileError


class HostError(ProfileError):
    pass


Runner = Callable[..., subprocess.CompletedProcess[str]]


def _publish_if_changed(path: Path, content: str, *, mode: int) -> bool:
    try:
        current = path.read_text(encoding="utf-8")
        metadata = path.stat(follow_symlinks=False)
    except FileNotFoundError:
        pass
    except (OSError, UnicodeDecodeError) as exc:
        raise HostError(f"proxy-runtime-invalid: {exc}") from exc
    else:
        if (
            current == content
            and stat.S_ISREG(metadata.st_mode)
            and metadata.st_uid == os.getuid()
            and metadata.st_mode & 0o777 == mode
        ):
            return False
    atomic_write_text(path, content, mode=mode)
    return True


def install_stable_proxy_runtime(
    *, source_root: Path, target: Path, serena: Path
) -> tuple[Path, bool]:
    """Install a self-contained proxy runtime outside disposable plugin caches."""

    if not source_root.is_absolute() or not target.is_absolute() or not serena.is_absolute():
        raise HostError("proxy-runtime-path-invalid: paths must be absolute")
    module_root = target.parent.parent / "lib/cmux-orchestrate-proxy/orch"
    try:
        proxy_module = (source_root / "orch/serena_mcp_proxy.py").read_text(encoding="utf-8")
        private_files = (source_root / "orch/private_files.py").read_text(encoding="utf-8")
        compile(proxy_module, "serena_mcp_proxy.py", "exec")
        compile(private_files, "private_files.py", "exec")
        serena_metadata = serena.stat(follow_symlinks=False)
        if (
            not stat.S_ISREG(serena_metadata.st_mode)
            or serena_metadata.st_uid != os.getuid()
            or serena_metadata.st_mode & 0o022
            or serena_metadata.st_mode & 0o111 == 0
        ):
            raise OSError("Serena executable is not a trusted operator-owned executable")
        changed = _publish_if_changed(module_root / "__init__.py", "", mode=0o600)
        changed |= _publish_if_changed(
            module_root / "private_files.py", private_files, mode=0o600
        )
        changed |= _publish_if_changed(
            module_root / "serena_mcp_proxy.py", proxy_module, mode=0o600
        )
        launcher = (
            "#!/usr/bin/env python3\n"
            "from pathlib import Path\n"
            "import sys\n"
            f"sys.path.insert(0, {str(module_root.parent)!r})\n"
            "from orch.serena_mcp_proxy import serve\n"
            "if len(sys.argv) != 2 or not sys.argv[1].startswith('--context='):\n"
            "    raise SystemExit('usage: serena-mcp-proxy --context=<host>')\n"
            f"raise SystemExit(serve(context=sys.argv[1].partition('=')[2], serena=Path({str(serena)!r})))\n"
        )
        compile(launcher, str(target), "exec")
        changed |= _publish_if_changed(target, launcher, mode=0o700)
    except (OSError, UnicodeDecodeError, SyntaxError) as exc:
        raise HostError(f"proxy-runtime-install-failed: {exc}") from exc
    return target, changed


def _run(runner: Runner, argv: list[str]) -> subprocess.CompletedProcess[str]:
    return runner(argv, capture_output=True, text=True, check=False, timeout=30)


def _current(host: str, runner: Runner) -> tuple[str, list[str]] | None:
    argv = [host, "mcp", "get", "serena"] + (["--json"] if host == "codex" else [])
    result = _run(runner, argv)
    if result.returncode != 0:
        return None
    if host == "codex":
        try:
            transport = json.loads(result.stdout)["transport"]
            if transport.get("type") != "stdio":
                raise KeyError("type")
            return transport["command"], list(transport.get("args") or [])
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise HostError("unsupported-host: Codex MCP JSON is malformed") from exc
    command = args = None
    for line in result.stdout.splitlines():
        stripped = line.strip()
        if stripped.startswith("Command:"):
            command = stripped.partition(":")[2].strip()
        elif stripped.startswith("Args:"):
            args = stripped.partition(":")[2].strip().split()
    if not command or args is None:
        raise HostError("unsupported-host: Claude MCP output is malformed")
    return command, args


def _load_receipt(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"schema_version": 1, "generation": 0, "hosts": {}}
    except (OSError, json.JSONDecodeError) as exc:
        raise HostError(f"ownership-receipt-invalid: {exc}") from exc
    if set(payload) != {"schema_version", "generation", "hosts"} or payload["schema_version"] != 1:
        raise HostError("ownership-receipt-invalid: closed payload mismatch")
    return payload


def reconcile_hosts(
    *, proxy: Path, receipt_path: Path,
    runtime_changed: bool = False,
    runner: Runner = subprocess.run,
) -> dict:
    """Inspect both full host commands, preserving unmanaged collisions."""
    if not proxy.is_absolute():
        raise HostError("proxy-path-invalid: proxy path must be absolute")
    prior = _load_receipt(receipt_path)
    desired = {
        "codex": {"command": str(proxy), "args": ["--context=codex"]},
        "claude": {"command": str(proxy), "args": ["--context=claude-code"]},
    }
    states = {}
    changed = False
    new_hosts = dict(prior["hosts"])
    observed: dict[str, tuple[str, list[str]] | None] = {}
    versions: dict[str, str] = {}
    # Discovery and ownership validation are a read-only phase. In particular,
    # a conflict in the second host must not leave the first host rewritten.
    for host in ("codex", "claude"):
        version = _run(runner, [host, "--version"])
        if version.returncode != 0:
            states[host] = {"state": "not-detected"}
            continue
        versions[host] = version.stdout.strip()
        current = _current(host, runner)
        observed[host] = current
        wanted = desired[host]
        if current == (wanted["command"], wanted["args"]):
            states[host] = {
                "state": "restart-required" if runtime_changed else "ready",
                "version": versions[host],
            }
            new_hosts[host] = wanted
            changed |= runtime_changed
            continue
        owned = prior["hosts"].get(host)
        if current is not None and owned != {"command": current[0], "args": current[1]}:
            raise HostError(f"ownership-conflict: unmanaged {host} serena entry")

    changed_hosts: list[str] = []
    try:
        for host in ("codex", "claude"):
            if host not in observed:
                continue
            current = observed[host]
            wanted = desired[host]
            if current == (wanted["command"], wanted["args"]):
                continue
            if current is not None:
                remove = [host, "mcp", "remove"]
                if host == "claude":
                    remove += ["--scope", "user"]
                result = _run(runner, [*remove, "serena"])
                if result.returncode != 0:
                    raise HostError(f"host-config-failed: could not remove owned {host} entry")
            add = [host, "mcp", "add"]
            if host == "claude":
                add += ["--scope", "user"]
            result = _run(runner, [*add, "serena", "--", wanted["command"], *wanted["args"]])
            if result.returncode != 0:
                if current is not None:
                    restored = _run(
                        runner,
                        [*add, "serena", "--", current[0], *current[1]],
                    )
                    if restored.returncode != 0:
                        raise HostError(
                            f"host-config-rollback-failed: restore {host}"
                        )
                raise HostError(f"host-config-failed: could not add {host} entry")
            changed_hosts.append(host)
            changed = True
            new_hosts[host] = wanted
            states[host] = {"state": "restart-required", "version": versions[host]}
    except HostError:
        # Best-effort rollback is explicit and bounded. If rollback itself
        # fails, preserve that fact instead of publishing a false ownership
        # generation.
        rollback_errors: list[str] = []
        for host in reversed(changed_hosts):
            remove = [host, "mcp", "remove"]
            if host == "claude":
                remove += ["--scope", "user"]
            result = _run(runner, [*remove, "serena"])
            if result.returncode != 0:
                rollback_errors.append(f"remove {host}")
                continue
            previous = observed[host]
            if previous is not None:
                add = [host, "mcp", "add"]
                if host == "claude":
                    add += ["--scope", "user"]
                restored = _run(
                    runner,
                    [*add, "serena", "--", previous[0], *previous[1]],
                )
                if restored.returncode != 0:
                    rollback_errors.append(f"restore {host}")
        if rollback_errors:
            raise HostError(
                "host-config-rollback-failed: " + ", ".join(rollback_errors)
            )
        raise
    generation = prior["generation"] + (1 if changed else 0)
    payload = {"schema_version": 1, "generation": generation, "hosts": new_hosts}
    atomic_write_text(receipt_path, json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n", mode=0o600)
    top_state = (
        "unsupported-host"
        if not observed
        else "restart-required" if changed else "registered"
    )
    return {**payload, "state": top_state, "hosts": states}
