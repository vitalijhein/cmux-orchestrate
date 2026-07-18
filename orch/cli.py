"""argparse verb dispatch for orch.

Exit codes: 0 success, 2 typed orch error (message on stderr).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path

from orch import graph as graph_ops
from orch.brief import (
    list_monitors,
    register_monitor,
    remove_monitor,
    render_brief,
)
from orch.capture import (
    NON_COMPLETION_OUTCOMES,
    capture_dispatch_attempted,
    reconcile_dispatch,
    reconcile_observed,
    record_lane_outcome,
)
from orch.export import render_export
from orch.evidence import (
    OVERRIDE_CLASSES,
    merge_record,
    record_adjudication,
    record_override,
    record_verdict,
)
from orch.frontier import (
    authority_bind,
    authority_unbind,
    compute_frontier,
    conformance_report,
    next_for_lane,
)
from orch.config import CONFIG_DIRNAME, CONFIG_FILENAME
from orch.config import load_config, set_config_value
from orch.config_contract import ConfigContractError, ContractIssue, load_config_document
from orch.hooks import (
    hook_lane_stop,
    hook_pretool,
    hook_session_start,
    hook_stop,
)
from orch.store_resolve import (
    BindingState,
    StoreResolution,
    machine_config_path,
    nearest_project_config_path,
    project_config_path,
    project_store_config,
    resolve_project_dir,
    resolve_project_file,
    resolve_store,
    resolve_store_outcome,
    write_store_binding,
)
from orch.jobs import (
    JobServiceClient,
    poll_job,
    resolve_job_api,
    resolve_job_api_layered,
    submit_job,
)
from orch.lifecycle import SPAWN_STATES, NodeState
from orch.profile import (
    DEFAULT_PROFILE,
    DEFAULT_REGISTRY,
    DEFAULT_SETTINGS,
    ProfileError,
    ensure_default_off,
    write_profile,
)
from orch.render import PROMPTS_DIR, render_prompt
from orch.routing import DISPATCH_STAGES, ROUTING_PATH, resolve_route
from orch.schema import Authority, OrchError, Projection
from orch.snapshot import build_snapshot, node_view, snapshot_to_json
from orch.solve import solve
from orch.stages import (
    DEFAULT_TEMPLATES,
    assign_template,
    gate_record,
    stage_complete,
)
from orch.store import DEFAULT_ROOT_BASE, Store, _atomic_write_text


def _add_store_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--store", type=Path, help="store directory (overrides --project)"
    )
    parser.add_argument("--project", help="project name under the root base")
    parser.add_argument(
        "--root-base",
        type=Path,
        default=DEFAULT_ROOT_BASE,
        help="base directory holding per-project stores",
    )


def _store_resolution(
    args: argparse.Namespace,
    *,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> StoreResolution:
    return resolve_store_outcome(
        cwd or Path.cwd(),
        os.environ if env is None else env,
        explicit_store=getattr(args, "store", None),
        explicit_project=getattr(args, "project", None),
        root_base=getattr(args, "root_base", DEFAULT_ROOT_BASE),
    )


def _resolve_store(args: argparse.Namespace) -> Store:
    result = _store_resolution(args)
    if result.state is BindingState.RESOLVED and result.store is not None:
        return result.store
    if result.state is BindingState.BROKEN:
        if result.cause is not None:
            raise result.cause
        raise OrchError(result.error or "store resolution failed")
    raise OrchError(
        "no orch store resolves for this session; pass --store DIR or"
        " --project NAME, set ORCH_STORE, or bind the project with 'orch use'"
    )


def _cmd_init(args: argparse.Namespace) -> int:
    store = Store.init(args.project_name, root_base=args.root_base)
    print(f"initialized orch store at {store.root}")
    return 0


def _cmd_node_register(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    store.register_node(args.node_id, title=args.title)
    print(f"registered node {args.node_id}")
    return 0


def _cmd_event_append(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    data = None
    if args.data is not None:
        try:
            data = json.loads(args.data)
        except json.JSONDecodeError as exc:
            raise OrchError(f"--data is not valid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise OrchError("--data must be a JSON object")
    event = store.append(
        node=args.node,
        event_type=args.type,
        author=args.author,
        authority=Authority(args.authority),
        data=data,
    )
    print(f"appended ordinal={event.ordinal} type={event.type} node={event.node}")
    return 0


def _render_projection_json(proj: Projection) -> str:
    return json.dumps(
        {
            "events": [e.model_dump(mode="json", exclude_none=True) for e in proj.events],
            "findings": [f.__dict__ for f in proj.findings],
        },
        indent=2,
        sort_keys=True,
    )


def _cmd_show(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    proj = store.project_node(args.node_id)
    if args.json:
        print(_render_projection_json(proj))
        return 0
    for finding in proj.findings:
        print(
            f"FINDING {finding.kind} {finding.file}:{finding.line_no} {finding.detail}",
            file=sys.stderr,
        )
    for event in proj.events:
        data = f" {json.dumps(event.data, sort_keys=True)}" if event.data else ""
        print(f"{event.ts} #{event.ordinal} [{event.authority}] {event.type}{data}")
    return 0


def _cmd_spawn(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    graph_ops.spawn(
        store,
        args.node_id,
        parent=args.parent,
        title=args.title,
        initial_state=args.state,
    )
    print(f"spawned {args.node_id} state={args.state}")
    return 0


def _cmd_block(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    graph_ops.add_edge(store, kind="hard-blocker", src=args.on, dst=args.node_id)
    print(f"{args.node_id} is now hard-blocked on {args.on}")
    return 0


def _cmd_edge_add(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    graph_ops.add_edge(store, kind=args.kind, src=args.src, dst=args.dst)
    print(f"edge added: {args.src} -[{args.kind}]-> {args.dst}")
    return 0


def _cmd_state(args: argparse.Namespace) -> int:
    if args.to == NodeState.SOLVED.value:
        raise OrchError(
            "reach `solved` only through `orch solve` (evidence-gated);"
            " raw `orch state --to solved` would bypass the review/gate floor"
        )
    store = _resolve_store(args)
    graph_ops.record_transition(
        store, args.node_id, to=args.to, reason=args.reason
    )
    print(f"{args.node_id} -> {args.to}")
    return 0


def _cmd_solve(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    solve(
        store,
        args.node_id,
        reason=args.reason or "master judged complete",
        tip=args.tip,
    )
    print(f"solved {args.node_id}")
    return 0


def _cmd_auto_solve(args: argparse.Namespace) -> int:
    from orch.solve import auto_solve_ready

    store = _resolve_store(args)
    solved = auto_solve_ready(store)
    print(f"auto-solved {len(solved)} node(s)")
    for node in solved:
        print(f"  {node} -> solved")
    return 0


def _cmd_ingest(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    doc = graph_ops.load_ingest_doc(args.file)
    if args.apply:
        diff = graph_ops.apply_ingest(store, doc)
        action = "applied"
    else:
        diff = graph_ops.diff_ingest(store, doc)
        action = "diff (dry run)"
    print(f"ingest {action}:")
    print(f"  added nodes:   {list(diff.added_nodes) or 'none'}")
    print(f"  removed nodes: {list(diff.removed_nodes) or 'none'} (never auto-removed)")
    print(f"  added edges:   {list(diff.added_edges) or 'none'}")
    print(f"  removed edges: {list(diff.removed_edges) or 'none'} (never auto-removed)")
    return 0


def _cmd_template_assign(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    overrides = None
    if args.overrides is not None:
        try:
            overrides = json.loads(args.overrides)
        except json.JSONDecodeError as exc:
            raise OrchError(f"--overrides is not valid JSON: {exc}") from exc
    assign_template(store, args.node_id, args.template, overrides=overrides)
    print(f"assigned template {args.template} to {args.node_id}")
    return 0


def _cmd_template_render(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    extra = args.context or ""
    if args.context_file is not None:
        extra = args.context_file.read_text(encoding="utf-8")
    rendered = render_prompt(
        store, node=args.node_id, stage=args.stage, extra_context=extra,
        cwd=Path.cwd(),
    )
    if args.json:
        print(json.dumps(asdict(rendered), indent=2, sort_keys=True))
        return 0
    print(rendered.text)
    print(f"template_version={rendered.template_version}", file=sys.stderr)
    return 0


def _cmd_verdict(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    record_verdict(
        store, args.node_id, stage=args.stage, verdict=args.verdict, reason=args.reason
    )
    print(f"verified verdict {args.verdict!r} recorded for {args.node_id}/{args.stage}")
    return 0


def _cmd_adjudicate(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    record_adjudication(
        store, args.node_id, subject=args.subject, verdict=args.verdict,
        reason=args.reason,
    )
    print(f"adjudication recorded for {args.node_id}: {args.subject} -> {args.verdict}")
    return 0


def _cmd_merge_record(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    event = merge_record(
        store, args.node_id, tip=args.tip, base=args.base, repo=args.repo
    )
    print(
        f"verified merge recorded for {args.node_id}:"
        f" {event.data['tip_sha']} ({event.data['commits_ahead']} commits over {args.base})"
    )
    return 0


def _cmd_override(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    record_override(
        store, args.node_id, stage=args.stage,
        override_class=getattr(args, "class"), reason=args.reason,
    )
    print(f"override ({getattr(args, 'class')}) recorded for {args.node_id}/{args.stage}")
    return 0


def _job_client(args: argparse.Namespace) -> JobServiceClient:
    # Explicit --api wins; otherwise resolve ORCH_JOB_API env > project config
    # job_api > shipped default. args.api defaults to None so the resolver runs.
    base = args.api or resolve_job_api(Path.cwd(), os.environ)
    return JobServiceClient(base_url=base)


def _cmd_job_submit(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    try:
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OrchError(f"cannot read job spec {args.spec}: {exc}") from exc
    job_id = submit_job(
        store, args.node_id, stage=args.stage, spec=spec,
        tree_sha=args.tree_sha, purpose=args.purpose, client=_job_client(args),
    )
    print(f"submitted job {job_id} for {args.node_id}/{args.stage}")
    return 0


def _cmd_job_poll(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    event = poll_job(store, args.node_id, stage=args.stage, client=_job_client(args))
    if event is None:
        print("no terminal record written (non-terminal, already recorded, or"
              " could-not-evaluate; see events)")
    else:
        print(f"job_finished recorded: state={event.data['state']}")
    return 0


def _cmd_gate(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    event = gate_record(
        store, args.node_id, args.stage, reader=_job_client(args)
    )
    print(f"gate_result recorded: {event.data['outcome']} -- {event.data['reason']}")
    return 0


def _cmd_stage_complete(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    event = stage_complete(
        store, args.node_id, args.stage_name, reader=_job_client(args)
    )
    if event is None:
        print(f"stage {args.stage_name} of {args.node_id} already complete (idempotent)")
    else:
        print(
            f"stage {args.stage_name} of {args.node_id} complete:"
            f" {event.data['evidence_status']}"
        )
    return 0


def _cmd_brief(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    print(render_brief(store, at=args.at), end="")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    text = render_export(store)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"exported to {args.out}")
    else:
        print(text, end="")
    return 0


def _cmd_monitor(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    if args.monitor_command == "register":
        register_monitor(store, monitor_id=args.id, note=args.note)
        print(f"monitor {args.id} registered")
    elif args.monitor_command == "list":
        monitors = list_monitors(store)
        if not monitors:
            print("none")
        for m in monitors:
            print(f"{m['id']}: {m['note']}")
    else:
        remove_monitor(store, monitor_id=args.id)
        print(f"monitor {args.id} removed")
    return 0


def _cmd_capture_dispatch(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    prompt = sys.stdin.read()
    slice_nodes = None
    if args.slice:
        slice_nodes = [n for n in args.slice.split(",") if n]
    event = capture_dispatch_attempted(
        store, node=args.node, lane=args.lane, prompt=prompt,
        snapshot_ref=args.snapshot, session_id=args.session_id,
        slice_nodes=slice_nodes, template_version=args.template_version,
        stage=args.stage,
    )
    print(f"attempt={event.data['attempt']}")
    return 0


def _cmd_capture_result(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    reconcile_dispatch(
        store, node=args.node, lane=args.lane, attempt=args.attempt,
        outcome=args.outcome,
    )
    print(f"dispatch result recorded: {args.node}/{args.lane}#{args.attempt} {args.outcome}")
    return 0


def _cmd_lane_outcome(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    event = record_lane_outcome(
        store, node=args.node_id, outcome=args.outcome, reason=args.reason
    )
    print(f"lane outcome recorded: {args.node_id} {event.data['outcome']}")
    return 0


def _cmd_claim(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    data = None
    if args.data is not None:
        try:
            data = json.loads(args.data)
        except json.JSONDecodeError as exc:
            raise OrchError(f"--data is not valid JSON: {exc}") from exc
    event = store.append(
        node=args.node_id,
        event_type=args.type,
        author=args.author,
        authority=Authority.CLAIM,
        data=data,
    )
    print(f"claim recorded: ordinal={event.ordinal} type={event.type}")
    return 0


def _cmd_frontier(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    view = compute_frontier(store)
    if args.json:
        print(json.dumps(asdict(view), indent=2, sort_keys=True))
        return 0
    mode = "BINDING" if view.binding else "shadow"
    print(
        f"frontier snapshot {view.snapshot_id} ({mode}, wip {view.wip},"
        f" lanes {view.occupied_lanes}/{view.max_lanes} busy,"
        f" {view.free_lanes} free"
        + (f", {view.stale_lanes} stale" if view.stale_lanes else "")
        + ")"
    )
    if not view.candidates:
        print("  startable: none")
    for i, c in enumerate(view.candidates, 1):
        print(f"  {i}. {c.node} -- {c.why}")
    for e in view.excluded:
        print(f"  excluded: {e.node} -- {e.reason}")
    return 0


def _cmd_snapshot(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    snap = build_snapshot(store)  # read-only; never mutates the store
    if args.node_id is not None:
        view = node_view(snap, args.node_id)
        if view is None:
            raise OrchError(f"unknown node {args.node_id!r}")
        print(json.dumps(asdict(view), indent=2, sort_keys=True))
        return 0
    print(snapshot_to_json(snap))
    return 0


def _cmd_watch(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    if args.once:
        from orch.viewer.plain import render_plain

        print(render_plain(build_snapshot(store)))
        return 0
    try:
        from orch.viewer.app import OrchWatchApp
    except ModuleNotFoundError as exc:
        raise OrchError(
            "orch watch needs the 'textual' package (pip install textual);"
            " 'orch snapshot --json' and 'orch watch --once' work without it"
        ) from exc
    OrchWatchApp(store, interval=args.interval).run()
    return 0


_HOOK_HANDLERS = {
    "session-start": hook_session_start,
    "stop": hook_stop,
    "pretool": hook_pretool,
    "lane-stop": hook_lane_stop,
}


def _cmd_hook(args: argparse.Namespace) -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(json.dumps(_invalid_hook_payload(args.hook_event, str(exc))))
        return 0
    if not isinstance(payload, dict):
        print(
            json.dumps(
                _invalid_hook_payload(
                    args.hook_event, "top-level hook payload is not an object"
                )
            )
        )
        return 0
    if "cwd" in payload and not isinstance(payload["cwd"], str):
        print(
            json.dumps(
                _invalid_hook_payload(args.hook_event, "cwd is not a string")
            )
        )
        return 0
    if args.hook_event == "pretool":
        tool_name = payload.get("tool_name")
        if not isinstance(tool_name, str) or not tool_name:
            print(
                json.dumps(
                    _invalid_hook_payload(
                        args.hook_event, "tool_name is not a non-empty string"
                    )
                )
            )
            return 0
        tool_input = payload.get("tool_input")
        if not isinstance(tool_input, Mapping):
            print(
                json.dumps(
                    _invalid_hook_payload(
                        args.hook_event, "tool_input is not an object"
                    )
                )
            )
            return 0
        command = tool_input.get("command")
        if ("command" in tool_input and not isinstance(command, str)) or (
            tool_name == "Bash" and not isinstance(command, str)
        ):
            print(
                json.dumps(
                    _invalid_hook_payload(
                        args.hook_event, "Bash command is not a string"
                    )
                )
            )
            return 0
    # Store resolution is layered + directory-scoped and retains binding intent
    # as absent, parked, resolved, or broken. The pure hook handlers decide how
    # each event treats that outcome, so malformed intent never collapses into
    # the same None value as a normal unbound session.
    cwd = Path(str(payload.get("cwd") or os.getcwd()))
    resolution = resolve_store_outcome(cwd, os.environ)
    handler = _HOOK_HANDLERS[args.hook_event]
    print(json.dumps(handler(payload, resolution)))
    return 0


def _invalid_hook_payload(event: str, detail: str) -> dict[str, object]:
    """Return a protocol-valid, fail-closed decision for malformed stdin."""

    reason = f"orch refused malformed {event} hook input: {detail}"
    if event == "pretool":
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
    if event in {"stop", "lane-stop"}:
        return {"decision": "block", "reason": reason}
    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": reason,
        }
    }


def _cmd_resolve_store(args: argparse.Namespace) -> int:
    """Report the shared resolver outcome without mutating configuration."""
    result = _store_resolution(args)
    payload = result.as_dict()
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        detail = payload.get("store") or payload.get("error") or "inert"
        print(f"{payload['state']} ({payload['source']}): {detail}")
    return 0


def _cmd_reconcile_observed(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    idle = [t for t in re.split(r"[,\s]+", args.idle or "") if t]
    released = reconcile_observed(
        store, idle_lanes=idle, require_stale=not args.include_fresh
    )
    print(f"released {len(released)} open dispatch(es) on idle lanes")
    for node, lane in released:
        print(f"  {lane}: {node} -> RELEASED")
    return 0


def _cmd_reconcile_integration(args: argparse.Namespace) -> int:
    from orch.evidence import SubprocessGit
    from orch.integration import reconcile_integration

    store = _resolve_store(args)
    runner = SubprocessGit(args.repo)
    updated = reconcile_integration(store, runner, base=args.base)
    print(f"refreshed integration for {len(updated)} solved node(s)")
    for node, on_main in updated:
        print(f"  {node}: on_main={on_main}")
    return 0


def _cmd_config(args: argparse.Namespace) -> int:
    from dataclasses import asdict as _asdict

    if args.config_command == "check":
        return _cmd_config_check(args)
    store = _resolve_store(args)
    if args.config_command == "set":
        cfg = set_config_value(store, args.key, args.value)
        print(f"config set {args.key}={getattr(cfg, args.key)}")
        return 0
    cfg = load_config(store)
    if args.json:
        print(json.dumps(_asdict(cfg), indent=2, sort_keys=True))
    else:
        for field, value in sorted(_asdict(cfg).items()):
            print(f"{field}={value}")
    return 0


def _cmd_config_check(args: argparse.Namespace) -> int:
    """Inventory config artifacts and report all structural issues read-only."""

    cwd = Path.cwd()
    env = os.environ
    resolution = _store_resolution(args, cwd=cwd, env=env)
    artifacts: dict[str, dict[str, object]] = {}

    def add(path: Path, role: str) -> None:
        try:
            key = str(path.resolve(strict=False))
        except (OSError, ValueError):
            # Keep malformed path intent printable; config check is the repair
            # surface and must not reproduce the resolver's original crash.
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
        add(
            resolution.path / CONFIG_DIRNAME / CONFIG_FILENAME,
            "store",
        )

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
            issue = ContractIssue(
                path=path_text,
                field="store",
                message=resolution.error or "resolved store is unusable",
                repair_hint=(
                    "point store at an initialized orch store or clear the broken"
                    " binding before retrying"
                ),
            ).as_dict()
            errors.append(issue)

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
            print(
                f"  {','.join(row['roles'])}: {row['status']} {row['path']}"
            )
        for issue in errors:
            print(
                f"  ERROR {issue['path']}:{issue['field']}: {issue['message']}"
                f"; repair: {issue['repair_hint']}"
            )
    return 0 if payload["ok"] else 2


def _config_surface(cwd: Path, env: Mapping[str, str]) -> list[tuple[str, str, str]]:
    """(name, layer, value) for every per-project-overridable config, so an
    operator sees which layer each of store/routing/lanes/prompts/job-api
    resolves from at a glance. Read-only diagnostic: a torn file surfaces as
    layer ``'error'`` with the message rather than aborting the whole report."""
    rows: list[tuple[str, str, str]] = []

    # store: env > project (parked when present-but-no-store) > machine > none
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

    # routing: project > plugin
    proj_routing = resolve_project_file(cwd, "routing.json")
    rows.append(
        ("routing", "project", str(proj_routing))
        if proj_routing
        else ("routing", "plugin", str(ROUTING_PATH))
    )

    # lanes: env > project > plugin (mirrors cmux-fleet._resolve_lanes_config)
    if env.get("CMUX_LANES"):
        rows.append(("lanes", "env", env["CMUX_LANES"]))
    else:
        proj_lanes = resolve_project_file(cwd, "lanes.json")
        rows.append(
            ("lanes", "project", str(proj_lanes))
            if proj_lanes
            else (
                "lanes",
                "plugin",
                str(ROUTING_PATH.parent / "lanes.default.json"),
            )
        )

    # prompts: project (per-stage) > plugin. Name the stages actually overridden
    # so a project overriding just impl.md does not read as overriding all four.
    proj_prompts = resolve_project_dir(cwd, "prompts")
    if proj_prompts:
        overridden = [s for s in DISPATCH_STAGES if (proj_prompts / f"{s}.md").is_file()]
        stages = ", ".join(overridden) if overridden else "none"
        rows.append(("prompts", f"project ({stages})", str(proj_prompts)))
    else:
        rows.append(("prompts", "plugin", str(PROMPTS_DIR)))

    # job-api: env > project > default
    try:
        source, value = resolve_job_api_layered(cwd, env)
        rows.append(("job-api", source, value))
    except OrchError as exc:
        rows.append(("job-api", "error", str(exc)))

    return rows


def _cmd_use(args: argparse.Namespace) -> int:
    env = os.environ
    cwd = Path.cwd()
    config_path = (
        machine_config_path(env) if args.glob else project_config_path(cwd)
    )
    scope = "machine" if args.glob else "project"
    if args.clear:
        write_store_binding(config_path, None)
        print(f"cleared {scope} store binding ({config_path})")
        return 0
    if args.store:
        store_path = str(Path(args.store).expanduser().resolve())
        Store.open(Path(store_path))  # fail-closed: refuse to bind a non-store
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
        # A torn store config must not abort the whole diagnostic. The surface
        # below still reports every other layer, and its store row shows the same
        # error. Without this guard the unguarded resolve raised here and exited
        # before the surface printed, the very case the surface exists for.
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
    if args.ensure_default_off:
        if ensure_default_off(
            settings_path=args.settings_path,
            registry_path=args.registry_path,
        ):
            print(f"pinned installed cmux-orchestrate off in {args.settings_path}")
    enabled = sorted(
        name for name, on in payload["enabledPlugins"].items() if on
    )
    print(
        f"orchestration profile written to {args.out}:"
        f" {len(payload['enabledPlugins'])} plugins mapped,"
        f" enabled: {', '.join(enabled)}"
    )
    return 0


def _cmd_route(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    profile = resolve_route(
        store, node=args.node_id, stage=args.stage, cwd=Path.cwd()
    )
    if args.json:
        print(json.dumps(asdict(profile), indent=2, sort_keys=True))
        return 0
    print(
        f"route {args.node_id} --stage {args.stage}:"
        f" lane_group={profile.lane_group} model={profile.model}"
        f" effort={profile.effort}"
    )
    return 0


def _cmd_next(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    result = next_for_lane(store, lane=args.lane)
    if args.json:
        print(json.dumps(asdict(result), indent=2, sort_keys=True))
        return 0
    if result.node is None:
        print(f"next: none -- {result.reason}")
    else:
        print(f"next: {result.node} -- {result.reason}")
    return 0


def _cmd_reconstruct_ledger(args: argparse.Namespace) -> int:
    from orch.reconstruct.ledger import parse_ledger, section_candidates

    text = args.file.read_text(encoding="utf-8")
    sections = parse_ledger(text, source=str(args.file))
    candidates = section_candidates(sections)
    if args.json:
        print(json.dumps(candidates, indent=2, sort_keys=True))
        return 0
    dated = [s for s in sections if s.ts is not None]
    undated = [s for s in sections if s.ts is None]
    date_only = [s for s in sections if s.date_only]
    with_jobs = [c for c in candidates if "job_ids" in c["data"]]
    print(f"sections: {len(sections)} ({len(dated)} dated,"
          f" {len(date_only)} date-only, {len(undated)} undated/structural)")
    print(f"candidates with job ids: {len(with_jobs)}")
    for section in undated:
        print(f"  undated: {section.source_ref} {section.title!r}")
    return 0


def _cmd_reconstruct_ingest(args: argparse.Namespace) -> int:
    from orch.reconstruct.ledger import ingest_reconstructed

    store = _resolve_store(args)
    try:
        items = json.loads(args.file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OrchError(f"cannot read ingest items {args.file}: {exc}") from exc
    if not isinstance(items, list):
        raise OrchError("reconstruct ingest expects a JSON array of event items")
    events, findings = ingest_reconstructed(store, items)
    print(f"ingested {len(events)} reconstructed events; {len(findings)} findings")
    for finding in findings:
        print(f"  {finding.kind} {finding.file}: {finding.detail}", file=sys.stderr)
    return 0 if not findings else 3


def _cmd_pause(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    graph_ops.pause(store, reason=args.reason)
    print("enforcement paused (logged); lift with 'orch resume'")
    return 0


def _cmd_resume(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    graph_ops.resume(store)
    print("enforcement resumed")
    return 0


def _cmd_authority(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    if args.authority_command == "bind":
        authority_bind(store, proof_report=args.proof_report)
        print(f"frontier BOUND (proof: {args.proof_report})")
    else:
        authority_unbind(store, reason=args.reason)
        print("frontier unbound; back to shadow")
    return 0


def _cmd_conformance(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    lanes = [t for t in (args.working_lanes or "").split(",") if t]
    report = conformance_report(store, observed_working_lanes=lanes or None)
    if not report.binding:
        print("shadow mode: conformance not evaluated")
        return 0
    print(f"conformant: {report.conformant}, overridden: {report.overridden},"
          f" deviations: {len(report.deviations)}")
    for d in report.deviations:
        print(f"  {d.kind}: {d.detail}")
    return 0 if not report.deviations else 1


def _cmd_findings(args: argparse.Namespace) -> int:
    store = _resolve_store(args)
    findings = list(store.project_all().findings) + list(
        graph_ops.graph_findings(store)
    )
    if not findings:
        print("none")
        return 0
    for f in findings:
        print(f"{f.kind} {f.file}:{f.line_no} {f.detail}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="orch")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="create a project store (fail-closed)")
    p_init.add_argument("project_name")
    p_init.add_argument("--root-base", type=Path, default=DEFAULT_ROOT_BASE)
    p_init.set_defaults(func=_cmd_init)

    p_node = sub.add_parser("node", help="node registry verbs")
    node_sub = p_node.add_subparsers(dest="node_command", required=True)
    p_register = node_sub.add_parser("register", help="register a node id")
    p_register.add_argument("node_id")
    p_register.add_argument("--title")
    _add_store_args(p_register)
    p_register.set_defaults(func=_cmd_node_register)

    p_event = sub.add_parser("event", help="event verbs")
    event_sub = p_event.add_subparsers(dest="event_command", required=True)
    p_append = event_sub.add_parser("append", help="append a claim event")
    p_append.add_argument("--node", required=True)
    p_append.add_argument("--type", required=True)
    p_append.add_argument("--author", required=True)
    p_append.add_argument(
        "--authority", default="claim", choices=[a.value for a in Authority]
    )
    p_append.add_argument("--data", help="JSON object payload")
    _add_store_args(p_append)
    p_append.set_defaults(func=_cmd_event_append)

    p_spawn = sub.add_parser("spawn", help="create a node (node-file-first, crash-safe)")
    p_spawn.add_argument("node_id")
    p_spawn.add_argument("--parent", help="spawned-from parent node id")
    p_spawn.add_argument("--title")
    p_spawn.add_argument(
        "--state",
        default=NodeState.DRAFT.value,
        choices=sorted(s.value for s in SPAWN_STATES),
    )
    _add_store_args(p_spawn)
    p_spawn.set_defaults(func=_cmd_spawn)

    p_block = sub.add_parser("block", help="hard-block a node on another")
    p_block.add_argument("node_id", help="the node that becomes blocked")
    p_block.add_argument("--on", required=True, help="the blocking node")
    _add_store_args(p_block)
    p_block.set_defaults(func=_cmd_block)

    p_edge = sub.add_parser("edge", help="edge verbs")
    edge_sub = p_edge.add_subparsers(dest="edge_command", required=True)
    p_edge_add = edge_sub.add_parser("add", help="add a typed edge")
    p_edge_add.add_argument("--kind", required=True, choices=sorted(graph_ops.EDGE_KINDS))
    p_edge_add.add_argument("--src", required=True)
    p_edge_add.add_argument("--dst", required=True)
    _add_store_args(p_edge_add)
    p_edge_add.set_defaults(func=_cmd_edge_add)

    p_state = sub.add_parser("state", help="record a lifecycle transition")
    p_state.add_argument("node_id")
    p_state.add_argument("--to", required=True, choices=[s.value for s in NodeState])
    p_state.add_argument("--reason", required=True)
    _add_store_args(p_state)
    p_state.set_defaults(func=_cmd_state)

    p_solve = sub.add_parser(
        "solve", help="record SOLVED (evidence-gated: passing verdict + green gate)"
    )
    p_solve.add_argument("node_id")
    p_solve.add_argument("--reason", default=None)
    p_solve.add_argument(
        "--tip", default=None,
        help="work-head SHA to seed integration detection (40-char hex)",
    )
    _add_store_args(p_solve)
    p_solve.set_defaults(func=_cmd_solve)

    p_auto_solve = sub.add_parser(
        "auto-solve",
        help="solve every in-acceptance node whose evidence gate is green",
    )
    _add_store_args(p_auto_solve)
    p_auto_solve.set_defaults(func=_cmd_auto_solve)

    p_ingest = sub.add_parser("ingest", help="validate/apply an LLM-produced graph doc")
    p_ingest.add_argument("file", type=Path)
    mode = p_ingest.add_mutually_exclusive_group(required=True)
    mode.add_argument("--diff", action="store_true", help="validate and show diff only")
    mode.add_argument("--apply", action="store_true", help="validate and apply additions")
    _add_store_args(p_ingest)
    p_ingest.set_defaults(func=_cmd_ingest)

    p_template = sub.add_parser("template", help="template verbs")
    template_sub = p_template.add_subparsers(dest="template_command", required=True)
    p_assign = template_sub.add_parser("assign", help="assign a stage template")
    p_assign.add_argument("node_id")
    p_assign.add_argument("template", choices=sorted(DEFAULT_TEMPLATES))
    p_assign.add_argument("--overrides", help='per-stage predicate overrides (JSON)')
    _add_store_args(p_assign)
    p_assign.set_defaults(func=_cmd_template_assign)
    p_render = template_sub.add_parser(
        "render", help="render a dispatch-stage prompt for a node"
    )
    p_render.add_argument("node_id")
    p_render.add_argument("--stage", required=True)
    p_render.add_argument("--context", help="task-specific prose for the slot")
    p_render.add_argument(
        "--context-file", type=Path, help="file with task-specific prose"
    )
    p_render.add_argument("--json", action="store_true")
    _add_store_args(p_render)
    p_render.set_defaults(func=_cmd_template_render)

    p_verdict = sub.add_parser("verdict", help="record a verified review verdict")
    p_verdict.add_argument("node_id")
    p_verdict.add_argument("--stage", required=True)
    p_verdict.add_argument("--verdict", required=True)
    p_verdict.add_argument("--reason", required=True)
    _add_store_args(p_verdict)
    p_verdict.set_defaults(func=_cmd_verdict)

    p_adj = sub.add_parser("adjudicate", help="record a verified adjudication")
    p_adj.add_argument("node_id")
    p_adj.add_argument("--subject", required=True)
    p_adj.add_argument("--verdict", required=True)
    p_adj.add_argument("--reason", required=True)
    _add_store_args(p_adj)
    p_adj.set_defaults(func=_cmd_adjudicate)

    p_merge = sub.add_parser(
        "merge-record", help="record a verified merge (SHA + ancestry checked)"
    )
    p_merge.add_argument("node_id")
    p_merge.add_argument("--tip", required=True, help="40-char commit SHA")
    p_merge.add_argument("--base", required=True, help="base ref for ancestry check")
    p_merge.add_argument("--repo", type=Path, help="repo to run git in (default: cwd)")
    _add_store_args(p_merge)
    p_merge.set_defaults(func=_cmd_merge_record)

    p_override = sub.add_parser("override", help="record a loud, reasoned override")
    p_override.add_argument("node_id")
    p_override.add_argument("--stage", required=True)
    p_override.add_argument(
        "--class", required=True, choices=sorted(OVERRIDE_CLASSES), dest="class"
    )
    p_override.add_argument("--reason", required=True)
    _add_store_args(p_override)
    p_override.set_defaults(func=_cmd_override)

    p_stage = sub.add_parser("stage", help="stage verbs")
    stage_sub = p_stage.add_subparsers(dest="stage_command", required=True)
    p_stage_complete = stage_sub.add_parser(
        "complete", help="complete a stage iff evidence allows"
    )
    p_stage_complete.add_argument("node_id")
    p_stage_complete.add_argument("stage_name")
    p_stage_complete.add_argument(
        "--api", default=None,
        help="job service base URL (default: ORCH_JOB_API env, else project"
        " .orchestration/config.json job_api, else the shipped endpoint)",
    )
    _add_store_args(p_stage_complete)
    p_stage_complete.set_defaults(func=_cmd_stage_complete)

    p_job = sub.add_parser("job", help="job service verbs (submit/poll)")
    job_sub = p_job.add_subparsers(dest="job_command", required=True)
    p_job_submit = job_sub.add_parser("submit", help="submit a job, capture the binding")
    p_job_submit.add_argument("node_id")
    p_job_submit.add_argument("--stage", required=True)
    p_job_submit.add_argument("--spec", type=Path, required=True, help="job spec JSON file")
    p_job_submit.add_argument("--tree-sha", required=True, help="40-char committed tree SHA")
    p_job_submit.add_argument("--purpose", required=True)
    p_job_submit.add_argument("--api", default=None)
    _add_store_args(p_job_submit)
    p_job_submit.set_defaults(func=_cmd_job_submit)

    p_job_poll = job_sub.add_parser("poll", help="poll the bound job once")
    p_job_poll.add_argument("node_id")
    p_job_poll.add_argument("--stage", required=True)
    p_job_poll.add_argument("--api", default=None)
    _add_store_args(p_job_poll)
    p_job_poll.set_defaults(func=_cmd_job_poll)

    p_gate = sub.add_parser(
        "gate", help="evaluate a stage predicate now; record verified gate_result"
    )
    p_gate.add_argument("node_id")
    p_gate.add_argument("stage")
    p_gate.add_argument("--api", default=None)
    _add_store_args(p_gate)
    p_gate.set_defaults(func=_cmd_gate)

    p_brief = sub.add_parser("brief", help="five-block state-recovery payload")
    p_brief.add_argument("--at", help="historical cut timestamp (ISO-8601 UTC Z)")
    _add_store_args(p_brief)
    p_brief.set_defaults(func=_cmd_brief)

    p_export = sub.add_parser("export", help="deterministic program markdown")
    p_export.add_argument("--out", type=Path, help="write to file instead of stdout")
    _add_store_args(p_export)
    p_export.set_defaults(func=_cmd_export)

    p_monitor = sub.add_parser("monitor", help="monitor registry (post-compaction re-arm)")
    monitor_sub = p_monitor.add_subparsers(dest="monitor_command", required=True)
    p_mon_reg = monitor_sub.add_parser("register")
    p_mon_reg.add_argument("--id", required=True)
    p_mon_reg.add_argument("--note", required=True)
    _add_store_args(p_mon_reg)
    p_mon_reg.set_defaults(func=_cmd_monitor)
    p_mon_list = monitor_sub.add_parser("list")
    _add_store_args(p_mon_list)
    p_mon_list.set_defaults(func=_cmd_monitor)
    p_mon_rm = monitor_sub.add_parser("remove")
    p_mon_rm.add_argument("--id", required=True)
    _add_store_args(p_mon_rm)
    p_mon_rm.set_defaults(func=_cmd_monitor)

    p_capture = sub.add_parser("capture", help="dispatch capture verbs (cmux-fleet)")
    capture_sub = p_capture.add_subparsers(dest="capture_command", required=True)
    p_cap_dispatch = capture_sub.add_parser(
        "dispatch", help="append dispatch_attempted (prompt from stdin)"
    )
    p_cap_dispatch.add_argument("--node", required=True)
    p_cap_dispatch.add_argument("--lane", required=True)
    p_cap_dispatch.add_argument("--snapshot", help="frontier snapshot ref")
    p_cap_dispatch.add_argument(
        "--slice",
        help="comma-separated node ids sharing this dispatch (slice membership)",
    )
    p_cap_dispatch.add_argument(
        "--template-version",
        help="sha256 of the rendered prompt template (orch template render)",
    )
    p_cap_dispatch.add_argument(
        "--session-id",
        help="agent session id of the dispatched lane (codex rollout uuid /"
        " claude session uuid) for later transcript lookup",
    )
    p_cap_dispatch.add_argument(
        "--stage",
        help="dispatch stage (plan/impl/review/compound); the lane-stop gate"
        " requires this stage's evidence before the lane may stop",
    )
    _add_store_args(p_cap_dispatch)
    p_cap_dispatch.set_defaults(func=_cmd_capture_dispatch)
    p_cap_result = capture_sub.add_parser(
        "result", help="reconcile a dispatch outcome"
    )
    p_cap_result.add_argument("--node", required=True)
    p_cap_result.add_argument("--lane", required=True)
    p_cap_result.add_argument("--attempt", type=int, required=True)
    p_cap_result.add_argument(
        "--outcome", required=True, choices=["WORKING", "SENT", "NOT-WORKING"]
    )
    _add_store_args(p_cap_result)
    p_cap_result.set_defaults(func=_cmd_capture_result)

    p_lane_outcome = sub.add_parser(
        "lane-outcome",
        help="record a lane's explicit non-completion of a dispatched node",
    )
    p_lane_outcome.add_argument("node_id")
    p_lane_outcome.add_argument(
        "--outcome", required=True, choices=sorted(NON_COMPLETION_OUTCOMES)
    )
    p_lane_outcome.add_argument("--reason", required=True)
    _add_store_args(p_lane_outcome)
    p_lane_outcome.set_defaults(func=_cmd_lane_outcome)

    p_claim = sub.add_parser("claim", help="lane-side claim (registered nodes only)")
    p_claim.add_argument("node_id")
    p_claim.add_argument("--type", required=True)
    p_claim.add_argument("--author", required=True)
    p_claim.add_argument("--data", help="JSON object payload")
    _add_store_args(p_claim)
    p_claim.set_defaults(func=_cmd_claim)

    p_frontier = sub.add_parser(
        "frontier", help="ranked startable nodes with explanations"
    )
    p_frontier.add_argument("--json", action="store_true")
    _add_store_args(p_frontier)
    p_frontier.set_defaults(func=_cmd_frontier)

    p_snapshot = sub.add_parser(
        "snapshot",
        help="read-only JSON read-model of the whole graph (for viewers/tools)",
    )
    p_snapshot.add_argument(
        "--node", dest="node_id", help="emit just this node's view"
    )
    p_snapshot.add_argument(
        "--json", action="store_true", help="JSON is the only format; accepted for clarity"
    )
    _add_store_args(p_snapshot)
    p_snapshot.set_defaults(func=_cmd_snapshot)

    p_watch = sub.add_parser(
        "watch", help="live read-only TUI of the graph (Textual; run in a pane)"
    )
    p_watch.add_argument(
        "--interval", type=float, default=1.0, help="poll seconds (default 1.0)"
    )
    p_watch.add_argument(
        "--once",
        action="store_true",
        help="print one static text frame and exit (no TTY, CI-safe)",
    )
    _add_store_args(p_watch)
    p_watch.set_defaults(func=_cmd_watch)

    p_hook = sub.add_parser(
        "hook", help="Claude Code hook adapters (stdin JSON -> decision JSON)"
    )
    p_hook.add_argument("hook_event", choices=sorted(_HOOK_HANDLERS))
    p_hook.set_defaults(func=_cmd_hook)

    p_resolve_store = sub.add_parser(
        "resolve-store",
        help="report the authoritative layered store-binding outcome",
    )
    p_resolve_store.add_argument("--json", action="store_true")
    _add_store_args(p_resolve_store)
    p_resolve_store.set_defaults(func=_cmd_resolve_store)

    p_config = sub.add_parser(
        "config", help="validate or edit the composite orchestration config"
    )
    config_sub = p_config.add_subparsers(dest="config_command", required=True)
    p_cfg_check = config_sub.add_parser(
        "check",
        help="read-only inventory of machine, project, and store config artifacts",
    )
    p_cfg_check.add_argument("--json", action="store_true")
    _add_store_args(p_cfg_check)
    p_cfg_check.set_defaults(func=_cmd_config)
    p_cfg_show = config_sub.add_parser("show", help="print the effective config")
    p_cfg_show.add_argument("--json", action="store_true")
    _add_store_args(p_cfg_show)
    p_cfg_show.set_defaults(func=_cmd_config)
    p_cfg_set = config_sub.add_parser("set", help="set a config key (validated)")
    p_cfg_set.add_argument("key")
    p_cfg_set.add_argument("value")
    _add_store_args(p_cfg_set)
    p_cfg_set.set_defaults(func=_cmd_config)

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
        "--clear",
        action="store_true",
        help="remove the store binding at the chosen scope",
    )
    p_use.set_defaults(func=_cmd_use)

    p_profile = sub.add_parser(
        "profile", help="corch launcher profile (complete enabledPlugins map)"
    )
    profile_sub = p_profile.add_subparsers(dest="profile_command", required=True)
    p_prof_write = profile_sub.add_parser(
        "write", help="regenerate the orchestration --settings profile"
    )
    p_prof_write.add_argument("--out", type=Path, default=DEFAULT_PROFILE)
    p_prof_write.add_argument(
        "--settings-path", type=Path, default=DEFAULT_SETTINGS
    )
    p_prof_write.add_argument(
        "--registry-path", type=Path, default=DEFAULT_REGISTRY
    )
    p_prof_write.add_argument(
        "--allow-shrink", action="store_true",
        help="accept an enumeration smaller than the existing profile"
        " (legit after uninstalls)",
    )
    p_prof_write.add_argument(
        "--ensure-default-off", action="store_true",
        help="also pin the discovered installed plugin false in user settings",
    )
    p_prof_write.set_defaults(func=_cmd_profile_write)

    p_route = sub.add_parser(
        "route", help="resolve (class template, dispatch stage) to a launcher"
        " profile (fail-closed)"
    )
    p_route.add_argument("node_id")
    p_route.add_argument("--stage", required=True)
    p_route.add_argument("--json", action="store_true")
    _add_store_args(p_route)
    p_route.set_defaults(func=_cmd_route)

    p_next = sub.add_parser(
        "next", help="lane-side same-slice pull: next startable node in the"
        " lane's dispatched slice"
    )
    p_next.add_argument("--lane", required=True)
    p_next.add_argument("--json", action="store_true")
    _add_store_args(p_next)
    p_next.set_defaults(func=_cmd_next)

    p_pause = sub.add_parser(
        "pause", help="suspend enforcement loudly (logged, reasoned)"
    )
    p_pause.add_argument("--reason", required=True)
    _add_store_args(p_pause)
    p_pause.set_defaults(func=_cmd_pause)
    p_resume = sub.add_parser("resume", help="lift an enforcement pause")
    _add_store_args(p_resume)
    p_resume.set_defaults(func=_cmd_resume)

    p_auth = sub.add_parser("authority", help="bind/unbind the frontier (U11)")
    auth_sub = p_auth.add_subparsers(dest="authority_command", required=True)
    p_bind = auth_sub.add_parser("bind", help="flip to binding (needs the proof)")
    p_bind.add_argument("--proof-report", required=True)
    _add_store_args(p_bind)
    p_bind.set_defaults(func=_cmd_authority)
    p_unbind = auth_sub.add_parser("unbind", help="rollback to shadow")
    p_unbind.add_argument("--reason", required=True)
    _add_store_args(p_unbind)
    p_unbind.set_defaults(func=_cmd_authority)

    p_reconcile = sub.add_parser(
        "reconcile-observed",
        help="free lanes a sweep observed IDLE (RELEASE their open dispatches)",
    )
    p_reconcile.add_argument(
        "--idle", required=True, help="comma/space list of lanes observed IDLE"
    )
    p_reconcile.add_argument(
        "--include-fresh", action="store_true",
        help="free even freshly-idle lanes (default: only stale ones, so a"
        " between-units pause is left for the lane's own pull)",
    )
    _add_store_args(p_reconcile)
    p_reconcile.set_defaults(func=_cmd_reconcile_observed)

    p_recon_int = sub.add_parser(
        "reconcile-integration",
        help="observe on_main (git ancestry) for solved nodes with a known tip",
    )
    p_recon_int.add_argument(
        "--repo", type=Path, default=None, help="work repo path (default: cwd)"
    )
    p_recon_int.add_argument("--base", default="main", help="integration branch")
    _add_store_args(p_recon_int)
    p_recon_int.set_defaults(func=_cmd_reconcile_integration)

    p_conf = sub.add_parser("conformance", help="binding-mode deviation report")
    p_conf.add_argument(
        "--working-lanes", help="comma list of lanes observed WORKING (sweep)"
    )
    _add_store_args(p_conf)
    p_conf.set_defaults(func=_cmd_conformance)

    p_recon = sub.add_parser("reconstruct", help="reconstruction verbs")
    recon_sub = p_recon.add_subparsers(dest="reconstruct_command", required=True)
    p_recon_ledger = recon_sub.add_parser(
        "ledger", help="parse a ledger; emit candidates (LLM maps, CLI validates)"
    )
    p_recon_ledger.add_argument("file", type=Path)
    p_recon_ledger.add_argument("--json", action="store_true")
    p_recon_ledger.set_defaults(func=_cmd_reconstruct_ledger)
    p_recon_ingest = recon_sub.add_parser(
        "ingest", help="validate + append LLM-mapped reconstructed events"
    )
    p_recon_ingest.add_argument("file", type=Path)
    _add_store_args(p_recon_ingest)
    p_recon_ingest.set_defaults(func=_cmd_reconstruct_ingest)

    p_findings = sub.add_parser("findings", help="surface store integrity findings")
    _add_store_args(p_findings)
    p_findings.set_defaults(func=_cmd_findings)

    p_show = sub.add_parser("show", help="project one node's events")
    p_show.add_argument("node_id")
    p_show.add_argument("--json", action="store_true")
    _add_store_args(p_show)
    p_show.set_defaults(func=_cmd_show)

    return parser


# Auto-export (self-steering U6): store-mutating verbs regenerate the
# store-side ledger so documentation exists without agent action. The
# high-frequency capture pair is excluded: a multi-lane dispatch fires
# 2xN capture verbs as separate CLI processes and each regen is a full
# event scan; the next non-capture mutating verb folds their events in.
_AUTO_EXPORT_ALWAYS = frozenset(
    {
        "spawn", "block", "state", "solve", "verdict", "adjudicate",
        "merge-record", "override", "claim", "pause", "resume", "gate",
        "job", "authority",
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
    # The mutation is already durable; the ledger is a derived view, so a
    # regen failure warns loudly but never fails the verb that triggered it.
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
        # OSError: a store on read-only/failed media must abort loudly, not
        # crash. JSONDecodeError: a torn graph.json must fail cleanly (rc 2)
        # so a recovery verb reports the corruption instead of tracebacking.
        print(f"orch: {exc}", file=sys.stderr)
        return 2
    if rc == 0 and _should_auto_export(args):
        _auto_export_ledger(args)
    return rc


if __name__ == "__main__":
    sys.exit(main())
