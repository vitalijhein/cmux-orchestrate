"""Dispatch-stage prompt rendering (self-steering U5).

Each dispatch stage has one versioned prompt file in ``prompts/``: a
hardcoded invocation-plus-standing-instructions part and exactly one
``{{context}}`` slot. Render fills the slot from the store plus the
orchestrator's task-specific prose; the file's sha256 is the template
version recorded on the dispatch capture.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from orch.routing import DISPATCH_STAGES
from orch.producers import has_trusted_producer
from orch.schema import OrchError
from orch.stages import _latest_assignment
from orch.store import Store
from orch.store_resolve import resolve_project_dir

_PACKAGE_DIR = Path(__file__).resolve().parent
_SOURCE_PROMPTS_DIR = _PACKAGE_DIR.parent / "prompts"
PROMPTS_DIR = (
    _SOURCE_PROMPTS_DIR
    if _SOURCE_PROMPTS_DIR.is_dir()
    else _PACKAGE_DIR / "_runtime" / "prompts"
)

_SLOT = "{{context}}"


class RenderError(OrchError):
    pass


@dataclass(frozen=True)
class RenderedPrompt:
    node: str
    stage: str
    template_version: str
    text: str


def _resolve_prompts_dir(
    stage: str, prompts_dir: Path | None, cwd: Path | None
) -> Path:
    """The directory to load ``<stage>.md`` from. Precedence, highest first:

      1. explicit ``prompts_dir``  -- tests / callers that name a dir directly
      2. project override          -- ``.orchestration/prompts`` up-tree from
                                      ``cwd`` IF it carries this stage's file
      3. plugin default            -- the shipped ``prompts/``

    Per-stage granularity (R3): a project prompts dir that overrides some OTHER
    stage but not this one falls to the plugin default for this stage. A present
    project ``<stage>.md`` is used and validated (a torn one fails closed in
    ``_load_prompt``), never silently masked by the plugin default."""
    if prompts_dir is not None:
        return prompts_dir
    if cwd is not None:
        project = resolve_project_dir(cwd, "prompts")
        if project is not None and (project / f"{stage}.md").is_file():
            return project
    return PROMPTS_DIR


def _load_prompt(stage: str, prompts_dir: Path) -> tuple[str, str]:
    """(content, sha256) of the stage's prompt file, slot-validated."""
    path = prompts_dir / f"{stage}.md"
    if not path.is_file():
        raise RenderError(
            f"no prompt template for dispatch stage {stage!r} at {path};"
            " rendering refuses rather than improvising a prompt"
        )
    try:
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        # A project-supplied .orchestration/prompts/<stage>.md is user-editable:
        # invalid UTF-8 raises UnicodeDecodeError (a ValueError, NOT an OSError),
        # which would escape the CLI's top-level (OrchError, OSError,
        # JSONDecodeError) catch. Fail closed as a typed RenderError instead.
        raise RenderError(
            f"prompt template {path} could not be read: {exc}"
        ) from exc
    if content.count(_SLOT) != 1:
        raise RenderError(
            f"prompt template {path} must contain exactly one {_SLOT} slot,"
            f" found {content.count(_SLOT)}"
        )
    return content, hashlib.sha256(content.encode("utf-8")).hexdigest()


def _store_context(store: Store, node: str) -> str:
    graph = store._read_graph()
    entry = graph["nodes"].get(node)
    if entry is None:
        raise RenderError(f"node {node!r} is not registered in this store")
    events = store.project_node(node).events
    assignment = _latest_assignment(events)
    template = assignment["template"] if assignment else "unassigned"
    slice_nodes: tuple[str, ...] = ()
    for event in events:
        if event.type == "dispatch_attempted" and has_trusted_producer(event):
            data = event.data or {}
            slice_nodes = tuple(data.get("slice") or ())
    lines = [f"Node: {node}"]
    title = entry.get("title")
    if title:
        lines.append(f"Title: {title}")
    lines.append(f"Class template: {template}")
    if slice_nodes:
        lines.append(f"Slice: {', '.join(slice_nodes)}")
    # Literal store path so the claim contract never depends on a shell env
    # var that may be unset in the lane (an empty --store fabricates a bad
    # default; RULE 1). The lane token still comes from $ORCH_LANE, which
    # the lane genuinely owns.
    lines.append(f"Store: {store.root}")
    return "\n".join(lines)


def render_prompt(
    store: Store,
    *,
    node: str,
    stage: str,
    extra_context: str = "",
    prompts_dir: Path | None = None,
    cwd: Path | None = None,
) -> RenderedPrompt:
    if stage not in DISPATCH_STAGES:
        raise RenderError(
            f"{stage!r} is not a dispatch stage; known: {list(DISPATCH_STAGES)}"
        )
    content, version = _load_prompt(stage, _resolve_prompts_dir(stage, prompts_dir, cwd))
    context = _store_context(store, node)
    if extra_context.strip():
        context = f"{context}\n\n{extra_context.strip()}"
    return RenderedPrompt(
        node=node,
        stage=stage,
        template_version=version,
        text=content.replace(_SLOT, context),
    )
