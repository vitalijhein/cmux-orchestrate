"""Two tree views over the DAG, both rendered as a Textual Tree.

- **execution** (default): the hard-blocker DAG as the real run order.
  Roots are startable heads (no open blocker); children are what each
  node unblocks (``u01 -> u02 -> u03``). A node blocked by more than its
  tree-parent is rooted under the first blocker and annotated with the
  others; a node reachable more than once (diamond) appears once in full
  and elsewhere as a ``(shown above)`` stub, so no edge is hidden.
- **containment**: the ``spawned-from`` lineage (program -> plan -> unit),
  the organizational hierarchy, with blockers shown as annotations.

Soft-ordering edges structure neither view (they are sequence hints, not
dependencies). ``execution_forest`` / ``containment_forest`` are pure
functions of the snapshot; the widget only renders their output.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from textual.widgets import Tree
from textual.widgets.tree import TreeNode

from orch.snapshot import Snapshot

_DIGITS = re.compile(r"(\d+)")


def _natural_key(node_id: str) -> list[tuple[int, object]]:
    """Sort ids so u1 < u2 < u10 (numeric runs compare as numbers).

    Each token is tagged (0, text) or (1, number) so a text run and a
    number run never compare directly (no int-vs-str TypeError on mixed
    ids like 'plan001-u2' vs 'cu8-cow4').
    """
    key: list[tuple[int, object]] = []
    for index, token in enumerate(_DIGITS.split(node_id)):
        if index % 2 == 1:
            key.append((1, int(token)))
        elif token:
            key.append((0, token))
    return key

_RETIRED = frozenset(
    {"solved", "superseded", "abandoned", "cancelled", "transferred"}
)

_STATE_STYLE = {
    "dispatchable": "green",
    "in-stage": "yellow",
    "in-acceptance": "cyan",
    "blocked": "red",
    "held": "magenta",
    "draft": "dim",
    "backlog": "dim",
    "solved": "green dim",
    "superseded": "dim",
    "abandoned": "dim",
    "cancelled": "dim",
    "transferred": "dim",
    "unknown/incomplete": "bright_magenta",
}


@dataclass(frozen=True)
class ForestNode:
    id: str
    state: str
    title: str | None
    annotation: str  # precomputed markup suffix (blocker info / ref stub)
    children: tuple["ForestNode", ...]


def _blocker_annotation(
    blockers: tuple[str, ...],
    state: str,
    prefix: str,
    dead: tuple[str, ...] = (),
) -> str:
    """Inline blocker note; empty on a retired node or with no blockers.

    Live blockers render red; dead blockers (terminal, never solve) render
    in a loud high-contrast style so a dead-ended successor is unmissable.
    """
    if not blockers or state in _RETIRED:
        return ""
    dead_set = set(dead)
    live = [b for b in blockers if b not in dead_set]
    dead_b = [b for b in blockers if b in dead_set]
    parts: list[str] = []
    if live:
        shown = ", ".join(live[:3])
        more = "" if len(live) <= 3 else f" +{len(live) - 3}"
        parts.append(f"[red]<- {prefix} {shown}{more}[/]")
    if dead_b:
        parts.append(f"[b white on red]<- DEAD {', '.join(dead_b[:3])}[/]")
    return "  " + "  ".join(parts) if parts else ""


def execution_forest(snapshot: Snapshot) -> tuple[ForestNode, ...]:
    """Hard-blocker DAG as run order: node -> what it unblocks."""
    views = {n.id: n for n in snapshot.nodes}
    succ: dict[str, list[str]] = defaultdict(list)
    indeg: dict[str, int] = {n.id: 0 for n in snapshot.nodes}
    for edge in snapshot.edges:
        if edge.kind == "hard-blocker":
            succ[edge.src].append(edge.dst)
            indeg[edge.dst] += 1
    roots = sorted((nid for nid, deg in indeg.items() if deg == 0), key=_natural_key)
    if not roots and views:  # every node blocked (cycle refused upstream); guard
        roots = sorted(views, key=_natural_key)
    visited: set[str] = set()

    def build(nid: str, parent: str | None) -> ForestNode:
        view = views[nid]
        if nid in visited:
            return ForestNode(
                id=nid, state=view.state, title=view.title,
                annotation="  [dim](shown above)[/]", children=(),
            )
        visited.add(nid)
        others = tuple(b for b in view.open_blocked_by if b != parent)
        annotation = _blocker_annotation(
            others, view.state, "also blocked by", dead=view.dead_blocked_by
        )
        children = tuple(
            build(c, nid) for c in sorted(succ.get(nid, []), key=_natural_key)
        )
        return ForestNode(
            id=nid, state=view.state, title=view.title,
            annotation=annotation, children=children,
        )

    return tuple(build(root, None) for root in roots)


def containment_forest(snapshot: Snapshot) -> tuple[ForestNode, ...]:
    """The spawned-from hierarchy: roots have no parent, children are spawned."""
    views = {n.id: n for n in snapshot.nodes}
    children: dict[str, list[str]] = defaultdict(list)
    has_parent: set[str] = set()
    for node in snapshot.nodes:
        parent = node.spawned_from
        if parent and parent in views:
            children[parent].append(node.id)
            has_parent.add(node.id)
    roots = sorted(
        (nid for nid in views if nid not in has_parent), key=_natural_key
    )

    def build(nid: str) -> ForestNode:
        view = views[nid]
        annotation = _blocker_annotation(
            view.open_blocked_by, view.state, "blocked by", dead=view.dead_blocked_by
        )
        kids = tuple(
            build(c) for c in sorted(children.get(nid, []), key=_natural_key)
        )
        return ForestNode(
            id=nid, state=view.state, title=view.title,
            annotation=annotation, children=kids,
        )

    return tuple(build(root) for root in roots)


def render_label(fnode: ForestNode) -> str:
    style = _STATE_STYLE.get(fnode.state, "white")
    badge = f"[{style}]{fnode.state}[/]"
    title = f"  {fnode.title}" if fnode.title else ""
    return f"{badge} {fnode.id}{title}{fnode.annotation}"


def collect_expanded(tree: Tree) -> set[str]:
    """Ids of currently-expanded tree nodes (to restore across a rebuild)."""
    expanded: set[str] = set()

    def walk(tnode: TreeNode) -> None:
        for child in tnode.children:
            if child.is_expanded and child.data is not None:
                expanded.add(child.data)
            walk(child)

    walk(tree.root)
    return expanded


def populate_tree(
    tree: Tree,
    snapshot: Snapshot,
    *,
    mode: str = "execution",
    expanded: set[str] | None = None,
    selected: str | None = None,
) -> None:
    """(Re)build the tree in ``mode``, preserving expansion and selection.

    When ``expanded`` is None: execution mode opens everything (the whole
    run chain, solved history dimmed), containment mode opens non-retired
    nodes and folds solved/retired subtrees.
    """
    forest = (
        execution_forest(snapshot)
        if mode == "execution"
        else containment_forest(snapshot)
    )
    tree.clear()
    to_select: list[TreeNode] = []

    def default_open(fnode: ForestNode) -> bool:
        return True if mode == "execution" else fnode.state not in _RETIRED

    def add(parent: TreeNode, fnode: ForestNode) -> None:
        label = render_label(fnode)
        if fnode.children:
            tnode = parent.add(label, data=fnode.id)
            open_it = (
                fnode.id in expanded if expanded is not None else default_open(fnode)
            )
            tnode.expand() if open_it else tnode.collapse()
        else:
            tnode = parent.add_leaf(label, data=fnode.id)
        if selected is not None and fnode.id == selected:
            to_select.append(tnode)
        for child in fnode.children:
            add(tnode, child)

    for root in forest:
        add(tree.root, root)
    if to_select:
        tree.move_cursor(to_select[0])


def build_tree(snapshot: Snapshot, *, mode: str = "execution") -> Tree:
    tree = Tree("graph")
    tree.show_root = False
    populate_tree(tree, snapshot, mode=mode)
    return tree
