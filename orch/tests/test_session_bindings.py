"""Hook-visible cmux session bindings are private, atomic, and exact."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from orch.dispatch_policy import DispatchPolicy
from orch.session_bindings import (
    SessionBindingError,
    bind_worker_session,
    resolve_session_binding,
    revoke_session_binding,
)


def _store(tmp_path: Path):
    root = tmp_path / "store"
    root.mkdir()
    meta = root / "meta.json"
    meta.write_text(json.dumps({"project": "proj"}), encoding="utf-8")
    return SimpleNamespace(root=root, meta_path=meta)


def _lease(tmp_path: Path, *, lease_id: str = "lease-one"):
    checkout = tmp_path / "checkout"
    checkout.mkdir(exist_ok=True)
    return SimpleNamespace(
        project="proj",
        workspace="workspace:77",
        surface="surface:241",
        lane="241",
        session_id="session-241",
        launch_id="launch-241",
        lease_id=lease_id,
        stage="impl",
        checkout_path=checkout,
        orch_executable=tmp_path / "plugin" / "bin" / "orch",
        policy=DispatchPolicy(
            source_file_ceiling=3,
            permitted_checkout_paths=(checkout,),
            browser_authority="deny",
        ),
    )


def _env(tmp_path: Path) -> dict[str, str]:
    return {
        "ORCH_SESSION_BINDINGS_DIR": str(tmp_path / "bindings"),
        "CMUX_WORKSPACE_ID": "workspace:77",
        "CMUX_SURFACE_ID": "surface:241",
    }


def test_binding_resolves_from_cmux_identity_before_worker_env_exists(tmp_path):
    store = _store(tmp_path)
    lease = _lease(tmp_path)
    env = _env(tmp_path)

    published = bind_worker_session(store, lease, environ=env)
    resolved = resolve_session_binding(env)

    assert resolved == published
    assert resolved.environment["ORCH_LANE"] == "241"
    assert resolved.environment["ORCH_LEASE_ID"] == "lease-one"
    assert json.loads(resolved.environment["ORCH_DISPATCH_POLICY"])[
        "source_file_ceiling"
    ] == 3
    binding_file = next((tmp_path / "bindings").glob("*.json"))
    assert binding_file.stat().st_mode & 0o077 == 0


def test_live_surface_binding_cannot_be_replaced_and_explicit_env_must_match(
    tmp_path,
):
    store = _store(tmp_path)
    env = _env(tmp_path)
    bind_worker_session(store, _lease(tmp_path), environ=env)

    with pytest.raises(SessionBindingError, match="already bound"):
        bind_worker_session(
            store, _lease(tmp_path, lease_id="lease-two"), environ=env
        )
    with pytest.raises(SessionBindingError, match="runtime lane identity"):
        resolve_session_binding(env | {"ORCH_LANE": "copied"})


def test_exact_terminal_safe_revocation_is_idempotent(tmp_path):
    store = _store(tmp_path)
    lease = _lease(tmp_path)
    env = _env(tmp_path)
    bind_worker_session(store, lease, environ=env)

    revoked = revoke_session_binding(
        workspace=lease.workspace,
        surface=lease.surface,
        lease_id=lease.lease_id,
        reason="positively_unsent",
        environ=env,
    )
    repeated = revoke_session_binding(
        workspace=lease.workspace,
        surface=lease.surface,
        lease_id=lease.lease_id,
        reason="positively_unsent",
        environ=env,
    )

    assert revoked == repeated
    assert resolve_session_binding(env) is None
    with pytest.raises(SessionBindingError, match="not 'lease-other'"):
        revoke_session_binding(
            workspace=lease.workspace,
            surface=lease.surface,
            lease_id="lease-other",
            reason="worker_terminal",
            environ=env,
        )


def test_same_binding_publication_is_atomic_and_idempotent(tmp_path):
    store = _store(tmp_path)
    lease = _lease(tmp_path)
    env = _env(tmp_path)

    with ThreadPoolExecutor(max_workers=4) as executor:
        records = tuple(
            executor.map(
                lambda _index: bind_worker_session(store, lease, environ=env),
                range(4),
            )
        )

    assert all(record == records[0] for record in records)
    assert records[0].generation == 1
    assert resolve_session_binding(env) == records[0]


def test_expired_present_binding_fails_closed(tmp_path, monkeypatch):
    store = _store(tmp_path)
    lease = _lease(tmp_path)
    env = _env(tmp_path)
    start = datetime(2026, 7, 19, tzinfo=timezone.utc)
    monkeypatch.setattr("orch.session_bindings._now", lambda: start)
    bind_worker_session(store, lease, environ=env, ttl_seconds=1)
    monkeypatch.setattr(
        "orch.session_bindings._now", lambda: start + timedelta(seconds=2)
    )

    with pytest.raises(SessionBindingError, match="expired"):
        resolve_session_binding(env)


def test_symlinked_registry_root_is_refused(tmp_path):
    store = _store(tmp_path)
    lease = _lease(tmp_path)
    actual = tmp_path / "actual"
    actual.mkdir()
    linked = tmp_path / "linked"
    linked.symlink_to(actual, target_is_directory=True)
    env = _env(tmp_path) | {"ORCH_SESSION_BINDINGS_DIR": str(linked)}

    with pytest.raises(SessionBindingError):
        bind_worker_session(store, lease, environ=env)
    assert list(actual.iterdir()) == []
