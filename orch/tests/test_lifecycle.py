"""Lifecycle state machine: the P6 transition table, epochs, projection."""

import pytest

from orch.lifecycle import (
    LEGAL_TRANSITIONS,
    UNKNOWN_INCOMPLETE,
    IllegalTransitionError,
    NodeState,
    current_epoch_events,
    project_lifecycle,
    validate_transition,
)
from orch.schema import SCHEMA_VERSION, Authority, Event


def state_event(ordinal: int, to: str, *, event_type: str = "state") -> Event:
    emitter = "orch state" if event_type == "state" else "orch spawn"
    return Event(
        v=SCHEMA_VERSION,
        ts=f"2026-07-16T12:00:{ordinal:02d}.000000Z",
        ordinal=ordinal,
        node="n1",
        type=event_type,
        author="orchestrator",
        authority=Authority.VERIFIED,
        emitter_verb=emitter,
        data={"to": to} if event_type == "state" else {"initial_state": to},
    )


def spawned(to: str = "draft") -> Event:
    return state_event(0, to, event_type="spawned")


def legacy_state_event(
    ordinal: int, to: str, *, event_type: str = "state"
) -> Event:
    """Exact pre-policy lifecycle envelope, for compatibility tests only."""
    return state_event(ordinal, to, event_type=event_type).model_copy(
        update={"authority": Authority.CLAIM, "emitter_verb": None}
    )


class TestTransitionTable:
    def test_table_matches_the_plan_state_diagram_exactly(self):
        expected = {
            NodeState.DRAFT: {NodeState.BACKLOG, NodeState.DISPATCHABLE},
            NodeState.BACKLOG: {NodeState.DISPATCHABLE, NodeState.ABANDONED},
            NodeState.DISPATCHABLE: {NodeState.IN_STAGE, NodeState.SUPERSEDED},
            NodeState.IN_STAGE: {
                NodeState.BLOCKED,
                NodeState.IN_ACCEPTANCE,
                NodeState.TRANSFERRED,
                NodeState.CANCELLED,
            },
            NodeState.BLOCKED: {NodeState.DISPATCHABLE},
            NodeState.IN_ACCEPTANCE: {
                NodeState.HELD,
                NodeState.SOLVED,
                NodeState.IN_STAGE,
            },
            NodeState.HELD: {NodeState.SOLVED, NodeState.IN_STAGE},
            NodeState.SOLVED: {NodeState.IN_STAGE},
            NodeState.SUPERSEDED: set(),
            NodeState.TRANSFERRED: set(),
            NodeState.ABANDONED: set(),
            NodeState.CANCELLED: set(),
        }
        assert {k: set(v) for k, v in LEGAL_TRANSITIONS.items()} == expected

    @pytest.mark.parametrize(
        ("src", "dst"),
        [
            (NodeState.SOLVED, NodeState.BACKLOG),
            (NodeState.SUPERSEDED, NodeState.IN_STAGE),
            (NodeState.DRAFT, NodeState.SOLVED),
            (NodeState.BACKLOG, NodeState.IN_STAGE),
        ],
    )
    def test_illegal_transitions_raise(self, src, dst):
        with pytest.raises(IllegalTransitionError):
            validate_transition(src, dst)


class TestProjection:
    def test_no_lifecycle_events_projects_unknown_incomplete(self):
        view = project_lifecycle(())
        assert view.state == UNKNOWN_INCOMPLETE
        assert view.epoch == 0

    def test_spawn_sets_initial_state(self):
        view = project_lifecycle((spawned("backlog"),))
        assert view.state == NodeState.BACKLOG

    def test_explicit_generic_claim_state_is_rejected(self):
        forged = state_event(1, "dispatchable").model_copy(
            update={"authority": Authority.CLAIM, "emitter_verb": "orch claim"}
        )
        with pytest.raises(IllegalTransitionError, match="trusted producer"):
            project_lifecycle((spawned("draft"), forged))

    def test_spawn_refuses_non_spawn_initial_state(self):
        with pytest.raises(IllegalTransitionError):
            project_lifecycle((spawned("solved"),))

    def test_full_happy_path(self):
        events = [spawned("draft")]
        for i, to in enumerate(
            ["dispatchable", "in-stage", "in-acceptance", "solved"], start=1
        ):
            events.append(state_event(i, to))
        view = project_lifecycle(tuple(events))
        assert view.state == NodeState.SOLVED
        assert view.epoch == 0

    def test_legacy_merged_string_reads_as_solved(self):
        # Backward-compat: pre-rename stores recorded the terminal state as
        # "merged". It must still project as SOLVED (read-alias, no rewrite).
        events = [legacy_state_event(0, "draft", event_type="spawned")]
        for i, to in enumerate(
            ["dispatchable", "in-stage", "in-acceptance", "merged"], start=1
        ):
            events.append(legacy_state_event(i, to))
        view = project_lifecycle(tuple(events))
        assert view.state == NodeState.SOLVED
        assert view.transitions[-1].to == NodeState.SOLVED

    def test_emitterless_claim_is_only_accepted_in_legacy_prefix(self):
        events = (
            spawned("draft"),
            legacy_state_event(1, "dispatchable"),
        )
        with pytest.raises(IllegalTransitionError, match="legacy lifecycle prefix"):
            project_lifecycle(events)

    def test_legacy_history_can_be_reopened_by_current_producer(self):
        events = (
            legacy_state_event(0, "dispatchable", event_type="spawned"),
            legacy_state_event(1, "in-stage"),
            legacy_state_event(2, "in-acceptance"),
            legacy_state_event(3, "merged"),
            state_event(4, "in-stage"),
            state_event(5, "in-acceptance"),
        )
        assert project_lifecycle(events).epoch == 1
        assert current_epoch_events(events) == events[-2:]

    def test_reopen_bumps_epoch_and_preserves_history(self):
        seq = [
            "dispatchable", "in-stage", "in-acceptance", "solved",
            "in-stage",  # reopened (regression)
            "in-acceptance", "solved",
        ]
        events = [spawned("draft")] + [
            state_event(i, to) for i, to in enumerate(seq, start=1)
        ]
        view = project_lifecycle(tuple(events))
        assert view.state == NodeState.SOLVED
        assert view.epoch == 1
        assert len(view.transitions) == len(seq) + 1
        assert [t.to for t in view.transitions[-3:]] == [
            NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED,
        ]

    def test_illegal_sequence_in_log_fails_closed(self):
        events = (spawned("draft"), state_event(1, "solved"))
        with pytest.raises(IllegalTransitionError):
            project_lifecycle(events)

    def test_current_epoch_events_is_all_before_reopen(self):
        events = tuple(
            [spawned("draft")]
            + [state_event(i, to) for i, to in enumerate(
                ["dispatchable", "in-stage", "in-acceptance"], start=1)]
        )
        assert current_epoch_events(events) == events  # no reopen -> all

    def test_current_epoch_events_slices_at_last_reopen(self):
        seq = ["dispatchable", "in-stage", "in-acceptance", "solved",
               "in-stage", "in-acceptance"]  # reopen at the 2nd in-stage
        events = tuple(
            [spawned("draft")]
            + [state_event(i, to) for i, to in enumerate(seq, start=1)]
        )
        sliced = current_epoch_events(events)
        # slice starts at the reopen transition (to in-stage, ordinal 5)
        assert sliced[0].type == "state" and sliced[0].data["to"] == "in-stage"
        assert sliced[0].ordinal == 5
        assert len(sliced) == 2

    def test_state_event_without_prior_spawn_fails_closed(self):
        with pytest.raises(IllegalTransitionError):
            project_lifecycle((state_event(1, "dispatchable"),))

    def test_state_event_missing_target_fails_closed(self):
        bad = Event(
            v=SCHEMA_VERSION,
            ts="2026-07-16T12:00:01.000000Z",
            ordinal=1,
            node="n1",
            type="state",
            author="x",
            authority=Authority.VERIFIED,
            emitter_verb="orch state",
        )
        with pytest.raises(IllegalTransitionError):
            project_lifecycle((spawned("draft"), bad))
