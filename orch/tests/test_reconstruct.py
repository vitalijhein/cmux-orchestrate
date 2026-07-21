"""Extractors: characterization against real ledger excerpts, honest provenance."""

import subprocess
from pathlib import Path

import pytest

from orch.capture import logical_dispatches
from orch.graph import spawn
from orch.lifecycle import NodeState, project_lifecycle
from orch.reconstruct.gitlog import merge_commits
from orch.reconstruct.jobsvc import reread_job
from orch.reconstruct.ledger import (
    apply_tokens,
    harvest_tokens,
    ingest_reconstructed,
    parse_ledger,
)
from orch.schema import Authority
from orch.store import Store

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def store(tmp_path) -> Store:
    s = Store.init("proj", root_base=tmp_path / "orchestrate")
    spawn(s, "n1", initial_state=NodeState.DISPATCHABLE)
    return s


class TestParser:
    def test_trailing_date_fixture_hand_count(self):
        text = (FIXTURES / "ledger_trailing_date.md").read_text()
        sections = parse_ledger(text, source="ledger_trailing_date.md")
        assert len(sections) == 4
        assert [s.title for s in sections] == [
            "Goal resume and Stage A dispatch",
            "Parity stop-condition adjudication",
            "Plan 001 U10 merge preflight",
            "Local-compute intervention",
        ]
        assert all(s.ts == "2026-07-10T00:00:00.000000Z" for s in sections)
        assert all(s.date_only for s in sections)

    def test_leading_datetime_fixture_hand_count(self):
        text = (FIXTURES / "ledger_leading_datetime.md").read_text()
        sections = parse_ledger(text, source="ledger_leading_datetime.md")
        assert len(sections) == 3
        # observed ledger convention: wall-clock CEST (UTC+2)
        assert sections[0].ts == "2026-07-16T08:50:00.000000Z"
        assert sections[0].title.startswith("CU8-COW round 1 adjudicated")
        assert not sections[0].date_only

    def test_explicit_cest_marker_parses(self):
        text = "### 2026-07-11 16:01 CEST. U41 pytest arm GREEN\n\n- body\n"
        (section,) = parse_ledger(text, source="x.md")
        assert section.ts == "2026-07-11T14:01:00.000000Z"
        assert section.title == "U41 pytest arm GREEN"

    @pytest.mark.parametrize(
        ("heading", "expected_ts", "title_start"),
        [
            (
                "## Wake 2026-07-13 07:49 CEST (post-compact) — keystone-fix12 gate submitted",
                "2026-07-13T05:49:00.000000Z",
                "Wake (post-compact)",
            ),
            (
                "## MERGE 2026-07-13 08:42 CEST — plan005 U13 (de6883d6d) → canon bc6686c2e",
                "2026-07-13T06:42:00.000000Z",
                "MERGE plan005 U13",
            ),
        ],
    )
    def test_embedded_datetime_format_from_real_corpus(
        self, heading, expected_ts, title_start
    ):
        (section,) = parse_ledger(heading + "\n\n- body\n", source="x.md")
        assert section.ts == expected_ts
        assert section.title.startswith(title_start)

    def test_approximate_time_stays_marked(self):
        heading = "## Wake 2026-07-13 ~13:40 CEST — entry-feedback + U33 MERGED"
        (section,) = parse_ledger(heading + "\n\n- body\n", source="x.md")
        assert section.ts == "2026-07-13T11:40:00.000000Z"
        assert section.approximate is True

    def test_masked_minute_floors_and_stays_approximate(self):
        heading = "## Wake 2026-07-14 03:5x CEST - CU3 MERGED (ef52049de)"
        (section,) = parse_ledger(heading + "\n\n- body\n", source="x.md")
        assert section.ts == "2026-07-14T01:50:00.000000Z"
        assert section.approximate is True

    def test_undated_section_has_no_fabricated_timestamp(self):
        text = "## Ledger contract\n\n- rules\n"
        (section,) = parse_ledger(text, source="x.md")
        assert section.ts is None

    def test_source_refs_carry_line_numbers(self):
        text = (FIXTURES / "ledger_leading_datetime.md").read_text()
        sections = parse_ledger(text, source="ledger_leading_datetime.md")
        assert sections[0].source_ref == "ledger_leading_datetime.md#L1"
        assert sections[1].source_ref.startswith("ledger_leading_datetime.md#L")


class TestTokens:
    def test_job_ids_harvested_from_real_fixture(self):
        text = (FIXTURES / "ledger_leading_datetime.md").read_text()
        sections = parse_ledger(text, source="f.md")
        tokens = harvest_tokens(sections[0].body)
        assert "cu8_cow_gate_b020c3ef6_20260716T081937_f05b" in tokens.job_ids
        tokens_dup = harvest_tokens(sections[2].body)
        assert (
            tokens_dup.job_ids.count(
                "cu8_cow2_canon_units_da923b8a_20260716T085630_1dff"
            )
            == 1
        )

    def test_machine_tokens_harvested(self):
        body = (
            "unit closed MERGED 3c9e743e6 into master;"
            " SATISFIED_BY(00cafe11d) covers AE2; SUPERSEDED_BY(plan004:U11)"
        )
        tokens = harvest_tokens(body)
        assert tokens.merged_shas == ("3c9e743e6",)
        assert tokens.satisfied_by == ("00cafe11d",)
        assert tokens.superseded_by == ("plan004:U11",)

    def test_apply_tokens_produces_edges_and_lifecycle(self, store):
        spawn(store, "successor", initial_state=NodeState.DISPATCHABLE)
        body = "SUPERSEDED_BY(successor) and MERGED deadbeef123"
        applied, findings = apply_tokens(store, "n1", harvest_tokens(body))
        assert findings == ()
        view = project_lifecycle(store.project_node("n1").events)
        assert view.state is NodeState.SUPERSEDED
        graph_edges = store._read_graph()["edges"]
        assert {"kind": "superseded-by", "src": "n1", "dst": "successor"} in graph_edges
        merge_events = [
            e for e in store.project_node("n1").events if e.type == "merge_candidate"
        ]
        assert merge_events[0].data["sha"] == "deadbeef123"
        assert merge_events[0].reconstructed is True

    def test_apply_tokens_freetext_target_is_finding_not_edge(self, store):
        body = "SUPERSEDED_BY(plan 004 U11 scorer rework)"
        applied, findings = apply_tokens(store, "n1", harvest_tokens(body))
        assert any(f.kind == "unrepresentable-target" for f in findings)


class TestIngest:
    def test_ingest_marks_reconstructed_and_transcribed(self, store):
        events, findings = ingest_reconstructed(
            store,
            [
                {
                    "node": "n1",
                    "type": "ledger_entry",
                    "ts": "2026-07-10T00:00:00.000000Z",
                    "data": {"title": "Goal resume"},
                    "source_refs": ["plan000.md#L223"],
                }
            ],
        )
        assert findings == []
        (event,) = events
        assert event.reconstructed is True
        assert event.inferred_ordinal is True
        assert event.provenance == "ledger-transcribed"
        assert event.authority is Authority.CLAIM
        assert event.source_refs == ("plan000.md#L223",)

    def test_missing_prompt_field_stays_absent(self, store):
        events, _ = ingest_reconstructed(
            store,
            [
                {
                    "node": "n1",
                    "type": "dispatch_attempted",
                    "ts": "2026-07-10T00:00:00.000000Z",
                    "data": {"lane": "241", "attempt": 1},
                }
            ],
        )
        assert "prompt" not in events[0].data
        assert events[0].emitter_verb == "orch reconstruct ingest"
        assert logical_dispatches(events) == ()

    def test_correction_class_validated(self, store):
        good, findings = ingest_reconstructed(
            store,
            [
                {
                    "node": "n1",
                    "type": "correction",
                    "ts": "2026-07-12T00:00:00.000000Z",
                    "correction_class": "re-adjudication-of-standing-evidence",
                    "data": {"note": "KORREKTUR"},
                },
                {
                    "node": "n1",
                    "type": "correction",
                    "ts": "2026-07-12T00:00:00.000000Z",
                    "correction_class": "vibes",
                    "data": {},
                },
            ],
        )
        assert len(good) == 1
        assert (
            good[0].data["correction_class"] == "re-adjudication-of-standing-evidence"
        )
        assert len(findings) == 1
        assert "correction_class" in findings[0].detail

    def test_unrepresentable_items_surface_as_findings_not_drops(self, store):
        events, findings = ingest_reconstructed(
            store,
            [
                {"type": "ledger_entry", "ts": "2026-07-10T00:00:00.000000Z"},
                {"node": "ghost", "type": "x", "ts": "2026-07-10T00:00:00.000000Z"},
                {"node": "n1", "type": "ok", "ts": "2026-07-10T00:00:00.000000Z"},
            ],
        )
        assert len(events) == 1
        assert len(findings) == 2
        assert all(f.kind == "schema-unrepresentable" for f in findings)

    def test_dateless_item_is_a_finding_never_a_fabricated_now(self, store):
        events, findings = ingest_reconstructed(
            store, [{"node": "n1", "type": "ledger_entry"}]
        )
        assert events == []
        assert "ts" in findings[0].detail

    def test_blocking_historic_evidence_cannot_be_reconstructed_as_solved(self, store):
        events, findings = ingest_reconstructed(
            store,
            [
                {
                    "node": "n1",
                    "type": "ledger_entry",
                    "ts": "2026-07-10T00:00:00.000000Z",
                    "data": {
                        "title": "P8-U15 BLOCKING",
                        "mapping_note": "probe-confirmed fail-opens, parked post-CU7",
                    },
                },
                {
                    "node": "n1",
                    "type": "state",
                    "ts": "2026-07-10T00:01:00.000000Z",
                    "data": {"to": "solved", "reason": "SATISFIED-BY"},
                },
            ],
        )

        assert [event.type for event in events] == ["ledger_entry"]
        assert len(findings) == 1
        assert "conflicts with historic" in findings[0].detail
        assert "blocking_conflict_adjudication" in findings[0].detail


class TestJobReread:
    class StubClient:
        def __init__(self, state=None, fail=False):
            self._state, self._fail = state, fail

        def state(self, job_id):
            if self._fail:
                raise OSError("404")
            return self._state

    def test_surviving_record_upgrades_to_primary_reread(self, store):
        event = reread_job(
            store,
            "n1",
            job_id="j1",
            client=self.StubClient({"state": "done", "exit_code": 0}),
        )
        assert event.authority is Authority.VERIFIED
        assert event.provenance == "primary-reread"
        assert event.data["state"] == "done"

    def test_gone_record_stays_ledger_transcribed(self, store):
        event = reread_job(store, "n1", job_id="j1", client=self.StubClient(fail=True))
        assert event is None
        gone = [
            e for e in store.project_node("n1").events if e.type == "job_record_gone"
        ]
        assert gone and gone[0].authority is Authority.CLAIM


class TestGitlog:
    def test_merge_commits_from_a_real_tiny_repo(self, tmp_path):
        repo = tmp_path / "repo"
        repo.mkdir()

        def git(*args):
            subprocess.run(
                ["git", "-C", str(repo), *args],
                check=True,
                capture_output=True,
                env={
                    "GIT_AUTHOR_NAME": "t",
                    "GIT_AUTHOR_EMAIL": "t@t",
                    "GIT_COMMITTER_NAME": "t",
                    "GIT_COMMITTER_EMAIL": "t@t",
                    "PATH": "/usr/bin:/bin",
                },
            )

        git("init", "-b", "main")
        (repo / "a.txt").write_text("a")
        git("add", "a.txt")
        git("commit", "-m", "base")
        git("checkout", "-b", "feature")
        (repo / "b.txt").write_text("b")
        git("add", "b.txt")
        git("commit", "-m", "feat: b")
        git("checkout", "main")
        git("merge", "--no-ff", "feature", "-m", "merge feature into main")

        merges = merge_commits(repo)
        assert len(merges) == 1
        assert merges[0].subject == "merge feature into main"
        assert len(merges[0].sha) == 40
        assert merges[0].ts.endswith("Z")
