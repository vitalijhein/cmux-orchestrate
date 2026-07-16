"""Containment tree: the DAG rendered as the human-readable hierarchy.

The tree structure is the ``spawned-from`` lineage -- program -> plan ->
unit -- which is a true tree (each node has one parent), shallow, and
matches how the work is actually organized. Real dependencies
(hard-blocker edges) are NOT rendered as nesting (that produced a deep,
misleading staircase and implied dependencies that did not exist);
instead each node's label carries an inline ``blocked by ...`` annotation
and the node-detail panel shows the full blocks / blocked-by adjacency.
``containment_forest`` is a pure function of the snapshot, unit-testable
without a running app; the widget only renders its output.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from textual.widgets import Tree
from textual.widgets.tree import TreeNode

from orch.snapshot import Snapshot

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
    children: tuple["ForestNode", ...]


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
    roots = sorted(nid for nid in views if nid not in has_parent)

    def build(nid: str) -> ForestNode:
        view = views[nid]
        kids = tuple(build(c) for c in sorted(children.get(nid, [])))
        return ForestNode(
            id=nid,
            state=view.state,
            title=view.title,
            blocked_by=view.blocked_by,
            children=kids,
        )

    return tuple(build(root) for root in roots)


def render_label(fnode: ForestNode) -> str:
    style = _STATE_STYLE.get(fnode.state, "white")
    badge = f"[{style}]{fnode.state}[/]"
    title = f"  {fnode.title}" if fnode.title else ""
    # Real dependency, shown inline: only open blockers on a live node matter.
    dep = ""
    if fnode.blocked_by and fnode.state not in _RETIRED:
        shown = ", ".join(fnode.blocked_by[:3])
        more = "" if len(fnode.blocked_by) <= 3 else f" +{len(fnode.blocked_by) - 3}"
        dep = f"  [red]<- blocked by {shown}{more}[/]"
    return f"{badge} {fnode.id}{title}{dep}"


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
    active work is visible and merged/retired subtrees stay folded.
    """
    tree.clear()
    forest = containment_forest(snapshot)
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
