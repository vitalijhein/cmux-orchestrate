"""Single-source lane registry contract and shipped default (U6)."""

import json
from pathlib import Path

import pytest

from orch.lanes_contract import (
    LanesContractError,
    empty_lanes_document,
    lanes_schema,
    validate_lanes_document,
)


ROOT = Path(__file__).resolve().parents[2]


def test_checked_in_schema_matches_stdlib_contract():
    checked_in = json.loads((ROOT / "schemas" / "lanes.schema.json").read_text())
    assert checked_in == lanes_schema()


def test_tracked_empty_default_is_schema_versioned_and_valid():
    default = json.loads((ROOT / "lanes.default.json").read_text())
    assert default == empty_lanes_document() == {
        "schema_version": 1,
        "lanes": {},
        "groups": {},
    }
    assert validate_lanes_document(default, source="lanes.default.json") == default


@pytest.mark.parametrize(
    "document",
    [
        {},
        {"schema_version": True, "lanes": {}, "groups": {}},
        {"schema_version": 2, "lanes": {}, "groups": {}},
        {"schema_version": 1, "lanes": [], "groups": {}},
        {"schema_version": 1, "lanes": {}, "groups": []},
        {"schema_version": 1, "lanes": {}, "groups": {}, "extra": 1},
        {
            "schema_version": 1,
            "lanes": {
                "1": {"workspace": "66", "surface": "surface:1", "pane": ""}
            },
            "groups": {"all": ["1"]},
        },
        {
            "schema_version": 1,
            "lanes": {
                "1": {
                    "workspace": "workspace:66",
                    "surface": "surface:1",
                    "pane": "pane:not-a-number",
                }
            },
            "groups": {"all": ["1"]},
        },
        {
            "schema_version": 1,
            "lanes": {
                "1": {
                    "workspace": "workspace:66",
                    "surface": "surface:1",
                    "unexpected": True,
                }
            },
            "groups": {"all": ["1"]},
        },
        {
            "schema_version": 1,
            "lanes": {},
            "groups": {"all": ["missing"]},
        },
        {
            "schema_version": 1,
            "lanes": {
                "1": {
                    "workspace": "workspace:66",
                    "surface": "surface:1",
                    "pane": "pane:1",
                }
            },
            "groups": {"all": ["1", "1"]},
        },
    ],
)
def test_invalid_documents_fail_closed(document):
    with pytest.raises(LanesContractError, match="fixture"):
        validate_lanes_document(document, source="fixture")


def test_duplicate_group_member_names_the_specific_contract_failure():
    document = {
        "schema_version": 1,
        "lanes": {
            "1": {
                "workspace": "workspace:66",
                "surface": "surface:1",
                "pane": "pane:1",
            }
        },
        "groups": {"all": ["1", "1"]},
    }

    with pytest.raises(LanesContractError, match="repeats lane '1'"):
        validate_lanes_document(document, source="fixture")


def test_valid_runtime_registry_is_returned_without_aliasing_input():
    document = {
        "schema_version": 1,
        "lanes": {
            "11": {
                "workspace": "workspace:66",
                "surface": "surface:11",
                "pane": "pane:7",
            }
        },
        "groups": {"workspace66": ["11"], "all": ["11"]},
    }
    normalized = validate_lanes_document(document, source="fixture")
    assert normalized == document
    assert normalized is not document
    assert normalized["lanes"] is not document["lanes"]


def test_legacy_closed_shape_is_read_as_v1_and_normalized_for_next_write():
    legacy = {
        "lanes": {
            "11": {"workspace": "workspace:66", "surface": "surface:11"}
        },
        "groups": {"all": ["11"]},
    }
    normalized = validate_lanes_document(legacy, source="legacy.json")
    assert normalized == {"schema_version": 1, **legacy}
    assert "schema_version" not in legacy


def test_lane_and_group_names_must_be_disjoint():
    ambiguous = {
        "schema_version": 1,
        "lanes": {
            "all": {
                "workspace": "workspace:66",
                "surface": "surface:11",
            },
            "12": {
                "workspace": "workspace:66",
                "surface": "surface:12",
            },
        },
        "groups": {"all": ["12"]},
    }

    with pytest.raises(LanesContractError, match="lane/group.*all"):
        validate_lanes_document(ambiguous, source="collision.json")
