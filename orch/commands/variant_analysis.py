"""CLI state machine for exact-tree variant analysis."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from orch.variant_analysis import VariantAnalysisError, disposition, prepare, run, seal


def register(sub: argparse._SubParsersAction, resolve_store) -> None:
    parser = sub.add_parser(
        "variant-analysis",
        help="prepare, run, disposition, and seal an exact-tree sweep",
    )
    commands = parser.add_subparsers(dest="variant_analysis_command", required=True)

    def invoke(args):
        try:
            store = resolve_store(args)
            if args.variant_analysis_command == "prepare":
                payload = prepare(
                    store,
                    node=args.node,
                    lease_id=args.reviewer_lease,
                    root=args.root,
                    revision=args.subject_revision,
                    launch_id=args.launch_id,
                    registration_generation=args.registration_generation,
                    epoch=args.epoch,
                    implementation_lease_id=args.implementation_lease,
                )
            elif args.variant_analysis_command == "run":
                payload = run(store, lease_id=args.reviewer_lease)
            elif args.variant_analysis_command == "disposition":
                payload = disposition(
                    store,
                    lease_id=args.reviewer_lease,
                    finding_id=args.finding,
                    value=args.value,
                    rationale=args.rationale,
                    owner_node=args.owner_node,
                )
            else:
                payload = seal(store, lease_id=args.reviewer_lease)
        except VariantAnalysisError as exc:
            print(
                json.dumps(
                    {
                        "schema_version": 1,
                        "state": "analysis-blocked",
                        "error": str(exc),
                    },
                    sort_keys=True,
                )
            )
            return 2
        print(json.dumps(payload, sort_keys=True))
        return 0

    prepare_parser = commands.add_parser("prepare")
    prepare_parser.add_argument("--node", required=True)
    prepare_parser.add_argument("--reviewer-lease", required=True)
    prepare_parser.add_argument("--implementation-lease", required=True)
    prepare_parser.add_argument("--root", type=Path, required=True)
    prepare_parser.add_argument("--subject-revision", required=True)
    prepare_parser.add_argument("--launch-id", required=True)
    prepare_parser.add_argument("--epoch", type=int, required=True)
    prepare_parser.add_argument("--registration-generation", type=int, required=True)
    for name in ("run", "seal"):
        command = commands.add_parser(name)
        command.add_argument("--reviewer-lease", required=True)
        command.set_defaults(func=invoke)
    disposition_parser = commands.add_parser("disposition")
    disposition_parser.add_argument("--reviewer-lease", required=True)
    disposition_parser.add_argument("--finding", required=True)
    disposition_parser.add_argument(
        "--value",
        choices=(
            "affected-fixed",
            "affected-unfixed",
            "false-positive",
            "retained-owned",
        ),
        required=True,
    )
    disposition_parser.add_argument("--rationale", required=True)
    disposition_parser.add_argument(
        "--owner-node", help="required live DAG owner for retained-owned residue"
    )
    for command in (prepare_parser, disposition_parser):
        command.set_defaults(func=invoke)
    for command in commands.choices.values():
        command.add_argument("--store")
