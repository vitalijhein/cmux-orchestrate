"""OrchWatchApp: the Textual app behind ``orch watch``.

Read-only and self-refreshing. A ``set_interval`` fires a threaded
worker that reads the store off the UI thread, but only rebuilds when
the store fingerprint (max mtime + file count) has moved, so a quiet
store costs nothing. The reactive ``snapshot`` drives a repaint that
preserves the operator's selection and tree expansion (U4/U5).

U3 mounts the regions and wires the poll loop with a plain-text
placeholder render; U4/U5/U6 replace the region contents with the
dependency Tree, the node-detail panel, and the frontier header.
"""

from __future__ import annotations

from textual import work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.reactive import reactive
from textual.widgets import Footer, Static, Tree

from orch.snapshot import Snapshot, build_snapshot, store_fingerprint
from orch.store import Store
from orch.viewer.tree import collect_expanded, populate_tree


class OrchWatchApp(App):
    CSS = """
    #summary { height: auto; padding: 0 1; background: $panel; }
    #graph-pane { width: 2fr; border-right: solid $primary; }
    #detail-pane { width: 1fr; }
    """
    BINDINGS = [
        ("q", "quit", "quit"),
        ("r", "reload", "reload"),
        ("t", "toggle_view", "exec/tree"),
        ("c", "copy_node", "copy id"),
        ("C", "copy_line", "copy line"),
    ]

    snapshot: reactive[Snapshot | None] = reactive(None)

    def __init__(self, store: Store, *, interval: float = 1.0) -> None:
        super().__init__()
        self._store = store
        self._interval = interval
        self._fingerprint: tuple[int, int] | None = None
        self._error: str | None = None
        self.skipped_polls = 0
        self.selected_node_id: str | None = None
        self.view_mode = "execution"  # default: the real run chain
        self._last_mode: str | None = None

    def compose(self) -> ComposeResult:
        yield Static("loading...", id="summary")
        with Horizontal(id="body"):
            yield Vertical(Tree("graph", id="graph"), id="graph-pane")
            yield Vertical(Static(id="detail"), id="detail-pane")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#graph", Tree).show_root = False
        self.load_now()  # first frame, synchronous
        self.set_interval(self._interval, self._poll)

    # ---- polling -----------------------------------------------------------

    def _poll(self) -> None:
        self._reload_worker()

    @work(exclusive=True, thread=True)
    def _reload_worker(self) -> None:
        """Off-thread store read; posts the result back to the UI thread."""
        fp = store_fingerprint(self._store)
        if fp == self._fingerprint and self.snapshot is not None:
            self.skipped_polls += 1
            return
        try:
            snap = build_snapshot(self._store)
        except Exception as exc:  # noqa: BLE001 - a bad store must not crash the pane
            self.call_from_thread(self._apply_error, str(exc))
            return
        self.call_from_thread(self._apply_snapshot, fp, snap)

    def load_now(self) -> None:
        """Synchronous load: first frame, ``action_reload``, and tests."""
        fp = store_fingerprint(self._store)
        if fp == self._fingerprint and self.snapshot is not None:
            self.skipped_polls += 1
            return
        try:
            snap = build_snapshot(self._store)
        except Exception as exc:  # noqa: BLE001
            self._apply_error(str(exc))
            return
        self._apply_snapshot(fp, snap)

    def _apply_snapshot(self, fp: tuple[int, int], snap: Snapshot) -> None:
        self._fingerprint = fp
        self._error = None
        self.snapshot = snap  # triggers watch_snapshot

    def _apply_error(self, message: str) -> None:
        self._error = message
        self._render_regions()

    def action_reload(self) -> None:
        self._fingerprint = None  # force a rebuild on demand
        self.load_now()

    def action_toggle_view(self) -> None:
        self.view_mode = (
            "containment" if self.view_mode == "execution" else "execution"
        )
        self._render_regions()

    def action_copy_node(self) -> None:
        if self.selected_node_id is None:
            return
        self.copy_to_clipboard(self.selected_node_id)
        self.notify(f"copied id: {self.selected_node_id}")

    def action_copy_line(self) -> None:
        from orch.snapshot import node_view

        if self.snapshot is None or self.selected_node_id is None:
            return
        view = node_view(self.snapshot, self.selected_node_id)
        if view is None:
            return
        line = f"{view.state}  {view.id}  {view.title or ''}".rstrip()
        self.copy_to_clipboard(line)
        self.notify("copied line")

    # ---- rendering ---------------------------------------------------------

    def watch_snapshot(self, snapshot: Snapshot | None) -> None:
        self._render_regions()

    def on_tree_node_highlighted(self, event: Tree.NodeHighlighted) -> None:
        if event.node.data is None:
            return  # the hidden root carries no node id; never clobber selection
        self.selected_node_id = event.node.data
        self._render_detail()

    def _render_regions(self) -> None:
        from orch.viewer.header import render_header

        summary = self.query_one("#summary", Static)
        tree = self.query_one("#graph", Tree)
        if self._error is not None:
            summary.update(f"[b red]store read failed:[/] {self._error}")
            return
        if self.snapshot is None:
            summary.update("loading...")
            return
        summary.update(render_header(self.snapshot, self.view_mode))
        if self._last_mode != self.view_mode:
            expanded = None  # structure changed; apply the mode's default expansion
            self._last_mode = self.view_mode
        else:
            expanded = collect_expanded(tree) or None
        populate_tree(
            tree,
            self.snapshot,
            mode=self.view_mode,
            expanded=expanded,
            selected=self.selected_node_id,
        )
        if self.selected_node_id is None and tree.root.children:
            self.selected_node_id = tree.root.children[0].data  # default focus
        self._render_detail()

    def _render_detail(self) -> None:
        from orch.snapshot import node_view
        from orch.viewer.detail import render_detail

        detail = self.query_one("#detail", Static)
        if self.snapshot is None or self.selected_node_id is None:
            detail.update("select a node")
            return
        view = node_view(self.snapshot, self.selected_node_id)
        if view is None:
            detail.update(f"node {self.selected_node_id} no longer present")
            return
        detail.update(render_detail(view))
