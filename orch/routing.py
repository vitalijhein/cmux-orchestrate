"""Static task-class routing (self-steering U4).

``(class template, dispatch stage)`` resolves to a launcher profile via
``routing.json`` at the repo root -- a versioned config lookup, never a
classifier: the stage already names the class deterministically. Every
miss refuses (RULE 1): an unmapped combination must never fall back to a
fabricated default model.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from orch.config_contract import RoutingContractError, parse_routing_document
from orch.schema import OrchError
from orch.stages import DEFAULT_TEMPLATES, TemplateError, _latest_assignment
from orch.store import Store
from orch.store_resolve import resolve_project_file

# Dispatch stages are what a lane is SENT to do; class templates keep
# their own evidence stages (impl/review/gate/merge/...). See the plan's
# Stage Vocabularies section for the mapping.
DISPATCH_STAGES = ("plan", "impl", "review", "compound")

# ``lane_group`` is launcher/profile metadata consumed by cmux-fleet, not a
# reference into a project's lanes.json registry.  Keep that advisory routing
# vocabulary explicit so typos fail here while valid per-project lane layouts
# remain independent.
LAUNCH_PROFILES = frozenset({"cm", "cy", "cyk", "cyd", "claudep", "claudepk"})

_PACKAGE_DIR = Path(__file__).resolve().parent
_SOURCE_ROUTING_PATH = _PACKAGE_DIR.parent / "routing.json"
ROUTING_PATH = (
    _SOURCE_ROUTING_PATH
    if _SOURCE_ROUTING_PATH.is_file()
    else _PACKAGE_DIR / "_runtime" / "routing.json"
)


class RoutingError(OrchError):
    pass


@dataclass(frozen=True)
class LaunchProfile:
    lane_group: str
    model: str
    effort: str


def load_routing(
    path: Path | None = None, *, cwd: Path | None = None
) -> dict[str, LaunchProfile]:
    """Load the routing table. Precedence, highest first:

      1. explicit ``path``     -- tests / callers that name a file directly
      2. project override      -- nearest ``.orchestration/routing.json`` up from
                                  ``cwd`` (each program routes its own way)
      3. plugin default        -- the shipped ``routing.json``

    A project override that is present-but-malformed fails closed (a typed
    RoutingError) rather than silently masking the broken file with the plugin
    default: absence falls through, a torn file does not (RULE 1)."""
    if path is None:
        project = resolve_project_file(cwd, "routing.json") if cwd is not None else None
        path = project or ROUTING_PATH
    if not path.is_file():
        raise RoutingError(
            f"routing config {path} is missing; routing refuses without it"
            " (no default profile is ever fabricated)"
        )
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RoutingError(f"routing config {path} is not valid JSON: {exc}") from exc
    except OSError as exc:
        # A project routing.json is user-editable and can be mid-write/unreadable;
        # fail closed with a typed, path-naming error rather than leaking a bare
        # OSError to the CLI's generic handler (consistent with the other resolvers).
        raise RoutingError(f"routing config {path} could not be read: {exc}") from exc
    try:
        document = parse_routing_document(raw, source=str(path))
    except RoutingContractError as exc:
        raise RoutingError(str(exc)) from exc
    routing: dict[str, LaunchProfile] = {}
    for key, value in document.root.items():
        template, sep, stage = key.rpartition(".")
        if not sep or not template or stage not in DISPATCH_STAGES:
            raise RoutingError(
                f"routing key {key!r} is not <class-template>.<dispatch-stage>;"
                f" dispatch stages: {list(DISPATCH_STAGES)}"
            )
        if template not in DEFAULT_TEMPLATES:
            raise RoutingError(
                f"routing key {key!r} names unknown class template {template!r};"
                f" known: {sorted(DEFAULT_TEMPLATES)}"
            )
        if value.lane_group not in LAUNCH_PROFILES:
            raise RoutingError(
                f"routing profile {key!r} names unknown launcher profile"
                f" {value.lane_group!r}; known: {sorted(LAUNCH_PROFILES)}"
            )
        routing[key] = LaunchProfile(
            lane_group=value.lane_group,
            model=value.model,
            effort=value.effort,
        )
    return routing


def resolve_route(
    store: Store,
    *,
    node: str,
    stage: str,
    path: Path | None = None,
    cwd: Path | None = None,
) -> LaunchProfile:
    if stage not in DISPATCH_STAGES:
        raise RoutingError(
            f"{stage!r} is not a dispatch stage; known: {list(DISPATCH_STAGES)}"
            " (evidence stages like merge/gate are never dispatched)"
        )
    events = store.project_node(node).events
    try:
        assignment = _latest_assignment(events)
    except TemplateError as exc:
        raise RoutingError(str(exc)) from exc
    if assignment is None:
        raise RoutingError(
            f"node {node!r} has no class template assigned; run"
            " 'orch template assign' before routing"
        )
    routing = load_routing(path, cwd=cwd)
    key = f"{assignment['template']}.{stage}"
    if key not in routing:
        raise RoutingError(
            f"no routing profile for {key!r}; known keys: {sorted(routing)}"
        )
    return routing[key]
