"""Job-service wrapper: two-step read, evidence from primaries only."""

import json

import pytest

from orch.evidence import EvidenceStatus, MergeEvidenceError, evaluate_stage
from orch.graph import spawn
import argparse

from orch import cli
from orch import jobs as jobs_module
from orch.jobs import (
    MINI_API_BASE_URL,
    JobServiceClient,
    JobServiceError,
    job_api_source,
    poll_job,
    resolve_job_api,
    resolve_job_api_layered,
    submit_job,
)
from orch.lifecycle import NodeState
from orch.schema import Authority
from orch.store import Store

SENTINEL = "22 passed, 1 skipped"
GATE_SPEC = {"type": "job_gate", "sentinel_exact": SENTINEL}
SHA = "a" * 40


class FakeHttp:
    """Injectable transport keyed on (method, path suffix)."""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, method, url, payload=None, *, timeout=None, token=None):
        self.calls.append((method, url, payload))
        for (m, suffix), response in self.responses.items():
            if m == method and url.endswith(suffix):
                if isinstance(response, Exception):
                    raise response
                return response
        raise AssertionError(f"unexpected request {method} {url}")


@pytest.fixture
def store(tmp_path) -> Store:
    s = Store.init("proj", root_base=tmp_path / "orchestrate")
    spawn(s, "n1", initial_state=NodeState.DISPATCHABLE)
    return s


def client_with(responses) -> tuple[JobServiceClient, FakeHttp]:
    http = FakeHttp(responses)
    return JobServiceClient(http=http), http


def submitted(store, responses):
    responses = {("POST", "/api/jobs"): {"job_id": "j42"}, **responses}
    client, http = client_with(responses)
    submit_job(
        store, "n1", stage="gate", spec={"name": "smoke"},
        tree_sha=SHA, purpose="recall gate", client=client,
    )
    return client, http


class TestResolveJobApi:
    """U4: job-service endpoint resolves ORCH_JOB_API env > project
    .orchestration/config.json job_api > shipped MINI_API_BASE_URL."""

    def _write_config(self, cwd, payload):
        d = cwd / ".orchestration"
        d.mkdir(parents=True, exist_ok=True)
        (d / "config.json").write_text(json.dumps(payload), encoding="utf-8")

    def test_env_override_wins(self, tmp_path):
        assert (
            resolve_job_api(tmp_path, {"ORCH_JOB_API": "http://env:1"})
            == "http://env:1"
        )

    def test_project_config_job_api(self, tmp_path):
        proj = tmp_path / "repo"
        proj.mkdir()
        self._write_config(proj, {"job_api": "http://proj:2"})
        assert resolve_job_api(proj, {}) == "http://proj:2"

    def test_default_when_nothing_set(self, tmp_path):
        work = tmp_path / "nowhere"
        work.mkdir()
        assert resolve_job_api(work, {}) == MINI_API_BASE_URL

    def test_config_without_job_api_falls_to_default(self, tmp_path):
        proj = tmp_path / "repo"
        proj.mkdir()
        self._write_config(proj, {"store": "/some/store"})  # store only, no job_api
        assert resolve_job_api(proj, {}) == MINI_API_BASE_URL

    def test_env_wins_over_project(self, tmp_path):
        proj = tmp_path / "repo"
        proj.mkdir()
        self._write_config(proj, {"job_api": "http://proj:2"})
        assert (
            resolve_job_api(proj, {"ORCH_JOB_API": "http://env:1"}) == "http://env:1"
        )

    def test_malformed_config_fails_closed(self, tmp_path):
        proj = tmp_path / "repo"
        d = proj / ".orchestration"
        d.mkdir(parents=True)
        (d / "config.json").write_text("{not json", encoding="utf-8")
        with pytest.raises(JobServiceError):
            resolve_job_api(proj, {})

    def test_job_api_wrong_type_fails_closed(self, tmp_path):
        proj = tmp_path / "repo"
        proj.mkdir()
        self._write_config(proj, {"job_api": 42})
        with pytest.raises(JobServiceError):
            resolve_job_api(proj, {})

    @pytest.mark.parametrize(
        "value",
        [
            "   ",
            "jobs:9100",
            "ftp://jobs:21",
            "http://jobs?q=1",
            "http://jobs:0",
            "http://jobs:65536",
            "http://[::::]:9100",
        ],
    )
    def test_project_job_api_requires_urllib_safe_http_base(
        self, tmp_path, value
    ):
        proj = tmp_path / "repo"
        proj.mkdir()
        self._write_config(proj, {"job_api": value})

        with pytest.raises(JobServiceError, match="job_api"):
            resolve_job_api(proj, {})

    @pytest.mark.parametrize("value", ["", "   ", "not-a-url", "file:///tmp/x"])
    def test_present_invalid_env_job_api_fails_closed(self, tmp_path, value):
        with pytest.raises(JobServiceError, match="ORCH_JOB_API"):
            resolve_job_api(tmp_path, {"ORCH_JOB_API": value})

    def test_legacy_empty_job_api_sentinel_falls_to_default(self, tmp_path):
        proj = tmp_path / "repo"
        proj.mkdir()
        self._write_config(proj, {"job_api": ""})

        assert resolve_job_api(proj, {}) == MINI_API_BASE_URL

    @pytest.mark.parametrize(
        "payload",
        [
            {"job_api": "http://proj:2", "unknown": True},
            {"job_api": "http://proj:2", "max_lanes": False},
            {"job_api": "http://proj:2", "lane_stale_seconds": -1},
        ],
    )
    def test_invalid_composite_peer_field_fails_closed(self, tmp_path, payload):
        proj = tmp_path / "repo"
        proj.mkdir()
        self._write_config(proj, payload)
        with pytest.raises(JobServiceError, match="config.json"):
            resolve_job_api(proj, {})

    def test_unversioned_combined_v1_config_is_accepted(self, tmp_path):
        proj = tmp_path / "repo"
        proj.mkdir()
        self._write_config(
            proj,
            {
                "store": "/store",
                "job_api": "http://proj:2",
                "max_lanes": 3,
                "lane_stale_seconds": 60,
            },
        )
        assert resolve_job_api(proj, {}) == "http://proj:2"

    def test_job_api_source_reports_layer(self, tmp_path):
        proj = tmp_path / "repo"
        proj.mkdir()
        assert job_api_source(proj, {"ORCH_JOB_API": "http://e:1"}) == "env"
        self._write_config(proj, {"job_api": "http://p:2"})
        assert job_api_source(proj, {}) == "project"
        empty = tmp_path / "empty"
        empty.mkdir()
        assert job_api_source(empty, {}) == "default"

    def test_layer_and_value_resolve_from_one_result(self, tmp_path):
        proj = tmp_path / "repo"
        proj.mkdir()
        self._write_config(proj, {"job_api": "http://project:2"})

        assert resolve_job_api_layered(proj, {}) == (
            "project",
            "http://project:2",
        )


class TestJobClientCliSeam:
    """The real CLI seam: _job_client wires --api (explicit wins) through
    resolve_job_api (env > project > default) when --api is omitted."""

    def test_explicit_api_wins(self, tmp_path, monkeypatch):
        monkeypatch.delenv("ORCH_JOB_API", raising=False)
        monkeypatch.chdir(tmp_path)
        client = cli._job_client(argparse.Namespace(api="http://explicit:9"))
        assert client._base_url == "http://explicit:9"

    def test_resolves_project_when_api_omitted(self, tmp_path, monkeypatch):
        monkeypatch.delenv("ORCH_JOB_API", raising=False)
        proj = tmp_path / "repo"
        (proj / ".orchestration").mkdir(parents=True)
        (proj / ".orchestration" / "config.json").write_text(
            json.dumps({"job_api": "http://proj:2"}), encoding="utf-8"
        )
        monkeypatch.chdir(proj)
        client = cli._job_client(argparse.Namespace(api=None))
        assert client._base_url == "http://proj:2"

    def test_parsed_job_handler_looks_up_facade_patch_at_execution(
        self, store, monkeypatch
    ):
        class FacadePatchObserved(RuntimeError):
            pass

        def patched_job_client(args):
            raise FacadePatchObserved

        args = cli.build_parser().parse_args(
            [
                "job",
                "poll",
                "n1",
                "--stage",
                "gate",
                "--store",
                str(store.root),
            ]
        )
        monkeypatch.setattr(cli, "_job_client", patched_job_client)

        with pytest.raises(FacadePatchObserved):
            args.func(args)


class TestClient:
    @pytest.mark.parametrize("value", ["", "jobs:9100", "https://jobs/#frag"])
    def test_invalid_base_url_is_typed(self, value):
        with pytest.raises(JobServiceError, match="base_url"):
            JobServiceClient(base_url=value)

    def test_urllib_request_construction_failure_is_typed(self, monkeypatch):
        client = JobServiceClient(base_url="http://jobs:9100")

        def fail_request(*args, **kwargs):
            raise ValueError("bad URL")

        monkeypatch.setattr(
            jobs_module.urllib.request,
            "Request",
            fail_request,
        )

        with pytest.raises(JobServiceError, match="unreachable"):
            client.state("j1")

    def test_per_job_endpoints_and_log_unwrap(self):
        client, http = client_with(
            {
                ("GET", "/api/jobs/j1/state"): {"state": "running"},
                ("GET", "/api/jobs/j1/logs?tail=200"): {"logs": "line1\nline2"},
            }
        )
        assert client.state("j1") == {"state": "running"}
        assert client.log_tail("j1", lines=200) == "line1\nline2"
        urls = [u for _, u, _ in http.calls]
        assert urls[0].endswith("/api/jobs/j1/state")
        assert urls[1].endswith("/api/jobs/j1/logs?tail=200")


class TestSubmit:
    def test_sha_width_checked_before_any_http(self, store):
        client, http = client_with({})
        with pytest.raises(MergeEvidenceError, match="41"):
            submit_job(
                store, "n1", stage="gate", spec={}, tree_sha="a" * 41,
                purpose="x", client=client,
            )
        assert http.calls == []

    def test_submit_records_job_submitted_claim(self, store):
        client, http = submitted(store, {})
        events = store.project_node("n1").events
        event = [e for e in events if e.type == "job_submitted"][-1]
        assert event.authority is Authority.CLAIM
        assert event.data["job_id"] == "j42"
        assert event.data["stage"] == "gate"
        assert event.data["tree_sha"] == SHA

    def test_submit_response_without_id_refused(self, store):
        client, _ = client_with({("POST", "/api/jobs"): {"ok": True}})
        with pytest.raises(JobServiceError, match="job id"):
            submit_job(
                store, "n1", stage="gate", spec={}, tree_sha=SHA,
                purpose="x", client=client,
            )


class TestPoll:
    def test_done_extracts_evidence_from_primaries(self, store):
        client, _ = submitted(
            store,
            {
                ("GET", "/api/jobs/j42/state"): {
                    "state": "done",
                    "wall_seconds": 42.5,
                    "ceiling_seconds": 180,
                    "kill_fired": False,
                },
                ("GET", "/api/jobs/j42/logs?tail=400"): {
                    "logs": f"...\n{SENTINEL}\nDONE\n"
                },
            },
        )
        finished = poll_job(store, "n1", stage="gate", client=client)
        assert finished is not None
        assert finished.authority is Authority.VERIFIED
        assert finished.provenance == "primary-reread"
        assert finished.emitter_verb == "orch job poll"
        assert finished.data["state"] == "done"
        assert SENTINEL in finished.data["result_lines"]
        assert finished.data["timing"] == {
            "wall_seconds": 42.5, "ceiling_seconds": 180, "kill_fired": False,
        }
        # the full two-step seam: gate predicate re-reads via the same client
        result = evaluate_stage(
            GATE_SPEC, store.project_node("n1").events,
            node="n1", stage="gate", reader=client,
        )
        assert result.status is EvidenceStatus.SATISFIED

    def test_done_without_sentinel_gate_fails_through_real_seam(self, store):
        client, _ = submitted(
            store,
            {
                ("GET", "/api/jobs/j42/state"): {"state": "done"},
                ("GET", "/api/jobs/j42/logs?tail=400"): {"logs": "DONE\n"},
            },
        )
        poll_job(store, "n1", stage="gate", client=client)
        result = evaluate_stage(
            GATE_SPEC, store.project_node("n1").events,
            node="n1", stage="gate", reader=client,
        )
        assert result.status is EvidenceStatus.FAILED

    @pytest.mark.parametrize(
        "state", ["failed", "crashed", "oom_killed", "stalled", "cancelled"]
    )
    def test_non_done_terminal_states_recorded_distinctly(self, store, state):
        client, _ = submitted(store, {("GET", "/api/jobs/j42/state"): {"state": state}})
        finished = poll_job(store, "n1", stage="gate", client=client)
        assert finished.data["state"] == state
        assert finished.data["timing"] == {"censored_by_state": state}

    @pytest.mark.parametrize(
        "state", ["failed", "crashed", "oom_killed", "stalled", "cancelled"]
    )
    def test_non_done_terminal_with_timing_fields_cannot_satisfy_measurement(
        self, store, state
    ):
        # A run that logged real wall time before failing must NOT satisfy the
        # measurement gate: the terminal state, not the duration, decides.
        client, _ = submitted(
            store,
            {
                ("GET", "/api/jobs/j42/state"): {
                    "state": state,
                    "wall_seconds": 120,
                    "ceiling_seconds": 3600,
                    "kill_fired": False,
                }
            },
        )
        finished = poll_job(store, "n1", stage="gate", client=client)
        assert finished.data["timing"] == {"censored_by_state": state}
        measurement = evaluate_stage(
            {"type": "measurement"}, store.project_node("n1").events,
            node="n1", stage="gate", reader=None,
        )
        assert measurement.status is EvidenceStatus.CENSORED

    def test_timed_out_carries_censoring_never_a_duration(self, store):
        client, _ = submitted(
            store, {("GET", "/api/jobs/j42/state"): {"state": "timed_out"}}
        )
        finished = poll_job(store, "n1", stage="gate", client=client)
        assert finished.data["timing"] == {"censored_by_state": "timed_out"}
        measurement = evaluate_stage(
            {"type": "measurement"}, store.project_node("n1").events,
            node="n1", stage="gate", reader=None,
        )
        assert measurement.status is EvidenceStatus.CENSORED

    def test_http_failure_records_unknown_never_fabricates(self, store):
        client, _ = submitted(
            store, {("GET", "/api/jobs/j42/state"): OSError("connection refused")}
        )
        assert poll_job(store, "n1", stage="gate", client=client) is None
        events = store.project_node("n1").events
        assert not any(e.type == "job_finished" for e in events)
        error = [e for e in events if e.type == "job_poll_error"][-1]
        assert error.data["outcome"] == "unknown/could-not-evaluate"

    def test_unmodeled_state_fails_closed_without_job_finished(self, store):
        client, _ = submitted(
            store, {("GET", "/api/jobs/j42/state"): {"state": "exploded"}}
        )
        assert poll_job(store, "n1", stage="gate", client=client) is None
        events = store.project_node("n1").events
        assert not any(e.type == "job_finished" for e in events)
        error = [e for e in events if e.type == "job_poll_error"][-1]
        assert error.data["outcome"] == "unmodeled-state"
        assert "exploded" in error.data["error"]

    def test_running_returns_none_without_event(self, store):
        client, _ = submitted(
            store, {("GET", "/api/jobs/j42/state"): {"state": "running"}}
        )
        assert poll_job(store, "n1", stage="gate", client=client) is None
        events = store.project_node("n1").events
        assert not any(
            e.type in ("job_finished", "job_poll_error") for e in events
        )

    def test_poll_is_idempotent_after_terminal(self, store):
        client, _ = submitted(
            store,
            {
                ("GET", "/api/jobs/j42/state"): {"state": "failed"},
            },
        )
        assert poll_job(store, "n1", stage="gate", client=client) is not None
        assert poll_job(store, "n1", stage="gate", client=client) is None
        events = store.project_node("n1").events
        assert [e.type for e in events].count("job_finished") == 1

    def test_evidence_comes_from_log_body_not_caller_claims(self, store):
        client, _ = submitted(
            store,
            {
                ("GET", "/api/jobs/j42/state"): {"state": "done"},
                ("GET", "/api/jobs/j42/logs?tail=400"): {"logs": "3 passed\n"},
            },
        )
        # a transcribed (wrong) summary claim exists; extraction must ignore it
        store.append(
            node="n1", event_type="result_summary", author="orchestrator",
            authority=Authority.CLAIM,
            data={"stage": "gate", "detail": SENTINEL},
        )
        finished = poll_job(store, "n1", stage="gate", client=client)
        assert finished.data["result_lines"] == ["3 passed"]
