"""Configuration, store binding, and static profile commands."""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path

from orch.commands.common import (
    add_store_args,
    resolve_store_from_args,
    store_resolution,
)
from orch.config import CONFIG_DIRNAME, CONFIG_FILENAME, load_config, set_config_value
from orch.config_contract import ConfigContractError, ContractIssue, load_config_document
from orch.jobs import resolve_job_api_layered
from orch.profile import (
    DEFAULT_PROFILE,
    DEFAULT_REGISTRY,
    DEFAULT_SETTINGS,
    ensure_default_off,
    write_profile,
)
from orch.render import PROMPTS_DIR
from orch.routing import DISPATCH_STAGES, ROUTING_PATH
from orch.schema import OrchError
from orch.store import Store
from orch.store_resolve import (
    BindingState,
    machine_config_path,
    nearest_project_config_path,
    project_config_path,
    project_store_config,
    resolve_project_dir,
    resolve_project_file,
    resolve_store,
    write_store_binding,
)


def _cmd_resolve_store(args: argparse.Namespace) -> int:
    result = store_resolution(args)
    payload = result.as_dict()
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        detail = payload.get("store") or payload.get("error") or "inert"
        print(f"{payload['state']} ({payload['source']}): {detail}")
    return 0


def _cmd_config(args: argparse.Namespace) -> int:
    if args.config_command == "check":
        return _cmd_config_check(args)
    store = resolve_store_from_args(args)
    if args.config_command == "set":
        cfg = set_config_value(store, args.key, args.value)
        print(f"config set {args.key}={getattr(cfg, args.key)}")
        return 0
    cfg = load_config(store)
    if args.json:
        print(json.dumps(asdict(cfg), indent=2, sort_keys=True))
    else:
        for field, value in sorted(asdict(cfg).items()):
            print(f"{field}={value}")
    return 0


def _cmd_config_check(args: argparse.Namespace) -> int:
    """Inventory config artifacts and report all structural issues read-only."""

    cwd = Path.cwd()
    env = os.environ
    resolution = store_resolution(args, cwd=cwd, env=env)
    artifacts: dict[str, dict[str, object]] = {}

    def add(path: Path, role: str) -> None:
        try:
            key = str(path.resolve(strict=False))
        except (OSError, ValueError):
            key = str(path)
        if key not in artifacts:
            artifacts[key] = {"path": str(path), "roles": set()}
        roles = artifacts[key]["roles"]
        assert isinstance(roles, set)
        roles.add(role)

    machine = machine_config_path(env)
    project = nearest_project_config_path(cwd) or project_config_path(cwd)
    add(machine, "machine")
    add(project, "project")
    if resolution.path is not None:
        add(resolution.path / CONFIG_DIRNAME / CONFIG_FILENAME, "store")

    errors: list[dict[str, str]] = []
    rendered: list[dict[str, object]] = []
    for item in artifacts.values():
        path = Path(str(item["path"]))
        roles = sorted(item["roles"])
        row: dict[str, object] = {"path": str(path), "roles": roles}
        if not os.path.lexists(path):
            row["status"] = "missing"
        else:
            try:
                parsed = load_config_document(path)
            except ConfigContractError as exc:
                row["status"] = "invalid"
                row["issues"] = [issue.as_dict() for issue in exc.issues]
                errors.extend(row["issues"])
            else:
                row.update(
                    {
                        "status": "valid",
                        "schema_version": parsed.model.schema_version,
                        "legacy_unversioned": parsed.legacy_unversioned,
                    }
                )
        rendered.append(row)

    if resolution.state is BindingState.BROKEN:
        error_paths = {issue["path"] for issue in errors}
        source_path = resolution.config_path or resolution.path
        path_text = str(source_path) if source_path is not None else "<store>"
        if path_text not in error_paths:
            errors.append(
                ContractIssue(
                    path=path_text,
                    field="store",
                    message=resolution.error or "resolved store is unusable",
                    repair_hint=(
                        "point store at an initialized orch store or clear the broken"
                        " binding before retrying"
                    ),
                ).as_dict()
            )

    payload = {
        "ok": not errors,
        "resolution": resolution.as_dict(),
        "artifacts": rendered,
        "errors": errors,
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"config check: {'OK' if payload['ok'] else 'INVALID'}")
        for row in rendered:
            print(f"  {','.join(row['roles'])}: {row['status']} {row['path']}")
        for issue in errors:
            print(
                f"  ERROR {issue['path']}:{issue['field']}: {issue['message']}"
                f"; repair: {issue['repair_hint']}"
            )
    return 0 if payload["ok"] else 2


def _config_surface(cwd: Path, env: Mapping[str, str]) -> list[tuple[str, str, str]]:
    """Return the resolved layer and value for every overridable config."""

    rows: list[tuple[str, str, str]] = []
    try:
        if env.get("ORCH_STORE"):
            rows.append(("store", "env", env["ORCH_STORE"]))
        else:
            project = project_store_config(cwd)
            if project is not None:
                _, store = project
                rows.append(
                    ("store", "project", store)
                    if store
                    else ("store", "project (parked)", "inert")
                )
            else:
                resolved = resolve_store(cwd, env)
                rows.append(
                    ("store", "machine", str(resolved.root))
                    if resolved is not None
                    else ("store", "none", "inert")
                )
    except OrchError as exc:
        rows.append(("store", "error", str(exc)))

    proj_routing = resolve_project_file(cwd, "routing.json")
    rows.append(
        ("routing", "project", str(proj_routing))
        if proj_routing
        else ("routing", "plugin", str(ROUTING_PATH))
    )

    if env.get("CMUX_LANES"):
        rows.append(("lanes", "env", env["CMUX_LANES"]))
    else:
        proj_lanes = resolve_project_file(cwd, "lanes.json")
        rows.append(
            ("lanes", "project", str(proj_lanes))
            if proj_lanes
            else ("lanes", "plugin", str(ROUTING_PATH.parent / "lanes.default.json"))
        )

    proj_prompts = resolve_project_dir(cwd, "prompts")
    if proj_prompts:
        overridden = [
            stage for stage in DISPATCH_STAGES if (proj_prompts / f"{stage}.md").is_file()
        ]
        stages = ", ".join(overridden) if overridden else "none"
        rows.append(("prompts", f"project ({stages})", str(proj_prompts)))
    else:
        rows.append(("prompts", "plugin", str(PROMPTS_DIR)))

    try:
        source, value = resolve_job_api_layered(cwd, env)
        rows.append(("job-api", source, value))
    except OrchError as exc:
        rows.append(("job-api", "error", str(exc)))
    return rows


def _cmd_use(args: argparse.Namespace) -> int:
    env = os.environ
    cwd = Path.cwd()
    config_path = machine_config_path(env) if args.glob else project_config_path(cwd)
    scope = "machine" if args.glob else "project"
    if args.clear:
        write_store_binding(config_path, None)
        print(f"cleared {scope} store binding ({config_path})")
        return 0
    if args.store:
        store_path = str(Path(args.store).expanduser().resolve())
        Store.open(Path(store_path))
        write_store_binding(config_path, store_path)
        print(f"bound {scope} store -> {store_path} ({config_path})")
        return 0
    try:
        resolved = resolve_store(cwd, env)
        if resolved is None:
            print("no store resolves for this session (inert)")
        else:
            print(f"effective store: {resolved.root}")
    except OrchError as exc:
        print(f"store config error: {exc}")
    print(f"config surface (cwd={cwd}):")
    for name, layer, value in _config_surface(cwd, env):
        print(f"  {name:<8} {layer:<20} {value}")
    print(
        "  note: routing/lanes/prompts rows show the resolved source;"
        " validity is enforced at use"
    )
    return 0


def _cmd_profile_write(args: argparse.Namespace) -> int:
    payload = write_profile(
        settings_path=args.settings_path,
        registry_path=args.registry_path,
        out_path=args.out,
        allow_shrink=args.allow_shrink,
    )
    if args.ensure_default_off and ensure_default_off(
        settings_path=args.settings_path,
        registry_path=args.registry_path,
    ):
        print(f"pinned installed cmux-orchestrate off in {args.settings_path}")
    enabled = sorted(name for name, on in payload["enabledPlugins"].items() if on)
    print(
        f"orchestration profile written to {args.out}:"
        f" {len(payload['enabledPlugins'])} plugins mapped,"
        f" enabled: {', '.join(enabled)}"
    )
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    p_resolve_store = sub.add_parser(
        "resolve-store", help="report the authoritative layered store-binding outcome"
    )
    p_resolve_store.add_argument("--json", action="store_true")
    add_store_args(p_resolve_store)
    p_resolve_store.set_defaults(func=_cmd_resolve_store)

    p_config = sub.add_parser(
        "config", help="validate or edit the composite orchestration config"
    )
    config_sub = p_config.add_subparsers(dest="config_command", required=True)
    p_check = config_sub.add_parser(
        "check", help="read-only inventory of machine, project, and store config artifacts"
    )
    p_check.add_argument("--json", action="store_true")
    add_store_args(p_check)
    p_check.set_defaults(func=_cmd_config)
    p_show = config_sub.add_parser("show", help="print the effective config")
    p_show.add_argument("--json", action="store_true")
    add_store_args(p_show)
    p_show.set_defaults(func=_cmd_config)
    p_set = config_sub.add_parser("set", help="set a config key (validated)")
    p_set.add_argument("key")
    p_set.add_argument("value")
    add_store_args(p_set)
    p_set.set_defaults(func=_cmd_config)

    p_use = sub.add_parser(
        "use",
        help="bind this project (or --global) to an orch store; no arg prints"
        " the effective resolution for the current directory",
    )
    p_use.add_argument("store", nargs="?", help="orch store path to bind")
    p_use.add_argument(
        "--global",
        dest="glob",
        action="store_true",
        help="write the machine-default binding"
        " (~/.claude/orchestrate/config.json) instead of the project-level"
        " .orchestration/config.json",
    )
    p_use.add_argument(
        "--clear", action="store_true", help="remove the store binding at the chosen scope"
    )
    p_use.set_defaults(func=_cmd_use)

    p_profile = sub.add_parser(
        "profile", help="corch launcher profile (complete enabledPlugins map)"
    )
    profile_sub = p_profile.add_subparsers(dest="profile_command", required=True)
    p_write = profile_sub.add_parser(
        "write", help="regenerate the orchestration --settings profile"
    )
    p_write.add_argument("--out", type=Path, default=DEFAULT_PROFILE)
    p_write.add_argument("--settings-path", type=Path, default=DEFAULT_SETTINGS)
    p_write.add_argument("--registry-path", type=Path, default=DEFAULT_REGISTRY)
    p_write.add_argument(
        "--allow-shrink",
        action="store_true",
        help="accept an enumeration smaller than the existing profile (legit after uninstalls)",
    )
    p_write.add_argument(
        "--ensure-default-off",
        action="store_true",
        help="also pin the discovered installed plugin false in user settings",
    )
    p_write.set_defaults(func=_cmd_profile_write)
