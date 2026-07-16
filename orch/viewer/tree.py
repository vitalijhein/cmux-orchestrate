"""Dependency tree: the DAG rendered as an interactive Textual Tree.

The node-link edges are shown as parent -> children expansion (n1 with
children n2, n3), which is the real ordering structure. A DAG cross-edge
(a node reachable from more than one parent) is rooted under its first
parent as a full subtree and appears under the others as an annotated
reference stub, so no edge is ever hidden. ``dependency_forest`` is a
pure function of the snapshot (unit-testable without a running app); the
widget builder only renders its output.
"""

from __future__ import annotations

from dataclasses import dataclass

from textual.widgets import Tree
from textual.widgets.tree import TreeNode

from orch.snapshot import Snapshot

ORDERING_KINDS = frozenset({"hard-blocker", "soft-ordering"})
_RETIRED = frozenset(
    {"merged", "superseded", "abandoned", "cancelled", "transferred"}
)

_STATE_STYLE = {
    "dispatchable": "green",
    "in-stage": "yellow",
    "in-acceptance": "cyan",
    "blocked": "red",
    "held": "magenta",
    "draft": "dim",
    "backlog": "dim",
    "merged": "green dim",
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
    blocked_by: tuple[str, ...]
    is_ref: bool  # cross-reference stub for an extra parent edge (DAG)
    children: tuple["ForestNode", ...]


def _ordering_adjacency(
    snapshot: Snapshot,
) -> tuple[dict[str, list[str]], dict[str, int]]:
    succ: dict[str, list[str]] = {}
    indeg: dict[str, int] = {n.id: 0 for n in snapshot.nodes}
    for edge in snapshot.edges:
        if edge.kind in ORDERING_KINDS:
            succ.setdefault(edge.src, []).append(edge.dst)
            indeg[edge.dst] = indeg.get(edge.dst, 0) + 1
    return succ, indeg


def dependency_forest(snapshot: Snapshot) -> tuple[ForestNode, ...]:
    """Roots are unblocked heads; children are ordering successors."""
    views = {n.id: n for n in snapshot.nodes}
    succ, indeg = _ordering_adjacency(snapshot)
    roots = sorted(nid for nid, deg in indeg.items() if deg == 0)
    # An ordering cycle is refused upstream, so a non-empty graph always has
    # a root; guard anyway rather than silently render nothing.
    if not roots and views:
        roots = sorted(views)
    visited: set[str] = set()

    def build(nid: str) -> ForestNode:
        view = views[nid]
        if nid in visited:
            return ForestNode(
                id=nid, state=view.state, title=view.title,
                blocked_by=view.blocked_by, is_ref=True, children=(),
            )
        visited.add(nid)
        children = tuple(build(c) for c in sorted(succ.get(nid, [])))
        return ForestNode(
            id=nid, state=view.state, title=view.title,
            blocked_by=view.blocked_by, is_ref=False, children=children,
        )

    return tuple(build(root) for root in roots)


def render_label(fnode: ForestNode) -> str:
    style = _STATE_STYLE.get(fnode.state, "white")
    badge = f"[{style}]{fnode.state}[/]"
    title = f" {fnode.title}" if fnode.title else ""
    if fnode.is_ref:
        extra = " [dim](also blocked-by; shown above)[/]"
    elif len(fnode.blocked_by) > 1:
        extra = f" [dim](blockers: {', '.join(fnode.blocked_by)})[/]"
    else:
        extra = ""
    return f"{fnode.id}{title}  {badge}{extra}"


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
    expanded: set[str] | None = None,
    selected: str | None = None,
) -> None:
    """(Re)build the tree contents, preserving expansion and selection.

    ``expanded`` is the set of ids to keep open (from ``collect_expanded``
    before the rebuild); when None, non-retired nodes open by default so
    the active frontier is visible and merged/retired subtrees stay folded.
    """
    tree.clear()
    forest = dependency_forest(snapshot)
    to_select: list[TreeNode] = []

    def add(parent: TreeNode, fnode: ForestNode) -> None:
        label = render_label(fnode)
        if fnode.children:
            tnode = parent.add(label, data=fnode.id)
            open_it = (
                fnode.id in expanded
                if expanded is not None
                else fnode.state not in _RETIRED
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


def build_tree(snapshot: Snapshot) -> Tree:
    tree = Tree("graph")
    tree.show_root = False
    populate_tree(tree, snapshot)
    return tree
