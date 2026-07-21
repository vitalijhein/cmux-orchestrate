"""Private runtime bindings from cmux session identity to execution leases.

Fleet publishes a binding before it sends task text.  Claude hooks can then
resolve the lease and policy from cmux's process-owned workspace/surface
identity even though an already-running agent process cannot receive new
environment variables.  One surface has at most one live lease binding.
"""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
from typing import TYPE_CHECKING, Any, Iterator

from orch.private_files import atomic_write_text, pin_parent

if TYPE_CHECKING:
    from orch.leases import ExecutionLease
    from orch.store import Store


SCHEMA_VERSION = 1
DEFAULT_TTL_SECONDS = 7 * 24 * 60 * 60
_REVOCATION_REASONS = frozenset(
    {
        "positively_unsent",
        "worker_terminal",
        "operator_superseded",
        "pre_dispatch_abort",
    }
)


class SessionBindingError(RuntimeError):
    """A runtime binding is missing, unsafe, conflicting, or expired."""


@dataclass(frozen=True)
class SessionBinding:
    workspace: str
    surface: str
    lane: str
    session_id: str
    launch_id: str
    store_root: Path
    lease_id: str
    stage: str
    checkout_path: Path
    orch_executable: Path
    policy: dict[str, object]
    generation: int
    bound_at: str
    expires_at: str
    active: bool = True
    revoked_at: str | None = None
    revocation_reason: str | None = None

    def to_mapping(self) -> dict[str, object]:
        payload = asdict(self)
        payload["schema_version"] = SCHEMA_VERSION
        for key in ("store_root", "checkout_path", "orch_executable"):
            payload[key] = str(payload[key])
        return payload

    @property
    def environment(self) -> dict[str, str]:
        """Exact compatibility carrier for the worker CLI and legacy hooks."""
        return {
            "ORCH_STORE": str(self.store_root),
            "ORCH_LEASE_ID": self.lease_id,
            "ORCH_LANE": self.lane,
            "ORCH_SESSION_ID": self.session_id,
            "ORCH_DISPATCH_POLICY": json.dumps(
                self.policy, sort_keys=True, separators=(",", ":")
            ),
            "CMUX_WORKSPACE_ID": self.workspace,
            "CMUX_SURFACE_ID": self.surface,
        }


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _timestamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_timestamp(value: str, *, field: str) -> datetime:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise SessionBindingError(f"session binding {field} is invalid") from exc


def bindings_root(environ: Mapping[str, str] | None = None) -> Path:
    source = os.environ if environ is None else environ
    explicit = source.get("ORCH_SESSION_BINDINGS_DIR")
    if explicit:
        root = Path(explicit).expanduser()
    elif source.get("CLAUDE_PLUGIN_DATA"):
        root = Path(source["CLAUDE_PLUGIN_DATA"]).expanduser() / "session-bindings"
    else:
        root = Path.home() / ".local" / "state" / "cmux-orchestrate" / "session-bindings"
    if not root.is_absolute():
        raise SessionBindingError("session binding root must be an absolute path")
    return Path(os.path.normpath(root))


def _identity_key(workspace: str, surface: str) -> str:
    if not workspace or not surface:
        raise SessionBindingError("cmux workspace and surface identity are required")
    return hashlib.sha256(f"{workspace}\0{surface}".encode()).hexdigest()


def _paths(
    workspace: str,
    surface: str,
    *,
    environ: Mapping[str, str] | None,
) -> tuple[Path, Path]:
    root = bindings_root(environ)
    key = _identity_key(workspace, surface)
    return root / f"{key}.json", root / f"{key}.lock"


def _validate_private_regular(metadata: os.stat_result, *, label: str) -> None:
    if (
        not stat.S_ISREG(metadata.st_mode)
        or metadata.st_uid != os.getuid()
        or metadata.st_mode & 0o077
    ):
        raise SessionBindingError(f"{label} must be a private owner-controlled file")


@contextmanager
def _locked(path: Path) -> Iterator[None]:
    pinned = None
    fd = -1
    try:
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW
        # Concurrent first publication can race while the private registry
        # directory is being created. Re-pin that directory on the transient
        # ENOENT rather than weakening the descriptor-relative open.
        for _attempt in range(3):
            pinned = pin_parent(path, create=True, label="session binding lock")
            try:
                fd = os.open(pinned.name, flags, 0o600, dir_fd=pinned.fd)
                break
            except FileNotFoundError:
                pinned.close()
                pinned = None
        if fd < 0 or pinned is None:
            raise FileNotFoundError(path)
        os.fchmod(fd, 0o600)
        _validate_private_regular(os.fstat(fd), label="session binding lock")
        fcntl.flock(fd, fcntl.LOCK_EX)
    except OSError as exc:
        if fd >= 0:
            os.close(fd)
        if pinned is not None:
            pinned.close()
        raise SessionBindingError(f"cannot lock session binding registry: {exc}") from exc
    try:
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
            pinned.close()


def _binding_from_mapping(payload: Any) -> SessionBinding:
    if not isinstance(payload, dict) or payload.get("schema_version") != SCHEMA_VERSION:
        raise SessionBindingError("session binding schema is unsupported")
    expected = {
        "schema_version",
        "workspace",
        "surface",
        "lane",
        "session_id",
        "launch_id",
        "store_root",
        "lease_id",
        "stage",
        "checkout_path",
        "orch_executable",
        "policy",
        "generation",
        "bound_at",
        "expires_at",
        "active",
        "revoked_at",
        "revocation_reason",
    }
    if set(payload) != expected:
        raise SessionBindingError("session binding has an incomplete or open payload")
    string_fields = (
        "workspace",
        "surface",
        "lane",
        "session_id",
        "launch_id",
        "store_root",
        "lease_id",
        "stage",
        "checkout_path",
        "orch_executable",
        "bound_at",
        "expires_at",
    )
    if any(not isinstance(payload.get(key), str) or not payload[key] for key in string_fields):
        raise SessionBindingError("session binding contains an invalid identity field")
    if (
        not isinstance(payload.get("policy"), dict)
        or isinstance(payload.get("generation"), bool)
        or not isinstance(payload.get("generation"), int)
        or payload["generation"] < 1
        or not isinstance(payload.get("active"), bool)
    ):
        raise SessionBindingError("session binding contains invalid policy/state data")
    for key in ("revoked_at", "revocation_reason"):
        if payload.get(key) is not None and not isinstance(payload[key], str):
            raise SessionBindingError(f"session binding {key} is invalid")
    _parse_timestamp(payload["bound_at"], field="bound_at")
    _parse_timestamp(payload["expires_at"], field="expires_at")
    return SessionBinding(
        workspace=payload["workspace"],
        surface=payload["surface"],
        lane=payload["lane"],
        session_id=payload["session_id"],
        launch_id=payload["launch_id"],
        store_root=Path(payload["store_root"]),
        lease_id=payload["lease_id"],
        stage=payload["stage"],
        checkout_path=Path(payload["checkout_path"]),
        orch_executable=Path(payload["orch_executable"]),
        policy=dict(payload["policy"]),
        generation=payload["generation"],
        bound_at=payload["bound_at"],
        expires_at=payload["expires_at"],
        active=payload["active"],
        revoked_at=payload["revoked_at"],
        revocation_reason=payload["revocation_reason"],
    )


def _read(path: Path) -> SessionBinding | None:
    try:
        pinned = pin_parent(path, create=False, label="session binding")
        fd = os.open(pinned.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=pinned.fd)
    except FileNotFoundError:
        if "pinned" in locals():
            pinned.close()
        return None
    except OSError as exc:
        if "pinned" in locals():
            pinned.close()
        raise SessionBindingError(f"cannot open session binding: {exc}") from exc
    try:
        _validate_private_regular(os.fstat(fd), label="session binding")
        with os.fdopen(fd, encoding="utf-8") as stream:
            fd = -1
            try:
                payload = json.load(stream)
            except json.JSONDecodeError as exc:
                raise SessionBindingError(f"session binding JSON is invalid: {exc}") from exc
        return _binding_from_mapping(payload)
    finally:
        if fd >= 0:
            os.close(fd)
        pinned.close()


def _publish(path: Path, binding: SessionBinding) -> None:
    atomic_write_text(
        path,
        json.dumps(binding.to_mapping(), sort_keys=True, separators=(",", ":")) + "\n",
        mode=0o600,
    )


def bind_worker_session(
    store: Store,
    lease: ExecutionLease,
    *,
    environ: Mapping[str, str] | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> SessionBinding:
    """Atomically publish one live lease for an exact cmux worker surface."""
    if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or ttl_seconds <= 0:
        raise SessionBindingError("session binding TTL must be a positive integer")
    if lease.project != json.loads(store.meta_path.read_text(encoding="utf-8"))["project"]:
        raise SessionBindingError("lease project does not match its store")
    path, lock = _paths(lease.workspace, lease.surface, environ=environ)
    with _locked(lock):
        current = _read(path)
        now = _now()
        if current is not None and current.active and _parse_timestamp(
            current.expires_at, field="expires_at"
        ) > now:
            if current.lease_id == lease.lease_id:
                return current
            raise SessionBindingError(
                f"cmux surface {lease.workspace}/{lease.surface} is already bound"
                f" to live lease {current.lease_id!r}"
            )
        generation = 1 if current is None else current.generation + 1
        binding = SessionBinding(
            workspace=lease.workspace,
            surface=lease.surface,
            lane=lease.lane,
            session_id=lease.session_id,
            launch_id=lease.launch_id,
            store_root=store.root,
            lease_id=lease.lease_id,
            stage=lease.stage,
            checkout_path=lease.checkout_path,
            orch_executable=lease.orch_executable,
            policy=lease.policy.to_mapping(),
            generation=generation,
            bound_at=_timestamp(now),
            expires_at=_timestamp(now + timedelta(seconds=ttl_seconds)),
        )
        _publish(path, binding)
        return binding


def revoke_session_binding(
    *,
    workspace: str,
    surface: str,
    lease_id: str,
    reason: str,
    environ: Mapping[str, str] | None = None,
) -> SessionBinding:
    """Revoke only an exact bound lease on a terminal-safe path."""
    if reason not in _REVOCATION_REASONS:
        raise SessionBindingError(
            f"session binding revocation reason must be one of {sorted(_REVOCATION_REASONS)}"
        )
    path, lock = _paths(workspace, surface, environ=environ)
    with _locked(lock):
        current = _read(path)
        if current is None:
            raise SessionBindingError("session binding does not exist")
        if current.lease_id != lease_id:
            raise SessionBindingError(
                f"session binding belongs to {current.lease_id!r}, not {lease_id!r}"
            )
        if not current.active:
            if current.revocation_reason == reason:
                return current
            raise SessionBindingError("session binding was already revoked differently")
        revoked = SessionBinding(
            **{
                **asdict(current),
                "generation": current.generation + 1,
                "active": False,
                "revoked_at": _timestamp(_now()),
                "revocation_reason": reason,
            }
        )
        _publish(path, revoked)
        return revoked


def load_session_binding(
    *,
    workspace: str,
    surface: str,
    environ: Mapping[str, str] | None = None,
) -> SessionBinding | None:
    """Load the exact surface record, including revoked/expired history."""
    path, _ = _paths(workspace, surface, environ=environ)
    binding = _read(path)
    if binding is not None and (
        binding.workspace != workspace or binding.surface != surface
    ):
        raise SessionBindingError("session binding key does not match its payload")
    return binding


def resolve_session_binding(
    environ: Mapping[str, str] | None = None,
) -> SessionBinding | None:
    """Resolve the active binding for cmux-owned process identity.

    Absent identity or binding is inert.  Present-but-malformed, mismatched, or
    expired state fails closed so hooks never silently downgrade a bound worker.
    """
    source = os.environ if environ is None else environ
    workspace = source.get("CMUX_WORKSPACE_ID")
    surface = source.get("CMUX_SURFACE_ID")
    if not workspace and not surface:
        return None
    if not workspace or not surface:
        raise SessionBindingError("cmux runtime identity is incomplete")
    binding = load_session_binding(
        workspace=workspace, surface=surface, environ=source
    )
    if binding is None:
        return None
    if not binding.active:
        return None
    if _parse_timestamp(binding.expires_at, field="expires_at") <= _now():
        raise SessionBindingError(
            f"session binding for lease {binding.lease_id!r} has expired"
        )
    comparisons = {
        "lane": (source.get("ORCH_LANE"), binding.lane),
        "session": (source.get("ORCH_SESSION_ID"), binding.session_id),
        "lease": (source.get("ORCH_LEASE_ID"), binding.lease_id),
        "store": (source.get("ORCH_STORE"), str(binding.store_root)),
    }
    for label, (actual, expected) in comparisons.items():
        if actual is not None and actual != expected:
            raise SessionBindingError(
                f"runtime {label} identity {actual!r} conflicts with bound {expected!r}"
            )
    return binding
