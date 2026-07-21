"""orch watch: a read-only, live-refreshing TUI of the DAG.

``plain`` carries the no-dependency text render (``orch watch --once``);
``app`` carries the Textual app and imports ``textual`` lazily so the
core CLI never depends on it.
"""
