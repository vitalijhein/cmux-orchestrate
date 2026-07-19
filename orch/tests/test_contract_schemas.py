"""Generated configuration schemas stay identical to runtime contracts (U7)."""

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from orch.config_contract import (
    ConfigContractError,
    OrchestrationConfigDocument,
    RoutingDocument,
    orchestration_config_schema,
    parse_config_document,
    routing_schema,
)


ROOT = Path(__file__).resolve().parents[2]


def _schema_accepts(schema, value):
    """Validate with the real Draft 2020-12 implementation we publish for."""

    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(
        schema, format_checker=FormatChecker()
    )
    return not list(validator.iter_errors(value))


def test_checked_in_schemas_equal_canonical_model_generation():
    assert json.loads(
        (ROOT / "schemas" / "orchestration-config.schema.json").read_text()
    ) == orchestration_config_schema()
    assert json.loads((ROOT / "schemas" / "routing.schema.json").read_text()) == routing_schema()


@pytest.mark.parametrize(
    "schema",
    [orchestration_config_schema(), routing_schema()],
)
def test_generated_schemas_declare_draft_2020_12(schema):
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["$id"].startswith("https://cmux-orchestrate.dev/schemas/")


@pytest.mark.parametrize(
    ("payload", "valid"),
    [
        ({"schema_version": 1}, True),
        (
            {
                "schema_version": 1,
                "store": "/store",
                "job_api": "http://jobs",
                "max_lanes": 2,
                "lane_stale_seconds": 30,
            },
            True,
        ),
        ({"schema_version": 1, "max_lanes": True}, False),
        ({"schema_version": 1.0, "max_lanes": 2.0}, True),
        ({"schema_version": 1, "max_lanes": 2.5}, False),
        ({"schema_version": 1, "lane_stale_seconds": 0}, False),
        ({"schema_version": 1, "store": "relative/store"}, False),
        ({"schema_version": 1, "store": "bad\x00path"}, False),
        ({"schema_version": 1, "store": "/store\n"}, False),
        ({"schema_version": 1, "job_api": "jobs:9100"}, False),
        ({"schema_version": 1, "job_api": "http://jobs\n"}, False),
        ({"schema_version": 1, "job_api": "https://jobs/path?q=1"}, False),
        ({"schema_version": 1, "job_api": "http://jobs:0"}, False),
        ({"schema_version": 1, "job_api": "http://jobs:65536"}, False),
        ({"schema_version": 1, "job_api": "http://[::::]:9100"}, False),
        ({"schema_version": 1, "unknown": 1}, False),
        ({"schema_version": 2}, False),
    ],
)
def test_config_schema_and_model_accept_the_same_versioned_fixtures(payload, valid):
    schema_valid = _schema_accepts(orchestration_config_schema(), payload)
    try:
        OrchestrationConfigDocument.model_validate(payload)
        model_valid = True
    except ValidationError:
        model_valid = False
    assert schema_valid is model_valid is valid


def test_legacy_config_compatibility_is_runtime_only_and_normalizes_v1():
    legacy = {"store": "/store", "max_lanes": 2}
    assert not _schema_accepts(orchestration_config_schema(), legacy)
    parsed = parse_config_document(legacy, source="legacy.json")
    assert parsed.document == {"schema_version": 1, **legacy}


def test_legacy_empty_optional_sentinels_normalize_but_versioned_values_refuse():
    parsed = parse_config_document(
        {"store": "", "job_api": ""}, source="legacy.json"
    )
    assert parsed.document == {
        "schema_version": 1,
        "store": None,
        "job_api": None,
    }
    with pytest.raises(ConfigContractError):
        parse_config_document(
            {"schema_version": 1, "store": "", "job_api": ""},
            source="v1.json",
        )


@pytest.mark.parametrize(
    ("payload", "valid"),
    [
        (
            {
                "docs.impl": {
                    "agent_invocation": "codex --model m",
                    "model": "m",
                    "effort": "low",
                }
            },
            True,
        ),
        ({}, False),
        (
            {
                "docs.impl": {
                    "agent_invocation": "codex --model m",
                    "model": "m",
                    "effort": "low",
                    "extra": 1,
                }
            },
            False,
        ),
        (
            {
                "docs.impl": {
                    "agent_invocation": "codex --model m",
                    "model": 42,
                    "effort": "low",
                }
            },
            False,
        ),
    ],
)
def test_routing_schema_and_model_accept_the_same_structural_fixtures(payload, valid):
    schema_valid = _schema_accepts(routing_schema(), payload)
    try:
        RoutingDocument.model_validate(payload)
        model_valid = True
    except ValidationError:
        model_valid = False
    assert schema_valid is model_valid is valid


def test_route_key_semantics_remain_outside_generated_structural_model():
    structurally_valid = {
        "docs.merge": {
            "agent_invocation": "codex --model m",
            "model": "m",
            "effort": "low",
        }
    }
    assert _schema_accepts(routing_schema(), structurally_valid)
    assert RoutingDocument.model_validate(structurally_valid)


def test_shipped_routing_document_satisfies_schema_and_model():
    shipped = json.loads((ROOT / "routing.json").read_text())
    assert _schema_accepts(routing_schema(), shipped)
    assert RoutingDocument.model_validate(shipped)
