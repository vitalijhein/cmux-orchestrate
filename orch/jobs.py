"""Mini Job Service client and wrapper: evidence machine-read from primaries.

Thin, self-owned client (stdlib urllib) against the sanctioned per-job
endpoints (``/api/jobs/<id>/state``, ``/api/jobs/<id>/logs?tail=``);
never the full job list. The wrapper's two-step read: terminality from
``state``, evidence extracted from the re-read log at poll time. Caller-
supplied summaries never enter the evidence (P16: result summaries are
non-authoritative by design; ``poll_job`` accepts none).
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Callable, Iterable

from orch.config_contract import (
    ConfigContractError,
    load_config_document,
    parse_config_document,
)
from orch.evidence import (
    NON_TERMINAL_STATES,
    TERMINAL_STATES,
    _latest_bound_job,
    validate_tip_sha,
)
from orch.schema import Authority, Event, OrchError, Provenance
from orch.store import Store
from orch.store_resolve import nearest_project_config_path

MINI_API_BASE_URL = "http://100.76.235.13:9100"
DEFAULT_LOG_TAIL_LINES = 400
_MAX_RESULT_LINES = 20

# Lines worth keeping as extracted evidence: result counts and gate markers.
_RESULT_LINE_RE = re.compile(
    r"(\b\d+ (passed|failed|skipped|error|errors)\b|NO-?GO|GATE|RECALL)", re.IGNORECASE
)

HttpFn = Callable[..., Any]


class JobServiceError(OrchError):
    pass


def _validate_job_api(value: object, *, source: str) -> str:
    """Validate every URL source against the canonical config contract."""

    try:
        parsed = parse_config_document(
            {"schema_version": 1, "job_api": value}, source=source
        )
    except ConfigContractError as exc:
        raise JobServiceError(str(exc)) from exc
    assert parsed.model.job_api is not None
    return parsed.model.job_api


def _read_job_api_field(path: Path) -> str | None:
    """The ``job_api`` string from a project ``.orchestration/config.json`` (the
    same file the store binding lives in), or None when the field is absent.
    Raises JobServiceError on an unreadable / non-object / wrong-typed file:
    a torn config fails closed, never silently masked by the default (RULE 1)."""
    try:
        job_api = load_config_document(path).model.job_api
    except ConfigContractError as exc:
        raise JobServiceError(str(exc)) from exc
    return job_api


def resolve_job_api_layered(cwd: Path, env: Mapping[str, str]) -> tuple[str, str]:
    """``(source, value)`` for the job-service base URL in a SINGLE walk+read.
    Precedence, highest first: ``ORCH_JOB_API`` env, then the ``job_api`` field of
    the nearest ``.orchestration/config.json`` up-tree, then MINI_API_BASE_URL.

    The single definition of the job-api precedence: ``job_api_source`` and
    ``resolve_job_api`` are thin projections of this, so the label the surface
    prints and the URL the client uses come from ONE read, never two independent
    re-resolves that could disagree or crash on a file changed mid-resolve. A
    missing override falls to the default (an absent endpoint is a config gap,
    not a safety fact); a present-but-malformed config fails closed (R6)."""
    if "ORCH_JOB_API" in env:
        return "env", _validate_job_api(
            env["ORCH_JOB_API"], source="ORCH_JOB_API"
        )
    project = nearest_project_config_path(cwd)
    if project is not None:
        job_api = _read_job_api_field(project)  # raises on malformed (fail-closed)
        if job_api:
            return "project", job_api
    return "default", MINI_API_BASE_URL


def job_api_source(cwd: Path, env: Mapping[str, str]) -> str:
    """Which layer ``resolve_job_api`` draws from: ``'env'``, ``'project'``, or
    ``'default'`` (thin projection of ``resolve_job_api_layered``)."""
    return resolve_job_api_layered(cwd, env)[0]


def resolve_job_api(cwd: Path, env: Mapping[str, str]) -> str:
    """The job-service base URL for a session at ``cwd`` (thin projection of
    ``resolve_job_api_layered``)."""
    return resolve_job_api_layered(cwd, env)[1]


def _urllib_http(
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
    *,
    timeout: float = 15.0,
    token: str | None = None,
) -> Any:
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        request = urllib.request.Request(
            url, data=body, headers=headers, method=method
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise JobServiceError(f"job service {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise JobServiceError(f"job service unreachable: {exc}") from exc
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise JobServiceError(
            f"job service returned a non-JSON body ({len(raw)} bytes): {exc}"
        ) from exc


class JobServiceClient:
    """Implements the evidence JobReader protocol against the Mini."""

    def __init__(
        self,
        base_url: str = MINI_API_BASE_URL,
        *,
        token: str | None = None,
        timeout_seconds: float = 15.0,
        http: HttpFn | None = None,
    ) -> None:
        self._base_url = _validate_job_api(
            base_url, source="JobServiceClient.base_url"
        ).rstrip("/")
        self._token = token if token is not None else os.environ.get("MONITOR_TOKEN")
        self._timeout_seconds = timeout_seconds
        self._http = http if http is not None else _urllib_http

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        return self._http(
            method,
            f"{self._base_url}{path}",
            payload,
            timeout=self._timeout_seconds,
            token=self._token,
        )

    def submit(self, spec: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/jobs", spec)

    def state(self, job_id: str) -> dict[str, Any]:
        return self._request("GET", f"/api/jobs/{job_id}/state")

    def log_tail(self, job_id: str, lines: int = DEFAULT_LOG_TAIL_LINES) -> str:
        payload = self._request("GET", f"/api/jobs/{job_id}/logs?tail={lines}")
        if isinstance(payload, dict):
            return str(payload.get("logs", ""))
        return str(payload)


# ---- wrapper verbs -----------------------------------------------------------


def submit_job(
    store: Store,
    node: str,
    *,
    stage: str,
    spec: dict[str, Any],
    tree_sha: str,
    purpose: str,
    client: JobServiceClient,
    author: str = "wrapper",
) -> str:
    tree_sha = validate_tip_sha(tree_sha)  # width-first, before any HTTP
    record = client.submit(spec)
    # the JobRecord's canonical field is job_id (dashboard.md API reference)
    if not isinstance(record, dict) or "job_id" not in record:
        raise JobServiceError(f"submit response carries no job id: {record!r}")
    job_id = str(record["job_id"])
    store.append(
        node=node,
        event_type="job_submitted",
        author=author,
        authority=Authority.CLAIM,
        data={"job_id": job_id, "stage": stage, "purpose": purpose, "tree_sha": tree_sha},
    )
    return job_id


def _extract_result_lines(log: str) -> list[str]:
    lines = [
        line.strip()
        for line in log.splitlines()
        if line.strip() and _RESULT_LINE_RE.search(line)
    ]
    return lines[-_MAX_RESULT_LINES:]


def _record_poll_error(
    store: Store, node: str, *, stage: str, job_id: str, outcome: str, error: str,
    author: str,
) -> None:
    store.append(
        node=node,
        event_type="job_poll_error",
        author=author,
        authority=Authority.CLAIM,
        data={"job_id": job_id, "stage": stage, "outcome": outcome, "error": error},
    )


def poll_job(
    store: Store,
    node: str,
    *,
    stage: str,
    client: JobServiceClient,
    author: str = "wrapper",
) -> Event | None:
    """Poll the bound job once; record job_finished on terminal state.

    Returns the job_finished event when a terminal state was recorded
    (now or earlier -> idempotent None), None while non-terminal or when
    the poll could not evaluate (recorded loudly, never fabricated).
    """
    events = store.project_node(node).events
    job_id = _latest_bound_job(events, stage)
    if job_id is None:
        raise JobServiceError(f"no job bound to stage {stage!r} of {node!r}")
    for event in reversed(events):
        if event.type == "job_finished" and (event.data or {}).get("job_id") == job_id:
            return None  # already recorded; idempotent

    try:
        raw = client.state(job_id)
    except Exception as exc:
        _record_poll_error(
            store, node, stage=stage, job_id=job_id,
            outcome="unknown/could-not-evaluate", error=str(exc), author=author,
        )
        return None
    if not isinstance(raw, dict) or "state" not in raw:
        _record_poll_error(
            store, node, stage=stage, job_id=job_id,
            outcome="unknown/could-not-evaluate",
            error=f"state record carries no 'state' field: {raw!r}", author=author,
        )
        return None
    state = raw["state"]
    if state in NON_TERMINAL_STATES:
        return None
    if state not in TERMINAL_STATES:
        _record_poll_error(
            store, node, stage=stage, job_id=job_id,
            outcome="unmodeled-state",
            error=f"unmodeled job state {state!r}; failing closed", author=author,
        )
        return None

    data: dict[str, Any] = {"job_id": job_id, "stage": stage, "state": state}
    if state == "done":
        if all(k in raw for k in ("wall_seconds", "ceiling_seconds", "kill_fired")):
            data["timing"] = {
                "wall_seconds": raw["wall_seconds"],
                "ceiling_seconds": raw["ceiling_seconds"],
                "kill_fired": raw["kill_fired"],
            }
        try:
            log = client.log_tail(job_id)
        except Exception as exc:
            _record_poll_error(
                store, node, stage=stage, job_id=job_id,
                outcome="unknown/could-not-evaluate",
                error=f"terminal state read but log re-read failed: {exc}",
                author=author,
            )
            return None
        data["result_lines"] = _extract_result_lines(log)
    else:
        # A non-done terminal state (timed_out / failed / crashed / oom_killed /
        # stalled / cancelled) is a distinct provenance state, never a duration:
        # censor by the terminal state itself so the measurement gate fails
        # closed instead of reading a failed run's wall time as a pass (P10,
        # RULE 1). Real timing is recorded only for a done run.
        data["timing"] = {"censored_by_state": state}

    finished = store.append(
        node=node,
        event_type="job_finished",
        author=author,
        authority=Authority.VERIFIED,
        emitter_verb="orch job poll",
        provenance=Provenance.PRIMARY_REREAD,
        data=data,
    )
    if "timing" in data:
        store.append(
            node=node,
            event_type="measurement",
            author=author,
            authority=Authority.CLAIM,
            data={"stage": stage, **data["timing"]},
        )
    return finished
