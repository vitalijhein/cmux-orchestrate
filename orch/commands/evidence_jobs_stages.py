"""Evidence, job-service, template, and stage-gate commands."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from orch.commands.common import ResolveStore, add_store_args
from orch.evidence import (
    OVERRIDE_CLASSES,
    merge_record,
    record_adjudication,
    record_verdict,
)
from orch.jobs import JobServiceClient, poll_job, submit_job
from orch.lanes_registry import LanesConfigError, load_cfg
from orch.lanes_contract import LanesContractError, require_approvable_control_lane
from orch.operator_actions import (
    approve_operator_request,
    cancel_operator_request,
    list_operator_requests,
    request_operator_action,
)
from orch.render import render_prompt
from orch.schema import OrchError
from orch.stages import DEFAULT_TEMPLATES, assign_template, gate_record, stage_complete

JobClientFactory = Callable[[argparse.Namespace], JobServiceClient]


def _cmd_template_assign(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    overrides = None
    if args.overrides is not None:
        try:
            overrides = json.loads(args.overrides)
        except json.JSONDecodeError as exc:
            raise OrchError(f"--overrides is not valid JSON: {exc}") from exc
    assign_template(store, args.node_id, args.template, overrides=overrides)
    print(f"assigned template {args.template} to {args.node_id}")
    return 0


def _cmd_template_render(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    extra = args.context or ""
    if args.context_file is not None:
        extra = args.context_file.read_text(encoding="utf-8")
    rendered = render_prompt(
        store,
        node=args.node_id,
        stage=args.stage,
        extra_context=extra,
        cwd=Path.cwd(),
    )
    if args.json:
        print(json.dumps(asdict(rendered), indent=2, sort_keys=True))
        return 0
    print(rendered.text)
    print(f"template_version={rendered.template_version}", file=sys.stderr)
    return 0


def _cmd_verdict(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    reviewer_lease = args.reviewer_lease or os.environ.get("ORCH_LEASE_ID")
    record_verdict(
        store,
        args.node_id,
        stage=args.stage,
        verdict=args.verdict,
        reason=args.reason,
        reviewer_lease_id=reviewer_lease,
        implementation_lease_id=args.implementation_lease,
        subject_revision=args.subject_revision,
        report_locator=args.report,
        report_sha256=args.report_sha256,
    )
    print(f"verified verdict {args.verdict!r} recorded for {args.node_id}/{args.stage}")
    return 0


def _cmd_adjudicate(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    record_adjudication(
        store,
        args.node_id,
        subject=args.subject,
        verdict=args.verdict,
        reason=args.reason,
    )
    print(f"adjudication recorded for {args.node_id}: {args.subject} -> {args.verdict}")
    return 0


def _cmd_merge_record(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    event = merge_record(
        store, args.node_id, tip=args.tip, base=args.base, repo=args.repo
    )
    print(
        f"verified merge recorded for {args.node_id}:"
        f" {event.data['tip_sha']} ({event.data['commits_ahead']} commits over {args.base})"
    )
    return 0


def _cmd_override(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    store = resolve_store(args)
    lanes_path = args.lanes_config
    if lanes_path is None and os.environ.get("CMUX_LANES"):
        lanes_path = Path(os.environ["CMUX_LANES"])
    if lanes_path is None:
        for root in (Path.cwd(), *Path.cwd().parents):
            candidate = root / ".orchestration" / "lanes.json"
            if candidate.is_file():
                lanes_path = candidate
                break
    if lanes_path is not None:
        try:
            cfg = load_cfg(str(lanes_path))
        except LanesConfigError as exc:
            raise OrchError(str(exc)) from exc
        approvable = []
        for lane in cfg.get("lanes", {}):
            try:
                require_approvable_control_lane(cfg, lane, source=str(lanes_path))
            except LanesContractError:
                continue
            approvable.append(lane)
        if not approvable:
            raise OrchError(
                f"override request would be unreachable: {lanes_path} has no"
                " registered control lane with session identity"
            )
    else:
        print(
            "warning: no lane registry was found; approval requires a registered"
            " control lane and a real TTY",
            file=sys.stderr,
        )
    request = request_operator_action(
        store,
        node=args.node_id,
        action="override",
        payload={"stage": args.stage, "class": getattr(args, "class")},
        reason=args.reason,
    )
    print(
        f"override request pending for {args.node_id}/{args.stage};"
        f" no waiver was applied\nnonce: {request.data['nonce']}\n"
        "approval requires a registered control lane and a real TTY"
    )
    return 0


def _cmd_operator_approve(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    if not sys.stdin.isatty():
        raise OrchError("operator approval requires a real TTY")
    try:
        cfg = load_cfg(str(args.lanes_config))
    except LanesConfigError as exc:
        raise OrchError(str(exc)) from exc
    try:
        entry = require_approvable_control_lane(
            cfg, args.lane, source=str(args.lanes_config)
        )
    except LanesContractError as exc:
        raise OrchError(str(exc)) from exc
    confirmation = input(f"Type APPROVE {args.nonce} to apply this action: ")
    approval = approve_operator_request(
        resolve_store(args),
        nonce=args.nonce,
        control_lane=args.lane,
        control_entry=entry,
        control_session_id=args.session,
        confirmation=confirmation,
        interactive=True,
    )
    print(f"operator request {args.nonce} approved by {approval.author}")
    return 0


def _cmd_operator_cancel(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    cancellation = cancel_operator_request(
        resolve_store(args), nonce=args.nonce, reason=args.reason
    )
    print(
        f"operator request {args.nonce} cancelled"
        f" (event ordinal {cancellation.ordinal})"
    )
    return 0


def _cmd_operator_list(args: argparse.Namespace, resolve_store: ResolveStore) -> int:
    rows = list_operator_requests(resolve_store(args), status=args.status)
    if args.json:
        print(json.dumps(rows, indent=2, sort_keys=True))
        return 0
    for row in rows:
        print(f"{row['nonce']}\t{row['status']}\t{row['action']}\t{row['node']}")
    return 0


def _cmd_job_submit(
    args: argparse.Namespace,
    resolve_store: ResolveStore,
    job_client: JobClientFactory,
) -> int:
    store = resolve_store(args)
    try:
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OrchError(f"cannot read job spec {args.spec}: {exc}") from exc
    job_id = submit_job(
        store,
        args.node_id,
        stage=args.stage,
        spec=spec,
        tree_sha=args.tree_sha,
        purpose=args.purpose,
        client=job_client(args),
    )
    print(f"submitted job {job_id} for {args.node_id}/{args.stage}")
    return 0


def _cmd_job_poll(
    args: argparse.Namespace,
    resolve_store: ResolveStore,
    job_client: JobClientFactory,
) -> int:
    store = resolve_store(args)
    event = poll_job(store, args.node_id, stage=args.stage, client=job_client(args))
    if event is None:
        print(
            "no terminal record written (non-terminal, already recorded, or"
            " could-not-evaluate; see events)"
        )
    else:
        print(f"job_finished recorded: state={event.data['state']}")
    return 0


def _cmd_gate(
    args: argparse.Namespace,
    resolve_store: ResolveStore,
    job_client: JobClientFactory,
) -> int:
    store = resolve_store(args)
    event = gate_record(store, args.node_id, args.stage, reader=job_client(args))
    print(f"gate_result recorded: {event.data['outcome']} -- {event.data['reason']}")
    return 0


def _cmd_stage_complete(
    args: argparse.Namespace,
    resolve_store: ResolveStore,
    job_client: JobClientFactory,
) -> int:
    store = resolve_store(args)
    event = stage_complete(
        store, args.node_id, args.stage_name, reader=job_client(args)
    )
    if event is None:
        print(
            f"stage {args.stage_name} of {args.node_id} already complete (idempotent)"
        )
    else:
        print(
            f"stage {args.stage_name} of {args.node_id} complete:"
            f" {event.data['evidence_status']}"
        )
    return 0


def register(
    sub: argparse._SubParsersAction,
    resolve_store: ResolveStore,
    job_client: JobClientFactory,
) -> None:
    def bind(handler):
        def bound(args):
            return handler(args, resolve_store)

        return bound

    def bind_job(handler):
        def bound(args):
            return handler(args, resolve_store, job_client)

        return bound

    p_template = sub.add_parser("template", help="template verbs")
    template_sub = p_template.add_subparsers(dest="template_command", required=True)
    p_assign = template_sub.add_parser("assign", help="assign a stage template")
    p_assign.add_argument("node_id")
    p_assign.add_argument("template", choices=sorted(DEFAULT_TEMPLATES))
    p_assign.add_argument("--overrides", help="per-stage predicate overrides (JSON)")
    add_store_args(p_assign)
    p_assign.set_defaults(func=bind(_cmd_template_assign))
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
    add_store_args(p_render)
    p_render.set_defaults(func=bind(_cmd_template_render))

    p_verdict = sub.add_parser("verdict", help="record a verified review verdict")
    p_verdict.add_argument("node_id")
    p_verdict.add_argument("--stage", required=True)
    p_verdict.add_argument("--verdict", required=True)
    p_verdict.add_argument("--reason", required=True)
    p_verdict.add_argument("--reviewer-lease")
    p_verdict.add_argument("--implementation-lease")
    p_verdict.add_argument("--subject-revision")
    p_verdict.add_argument(
        "--report", help="store-relative sealed variant-analysis report locator"
    )
    p_verdict.add_argument("--report-sha256")
    add_store_args(p_verdict)
    p_verdict.set_defaults(func=bind(_cmd_verdict))

    p_adj = sub.add_parser("adjudicate", help="record a verified adjudication")
    p_adj.add_argument("node_id")
    p_adj.add_argument("--subject", required=True)
    p_adj.add_argument("--verdict", required=True)
    p_adj.add_argument("--reason", required=True)
    add_store_args(p_adj)
    p_adj.set_defaults(func=bind(_cmd_adjudicate))

    p_merge = sub.add_parser(
        "merge-record", help="record a verified merge (SHA + ancestry checked)"
    )
    p_merge.add_argument("node_id")
    p_merge.add_argument("--tip", required=True, help="40-char commit SHA")
    p_merge.add_argument("--base", required=True, help="base ref for ancestry check")
    p_merge.add_argument("--repo", type=Path, help="repo to run git in (default: cwd)")
    add_store_args(p_merge)
    p_merge.set_defaults(func=bind(_cmd_merge_record))

    p_override = sub.add_parser(
        "override", help="request a loud, reasoned override (approval is separate)"
    )
    p_override.add_argument("node_id")
    p_override.add_argument("--stage", required=True)
    p_override.add_argument(
        "--class", required=True, choices=sorted(OVERRIDE_CLASSES), dest="class"
    )
    p_override.add_argument("--reason", required=True)
    p_override.add_argument(
        "--lanes-config",
        type=Path,
        help="v2 lane registry; defaults to CMUX_LANES or nearest project registry",
    )
    add_store_args(p_override)
    p_override.set_defaults(func=bind(_cmd_override))

    p_operator = sub.add_parser("operator", help="manage operator requests")
    operator_sub = p_operator.add_subparsers(dest="operator_command", required=True)
    p_operator_approve = operator_sub.add_parser(
        "approve", help="interactively approve and apply one exact request"
    )
    p_operator_approve.add_argument("nonce")
    p_operator_approve.add_argument("--lane", required=True)
    p_operator_approve.add_argument("--session", required=True)
    p_operator_approve.add_argument(
        "--lanes-config", type=Path, required=True, help="v2 lane registry"
    )
    add_store_args(p_operator_approve)
    p_operator_approve.set_defaults(func=bind(_cmd_operator_approve))
    p_operator_cancel = operator_sub.add_parser(
        "cancel", help="terminally cancel one pending request"
    )
    p_operator_cancel.add_argument("nonce")
    p_operator_cancel.add_argument("--reason", required=True)
    add_store_args(p_operator_cancel)
    p_operator_cancel.set_defaults(func=bind(_cmd_operator_cancel))
    p_operator_list = operator_sub.add_parser(
        "list", help="list requests with projected lifecycle status"
    )
    p_operator_list.add_argument(
        "--status", choices=("pending", "approved", "cancelled")
    )
    p_operator_list.add_argument("--json", action="store_true")
    add_store_args(p_operator_list)
    p_operator_list.set_defaults(func=bind(_cmd_operator_list))

    p_stage = sub.add_parser("stage", help="stage verbs")
    stage_sub = p_stage.add_subparsers(dest="stage_command", required=True)
    p_stage_complete = stage_sub.add_parser(
        "complete", help="complete a stage iff evidence allows"
    )
    p_stage_complete.add_argument("node_id")
    p_stage_complete.add_argument("stage_name")
    p_stage_complete.add_argument(
        "--api",
        default=None,
        help="job service base URL (default: ORCH_JOB_API env, else project"
        " .orchestration/config.json job_api, else the shipped endpoint)",
    )
    add_store_args(p_stage_complete)
    p_stage_complete.set_defaults(func=bind_job(_cmd_stage_complete))

    p_job = sub.add_parser("job", help="job service verbs (submit/poll)")
    job_sub = p_job.add_subparsers(dest="job_command", required=True)
    p_job_submit = job_sub.add_parser(
        "submit", help="submit a job, capture the binding"
    )
    p_job_submit.add_argument("node_id")
    p_job_submit.add_argument("--stage", required=True)
    p_job_submit.add_argument(
        "--spec", type=Path, required=True, help="job spec JSON file"
    )
    p_job_submit.add_argument(
        "--tree-sha", required=True, help="40-char committed tree SHA"
    )
    p_job_submit.add_argument("--purpose", required=True)
    p_job_submit.add_argument("--api", default=None)
    add_store_args(p_job_submit)
    p_job_submit.set_defaults(func=bind_job(_cmd_job_submit))

    p_job_poll = job_sub.add_parser("poll", help="poll the bound job once")
    p_job_poll.add_argument("node_id")
    p_job_poll.add_argument("--stage", required=True)
    p_job_poll.add_argument("--api", default=None)
    add_store_args(p_job_poll)
    p_job_poll.set_defaults(func=bind_job(_cmd_job_poll))

    p_gate = sub.add_parser(
        "gate", help="evaluate a stage predicate now; record verified gate_result"
    )
    p_gate.add_argument("node_id")
    p_gate.add_argument("stage")
    p_gate.add_argument("--api", default=None)
    add_store_args(p_gate)
    p_gate.set_defaults(func=bind_job(_cmd_gate))
