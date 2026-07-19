"""Append-only per-node event store with fail-closed init and projection.

Layout of ``~/.claude/orchestrate/<project>/``:

    meta.json      {"schema_version", "project", "created_at"}
    graph.json     node/edge registry (atomic rewrite under the store lock)
    ordinal        per-store monotonic counter (persisted before each append)
    nodes/<id>.jsonl   one event line per append (fsync'd)
    .orch.lock     flock sentinel (auto-released on holder death)

Ordering guarantee: the counter is persisted *before* the event line is
written, so a crash can skip an ordinal but never duplicate one.
"""

from __future__ import annotations

import fcntl
import inspect
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from orch.schema import (
    SCHEMA_VERSION,
    Authority,
    Event,
    Finding,
    Projection,
    Provenance,
    StoreIntegrityError,
    StoreNotInitializedError,
    SyncedFilesystemError,
    UnknownSchemaVersionError,
    UnregisteredNodeError,
    VerifiedEmissionError,
    encode_line,
    now_ts,
    try_decode_line,
    validate_node_id,
)
from orch.producers import validate_reserved_emission

DEFAULT_ROOT_BASE = Path("~/.claude/orchestrate").expanduser()

_LOCK_NAME = ".orch.lock"

# Path components that mark a synced/cloud filesystem, where O_APPEND and
# flock semantics are not trustworthy (P1). Marker-based by design.
_SYNC_MARKERS = frozenset(
    {
        "Mobile Documents",
        "com~apple~CloudDocs",
        "Dropbox",
        ".dropbox",
        "OneDrive",
        "Google Drive",
        "GoogleDrive",
    }
)


def _synced_marker(path: Path) -> str | None:
    for part in path.resolve().parts:
        if part in _SYNC_MARKERS:
            return part
    return None


def _refuse_synced(path: Path) -> None:
    marker = _synced_marker(path)
    if marker is not None:
        raise SyncedFilesystemError(
            f"store path {path} lies under synced-filesystem marker {marker!r};"
            " the store requires a local, non-synced filesystem"
        )


def _atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    # fsync the parent directory so the rename itself is durable: without this
    # a power loss can lose the ordinal-file rename while a later fsync'd event
    # line survives, and the restart re-reads the stale ordinal and duplicates
    # one, breaking the "never duplicate an ordinal" invariant.
    dir_fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


class Store:
    """Single append path for one project's orchestration events."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self._lock_depth = 0

    # ---- layout -----------------------------------------------------------

    @property
    def meta_path(self) -> Path:
        return self.root / "meta.json"

    @property
    def graph_path(self) -> Path:
        return self.root / "graph.json"

    @property
    def ordinal_path(self) -> Path:
        return self.root / "ordinal"

    @property
    def nodes_dir(self) -> Path:
        return self.root / "nodes"

    def node_log_path(self, node_id: str) -> Path:
        return self.nodes_dir / f"{validate_node_id(node_id)}.jsonl"

    # ---- lifecycle --------------------------------------------------------

    @classmethod
    def init(cls, project: str, *, root_base: Path = DEFAULT_ROOT_BASE) -> "Store":
        validate_node_id(project)  # same safety envelope as node ids
        root = Path(root_base) / project
        _refuse_synced(root)
        store = cls(root)
        if store.meta_path.exists():
            return cls.open(root)
        store.nodes_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write_text(
            store.meta_path,
            json.dumps(
                {
                    "schema_version": SCHEMA_VERSION,
                    "project": project,
                    "created_at": now_ts(),
                },
                sort_keys=True,
            )
            + "\n",
        )
        _atomic_write_text(
            store.graph_path,
            json.dumps(
                {"schema_version": SCHEMA_VERSION, "nodes": {}, "edges": []},
                sort_keys=True,
            )
            + "\n",
        )
        _atomic_write_text(store.ordinal_path, "0\n")
        (store.root / _LOCK_NAME).touch()
        return store

    @classmethod
    def open(cls, root: Path) -> "Store":
        root = Path(root)
        _refuse_synced(root)
        store = cls(root)
        if not store.meta_path.is_file():
            raise StoreNotInitializedError(f"no orch store at {root} (run `orch init`)")
        meta = json.loads(store.meta_path.read_text(encoding="utf-8"))
        if "schema_version" not in meta:
            raise StoreIntegrityError(f"{store.meta_path} carries no schema_version")
        if meta["schema_version"] != SCHEMA_VERSION:
            raise UnknownSchemaVersionError(
                f"store schema_version {meta['schema_version']!r} is not supported"
                f" (this reader knows {SCHEMA_VERSION}); refusing to open"
            )
        return store

    # ---- locking ----------------------------------------------------------

    @contextmanager
    def _lock(self) -> Iterator[None]:
        """Exclusive store lock; reentrant per Store instance.

        Reentrancy matters because composite verbs (spawn, record
        transitions) validate and append under one lock; a second flock
        attempt on a fresh fd in the same process would deadlock.
        """
        if self._lock_depth > 0:
            self._lock_depth += 1
            try:
                yield
            finally:
                self._lock_depth -= 1
            return
        lock_path = self.root / _LOCK_NAME
        fd = open(lock_path, "a+")
        try:
            fcntl.flock(fd.fileno(), fcntl.LOCK_EX)
            self._lock_depth = 1
            yield
        finally:
            self._lock_depth = 0
            try:
                fcntl.flock(fd.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            fd.close()

    # ---- graph registry (minimal U1 surface; U2 owns the full graph) ------

    def _read_graph(self) -> dict[str, Any]:
        if not self.graph_path.is_file():
            raise StoreIntegrityError(f"missing {self.graph_path}")
        graph = json.loads(self.graph_path.read_text(encoding="utf-8"))
        if graph.get("schema_version") != SCHEMA_VERSION:
            raise UnknownSchemaVersionError(
                f"graph schema_version {graph.get('schema_version')!r} unsupported"
            )
        return graph

    def _write_graph(self, graph: dict[str, Any]) -> None:
        _atomic_write_text(self.graph_path, json.dumps(graph, sort_keys=True) + "\n")

    def register_node(self, node_id: str, *, title: str | None = None) -> None:
        validate_node_id(node_id)
        with self._lock():
            graph = self._read_graph()
            if node_id in graph["nodes"]:
                return
            entry: dict[str, Any] = {"registered_at": now_ts()}
            if title is not None:
                entry["title"] = title
            graph["nodes"][node_id] = entry
            self._write_graph(graph)

    def registered_nodes(self) -> frozenset[str]:
        return frozenset(self._read_graph()["nodes"])

    # ---- append (the single write path) -----------------------------------

    def append(
        self,
        *,
        node: str,
        event_type: str,
        author: str,
        authority: Authority | str,
        data: dict[str, Any] | None = None,
        ts: str | None = None,
        provenance: Provenance | str | None = None,
        source_refs: tuple[str, ...] | None = None,
        reconstructed: bool | None = None,
        inferred_ordinal: bool | None = None,
        emitter_verb: str | None = None,
    ) -> Event:
        authority = Authority(authority)
        caller = inspect.currentframe()
        caller = caller.f_back if caller is not None else None
        producer_module = caller.f_globals.get("__name__") if caller is not None else None
        del caller
        validate_reserved_emission(
            event_type,
            authority,
            emitter_verb,
            producer_module=producer_module,
        )
        if authority is Authority.VERIFIED and emitter_verb is None:
            raise VerifiedEmissionError(
                "verified events are emitted only by verifying verbs"
                " (orch gate / merge-record / verdict / adjudicate);"
                " pass emitter_verb from the verb implementation"
            )
        if (
            authority is Authority.VERIFIED
            and provenance is not None
            and Provenance(provenance) is Provenance.LEDGER_TRANSCRIBED
        ):
            raise VerifiedEmissionError(
                "a ledger-transcribed event can never be verified (P18):"
                " transcribed prose is a claim about the past, not a primary"
                " re-read; emit it as authority=claim"
            )
        with self._lock():
            if node not in self._read_graph()["nodes"]:
                raise UnregisteredNodeError(
                    f"node {node!r} is not registered in graph.json; refusing append"
                )
            return self._write_event_locked(
                node=node,
                event_type=event_type,
                author=author,
                authority=authority,
                data=data,
                ts=ts,
                provenance=provenance,
                source_refs=source_refs,
                reconstructed=reconstructed,
                inferred_ordinal=inferred_ordinal,
                emitter_verb=emitter_verb,
                _producer_module=producer_module,
            )

    def _write_event_locked(
        self,
        *,
        node: str,
        event_type: str,
        author: str,
        authority: Authority | str,
        data: dict[str, Any] | None = None,
        ts: str | None = None,
        provenance: Provenance | str | None = None,
        source_refs: tuple[str, ...] | None = None,
        reconstructed: bool | None = None,
        inferred_ordinal: bool | None = None,
        emitter_verb: str | None = None,
        _producer_module: str | None = None,
    ) -> Event:
        """Write one event line. Package-internal: callers hold the lock.

        Skips the registration check on purpose; graph.spawn's node-file-
        first phase is the only legitimate unregistered write. The public
        ``append`` keeps the P5 fail-closed check.
        """
        if self._lock_depth == 0:
            raise StoreIntegrityError("_write_event_locked called without the store lock")
        authority = Authority(authority)
        if _producer_module is None:
            caller = inspect.currentframe()
            caller = caller.f_back if caller is not None else None
            _producer_module = (
                caller.f_globals.get("__name__") if caller is not None else None
            )
            del caller
        validate_reserved_emission(
            event_type,
            authority,
            emitter_verb,
            producer_module=_producer_module,
        )
        if authority is Authority.VERIFIED and emitter_verb is None:
            raise VerifiedEmissionError(
                "verified events are emitted only by verifying verbs;"
                " pass emitter_verb from the verb implementation"
            )
        if (
            authority is Authority.VERIFIED
            and provenance is not None
            and Provenance(provenance) is Provenance.LEDGER_TRANSCRIBED
        ):
            raise VerifiedEmissionError(
                "a ledger-transcribed event can never be verified (P18):"
                " emit it as authority=claim"
            )
        ordinal = self._next_ordinal_locked()
        event = Event(
            v=SCHEMA_VERSION,
            ts=ts if ts is not None else now_ts(),
            ordinal=ordinal,
            node=node,
            type=event_type,
            author=author,
            authority=authority,
            data=data,
            provenance=Provenance(provenance) if provenance is not None else None,
            source_refs=source_refs,
            reconstructed=reconstructed,
            inferred_ordinal=inferred_ordinal,
            emitter_verb=emitter_verb,
        )
        with open(self.node_log_path(node), "a", encoding="utf-8") as fh:
            fh.write(encode_line(event) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return event

    def _next_ordinal_locked(self) -> int:
        if not self.ordinal_path.is_file():
            raise StoreIntegrityError(
                f"missing ordinal counter {self.ordinal_path}; the store is"
                " corrupt (a fabricated default would break ordinal uniqueness)"
            )
        raw = self.ordinal_path.read_text(encoding="utf-8").strip()
        try:
            current = int(raw)
        except ValueError as exc:
            raise StoreIntegrityError(
                f"ordinal counter {self.ordinal_path} holds non-integer {raw!r}"
            ) from exc
        nxt = current + 1
        _atomic_write_text(self.ordinal_path, f"{nxt}\n")
        return nxt

    # ---- projection --------------------------------------------------------

    def project_node(self, node_id: str) -> Projection:
        validate_node_id(node_id)
        if node_id not in self._read_graph()["nodes"]:
            raise UnregisteredNodeError(f"node {node_id!r} is not registered")
        return self._project_file(self.node_log_path(node_id))

    def _project_file(self, path: Path) -> Projection:
        if not path.is_file():
            return Projection(events=(), findings=())
        events: list[Event] = []
        findings: list[Finding] = []
        with open(path, encoding="utf-8") as fh:
            for line_no, raw in enumerate(fh, 1):
                if not raw.strip():
                    continue
                event, finding = try_decode_line(
                    raw.rstrip("\n"), file=str(path), line_no=line_no
                )
                if finding is not None:
                    findings.append(finding)
                    continue
                assert event is not None
                events.append(event)
        return Projection(events=tuple(events), findings=tuple(findings))

    def project_all(self) -> Projection:
        events: list[Event] = []
        findings: list[Finding] = []
        for path in sorted(self.nodes_dir.glob("*.jsonl")):
            proj = self._project_file(path)
            events.extend(proj.events)
            findings.extend(proj.findings)
        events.sort(key=lambda e: (e.ts, e.ordinal))
        return Projection(events=tuple(events), findings=tuple(findings))
