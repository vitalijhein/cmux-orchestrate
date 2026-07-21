"""Store lifecycle and graph mutation/query commands."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from orch import graph as graph_ops
from orch.commands.common import ResolveStore, add_store_args
from orch.lifecycle import SPAWN_STATES, NodeState
from orch.schema import Authority, OrchError, Projection
from orch.solve import accept_and_solve, solve
from orch.store import DEFAULT_ROOT_BASE, Store


def _cmd_init(args: argparse.Namespace) -> int:
    store = Store.init(args.project_name, root_base=args.root_base)
    print(f"initialized orch store at {store.root}")
    return 0


def _cmd_node_register(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    store.register_node(args.node_id, title=args.title)
    print(f"registered node {args.node_id}")
    return 0


def _cmd_event_append(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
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


def _cmd_show(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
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


def _cmd_spawn(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    graph_ops.spawn(
        store,
        args.node_id,
        parent=args.parent,
        title=args.title,
        initial_state=args.state,
    )
    print(f"spawned {args.node_id} state={args.state}")
    return 0


def _cmd_accept_and_solve(
    args: argparse.Namespace, resolve_store: ResolveStore
) -> int:
    result = accept_and_solve(resolve_store(args), args.node_id)
    if result.advanced:
        print("advanced: " + " -> ".join(state.value for state in result.advanced))
    if result.done:
        print(f"{args.node_id}: solved")
    else:
        print(f"next: {result.next_command}")
        print(f"reason: {result.reason}")
    return 0


def _cmd_block(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    graph_ops.add_edge(store, kind="hard-blocker", src=args.on, dst=args.node_id)
    print(f"{args.node_id} is now hard-blocked on {args.on}")
    return 0


def _cmd_edge_add(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    graph_ops.add_edge(store, kind=args.kind, src=args.src, dst=args.dst)
    print(f"edge added: {args.src} -[{args.kind}]-> {args.dst}")
    return 0


def _cmd_state(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    if args.to == NodeState.SOLVED.value:
        raise OrchError(
            "reach `solved` only through `orch solve` (evidence-gated);"
            " raw `orch state --to solved` would bypass the"
            " variant-analysis/review/gate floor"
        )
    store = resolve_store(args)
    graph_ops.record_transition(store, args.node_id, to=args.to, reason=args.reason)
    print(f"{args.node_id} -> {args.to}")
    return 0


def _cmd_solve(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    solve(
        store,
        args.node_id,
        reason=args.reason or "master judged complete",
        tip=args.tip,
    )
    print(f"solved {args.node_id}")
    return 0


def _cmd_auto_solve(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    from orch.solve import auto_solve_ready

    store = resolve_store(args)
    solved = auto_solve_ready(store)
    print(f"auto-solved {len(solved)} node(s)")
    for node in solved:
        print(f"  {node} -> solved")
    return 0


def _cmd_ingest(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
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


def _cmd_pause(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    graph_ops.pause(store, reason=args.reason)
    print("enforcement paused (logged); lift with 'orch resume'")
    return 0


def _cmd_resume(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    graph_ops.resume(store)
    print("enforcement resumed")
    return 0


def _cmd_findings(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    findings = list(store.project_all().findings) + list(
        graph_ops.graph_findings(store)
    )
    if not findings:
        print("none")
        return 0
    for finding in findings:
        print(f"{finding.kind} {finding.file}:{finding.line_no} {finding.detail}")
    return 0


def register(sub: argparse._SubParsersAction, resolve_store: ResolveStore) -> None:
    def bind(handler):
        def bound(args):
            return handler(args, resolve_store)

        return bound

    p_init = sub.add_parser("init", help="create a project store (fail-closed)")
    p_init.add_argument("project_name")
    p_init.add_argument("--root-base", type=Path, default=DEFAULT_ROOT_BASE)
    p_init.set_defaults(func=_cmd_init)

    p_node = sub.add_parser("node", help="node registry verbs")
    node_sub = p_node.add_subparsers(dest="node_command", required=True)
    p_register = node_sub.add_parser("register", help="register a node id")
    p_register.add_argument("node_id")
    p_register.add_argument("--title")
    add_store_args(p_register)
    p_register.set_defaults(func=bind(_cmd_node_register))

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
    add_store_args(p_append)
    p_append.set_defaults(func=bind(_cmd_event_append))

    p_spawn = sub.add_parser("spawn", help="create a node (node-file-first, crash-safe)")
    p_spawn.add_argument("node_id")
    p_spawn.add_argument("--parent", help="spawned-from parent node id")
    p_spawn.add_argument("--title")
    p_spawn.add_argument(
        "--state",
        default=NodeState.DRAFT.value,
        choices=sorted(s.value for s in SPAWN_STATES),
    )
    add_store_args(p_spawn)
    p_spawn.set_defaults(func=bind(_cmd_spawn))

    p_block = sub.add_parser("block", help="hard-block a node on another")
    p_block.add_argument("node_id", help="the node that becomes blocked")
    p_block.add_argument("--on", required=True, help="the blocking node")
    add_store_args(p_block)
    p_block.set_defaults(func=bind(_cmd_block))

    p_edge = sub.add_parser("edge", help="edge verbs")
    edge_sub = p_edge.add_subparsers(dest="edge_command", required=True)
    p_edge_add = edge_sub.add_parser("add", help="add a typed edge")
    p_edge_add.add_argument("--kind", required=True, choices=sorted(graph_ops.EDGE_KINDS))
    p_edge_add.add_argument("--src", required=True)
    p_edge_add.add_argument("--dst", required=True)
    add_store_args(p_edge_add)
    p_edge_add.set_defaults(func=bind(_cmd_edge_add))

    p_state = sub.add_parser("state", help="record a lifecycle transition")
    p_state.add_argument("node_id")
    p_state.add_argument("--to", required=True, choices=[s.value for s in NodeState])
    p_state.add_argument("--reason", required=True)
    add_store_args(p_state)
    p_state.set_defaults(func=bind(_cmd_state))

    p_solve = sub.add_parser(
        "solve", help="record SOLVED (evidence-gated: passing verdict + green gate)"
    )
    p_solve.add_argument("node_id")
    p_solve.add_argument("--reason", default=None)
    p_solve.add_argument(
        "--tip", default=None,
        help="work-head SHA to seed integration detection (40-char hex)",
    )
    add_store_args(p_solve)
    p_solve.set_defaults(func=bind(_cmd_solve))

    p_accept = sub.add_parser(
        "accept-and-solve",
        help="advance the legal implementation/acceptance/solve path until evidence is missing",
    )
    p_accept.add_argument("node_id")
    add_store_args(p_accept)
    p_accept.set_defaults(func=bind(_cmd_accept_and_solve))

    p_auto_solve = sub.add_parser(
        "auto-solve",
        help="solve every in-acceptance node whose evidence gate is green",
    )
    add_store_args(p_auto_solve)
    p_auto_solve.set_defaults(func=bind(_cmd_auto_solve))

    p_ingest = sub.add_parser("ingest", help="validate/apply an LLM-produced graph doc")
    p_ingest.add_argument("file", type=Path)
    mode = p_ingest.add_mutually_exclusive_group(required=True)
    mode.add_argument("--diff", action="store_true", help="validate and show diff only")
    mode.add_argument("--apply", action="store_true", help="validate and apply additions")
    add_store_args(p_ingest)
    p_ingest.set_defaults(func=bind(_cmd_ingest))

    p_pause = sub.add_parser(
        "pause", help="suspend enforcement loudly (logged, reasoned)"
    )
    p_pause.add_argument("--reason", required=True)
    add_store_args(p_pause)
    p_pause.set_defaults(func=bind(_cmd_pause))

    p_resume = sub.add_parser("resume", help="lift an enforcement pause")
    add_store_args(p_resume)
    p_resume.set_defaults(func=bind(_cmd_resume))

    p_findings = sub.add_parser("findings", help="surface store integrity findings")
    add_store_args(p_findings)
    p_findings.set_defaults(func=bind(_cmd_findings))

    p_show = sub.add_parser("show", help="project one node's events")
    p_show.add_argument("node_id")
    p_show.add_argument("--json", action="store_true")
    add_store_args(p_show)
    p_show.set_defaults(func=bind(_cmd_show))
