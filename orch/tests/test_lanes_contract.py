"""Single-source lane registry contract and shipped default (U6)."""

import json
from pathlib import Path

import pytest

from orch.lanes_contract import (
    LanesContractError,
    empty_lanes_document,
    lanes_schema,
    require_approvable_control_lane,
    require_current_orch_executable,
    require_worker_lane,
    validate_lanes_document,
)


ROOT = Path(__file__).resolve().parents[2]


def test_checked_in_schema_matches_stdlib_contract():
    checked_in = json.loads((ROOT / "schemas" / "lanes.schema.json").read_text())
    assert checked_in == lanes_schema()


def test_tracked_empty_default_is_schema_versioned_and_valid():
    default = json.loads((ROOT / "lanes.default.json").read_text())
    assert (
        default
        == empty_lanes_document()
        == {
            "schema_version": 2,
            "lanes": {},
            "groups": {},
        }
    )
    assert validate_lanes_document(default, source="lanes.default.json") == default


@pytest.mark.parametrize(
    "document",
    [
        {},
        {"schema_version": True, "lanes": {}, "groups": {}},
        {"schema_version": 3, "lanes": {}, "groups": {}},
        {"schema_version": 2, "lanes": [], "groups": {}},
        {"schema_version": 2, "lanes": {}, "groups": []},
        {"schema_version": 2, "lanes": {}, "groups": {}, "extra": 1},
        {
            "schema_version": 2,
            "lanes": {
                "1": {
                    "workspace": "66",
                    "surface": "surface:1",
                    "pane": "",
                    "role": "control",
                }
            },
            "groups": {"all": ["1"]},
        },
        {
            "schema_version": 2,
            "lanes": {
                "1": {
                    "workspace": "workspace:66",
                    "surface": "surface:1",
                    "pane": "pane:not-a-number",
                    "role": "control",
                }
            },
            "groups": {"all": ["1"]},
        },
        {
            "schema_version": 2,
            "lanes": {
                "1": {
                    "workspace": "workspace:66",
                    "surface": "surface:1",
                    "role": "control",
                    "unexpected": True,
                }
            },
            "groups": {"all": ["1"]},
        },
        {
            "schema_version": 2,
            "lanes": {},
            "groups": {"all": ["missing"]},
        },
        {
            "schema_version": 2,
            "lanes": {
                "1": {
                    "workspace": "workspace:66",
                    "surface": "surface:1",
                    "pane": "pane:1",
                    "role": "control",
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
        "schema_version": 2,
        "lanes": {
            "1": {
                "workspace": "workspace:66",
                "surface": "surface:1",
                "pane": "pane:1",
                "role": "control",
            }
        },
        "groups": {"all": ["1", "1"]},
    }

    with pytest.raises(LanesContractError, match="repeats lane '1'"):
        validate_lanes_document(document, source="fixture")


def test_duplicate_transport_coordinates_name_both_lanes():
    document = {
        "schema_version": 2,
        "lanes": {
            "first": {
                "workspace": "workspace:66",
                "surface": "surface:1",
                "role": "control",
            },
            "alias": {
                "workspace": "workspace:66",
                "surface": "surface:1",
                "role": "control",
            },
        },
        "groups": {"all": ["first", "alias"]},
    }

    with pytest.raises(
        LanesContractError,
        match=r"lanes 'first' and 'alias' share transport coordinate",
    ):
        validate_lanes_document(document, source="fixture")


def test_valid_runtime_registry_is_returned_without_aliasing_input():
    document = {
        "schema_version": 2,
        "lanes": {
            "11": {
                "workspace": "workspace:66",
                "surface": "surface:11",
                "pane": "pane:7",
                "role": "worker",
                "session": {"id": "session-11", "launch_id": "launch-11"},
                "execution": {
                    "mode": "writable",
                    "repository_root": "/srv/repository",
                    "worktree_root": "/srv/worktrees",
                    "orch_executable": "/opt/cmux-orchestrate/bin/orch",
                },
            }
        },
        "groups": {"workspace66": ["11"], "all": ["11"]},
    }
    normalized = validate_lanes_document(document, source="fixture")
    assert normalized == document
    assert normalized is not document
    assert normalized["lanes"] is not document["lanes"]


def test_dispatch_preflight_refuses_stale_orch_executable(tmp_path):
    current = tmp_path / "cache" / "current" / "bin" / "orch"
    stale = tmp_path / "cache" / "old" / "bin" / "orch"
    for path in (current, stale):
        path.parent.mkdir(parents=True)
        path.write_text("#!/bin/sh\n", encoding="utf-8")
        path.chmod(0o755)
    worker = {"execution": {"orch_executable": str(stale)}}

    with pytest.raises(LanesContractError, match="stale orch executable"):
        require_current_orch_executable(
            worker, current_executable=current, source="lanes.json"
        )

    worker["execution"]["orch_executable"] = str(current)
    assert (
        require_current_orch_executable(
            worker, current_executable=current, source="lanes.json"
        )
        == current.resolve()
    )


def test_dispatch_preflight_refuses_missing_or_non_executable_orch(tmp_path):
    current = tmp_path / "current-orch"
    current.write_text("#!/bin/sh\n", encoding="utf-8")
    current.chmod(0o755)
    worker = {"execution": {"orch_executable": str(tmp_path / "missing")}}
    with pytest.raises(LanesContractError, match="missing or unreadable"):
        require_current_orch_executable(worker, current_executable=current)

    inert = tmp_path / "inert-orch"
    inert.write_text("#!/bin/sh\n", encoding="utf-8")
    worker["execution"]["orch_executable"] = str(inert)
    with pytest.raises(LanesContractError, match="not an executable file"):
        require_current_orch_executable(worker, current_executable=inert)


def test_dispatch_preflight_refuses_symlinked_orch_path(tmp_path):
    current = tmp_path / "current-orch"
    current.write_text("#!/bin/sh\n", encoding="utf-8")
    current.chmod(0o755)
    alias = tmp_path / "orch-alias"
    alias.symlink_to(current)
    worker = {"execution": {"orch_executable": str(alias)}}

    with pytest.raises(LanesContractError, match="must not be a symlinked path"):
        require_current_orch_executable(worker, current_executable=current)


def test_legacy_closed_shape_is_read_as_v1_and_normalized_for_next_write():
    legacy = {
        "lanes": {"11": {"workspace": "workspace:66", "surface": "surface:11"}},
        "groups": {"all": ["11"]},
    }
    normalized = validate_lanes_document(legacy, source="legacy.json")
    assert normalized == {
        "schema_version": 2,
        "lanes": {
            "11": {
                "workspace": "workspace:66",
                "surface": "surface:11",
                "role": "control",
            }
        },
        "groups": {"all": ["11"]},
    }
    assert "schema_version" not in legacy


def test_transport_only_control_is_valid_but_not_approval_capable():
    document = {
        "schema_version": 2,
        "lanes": {
            "control": {
                "workspace": "workspace:66",
                "surface": "surface:11",
                "role": "control",
            }
        },
        "groups": {"all": ["control"]},
    }

    assert validate_lanes_document(document)["lanes"]["control"]["role"] == "control"
    with pytest.raises(
        LanesContractError,
        match="control lane 'control' is not approval-capable; session metadata is missing",
    ):
        require_approvable_control_lane(document, "control", source="fixture")


def test_control_with_registered_session_is_approval_capable():
    document = {
        "schema_version": 2,
        "lanes": {
            "control": {
                "workspace": "workspace:66",
                "surface": "surface:11",
                "role": "control",
                "session": {"id": "session-11", "launch_id": "launch-11"},
            }
        },
        "groups": {"all": ["control"]},
    }

    assert (
        require_approvable_control_lane(document, "control")
        == document["lanes"]["control"]
    )


def test_explicit_v1_is_normalized_to_non_dispatchable_control_lanes():
    legacy = {
        "schema_version": 1,
        "lanes": {
            "11": {
                "workspace": "workspace:66",
                "surface": "surface:11",
                "pane": "pane:7",
            }
        },
        "groups": {"all": ["11"]},
    }

    normalized = validate_lanes_document(legacy, source="legacy-v1.json")

    assert normalized["schema_version"] == 2
    assert normalized["lanes"]["11"]["role"] == "control"
    with pytest.raises(LanesContractError, match="control.*not dispatchable"):
        require_worker_lane(normalized, "11", source="legacy-v1.json")


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (
            {
                "workspace": "workspace:66",
                "surface": "surface:11",
                "role": "worker",
                "execution": {
                    "mode": "writable",
                    "repository_root": "/repo",
                    "worktree_root": "/worktrees",
                    "orch_executable": "/plugin/bin/orch",
                },
            },
            "session",
        ),
        (
            {
                "workspace": "workspace:66",
                "surface": "surface:11",
                "role": "worker",
                "session": {"id": "session-11", "launch_id": "launch-11"},
            },
            "execution",
        ),
        (
            {
                "workspace": "workspace:66",
                "surface": "surface:11",
                "role": "worker",
                "session": {"id": "session-11", "launch_id": "launch-11"},
                "execution": {
                    "mode": "writable",
                    "repository_root": "/repo",
                    "orch_executable": "/plugin/bin/orch",
                },
            },
            "worktree_root",
        ),
    ],
)
def test_v2_worker_requires_exact_session_and_execution_metadata(entry, message):
    document = {
        "schema_version": 2,
        "lanes": {"11": entry},
        "groups": {"all": ["11"]},
    }

    with pytest.raises(LanesContractError, match=message):
        validate_lanes_document(document, source="worker.json")


def test_worker_metadata_is_closed_and_dispatch_accessor_is_defensive():
    document = {
        "schema_version": 2,
        "lanes": {
            "11": {
                "workspace": "workspace:66",
                "surface": "surface:11",
                "role": "worker",
                "session": {"id": "session-11", "launch_id": "launch-11"},
                "execution": {
                    "mode": "read-only",
                    "repository_root": "/repo",
                    "orch_executable": "/plugin/bin/orch",
                },
            }
        },
        "groups": {"workers": ["11"]},
    }

    normalized = validate_lanes_document(document, source="worker.json")
    binding = require_worker_lane(normalized, "11", source="worker.json")

    assert binding == document["lanes"]["11"]
    binding["session"]["id"] = "mutated"
    assert normalized["lanes"]["11"]["session"]["id"] == "session-11"


def test_lane_and_group_names_must_be_disjoint():
    ambiguous = {
        "schema_version": 2,
        "lanes": {
            "all": {
                "workspace": "workspace:66",
                "surface": "surface:11",
                "role": "control",
            },
            "12": {
                "workspace": "workspace:66",
                "surface": "surface:12",
                "role": "control",
            },
        },
        "groups": {"all": ["12"]},
    }

    with pytest.raises(LanesContractError, match="lane/group.*all"):
        validate_lanes_document(ambiguous, source="collision.json")
