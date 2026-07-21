"""Event taxonomy and line codec for the orch store.

Contract (Decision-Journal lineage): every stored line is a single
deterministic ``json.dumps(sort_keys=True)`` envelope ``{"crc32", "event"}``
where the crc32 covers the canonical serialization of the event body.
Optional facts are absent on disk, never defaulted (RULE 1).
"""

from __future__ import annotations

import json
import re
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = 1

# Node ids double as store filenames: no separators, no dot-prefix,
# bounded length.
_NODE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class OrchError(Exception):
    """Base for all typed orch failures."""


class InvalidNodeIdError(OrchError, ValueError):
    """ValueError subclass so pydantic wraps it into ValidationError."""


class UnknownSchemaVersionError(OrchError):
    pass


class StoreNotInitializedError(OrchError):
    pass


class StoreIntegrityError(OrchError):
    pass


class SyncedFilesystemError(OrchError):
    pass


class UnregisteredNodeError(OrchError):
    pass


class VerifiedEmissionError(OrchError):
    pass


class InvalidEventError(OrchError):
    pass


class Authority(StrEnum):
    CLAIM = "claim"
    VERIFIED = "verified"


class Provenance(StrEnum):
    PRIMARY_REREAD = "primary-reread"
    LEDGER_TRANSCRIBED = "ledger-transcribed"


def validate_node_id(node_id: str) -> str:
    if not _NODE_ID_RE.match(node_id):
        raise InvalidNodeIdError(
            f"invalid node id {node_id!r}: must match {_NODE_ID_RE.pattern}"
        )
    return node_id


def now_ts() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def age_seconds(ts: str, now: str) -> float:
    """Seconds between two now_ts() ISO strings (ts .. now)."""
    a = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    b = datetime.fromisoformat(now.replace("Z", "+00:00"))
    return (b - a).total_seconds()


_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")


class Event(BaseModel):
    """One stored fact. Frozen; unknown fields refused; absents stay absent."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    v: int = Field(ge=1)
    ts: str
    ordinal: int = Field(ge=0)
    node: str
    type: str = Field(min_length=1)
    author: str = Field(min_length=1)
    authority: Authority
    # Optional facts. None means "not recorded"; serialization drops them.
    data: dict[str, Any] | None = None
    provenance: Provenance | None = None
    source_refs: tuple[str, ...] | None = None
    reconstructed: bool | None = None
    inferred_ordinal: bool | None = None
    emitter_verb: str | None = None

    @field_validator("ts")
    @classmethod
    def _ts_is_canonical_utc(cls, value: str) -> str:
        if not _TS_RE.match(value):
            raise ValueError(
                f"timestamp {value!r} must be ISO-8601 UTC with microseconds"
                " and a trailing Z (e.g. 2026-07-16T12:00:00.000000Z)"
            )
        return value

    @field_validator("node")
    @classmethod
    def _node_is_valid_id(cls, value: str) -> str:
        return validate_node_id(value)


@dataclass(frozen=True)
class Finding:
    """A surfaced store-integrity problem; never absorbed silently."""

    kind: str
    file: str
    line_no: int
    detail: str


@dataclass(frozen=True)
class Projection:
    events: tuple[Event, ...]
    findings: tuple[Finding, ...]


def _canonical_body(body: dict[str, Any]) -> str:
    return json.dumps(body, sort_keys=True, separators=(",", ":"))


def encode_line(event: Event) -> str:
    body = event.model_dump(mode="json", exclude_none=True)
    crc = zlib.crc32(_canonical_body(body).encode("utf-8")) & 0xFFFFFFFF
    return json.dumps(
        {"crc32": crc, "event": body}, sort_keys=True, separators=(",", ":")
    )


def decode_line(line: str, *, file: str = "<line>", line_no: int = 0) -> Event:
    """Decode a trusted, crc-checked line. Raises on any deviation.

    Store projection wants findings for torn writes; use
    ``try_decode_line`` there. This strict variant is for round-trips.
    """
    event, finding = try_decode_line(line, file=file, line_no=line_no)
    if finding is not None:
        raise InvalidEventError(f"{file}:{line_no}: {finding.detail}")
    assert event is not None
    return event


def try_decode_line(
    line: str, *, file: str, line_no: int
) -> tuple[Event | None, Finding | None]:
    """Decode one stored line.

    Torn writes (unparseable JSON, wrong envelope shape, crc mismatch)
    come back as a ``Finding``. A crc-valid line that is semantically
    wrong is a writer bug, not a torn write: unknown ``v`` raises
    ``UnknownSchemaVersionError``, any other validation failure raises
    ``InvalidEventError`` (fail closed, never skip).
    """

    def torn(detail: str) -> tuple[None, Finding]:
        return None, Finding(kind="torn-write", file=file, line_no=line_no, detail=detail)

    try:
        envelope = json.loads(line)
    except json.JSONDecodeError as exc:
        return torn(f"unparseable JSON: {exc}")
    if not isinstance(envelope, dict) or set(envelope) != {"crc32", "event"}:
        return torn("envelope is not {crc32, event}")
    body = envelope["event"]
    if not isinstance(body, dict):
        return torn("event body is not an object")
    expected_crc = zlib.crc32(_canonical_body(body).encode("utf-8")) & 0xFFFFFFFF
    if envelope["crc32"] != expected_crc:
        return torn(f"crc32 mismatch: stored {envelope['crc32']}, computed {expected_crc}")

    if "v" not in body:
        raise InvalidEventError(f"{file}:{line_no}: crc-valid event without schema version")
    if body["v"] != SCHEMA_VERSION:
        raise UnknownSchemaVersionError(
            f"{file}:{line_no}: event schema_version {body['v']!r} is not"
            f" supported (this reader knows {SCHEMA_VERSION}); refusing to interpret"
        )
    try:
        return Event.model_validate(body), None
    except ValueError as exc:
        raise InvalidEventError(f"{file}:{line_no}: crc-valid but invalid event: {exc}") from exc
