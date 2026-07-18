"""Stdlib-only contract for cmux-fleet lane registries.

The runtime validator and the checked-in JSON Schema intentionally describe the
same closed document.  Keeping this module free of package dependencies lets the
standalone ``cmux-fleet.py`` launcher fail closed before it touches cmux or a
registry destination.
"""

from __future__ import annotations

from copy import deepcopy
import re
from typing import Any


LANES_SCHEMA_VERSION = 1
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_WORKSPACE_RE = re.compile(r"^workspace:\d+$")
_SURFACE_RE = re.compile(r"^surface:\d+$")
_PANE_RE = re.compile(r"^(?:|pane:\d+)$")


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
                    "required": ["workspace", "surface"],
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
                    },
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


def validate_lanes_document(
    document: object, *, source: str = "<memory>"
) -> dict[str, Any]:
    """Validate the complete document and return a defensive deep copy.

    JSON Schema cannot express that every group member names a declared lane,
    so this runtime check deliberately adds that cross-reference invariant.
    """

    if not isinstance(document, dict):
        _fail(source, "top level must be an object")
    # Pre-contract private registries used exactly {lanes, groups}. Readers
    # interpret that closed shape as v1; every writer receives this normalized
    # copy and therefore emits the marker on its next atomic replacement.
    if set(document) == {"lanes", "groups"}:
        document = {"schema_version": LANES_SCHEMA_VERSION, **document}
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
    for name, entry in lanes.items():
        if not _valid_name(name):
            _fail(source, f"invalid lane name {name!r}")
        lane_names.add(name)
        if not isinstance(entry, dict):
            _fail(source, f"lane {name!r} must be an object")
        entry_keys = set(entry)
        required = {"workspace", "surface"}
        allowed = required | {"pane"}
        if not required.issubset(entry_keys) or not entry_keys.issubset(allowed):
            _fail(
                source,
                f"lane {name!r} must contain only workspace, surface, and optional pane",
            )
        workspace = entry["workspace"]
        surface = entry["surface"]
        pane = entry.get("pane", "")
        if not isinstance(workspace, str) or not _WORKSPACE_RE.fullmatch(workspace):
            _fail(source, f"lane {name!r} has invalid workspace {workspace!r}")
        if not isinstance(surface, str) or not _SURFACE_RE.fullmatch(surface):
            _fail(source, f"lane {name!r} has invalid surface {surface!r}")
        if not isinstance(pane, str) or not _PANE_RE.fullmatch(pane):
            _fail(source, f"lane {name!r} has invalid pane {pane!r}")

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
