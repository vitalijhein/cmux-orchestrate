"""Event taxonomy: validation, determinism, absent-not-defaulted."""

import json

import pytest
from pydantic import ValidationError

from orch.schema import (
    SCHEMA_VERSION,
    Authority,
    Event,
    InvalidNodeIdError,
    decode_line,
    encode_line,
    validate_node_id,
)


def make_event(**overrides) -> Event:
    base = {
        "v": SCHEMA_VERSION,
        "ts": "2026-07-16T12:00:00.000000Z",
        "ordinal": 1,
        "node": "plan003:U4",
        "type": "note",
        "author": "orchestrator",
        "authority": Authority.CLAIM,
    }
    base.update(overrides)
    return Event(**base)


class TestEventValidation:
    def test_minimal_event_round_trips_through_line_encoding(self):
        event = make_event(data={"msg": "hello", "n": 3})
        line = encode_line(event)
        decoded = decode_line(line)
        assert decoded == event

    def test_absent_optional_fields_stay_absent_on_disk(self):
        event = make_event()
        body = json.loads(encode_line(event))["event"]
        assert "data" not in body
        assert "provenance" not in body
        assert "source_refs" not in body
        assert "reconstructed" not in body
        assert "emitter_verb" not in body

    def test_unknown_extra_field_is_refused(self):
        with pytest.raises(ValidationError):
            make_event(surprise="nope")

    def test_bad_timestamp_is_refused(self):
        with pytest.raises(ValidationError):
            make_event(ts="16.07.2026 12:00")

    def test_non_utc_timestamp_is_refused(self):
        with pytest.raises(ValidationError):
            make_event(ts="2026-07-16T12:00:00+02:00")

    def test_empty_author_is_refused(self):
        with pytest.raises(ValidationError):
            make_event(author="")

    def test_negative_ordinal_is_refused(self):
        with pytest.raises(ValidationError):
            make_event(ordinal=-1)

    def test_provenance_values(self):
        event = make_event(provenance="primary-reread")
        assert decode_line(encode_line(event)).provenance == "primary-reread"
        with pytest.raises(ValidationError):
            make_event(provenance="vibes")


class TestNodeIdValidation:
    @pytest.mark.parametrize(
        "node_id",
        ["plan003:U4", "n1", "CU8-COW2", "a.b_c-d:e", "X" * 128],
    )
    def test_accepts_safe_ids(self, node_id):
        assert validate_node_id(node_id) == node_id

    @pytest.mark.parametrize(
        "node_id",
        ["", "a/b", "../etc", "a b", ".hidden", "-lead", "x" * 129, "a\nb"],
    )
    def test_refuses_unsafe_ids(self, node_id):
        with pytest.raises(InvalidNodeIdError):
            validate_node_id(node_id)

    def test_event_node_field_uses_same_validation(self):
        with pytest.raises(ValidationError):
            make_event(node="a/b")


class TestLineEncoding:
    def test_line_is_single_deterministic_sorted_json(self):
        event = make_event(data={"b": 2, "a": 1})
        line = encode_line(event)
        assert "\n" not in line
        assert line == encode_line(event)
        envelope = json.loads(line)
        assert set(envelope) == {"crc32", "event"}
        assert list(envelope["event"]) == sorted(envelope["event"])
