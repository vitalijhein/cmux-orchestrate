"""Static task-class routing (self-steering U4).

``(class template, dispatch stage)`` resolves to one fully written coding-agent
invocation via ``routing.json`` at the repo root -- a versioned config lookup,
never a classifier: the stage already names the class deterministically. Every
miss refuses (RULE 1): an unmapped combination must never fall back to a
fabricated default model or machine-local shell alias.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
import shlex

from orch.config_contract import RoutingContractError, parse_routing_document
from orch.schema import OrchError
from orch.stages import DEFAULT_TEMPLATES, TemplateError, _latest_assignment
from orch.store import Store
from orch.store_resolve import resolve_project_file

# Dispatch stages are what a lane is SENT to do; class templates keep
# their own evidence stages (impl/review/gate/merge/...). See the plan's
# Stage Vocabularies section for the mapping.
DISPATCH_STAGES = ("plan", "impl", "review", "compound")

_CODING_AGENT_EXECUTABLES = frozenset({"claude", "codex"})
_SHELL_CONTROL_CHARACTERS = frozenset("&();<>|")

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
    agent_invocation: str
    model: str
    effort: str


def _option_values(argv: list[str], name: str) -> list[str]:
    values: list[str] = []
    for index, token in enumerate(argv):
        if token == name:
            if index + 1 < len(argv):
                values.append(argv[index + 1])
            continue
        prefix = f"{name}="
        if token.startswith(prefix):
            values.append(token[len(prefix) :])
    return values


def _codex_config_values(argv: list[str], name: str) -> list[str]:
    values: list[str] = []
    for index, token in enumerate(argv):
        raw: str | None = None
        if token in {"-c", "--config"}:
            raw = argv[index + 1] if index + 1 < len(argv) else None
        elif token.startswith("--config="):
            raw = token.removeprefix("--config=")
        if raw is None or "=" not in raw:
            continue
        key, value = raw.split("=", 1)
        if key.strip() == name:
            values.append(value.strip().strip('"\''))
    return values


def _only_declared_value(values: list[str], *, declared: str) -> str | None:
    if len(values) != 1:
        return None
    value = values[0]
    return value if value == declared else None


def _validate_agent_invocation(
    invocation: str, *, model: str, effort: str, key: str
) -> None:
    if "\n" in invocation or "\r" in invocation or "`" in invocation or "$(" in invocation:
        raise RoutingError(
            f"routing profile {key!r} must contain one full codex or claude"
            " invocation without shell command separators or substitutions"
        )
    try:
        lexer = shlex.shlex(invocation, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        tokens = list(lexer)
    except ValueError as exc:
        raise RoutingError(
            f"routing profile {key!r} agent_invocation is not valid shell syntax:"
            f" {exc}"
        ) from exc
    if not tokens or any(
        any(character in _SHELL_CONTROL_CHARACTERS for character in token)
        for token in tokens
    ):
        raise RoutingError(
            f"routing profile {key!r} must contain one full codex or claude"
            " invocation without shell control operators"
        )

    executable = tokens[0]
    if executable not in _CODING_AGENT_EXECUTABLES:
        raise RoutingError(
            f"routing profile {key!r} must contain one full codex or claude"
            f" invocation; unsupported executable {executable or invocation!r}"
        )

    argv = tokens
    if "--" in argv:
        raise RoutingError(
            f"routing profile {key!r} agent_invocation must not use the"
            " end-of-options marker"
        )
    model_values = _option_values(argv, "--model") + _option_values(argv, "-m")
    invoked_model = _only_declared_value(model_values, declared=model)
    if invoked_model is None:
        raise RoutingError(
            f"routing profile {key!r} declares model {model!r} but its"
            f" agent_invocation selects {model_values!r}; exactly one matching"
            " selector is required"
        )
    effort_values = (
        _codex_config_values(argv, "model_reasoning_effort")
        if executable == "codex"
        else _option_values(argv, "--effort")
    )
    invoked_effort = _only_declared_value(effort_values, declared=effort)
    if invoked_effort is None:
        raise RoutingError(
            f"routing profile {key!r} declares effort {effort!r} but its"
            f" agent_invocation selects {effort_values!r}; exactly one matching"
            " selector is required"
        )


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
        _validate_agent_invocation(
            value.agent_invocation,
            model=value.model,
            effort=value.effort,
            key=key,
        )
        routing[key] = LaunchProfile(
            agent_invocation=value.agent_invocation,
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
