"""Repository context inspection and onboarding commands."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from orch.project_onboard import (
    AGENTS_PATH,
    PROJECT_CONTEXT_PATH,
    build_project_context,
    check_project_onboarding,
    onboard_project,
    repository_root,
)


def _cmd_project_inspect(args: argparse.Namespace) -> int:
    payload = build_project_context(args.root)
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(
            f"project {payload['project']['name']}:"
            f" {len(payload['project_commands'])} discovered project command(s),"
            f" {len(payload['command_discovery']['project_sources'])} source file(s)"
        )
    return 0


def _cmd_project_onboard(args: argparse.Namespace) -> int:
    root = repository_root(args.root)
    onboard_project(root)
    print(
        "wrote repository agent context:"
        f" {(root / PROJECT_CONTEXT_PATH).relative_to(root)} and"
        f" {(root / AGENTS_PATH).relative_to(root)}"
    )
    return 0


def _cmd_project_check(args: argparse.Namespace) -> int:
    errors = check_project_onboarding(args.root)
    if not errors:
        print("repository agent context is current")
        return 0
    print("repository agent context is stale:")
    for error in errors:
        print(f"  - {error}")
    return 1


def register(sub: argparse._SubParsersAction) -> None:
    project = sub.add_parser(
        "project", help="inspect and persist repository-local agent context"
    )
    project_sub = project.add_subparsers(dest="project_command", required=True)

    inspect = project_sub.add_parser(
        "inspect", help="discover project context without changing files"
    )
    inspect.add_argument("--root", type=Path, default=Path.cwd())
    inspect.add_argument("--json", action="store_true")
    inspect.set_defaults(func=_cmd_project_inspect)

    onboard = project_sub.add_parser(
        "onboard", help="write project-context.json and a managed AGENTS.md block"
    )
    onboard.add_argument("--root", type=Path, default=Path.cwd())
    onboard.set_defaults(func=_cmd_project_onboard)

    check = project_sub.add_parser(
        "check", help="refuse when repository agent context is missing or stale"
    )
    check.add_argument("--root", type=Path, default=Path.cwd())
    check.set_defaults(func=_cmd_project_check)
