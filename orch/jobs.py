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
from typing import Any, Callable, Iterable

from orch.evidence import (
    NON_TERMINAL_STATES,
    TERMINAL_STATES,
    _latest_bound_job,
    validate_tip_sha,
)
from orch.schema import Authority, Event, OrchError, Provenance
from orch.store import Store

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
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise JobServiceError(f"job service {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise JobServiceError(f"job service unreachable: {exc}") from exc
    if not raw:
        return {}
    return json.loads(raw)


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
        self._base_url = base_url.rstrip("/")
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
    if state == "timed_out":
        # a timeout is a distinct provenance state, never a duration (P10)
        data["timing"] = {"censored_by_state": "timed_out"}
    elif all(k in raw for k in ("wall_seconds", "ceiling_seconds", "kill_fired")):
        data["timing"] = {
            "wall_seconds": raw["wall_seconds"],
            "ceiling_seconds": raw["ceiling_seconds"],
            "kill_fired": raw["kill_fired"],
        }
    if state == "done":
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


def poll_until_terminal(
    store: Store,
    node: str,
    *,
    stage: str,
    client: JobServiceClient,
    interval_seconds: float = 30.0,
    max_wait_seconds: float = 3600.0,
    sleep: Callable[[float], None] | None = None,
    author: str = "wrapper",
) -> Event | None:
    """Convenience loop over poll_job; bounded, injectable sleep."""
    import time as _time

    sleeper = sleep if sleep is not None else _time.sleep
    waited = 0.0
    while waited <= max_wait_seconds:
        finished = poll_job(store, node, stage=stage, client=client, author=author)
        if finished is not None:
            return finished
        events = store.project_node(node).events
        job_id = _latest_bound_job(events, stage)
        for event in reversed(events):
            if event.type == "job_finished" and (event.data or {}).get("job_id") == job_id:
                return None  # recorded by a concurrent poller
        sleeper(interval_seconds)
        waited += interval_seconds
    return None
