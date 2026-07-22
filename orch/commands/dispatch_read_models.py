"""Dispatch capture, frontier control, and operational read-model commands."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict
from pathlib import Path

from orch.brief import list_monitors, register_monitor, remove_monitor, render_brief
from orch.capture import (
    NON_COMPLETION_OUTCOMES,
    capture_dispatch_attempted,
    reconcile_dispatch,
    reconcile_observed,
    record_lane_outcome,
    supersede_dispatch,
)
from orch.commands.common import ResolveStore, add_store_args
from orch.export import render_export
from orch.frontier import (
    authority_unbind,
    compute_frontier,
    conformance_report,
    next_for_lane,
)
from orch.operator_actions import OPERATOR_NODE, request_operator_action
from orch.dispatch_policy import DispatchPolicy
from orch.lanes_contract import LANES_SCHEMA_VERSION, require_worker_lane
from orch.leases import (
    BOUND_WORKER_CLAIM_TYPES,
    lease_payload,
    prepare_execution_lease,
    record_worker_claim,
)
from orch.routing import resolve_route
from orch.schema import Authority, OrchError
from orch.snapshot import build_snapshot, node_view, snapshot_to_json
from orch.stage_vocab import DISPATCH_STAGES
from orch.watcher import (
    CmuxNudger,
    arm as arm_watcher,
    cancel as cancel_watcher,
    load as load_watcher,
    run as run_watcher,
    StaleWatcherOwnerError,
    supersede as supersede_watcher,
)


def _cmd_brief(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    print(render_brief(resolve_store(args), at=args.at), end="")
    return 0


def _cmd_export(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    text = render_export(resolve_store(args))
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"exported to {args.out}")
    else:
        print(text, end="")
    return 0


def _cmd_monitor(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    if args.monitor_command == "register":
        register_monitor(store, monitor_id=args.id, note=args.note)
        print(f"monitor {args.id} registered")
    elif args.monitor_command == "list":
        monitors = list_monitors(store)
        if not monitors:
            print("none")
        for monitor in monitors:
            print(f"{monitor['id']}: {monitor['note']}")
    elif args.monitor_command == "remove":
        remove_monitor(store, monitor_id=args.id)
        print(f"monitor {args.id} removed")
    elif args.monitor_command == "wake-arm":
        record = arm_watcher(
            store,
            watcher_id=args.id,
            owner_token=args.owner,
            control_surface=args.surface,
        )
        print(json.dumps(asdict(record), default=str, sort_keys=True))
    elif args.monitor_command == "wake-status":
        record = load_watcher(store, args.id)
        if args.owner is not None and record.owner_token != args.owner:
            raise StaleWatcherOwnerError(
                f"watcher {args.id!r} belongs to {record.owner_token!r};"
                f" supplied owner {args.owner!r} may not inspect it"
            )
        print(json.dumps(asdict(record), default=str, sort_keys=True))
    elif args.monitor_command == "wake-cancel":
        record = cancel_watcher(store, watcher_id=args.id, owner_token=args.owner)
        print(f"watcher {record.watcher_id}: {record.phase}")
    elif args.monitor_command == "wake-supersede":
        record = supersede_watcher(
            store,
            watcher_id=args.id,
            expected_owner_token=args.expected_owner,
            new_owner_token=args.owner,
            control_surface=args.surface,
        )
        print(f"watcher {record.watcher_id}: owner={record.owner_token}")
    elif args.monitor_command == "wake-run":
        result = run_watcher(
            store,
            watcher_id=args.id,
            owner_token=args.owner,
            nudger=CmuxNudger(),
        )
        print(f"watcher {args.id}: {result.action} ({result.reason})")
    return 0


def _cmd_capture_dispatch(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    prompt = sys.stdin.read()
    slice_nodes = (
        [node for node in args.slice.split(",") if node] if args.slice else None
    )
    event = capture_dispatch_attempted(
        store,
        node=args.node,
        lane=args.lane,
        prompt=prompt,
        snapshot_ref=args.snapshot,
        session_id=args.session_id,
        slice_nodes=slice_nodes,
        template_version=args.template_version,
        stage=args.stage,
        lease_id=args.lease_id,
    )
    print(f"attempt={event.data['attempt']}")
    return 0


def _cmd_capture_result(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    reconcile_dispatch(
        resolve_store(args),
        node=args.node,
        lane=args.lane,
        attempt=args.attempt,
        outcome=args.outcome,
    )
    print(
        f"dispatch result recorded: {args.node}/{args.lane}#{args.attempt} {args.outcome}"
    )
    return 0


def _cmd_dispatch_supersede(
    args: argparse.Namespace, resolve_store: ResolveStore
) -> int:
    event = supersede_dispatch(
        resolve_store(args), node=args.node, lane=args.lane, reason=args.reason
    )
    print(
        f"dispatch superseded: {args.node}/{args.lane}#"
        f"{event.data['attempt']} lease={event.data['lease_id']}"
    )
    return 0


def _cmd_lane_outcome(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    event = record_lane_outcome(
        resolve_store(args), node=args.node_id, outcome=args.outcome, reason=args.reason
    )
    print(f"lane outcome recorded: {args.node_id} {event.data['outcome']}")
    return 0


def _cmd_claim(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    data = None
    if args.data is not None:
        try:
            data = json.loads(args.data)
        except json.JSONDecodeError as exc:
            raise OrchError(f"--data is not valid JSON: {exc}") from exc
    store = resolve_store(args)
    if args.type in BOUND_WORKER_CLAIM_TYPES:
        if args.author is not None:
            raise OrchError(
                f"{args.type} derives author from its execution lease;"
                " remove --author and supply the bound worker runtime"
            )
        event = record_worker_claim(
            store,
            node=args.node_id,
            event_type=args.type,
            data=data,
            environ=os.environ,
        )
    else:
        if args.author is None:
            raise OrchError("generic claims require --author")
        event = store.append(
            node=args.node_id,
            event_type=args.type,
            author=args.author,
            authority=Authority.CLAIM,
            data=data,
        )
    print(f"claim recorded: ordinal={event.ordinal} type={event.type}")
    return 0


def _cmd_capture_lease(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    try:
        entry = json.loads(args.lane_entry)
        policy_payload = json.loads(args.policy)
    except json.JSONDecodeError as exc:
        raise OrchError(f"lease JSON is invalid: {exc}") from exc
    document = {
        "schema_version": LANES_SCHEMA_VERSION,
        "lanes": {args.lane: entry},
        "groups": {},
    }
    try:
        worker = require_worker_lane(document, args.lane, source="--lane-entry")
        policy = DispatchPolicy.from_mapping(policy_payload)
    except ValueError as exc:
        raise OrchError(str(exc)) from exc
    lease = prepare_execution_lease(
        resolve_store(args),
        node=args.node,
        lane=args.lane,
        lane_entry=worker,
        stage=args.stage,
        base_revision=args.base,
        policy=policy,
        reviewed_lease_id=args.reviewed_lease,
    )
    print(json.dumps(lease_payload(lease), sort_keys=True))
    return 0


def _cmd_frontier(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    view = compute_frontier(resolve_store(args))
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
    for index, candidate in enumerate(view.candidates, 1):
        print(f"  {index}. {candidate.node} -- {candidate.why}")
    for excluded in view.excluded:
        print(f"  excluded: {excluded.node} -- {excluded.reason}")
    return 0


def _cmd_snapshot(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    snapshot = build_snapshot(resolve_store(args))
    if args.node_id is not None:
        view = node_view(snapshot, args.node_id)
        if view is None:
            raise OrchError(f"unknown node {args.node_id!r}")
        print(json.dumps(asdict(view), indent=2, sort_keys=True))
        return 0
    print(snapshot_to_json(snapshot))
    return 0


def _cmd_watch(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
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


def _cmd_reconcile_observed(
    args: argparse.Namespace, resolve_store: ResolveStore
) -> int:
    idle = [token for token in re.split(r"[,\s]+", args.idle or "") if token]
    observed = reconcile_observed(
        resolve_store(args), idle_lanes=idle, require_stale=not args.include_fresh
    )
    print(f"recorded {len(observed)} diagnostic idle observation(s)")
    for node, lane in observed:
        print(f"  {lane}: {node} -> worker_idle (capacity retained)")
    return 0


def _cmd_reconcile_integration(
    args: argparse.Namespace, resolve_store: ResolveStore
) -> int:
    from orch.evidence import SubprocessGit
    from orch.integration import reconcile_integration

    updated = reconcile_integration(
        resolve_store(args), SubprocessGit(args.repo), base=args.base
    )
    print(f"refreshed integration for {len(updated)} solved node(s)")
    for node, on_main in updated:
        print(f"  {node}: on_main={on_main}")
    return 0


def _cmd_route(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    profile = resolve_route(
        resolve_store(args), node=args.node_id, stage=args.stage, cwd=Path.cwd()
    )
    if args.json:
        print(json.dumps(asdict(profile), indent=2, sort_keys=True))
        return 0
    print(
        f"route {args.node_id} --stage {args.stage}:"
        f" model={profile.model} effort={profile.effort}"
        f"\nagent invocation: {profile.agent_invocation}"
    )
    return 0


def _cmd_next(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    result = next_for_lane(resolve_store(args), lane=args.lane)
    if args.json:
        print(json.dumps(asdict(result), indent=2, sort_keys=True))
        return 0
    if result.node is None:
        print(f"next: none -- {result.reason}")
    else:
        print(f"next: {result.node} -- {result.reason}")
    return 0


def _cmd_authority(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    if args.authority_command == "bind":
        if OPERATOR_NODE not in store.registered_nodes():
            store.register_node(OPERATOR_NODE, title="operator authority requests")
        request = request_operator_action(
            store,
            node=OPERATOR_NODE,
            action="authority-bind",
            payload={"proof_report": args.proof_report},
            reason=args.reason,
        )
        print(
            "authority-bind request pending; frontier remains in shadow mode"
            f"\nnonce: {request.data['nonce']}"
        )
    else:
        authority_unbind(store, reason=args.reason)
        print("frontier unbound; back to shadow")
    return 0


def _cmd_conformance(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    lanes = [token for token in (args.working_lanes or "").split(",") if token]
    report = conformance_report(
        resolve_store(args), observed_working_lanes=lanes or None
    )
    mode = "binding enforcement" if report.binding else "shadow observation"
    print(
        f"{mode}: conformant: {report.conformant}, overridden: {report.overridden},"
        f" deviations: {len(report.deviations)}"
    )
    for deviation in report.deviations:
        print(f"  {deviation.kind}: {deviation.detail}")
    if not report.binding:
        return 0
    return 0 if not report.deviations else 1


def register(sub: argparse._SubParsersAction, resolve_store: ResolveStore) -> None:
    def bind(handler):
        def bound(args):
            return handler(args, resolve_store)

        return bound

    p_brief = sub.add_parser("brief", help="five-block state-recovery payload")
    p_brief.add_argument("--at", help="historical cut timestamp (ISO-8601 UTC Z)")
    add_store_args(p_brief)
    p_brief.set_defaults(func=bind(_cmd_brief))

    p_export = sub.add_parser("export", help="deterministic program markdown")
    p_export.add_argument("--out", type=Path, help="write to file instead of stdout")
    add_store_args(p_export)
    p_export.set_defaults(func=bind(_cmd_export))

    p_monitor = sub.add_parser(
        "monitor", help="monitor registry (post-compaction re-arm)"
    )
    monitor_sub = p_monitor.add_subparsers(dest="monitor_command", required=True)
    p_register = monitor_sub.add_parser("register")
    p_register.add_argument("--id", required=True)
    p_register.add_argument("--note", required=True)
    add_store_args(p_register)
    p_register.set_defaults(func=bind(_cmd_monitor))
    p_list = monitor_sub.add_parser("list")
    add_store_args(p_list)
    p_list.set_defaults(func=bind(_cmd_monitor))
    p_remove = monitor_sub.add_parser("remove")
    p_remove.add_argument("--id", required=True)
    add_store_args(p_remove)
    p_remove.set_defaults(func=bind(_cmd_monitor))
    p_wake_arm = monitor_sub.add_parser("wake-arm")
    p_wake_arm.add_argument("--id", required=True)
    p_wake_arm.add_argument("--owner", required=True)
    p_wake_arm.add_argument("--surface", required=True)
    add_store_args(p_wake_arm)
    p_wake_arm.set_defaults(func=bind(_cmd_monitor))
    p_wake_status = monitor_sub.add_parser("wake-status")
    p_wake_status.add_argument("--id", required=True)
    p_wake_status.add_argument(
        "--owner", help="optional owner assertion; mismatches fail closed"
    )
    add_store_args(p_wake_status)
    p_wake_status.set_defaults(func=bind(_cmd_monitor))
    p_wake_cancel = monitor_sub.add_parser("wake-cancel")
    p_wake_cancel.add_argument("--id", required=True)
    p_wake_cancel.add_argument("--owner", required=True)
    add_store_args(p_wake_cancel)
    p_wake_cancel.set_defaults(func=bind(_cmd_monitor))
    p_wake_supersede = monitor_sub.add_parser("wake-supersede")
    p_wake_supersede.add_argument("--id", required=True)
    p_wake_supersede.add_argument("--expected-owner", required=True)
    p_wake_supersede.add_argument("--owner", required=True)
    p_wake_supersede.add_argument("--surface", required=True)
    add_store_args(p_wake_supersede)
    p_wake_supersede.set_defaults(func=bind(_cmd_monitor))
    p_wake_run = monitor_sub.add_parser("wake-run")
    p_wake_run.add_argument("--id", required=True)
    p_wake_run.add_argument("--owner", required=True)
    add_store_args(p_wake_run)
    p_wake_run.set_defaults(func=bind(_cmd_monitor))

    p_capture = sub.add_parser("capture", help="dispatch capture verbs (cmux-fleet)")
    capture_sub = p_capture.add_subparsers(dest="capture_command", required=True)
    p_dispatch = capture_sub.add_parser(
        "dispatch", help="append dispatch_attempted (prompt from stdin)"
    )
    p_dispatch.add_argument("--node", required=True)
    p_dispatch.add_argument("--lane", required=True)
    p_dispatch.add_argument("--snapshot", help="frontier snapshot ref")
    p_dispatch.add_argument(
        "--slice",
        help="comma-separated node ids sharing this dispatch (slice membership)",
    )
    p_dispatch.add_argument(
        "--template-version",
        help="sha256 of the rendered prompt template (orch template render)",
    )
    p_dispatch.add_argument(
        "--session-id",
        help="agent session id of the dispatched lane (codex rollout uuid /"
        " claude session uuid) for later transcript lookup",
    )
    p_dispatch.add_argument("--lease-id", help="immutable execution lease id")
    p_dispatch.add_argument(
        "--stage",
        help=f"dispatch stage ({'/'.join(DISPATCH_STAGES)});"
        " the lane-stop gate"
        " requires this stage's evidence before the lane may stop",
    )
    add_store_args(p_dispatch)
    p_dispatch.set_defaults(func=bind(_cmd_capture_dispatch))
    p_result = capture_sub.add_parser("result", help="reconcile a dispatch outcome")
    p_result.add_argument("--node", required=True)
    p_result.add_argument("--lane", required=True)
    p_result.add_argument("--attempt", type=int, required=True)
    p_result.add_argument(
        "--outcome",
        required=True,
        choices=[
            "dispatch_delivered",
            "positively_unsent",
            "verification_unknown",
            "worker_started",
            "worker_idle",
            "worker_terminal",
            "WORKING",
            "SENT",
            "NOT-WORKING",
        ],
    )
    add_store_args(p_result)
    p_result.set_defaults(func=bind(_cmd_capture_result))

    p_dispatch_operator = sub.add_parser(
        "dispatch", help="operator control of active dispatch leases"
    )
    dispatch_operator_sub = p_dispatch_operator.add_subparsers(
        dest="dispatch_command", required=True
    )
    p_dispatch_supersede = dispatch_operator_sub.add_parser(
        "supersede",
        help="truthfully close an active lease for corrected re-dispatch",
    )
    p_dispatch_supersede.add_argument("--node", required=True)
    p_dispatch_supersede.add_argument("--lane", required=True)
    p_dispatch_supersede.add_argument("--reason", required=True)
    add_store_args(p_dispatch_supersede)
    p_dispatch_supersede.set_defaults(func=bind(_cmd_dispatch_supersede))

    p_lease = capture_sub.add_parser(
        "lease", help="prepare a worker checkout and immutable execution lease"
    )
    p_lease.add_argument("--node", required=True)
    p_lease.add_argument("--lane", required=True)
    p_lease.add_argument("--lane-entry", required=True, help="closed worker lane JSON")
    p_lease.add_argument("--stage", required=True)
    p_lease.add_argument("--base", required=True, help="exact 40-character base SHA")
    p_lease.add_argument("--policy", default="{}", help="closed dispatch policy JSON")
    p_lease.add_argument("--reviewed-lease")
    add_store_args(p_lease)
    p_lease.set_defaults(func=bind(_cmd_capture_lease))

    p_lane = sub.add_parser(
        "lane-outcome",
        help="record a lane's explicit non-completion of a dispatched node",
    )
    p_lane.add_argument("node_id")
    p_lane.add_argument(
        "--outcome", required=True, choices=sorted(NON_COMPLETION_OUTCOMES)
    )
    p_lane.add_argument("--reason", required=True)
    add_store_args(p_lane)
    p_lane.set_defaults(func=bind(_cmd_lane_outcome))

    p_claim = sub.add_parser("claim", help="lane-side claim (registered nodes only)")
    p_claim.add_argument("node_id")
    p_claim.add_argument("--type", required=True)
    p_claim.add_argument(
        "--author",
        help="generic-claim author; forbidden for lease-bound worker completion types",
    )
    p_claim.add_argument("--data", help="JSON object payload")
    add_store_args(p_claim)
    p_claim.set_defaults(func=bind(_cmd_claim))

    p_frontier = sub.add_parser(
        "frontier", help="ranked startable nodes with explanations"
    )
    p_frontier.add_argument("--json", action="store_true")
    add_store_args(p_frontier)
    p_frontier.set_defaults(func=bind(_cmd_frontier))

    p_snapshot = sub.add_parser(
        "snapshot",
        help="read-only JSON read-model of the whole graph (for viewers/tools)",
    )
    p_snapshot.add_argument("--node", dest="node_id", help="emit just this node's view")
    p_snapshot.add_argument(
        "--json",
        action="store_true",
        help="JSON is the only format; accepted for clarity",
    )
    add_store_args(p_snapshot)
    p_snapshot.set_defaults(func=bind(_cmd_snapshot))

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
    add_store_args(p_watch)
    p_watch.set_defaults(func=bind(_cmd_watch))

    p_route = sub.add_parser(
        "route",
        help=(
            "resolve (class template, dispatch stage) to a full coding-agent"
            " invocation (fail-closed)"
        ),
    )
    p_route.add_argument("node_id")
    p_route.add_argument("--stage", required=True)
    p_route.add_argument("--json", action="store_true")
    add_store_args(p_route)
    p_route.set_defaults(func=bind(_cmd_route))

    p_next = sub.add_parser(
        "next",
        help="lane-side same-slice pull: next startable node in the lane's dispatched slice",
    )
    p_next.add_argument("--lane", required=True)
    p_next.add_argument("--json", action="store_true")
    add_store_args(p_next)
    p_next.set_defaults(func=bind(_cmd_next))

    p_authority = sub.add_parser("authority", help="bind/unbind the frontier (U11)")
    authority_sub = p_authority.add_subparsers(dest="authority_command", required=True)
    p_bind = authority_sub.add_parser("bind", help="flip to binding (needs the proof)")
    p_bind.add_argument("--proof-report", required=True)
    p_bind.add_argument("--reason", required=True)
    add_store_args(p_bind)
    p_bind.set_defaults(func=bind(_cmd_authority))
    p_unbind = authority_sub.add_parser("unbind", help="rollback to shadow")
    p_unbind.add_argument("--reason", required=True)
    add_store_args(p_unbind)
    p_unbind.set_defaults(func=bind(_cmd_authority))

    p_reconcile = sub.add_parser(
        "reconcile-observed",
        help="record diagnostic IDLE observations without releasing worker capacity",
    )
    p_reconcile.add_argument(
        "--idle", required=True, help="comma/space list of lanes observed IDLE"
    )
    p_reconcile.add_argument(
        "--include-fresh",
        action="store_true",
        help="record even freshly-idle lanes (default: only stale observations are persisted)",
    )
    add_store_args(p_reconcile)
    p_reconcile.set_defaults(func=bind(_cmd_reconcile_observed))

    p_integration = sub.add_parser(
        "reconcile-integration",
        help="observe on_main (git ancestry) for solved nodes with a known tip",
    )
    p_integration.add_argument(
        "--repo", type=Path, default=None, help="work repo path (default: cwd)"
    )
    p_integration.add_argument("--base", default="main", help="integration branch")
    add_store_args(p_integration)
    p_integration.set_defaults(func=bind(_cmd_reconcile_integration))

    p_conformance = sub.add_parser(
        "conformance", help="deviation report (observational in shadow, enforced in binding)"
    )
    p_conformance.add_argument(
        "--working-lanes", help="comma list of lanes observed WORKING (sweep)"
    )
    add_store_args(p_conformance)
    p_conformance.set_defaults(func=bind(_cmd_conformance))
