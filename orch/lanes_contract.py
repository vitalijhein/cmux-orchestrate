"""Stdlib-only contract for cmux-fleet lane registries.

The runtime validator and the checked-in JSON Schema intentionally describe the
same closed document.  Keeping this module free of package dependencies lets the
standalone ``cmux-fleet.py`` launcher fail closed before it touches cmux or a
registry destination.
"""

from __future__ import annotations

from copy import deepcopy
import posixpath
from pathlib import Path
import re
from typing import Any


LANES_SCHEMA_VERSION = 2
LEGACY_LANES_SCHEMA_VERSION = 1
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_WORKSPACE_RE = re.compile(r"^workspace:\d+$")
_SURFACE_RE = re.compile(r"^surface:\d+$")
_PANE_RE = re.compile(r"^(?:|pane:\d+)$")
_IDENTITY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@-]{0,127}$")
_ABSOLUTE_PATH_RE = re.compile(r"^/[^\x00\r\n]*$")
_ROLES = frozenset({"worker", "control"})
_EXECUTION_MODES = frozenset({"writable", "read-only"})
_TRANSPORT_KEYS = frozenset({"workspace", "surface", "pane"})


class LanesContractError(ValueError):
    """The supplied value is not a complete lane-registry document."""


def empty_lanes_document() -> dict[str, Any]:
    """Return a fresh, schema-valid, deliberately non-routing document."""

    return {"schema_version": LANES_SCHEMA_VERSION, "lanes": {}, "groups": {}}


def lanes_schema() -> dict[str, Any]:
    """Return the canonical JSON Schema for the lane-registry document."""

    name_pattern = _NAME_RE.pattern
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://cmux-orchestrate.dev/schemas/lanes.schema.json",
        "title": "cmux-fleet lane registry",
        "type": "object",
        "additionalProperties": False,
        "required": ["schema_version", "lanes", "groups"],
        "properties": {
            "schema_version": {"const": LANES_SCHEMA_VERSION},
            "lanes": {
                "type": "object",
                "propertyNames": {"pattern": name_pattern},
                "additionalProperties": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["workspace", "surface", "role"],
                    "properties": {
                        "workspace": {
                            "type": "string",
                            "pattern": _WORKSPACE_RE.pattern,
                        },
                        "surface": {
                            "type": "string",
                            "pattern": _SURFACE_RE.pattern,
                        },
                        "pane": {
                            "type": "string",
                            "pattern": _PANE_RE.pattern,
                        },
                        "role": {
                            "type": "string",
                            "enum": sorted(_ROLES),
                        },
                        "session": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["id", "launch_id"],
                            "properties": {
                                "id": {
                                    "type": "string",
                                    "pattern": _IDENTITY_RE.pattern,
                                },
                                "launch_id": {
                                    "type": "string",
                                    "pattern": _IDENTITY_RE.pattern,
                                },
                            },
                        },
                        "execution": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": [
                                "mode",
                                "repository_root",
                                "orch_executable",
                            ],
                            "properties": {
                                "mode": {
                                    "type": "string",
                                    "enum": sorted(_EXECUTION_MODES),
                                },
                                "repository_root": {
                                    "type": "string",
                                    "pattern": _ABSOLUTE_PATH_RE.pattern,
                                },
                                "worktree_root": {
                                    "type": "string",
                                    "pattern": _ABSOLUTE_PATH_RE.pattern,
                                },
                                "orch_executable": {
                                    "type": "string",
                                    "pattern": _ABSOLUTE_PATH_RE.pattern,
                                },
                            },
                            "allOf": [
                                {
                                    "if": {
                                        "properties": {"mode": {"const": "writable"}}
                                    },
                                    "then": {"required": ["worktree_root"]},
                                    "else": {"not": {"required": ["worktree_root"]}},
                                }
                            ],
                        },
                    },
                    "allOf": [
                        {
                            "if": {"properties": {"role": {"const": "worker"}}},
                            "then": {"required": ["session", "execution"]},
                            "else": {"not": {"required": ["execution"]}},
                        }
                    ],
                },
            },
            "groups": {
                "type": "object",
                "propertyNames": {"pattern": name_pattern},
                "additionalProperties": {
                    "type": "array",
                    "uniqueItems": True,
                    "items": {"type": "string", "pattern": name_pattern},
                },
            },
        },
    }


def _fail(source: str, detail: str) -> None:
    raise LanesContractError(f"lanes registry {source}: {detail}")


def _valid_name(value: object) -> bool:
    return isinstance(value, str) and _NAME_RE.fullmatch(value) is not None


def _normalize_legacy(document: dict[str, Any], *, source: str) -> dict[str, Any]:
    """Turn the closed v1 transport map into non-dispatchable v2 controls.

    A v1 registry carries no trustworthy role or runtime identity.  Defaulting
    it to worker would silently authorize dispatch, so migration deliberately
    preserves routing coordinates while making every lane control-only until
    an operator writes the complete v2 worker envelope.
    """

    expected = {"schema_version", "lanes", "groups"}
    if set(document) == {"lanes", "groups"}:
        document = {"schema_version": LEGACY_LANES_SCHEMA_VERSION, **document}
    if set(document) != expected:
        return document
    version = document.get("schema_version")
    if isinstance(version, bool) or version != LEGACY_LANES_SCHEMA_VERSION:
        return document
    lanes = document.get("lanes")
    if not isinstance(lanes, dict):
        return document
    normalized = deepcopy(document)
    normalized["schema_version"] = LANES_SCHEMA_VERSION
    for name, entry in normalized["lanes"].items():
        if not isinstance(entry, dict):
            continue
        extra = sorted(set(entry) - _TRANSPORT_KEYS)
        if extra:
            _fail(
                source,
                f"legacy v1 lane {name!r} has unsupported keys {extra};"
                " remove them or rewrite the lane as an exact v2 entry",
            )
        entry["role"] = "control"
    return normalized


def normalize_discovered_lanes(document: object, *, source: str = "<memory>") -> object:
    """Safely type transport-only lanes produced by legacy discovery code.

    Discovery can observe coordinates, but it cannot prove that a terminal is
    a worker or bind its Claude session.  Transport-only additions therefore
    become v2 control lanes.  Partially supplied identity metadata is rejected
    later by the exact v2 validator rather than guessed here.
    """

    if (
        not isinstance(document, dict)
        or document.get("schema_version") != LANES_SCHEMA_VERSION
    ):
        return document
    lanes = document.get("lanes")
    if not isinstance(lanes, dict):
        return document
    normalized = deepcopy(document)
    for name, entry in normalized["lanes"].items():
        if not isinstance(entry, dict) or "role" in entry:
            continue
        if not set(entry).issubset(_TRANSPORT_KEYS):
            _fail(
                source,
                f"lane {name!r} lacks role but carries identity/execution"
                " metadata; declare an exact v2 worker or control entry",
            )
        entry["role"] = "control"
    return normalized


def _validate_identity(value: object, *, source: str, detail: str) -> None:
    if not isinstance(value, str) or _IDENTITY_RE.fullmatch(value) is None:
        _fail(source, f"{detail} must be a stable non-empty identity token")


def _validate_absolute_path(value: object, *, source: str, detail: str) -> None:
    if (
        not isinstance(value, str)
        or _ABSOLUTE_PATH_RE.fullmatch(value) is None
        or posixpath.normpath(value) != value
    ):
        _fail(source, f"{detail} must be a normalized absolute path")


def _validate_session(value: object, *, source: str, lane: str, role: str) -> None:
    if not isinstance(value, dict):
        _fail(source, f"{role} lane {lane!r} session must be an object")
    expected = {"id", "launch_id"}
    if set(value) != expected:
        _fail(
            source,
            f"{role} lane {lane!r} session must contain exactly id and launch_id",
        )
    _validate_identity(
        value["id"], source=source, detail=f"{role} lane {lane!r} session id"
    )
    _validate_identity(
        value["launch_id"],
        source=source,
        detail=f"{role} lane {lane!r} launch_id",
    )


def _validate_execution(value: object, *, source: str, lane: str) -> None:
    if not isinstance(value, dict):
        _fail(source, f"worker lane {lane!r} execution must be an object")
    mode = value.get("mode")
    if mode not in _EXECUTION_MODES:
        _fail(
            source,
            f"worker lane {lane!r} execution mode must be one of"
            f" {sorted(_EXECUTION_MODES)}",
        )
    required = {"mode", "repository_root", "orch_executable"}
    if mode == "writable":
        required.add("worktree_root")
    if set(value) != required:
        _fail(
            source,
            f"worker lane {lane!r} execution for mode {mode!r} must contain"
            f" exactly {sorted(required)}",
        )
    for key in required - {"mode"}:
        _validate_absolute_path(
            value[key],
            source=source,
            detail=f"worker lane {lane!r} execution {key}",
        )


def require_current_orch_executable(
    worker: dict[str, Any],
    *,
    current_executable: Path,
    source: str = "<memory>",
) -> Path:
    """Refuse a worker registry pinned to an absent or stale orch release.

    Registry validation proves shape only. Dispatch preflight must additionally
    bind the recorded executable to the currently installed, attested release;
    accepting an older plugin-cache path would run stale hooks and policy code.
    """
    execution = worker.get("execution")
    if not isinstance(execution, dict):
        _fail(source, "worker lane has no validated execution envelope")
    recorded_raw = execution.get("orch_executable")
    if not isinstance(recorded_raw, str):
        _fail(source, "worker lane execution has no orch_executable")
    recorded = Path(recorded_raw)
    try:
        recorded_resolved = recorded.resolve(strict=True)
        current_resolved = current_executable.resolve(strict=True)
    except OSError as exc:
        _fail(source, f"orch executable is missing or unreadable: {exc}")
    if recorded != recorded_resolved:
        _fail(source, f"orch executable must not be a symlinked path: {recorded}")
    if not recorded_resolved.is_file() or recorded_resolved.stat().st_mode & 0o111 == 0:
        _fail(source, f"orch executable is not an executable file: {recorded}")
    if recorded_resolved != current_resolved:
        _fail(
            source,
            f"stale orch executable {recorded_resolved}; current installed release is"
            f" {current_resolved}; refresh the lane registry before dispatch",
        )
    return current_resolved


def validate_lanes_document(
    document: object, *, source: str = "<memory>"
) -> dict[str, Any]:
    """Validate the complete document and return a defensive deep copy.

    JSON Schema cannot express that every group member names a declared lane,
    so this runtime check deliberately adds that cross-reference invariant.
    """

    if not isinstance(document, dict):
        _fail(source, "top level must be an object")
    document = _normalize_legacy(document, source=source)
    expected = {"schema_version", "lanes", "groups"}
    actual = set(document)
    if actual != expected:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        details = []
        if missing:
            details.append(f"missing keys {missing}")
        if extra:
            details.append(f"unknown keys {extra}")
        _fail(source, "; ".join(details))

    version = document["schema_version"]
    if isinstance(version, bool) or version != LANES_SCHEMA_VERSION:
        _fail(source, f"schema_version must be {LANES_SCHEMA_VERSION}")

    lanes = document["lanes"]
    groups = document["groups"]
    if not isinstance(lanes, dict):
        _fail(source, "lanes must be an object")
    if not isinstance(groups, dict):
        _fail(source, "groups must be an object")

    collisions = sorted(set(lanes) & set(groups))
    if collisions:
        _fail(
            source,
            f"lane/group names must be disjoint; collisions: {collisions}",
        )

    lane_names: set[str] = set()
    coordinates: dict[tuple[str, str], str] = {}
    for name, entry in lanes.items():
        if not _valid_name(name):
            _fail(source, f"invalid lane name {name!r}")
        lane_names.add(name)
        if not isinstance(entry, dict):
            _fail(source, f"lane {name!r} must be an object")
        entry_keys = set(entry)
        required = {"workspace", "surface", "role"}
        allowed = required | {"pane", "session", "execution"}
        if not required.issubset(entry_keys) or not entry_keys.issubset(allowed):
            _fail(
                source,
                f"lane {name!r} must contain workspace, surface, role, and"
                " only optional pane/session/execution metadata",
            )
        workspace = entry["workspace"]
        surface = entry["surface"]
        pane = entry.get("pane", "")
        if not isinstance(workspace, str) or not _WORKSPACE_RE.fullmatch(workspace):
            _fail(source, f"lane {name!r} has invalid workspace {workspace!r}")
        if not isinstance(surface, str) or not _SURFACE_RE.fullmatch(surface):
            _fail(source, f"lane {name!r} has invalid surface {surface!r}")
        coordinate = (workspace, surface)
        previous_lane = coordinates.get(coordinate)
        if previous_lane is not None:
            _fail(
                source,
                f"lanes {previous_lane!r} and {name!r} share transport coordinate"
                f" {workspace}/{surface}; each cmux surface may name exactly one lane",
            )
        coordinates[coordinate] = name
        if not isinstance(pane, str) or not _PANE_RE.fullmatch(pane):
            _fail(source, f"lane {name!r} has invalid pane {pane!r}")
        role = entry["role"]
        if role not in _ROLES:
            _fail(source, f"lane {name!r} has invalid role {role!r}")
        if role == "worker":
            if "session" not in entry:
                _fail(source, f"worker lane {name!r} requires session metadata")
            if "execution" not in entry:
                _fail(source, f"worker lane {name!r} requires execution metadata")
            _validate_session(entry["session"], source=source, lane=name, role="worker")
            _validate_execution(entry["execution"], source=source, lane=name)
        else:
            if "execution" in entry:
                _fail(
                    source,
                    f"control lane {name!r} cannot carry worker execution metadata",
                )
            if "session" in entry:
                _validate_session(
                    entry["session"], source=source, lane=name, role="control"
                )

    for name, members in groups.items():
        if not _valid_name(name):
            _fail(source, f"invalid group name {name!r}")
        if not isinstance(members, list):
            _fail(source, f"group {name!r} must be an array")
        seen: set[str] = set()
        for member in members:
            if not _valid_name(member):
                _fail(source, f"group {name!r} has invalid member {member!r}")
            if member in seen:
                _fail(source, f"group {name!r} repeats lane {member!r}")
            seen.add(member)
            if member not in lane_names:
                _fail(source, f"group {name!r} references unknown lane {member!r}")

    return deepcopy(document)


def require_worker_lane(
    document: object, lane: str, *, source: str = "<memory>"
) -> dict[str, Any]:
    """Return one exact dispatchable worker envelope or fail closed."""

    normalized = validate_lanes_document(document, source=source)
    entry = normalized["lanes"].get(lane)
    if entry is None:
        _fail(source, f"unknown lane {lane!r}")
    if entry["role"] != "worker":
        _fail(source, f"control lane {lane!r} is not dispatchable as a worker")
    return entry


def require_approvable_control_lane(
    document: object, lane: str, *, source: str = "<memory>"
) -> dict[str, Any]:
    """Return a control lane with registered approval identity metadata."""

    normalized = validate_lanes_document(document, source=source)
    entry = normalized["lanes"].get(lane)
    if entry is None:
        _fail(source, f"unknown lane {lane!r}")
    if entry["role"] != "control":
        _fail(source, f"worker lane {lane!r} cannot approve operator requests")
    if "session" not in entry:
        _fail(
            source,
            f"control lane {lane!r} is not approval-capable; session metadata is missing",
        )
    return entry
