"""Explicit setup and read-only status commands for analysis tools."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from orch.analysis_toolchain import (
    AnalysisToolchainError,
    DEFAULT_MANIFEST,
    default_data_root,
    setup_toolchain,
    toolchain_status,
)
from orch.mcp_hosts import HostError, install_stable_proxy_runtime, reconcile_hosts
from orch.serena_mcp_proxy import ProxyError, serve


def _emit(payload: dict[str, object]) -> None:
    print(json.dumps(payload, sort_keys=True, separators=(",", ":")))


def _run(args: argparse.Namespace) -> int:
    try:
        kwargs = {
            "manifest_path": Path(args.manifest),
            "data_root": Path(args.data_root).expanduser(),
        }
        payload = (
            setup_toolchain(**kwargs)
            if args.analysis_tools_command == "setup"
            else toolchain_status(**kwargs)
        )
    except AnalysisToolchainError as exc:
        _emit({
            "schema_version": 1, "state": "blocked", "code": exc.code,
            "detail": str(exc),
        })
        return 2
    _emit(payload)
    return 0 if payload["state"] == "ready" else 2


def _reconcile(args: argparse.Namespace) -> int:
    try:
        status = toolchain_status()
        if status["state"] != "ready":
            raise HostError("analysis-toolchain-not-ready")
        proxy, runtime_changed = install_stable_proxy_runtime(
            source_root=DEFAULT_MANIFEST.parents[1].resolve(),
            target=Path(args.proxy).expanduser().resolve(),
            serena=Path(status["tools"]["serena"]["path"]),
        )
        payload = reconcile_hosts(
            proxy=proxy,
            receipt_path=Path(args.receipt).expanduser(),
            runtime_changed=runtime_changed,
        )
    except HostError as exc:
        _emit({"schema_version":1, "state":"blocked", "code":"host-reconcile-failed", "detail":str(exc)})
        return 2
    _emit(payload)
    return 2 if payload["state"] == "unsupported-host" else 0


def _proxy(args: argparse.Namespace) -> int:
    try:
        status = toolchain_status()
        if status["state"] != "ready":
            raise ProxyError("analysis-toolchain-not-ready")
        return serve(context=args.context, serena=Path(status["tools"]["serena"]["path"]))
    except (AnalysisToolchainError, ProxyError) as exc:
        print(f"serena-mcp-proxy: {exc}", file=__import__("sys").stderr)
        return 2


def register(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("analysis-tools", help="manage the pinned analysis toolchain")
    commands = parser.add_subparsers(dest="analysis_tools_command", required=True)
    for name in ("status", "setup"):
        command = commands.add_parser(name)
        command.add_argument("--json", action="store_true", help="emit the closed JSON status (default)")
        command.add_argument("--manifest", default=str(DEFAULT_MANIFEST), help=argparse.SUPPRESS)
        command.add_argument("--data-root", default=str(default_data_root()), help=argparse.SUPPRESS)
        command.set_defaults(func=_run)
    reconcile = commands.add_parser("reconcile-hosts")
    reconcile.add_argument("--json", action="store_true")
    reconcile.add_argument("--proxy", default=str(Path.home() / ".serena/bin/serena-mcp-proxy"), help=argparse.SUPPRESS)
    reconcile.add_argument("--receipt", default=str(default_data_root() / "mcp-hosts.json"), help=argparse.SUPPRESS)
    reconcile.set_defaults(func=_reconcile)
    proxy = commands.add_parser("proxy", help=argparse.SUPPRESS)
    proxy.add_argument("--context", choices=("codex", "claude-code"), required=True)
    proxy.set_defaults(func=_proxy)
