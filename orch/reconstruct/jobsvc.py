"""Job-record re-read: upgrade ledger-transcribed facts to primary-reread.

A surviving Mini job record re-read at reconstruction time yields a
verified event with primary-reread provenance. A gone record is recorded
loudly as a claim; the ledger-transcribed fact keeps its weaker
provenance and can never satisfy a verified-gate predicate (P18).
"""

from __future__ import annotations

from orch.schema import Authority, Event, Provenance
from orch.store import Store


def reread_job(
    store: Store,
    node: str,
    *,
    job_id: str,
    client,
    author: str = "reconstructor",
) -> Event | None:
    try:
        raw = client.state(job_id)
    except Exception as exc:
        _record_gone(store, node, job_id=job_id, error=str(exc), author=author)
        return None
    if not isinstance(raw, dict) or "state" not in raw:
        _record_gone(
            store, node, job_id=job_id,
            error=f"state record carries no 'state' field: {raw!r}", author=author,
        )
        return None
    data = {"job_id": job_id, "state": raw["state"]}
    # exit_code is optional in the record; absent stays absent
    if "exit_code" in raw:
        data["exit_code"] = raw["exit_code"]
    return store.append(
        node=node,
        event_type="job_record_reread",
        author=author,
        authority=Authority.VERIFIED,
        emitter_verb="orch reconstruct jobs",
        provenance=Provenance.PRIMARY_REREAD,
        reconstructed=True,
        data=data,
    )


def _record_gone(
    store: Store, node: str, *, job_id: str, error: str, author: str
) -> None:
    store.append(
        node=node,
        event_type="job_record_gone",
        author=author,
        authority=Authority.CLAIM,
        reconstructed=True,
        data={"job_id": job_id, "error": error},
    )
