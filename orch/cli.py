"""argparse composition and top-level error adaptation for orch.

Exit codes: 0 success, 2 typed orch error (message on stderr).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from orch.commands import (
    analysis_tools,
    configuration_bindings,
    dispatch_read_models,
    evidence_jobs_stages,
    historical_completion,
    hooks,
    project_onboarding,
    reconstruction,
    store_graph,
    variant_rules,
    variant_analysis,
)
from orch.commands.common import resolve_store_from_args as _resolve_store
from orch.export import render_export
from orch.jobs import JobServiceClient, resolve_job_api
from orch.profile import ProfileError
from orch.schema import OrchError
from orch.store import _atomic_write_text

_COMMAND_ORDER = (
    "analysis-tools",
    "variant-rules",
    "variant-analysis",
    "init",
    "node",
    "event",
    "spawn",
    "block",
    "edge",
    "state",
    "solve",
    "accept-and-solve",
    "auto-solve",
    "ingest",
    "template",
    "verdict",
    "adjudicate",
    "merge-record",
    "override",
    "operator",
    "stage",
    "job",
    "gate",
    "brief",
    "export",
    "monitor",
    "capture",
    "dispatch",
    "lane-outcome",
    "claim",
    "frontier",
    "snapshot",
    "watch",
    "hook",
    "resolve-store",
    "config",
    "project",
    "use",
    "profile",
    "route",
    "next",
    "pause",
    "resume",
    "authority",
    "reconcile",
    "reconcile-observed",
    "reconcile-integration",
    "conformance",
    "reconstruct",
    "findings",
    "show",
)


def _job_client(args: argparse.Namespace) -> JobServiceClient:
    """Resolve the job client at execution time through the public CLI seam."""

    base = args.api or resolve_job_api(Path.cwd(), os.environ)
    return JobServiceClient(base_url=base)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="orch")
    sub = parser.add_subparsers(dest="command", required=True)

    analysis_tools.register(sub)
    variant_rules.register(sub)
    variant_analysis.register(sub, _resolve_store)
    store_graph.register(sub, _resolve_store)
    evidence_jobs_stages.register(
        sub,
        _resolve_store,
        # Deliberately resolve the facade global only when the parsed handler
        # runs. Tests and embedders patch orch.cli._job_client after parsing.
        lambda args: _job_client(args),
    )
    historical_completion.register(sub, _resolve_store)
    dispatch_read_models.register(sub, _resolve_store)
    hooks.register(sub)
    configuration_bindings.register(sub)
    project_onboarding.register(sub)
    reconstruction.register(sub, _resolve_store)
    # Families own their parsers, while the facade preserves the established
    # top-level help/error ordering as part of the CLI compatibility surface.
    parsers = {name: sub.choices[name] for name in _COMMAND_ORDER}
    sub._name_parser_map.clear()
    sub._name_parser_map.update(parsers)
    rank = {name: index for index, name in enumerate(_COMMAND_ORDER)}
    sub._choices_actions.sort(key=lambda action: rank[action.dest])
    return parser


# Store-mutating verbs regenerate the store-side ledger so documentation
# exists without agent action. The high-frequency capture pair is excluded.
_AUTO_EXPORT_ALWAYS = frozenset(
    {
        "spawn",
        "block",
        "state",
        "solve",
        "accept-and-solve",
        "verdict",
        "adjudicate",
        "merge-record",
        "override",
        "operator",
        "claim",
        "pause",
        "resume",
        "gate",
        "job",
        "authority",
        "reconcile",
    }
)


def _should_auto_export(args: argparse.Namespace) -> bool:
    command = getattr(args, "command", None)
    if command in _AUTO_EXPORT_ALWAYS:
        return True
    if command == "template":
        return args.template_command == "assign"
    if command == "monitor":
        return args.monitor_command in ("register", "remove")
    if command == "reconstruct":
        return args.reconstruct_command == "ingest"
    if command == "reconcile":
        return args.reconcile_command == "historical-completion"
    if command == "ingest":
        return bool(getattr(args, "apply", False))
    if command == "edge":
        return args.edge_command == "add"
    if command == "stage":
        return args.stage_command == "complete"
    if command == "node":
        return args.node_command == "register"
    if command == "event":
        return args.event_command == "append"
    return False


def _auto_export_ledger(args: argparse.Namespace) -> None:
    try:
        store = _resolve_store(args)
        _atomic_write_text(store.root / "ledger.md", render_export(store))
    except Exception as exc:
        print(f"orch: auto-export of ledger.md failed: {exc}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        rc = args.func(args)
    except (OrchError, ProfileError, OSError, json.JSONDecodeError) as exc:
        print(f"orch: {exc}", file=sys.stderr)
        return 2
    if rc == 0 and _should_auto_export(args):
        _auto_export_ledger(args)
    return rc


if __name__ == "__main__":
    sys.exit(main())
