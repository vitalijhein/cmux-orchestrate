"""Closed, lease-carried dispatch policy and pure enforcement helpers.

The policy is runtime data, not prompt authority.  Session/lease wiring may
attach its canonical JSON through ``ORCH_DISPATCH_POLICY``; this module owns
the closed contract and refuses malformed attachments before a tool runs.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import stat

from orch.private_files import pin_parent


POLICY_SCHEMA_VERSION = 1
RUNTIME_POLICY_ENV = "ORCH_DISPATCH_POLICY"

_ALLOWED_KEYS = frozenset(
    {
        "schema_version",
        "source_file_ceiling",
        "generated_artifact_treatment",
        "allowed_generated_paths",
        "permitted_checkout_paths",
        "browser_authority",
        "local_renderer_authority",
    }
)
_GENERATED_ARTIFACT_TREATMENTS = frozenset({"count", "exclude_declared"})
_BROWSER_AUTHORITIES = frozenset({"allow", "deny"})
_RENDERER_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")
_GENERATED_PATTERN = re.compile(r"^[A-Za-z0-9*?_[\]./+@{}-]+$")


class PolicyContractError(ValueError):
    """A dispatch policy is malformed, open, or ambiguous."""


class PolicyViolation(RuntimeError):
    """A proposed tool action or completion violates the active policy."""


def _string_array(value: object, *, field: str) -> list[str]:
    if not isinstance(value, list) or not all(
        isinstance(item, str) and item for item in value
    ):
        raise PolicyContractError(f"{field} must be an array of non-empty strings")
    if value != list(dict.fromkeys(value)):
        raise PolicyContractError(f"{field} must not contain duplicates")
    return value


def _absolute_lexical_path(value: str, *, field: str) -> Path:
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        raise PolicyContractError(f"{field} entries must be absolute paths")
    if ".." in candidate.parts:
        raise PolicyContractError(f"{field} entries must not contain '..'")
    return Path(os.path.normpath(candidate))


@dataclass(frozen=True)
class DispatchPolicy:
    """Schema-v1 closed dispatch constraints with fail-closed defaults."""

    source_file_ceiling: int = 0
    generated_artifact_treatment: str = "count"
    allowed_generated_paths: tuple[str, ...] = ()
    permitted_checkout_paths: tuple[Path, ...] = ()
    browser_authority: str = "deny"
    local_renderer_authority: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (
            isinstance(self.source_file_ceiling, bool)
            or not isinstance(self.source_file_ceiling, int)
            or self.source_file_ceiling < 0
        ):
            raise PolicyContractError(
                "source_file_ceiling must be a non-negative integer"
            )
        if (
            not isinstance(self.generated_artifact_treatment, str)
            or self.generated_artifact_treatment
            not in _GENERATED_ARTIFACT_TREATMENTS
        ):
            raise PolicyContractError(
                "generated_artifact_treatment must be 'count' or "
                "'exclude_declared'"
            )
        if not isinstance(self.allowed_generated_paths, tuple) or not all(
            isinstance(item, str) and item for item in self.allowed_generated_paths
        ):
            raise PolicyContractError(
                "allowed_generated_paths must be a tuple of non-empty patterns"
            )
        if len(set(self.allowed_generated_paths)) != len(self.allowed_generated_paths):
            raise PolicyContractError("allowed_generated_paths must not contain duplicates")
        for pattern in self.allowed_generated_paths:
            candidate = Path(pattern)
            if (
                candidate.is_absolute()
                or ".." in candidate.parts
                or _GENERATED_PATTERN.fullmatch(pattern) is None
            ):
                raise PolicyContractError(
                    "allowed_generated_paths entries must be safe checkout-relative"
                    " glob patterns"
                )
        if not isinstance(self.permitted_checkout_paths, tuple):
            raise PolicyContractError("permitted_checkout_paths must be a tuple")
        if not all(
            isinstance(root, Path) for root in self.permitted_checkout_paths
        ):
            raise PolicyContractError(
                "permitted_checkout_paths entries must be Path objects"
            )
        if len(set(self.permitted_checkout_paths)) != len(
            self.permitted_checkout_paths
        ):
            raise PolicyContractError(
                "permitted_checkout_paths must not contain duplicates"
        )
        for root in self.permitted_checkout_paths:
            normalized = _absolute_lexical_path(
                str(root), field="permitted_checkout_paths"
            )
            if root != normalized:
                raise PolicyContractError(
                    "permitted_checkout_paths entries must be normalized"
                )
        if (
            not isinstance(self.browser_authority, str)
            or self.browser_authority not in _BROWSER_AUTHORITIES
        ):
            raise PolicyContractError(
                "browser_authority must be exactly 'allow' or 'deny'"
            )
        if not isinstance(self.local_renderer_authority, tuple) or not all(
            isinstance(item, str) and item for item in self.local_renderer_authority
        ):
            raise PolicyContractError(
                "local_renderer_authority must be a tuple of non-empty strings"
            )
        if len(set(self.local_renderer_authority)) != len(
            self.local_renderer_authority
        ):
            raise PolicyContractError(
                "local_renderer_authority must not contain duplicates"
            )
        if any(
            _RENDERER_NAME.fullmatch(item) is None
            for item in self.local_renderer_authority
        ):
            raise PolicyContractError(
                "local_renderer_authority entries must be executable basenames"
            )

    @classmethod
    def from_mapping(cls, payload: Mapping[str, object]) -> DispatchPolicy:
        if not isinstance(payload, Mapping):
            raise PolicyContractError("dispatch policy must be an object")
        unknown = sorted(set(payload) - _ALLOWED_KEYS)
        if unknown:
            raise PolicyContractError(f"dispatch policy has unknown fields: {unknown}")

        version = payload.get("schema_version", POLICY_SCHEMA_VERSION)
        if (
            isinstance(version, bool)
            or not isinstance(version, int)
            or version != POLICY_SCHEMA_VERSION
        ):
            raise PolicyContractError(
                f"dispatch policy schema_version must be {POLICY_SCHEMA_VERSION}"
            )

        ceiling = payload.get("source_file_ceiling", 0)
        generated = payload.get("generated_artifact_treatment", "count")
        allowed_generated_paths = _string_array(
            payload.get("allowed_generated_paths", []),
            field="allowed_generated_paths",
        )

        raw_paths = _string_array(
            payload.get("permitted_checkout_paths", []),
            field="permitted_checkout_paths",
        )
        paths = tuple(
            _absolute_lexical_path(item, field="permitted_checkout_paths")
            for item in raw_paths
        )

        browser = payload.get("browser_authority", "deny")

        renderers = _string_array(
            payload.get("local_renderer_authority", []),
            field="local_renderer_authority",
        )
        return cls(
            source_file_ceiling=ceiling,
            generated_artifact_treatment=generated,
            allowed_generated_paths=tuple(allowed_generated_paths),
            permitted_checkout_paths=paths,
            browser_authority=browser,
            local_renderer_authority=tuple(renderers),
        )

    @classmethod
    def from_json(cls, raw: str) -> DispatchPolicy:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PolicyContractError(f"dispatch policy is invalid JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise PolicyContractError("dispatch policy must be a JSON object")
        return cls.from_mapping(payload)

    def to_mapping(self) -> dict[str, object]:
        return {
            "schema_version": POLICY_SCHEMA_VERSION,
            "source_file_ceiling": self.source_file_ceiling,
            "generated_artifact_treatment": self.generated_artifact_treatment,
            "allowed_generated_paths": list(self.allowed_generated_paths),
            "permitted_checkout_paths": [
                str(path) for path in self.permitted_checkout_paths
            ],
            "browser_authority": self.browser_authority,
            "local_renderer_authority": list(self.local_renderer_authority),
        }


def runtime_dispatch_policy(
    environ: Mapping[str, str] | None = None,
) -> DispatchPolicy | None:
    """Read the lease-attached policy carrier, when one is present."""

    source = os.environ if environ is None else environ
    raw = source.get(RUNTIME_POLICY_ENV)
    if raw is None:
        return None
    return DispatchPolicy.from_json(raw)


def _lexical_target(path: Path, *, cwd: Path) -> Path:
    candidate = path.expanduser()
    if not candidate.is_absolute():
        candidate = cwd / candidate
    return Path(os.path.normpath(candidate))


def _close_quietly(fd: int) -> None:
    try:
        os.close(fd)
    except OSError:
        pass


def _validate_existing_directory(fd: int, *, path: Path) -> None:
    metadata = os.fstat(fd)
    if not stat.S_ISDIR(metadata.st_mode):
        raise PolicyViolation(f"mutation path component is not a directory: {path}")
    if metadata.st_uid not in {0, os.getuid()} or metadata.st_mode & 0o022:
        raise PolicyViolation(
            f"mutation path component is not owner-controlled: {path}"
        )


def _validate_below_root(root: Path, relative: Path) -> None:
    """Validate existing components through directory fds without symlinks."""

    try:
        pinned = pin_parent(
            root / ".orch-policy-containment",
            create=False,
            label="permitted checkout",
        )
    except OSError as exc:
        raise PolicyViolation(f"permitted checkout is unsafe: {root}: {exc}") from exc

    current = pinned.fd
    try:
        _validate_existing_directory(current, path=root)
        parts = () if relative == Path(".") else relative.parts
        flags = os.O_RDONLY | os.O_NOFOLLOW
        directory_flags = flags | os.O_DIRECTORY
        walked = root
        for index, part in enumerate(parts):
            walked /= part
            final = index == len(parts) - 1
            try:
                metadata = os.stat(part, dir_fd=current, follow_symlinks=False)
            except FileNotFoundError:
                return
            if stat.S_ISLNK(metadata.st_mode):
                raise PolicyViolation(
                    f"mutation path contains a symlink component: {walked}"
                )
            if final:
                if stat.S_ISREG(metadata.st_mode) and metadata.st_nlink != 1:
                    raise PolicyViolation(
                        f"mutation path is a hard-linked file: {walked}"
                    )
                return
            try:
                child = os.open(part, directory_flags, dir_fd=current)
            except OSError as exc:
                raise PolicyViolation(
                    f"mutation path component is unsafe: {walked}: {exc}"
                ) from exc
            if current != pinned.fd:
                _close_quietly(current)
            current = child
            _validate_existing_directory(current, path=walked)
    finally:
        if current != pinned.fd:
            _close_quietly(current)
        try:
            pinned.close()
        except OSError:
            pass


def validate_mutation_path(
    path: Path | str,
    *,
    policy: DispatchPolicy,
    cwd: Path | str,
) -> Path:
    """Return the lexical target only when a trusted permitted root contains it."""

    cwd_path = Path(cwd).expanduser()
    if not cwd_path.is_absolute():
        cwd_path = Path.cwd() / cwd_path
    target = _lexical_target(Path(path), cwd=Path(os.path.normpath(cwd_path)))
    for root in policy.permitted_checkout_paths:
        try:
            relative = target.relative_to(root)
        except ValueError:
            continue
        _validate_below_root(root, relative)
        return target
    raise PolicyViolation(f"mutation target is outside permitted checkout paths: {target}")


@dataclass(frozen=True)
class CompletionEvidence:
    counted_source_paths: tuple[Path, ...]
    excluded_generated_paths: tuple[Path, ...]


_MANDATED_CLOSEOUT_PREFIX = Path(".orchestration/variant-analysis")


def _is_mandated_closeout_artifact(
    path: Path, *, policy: DispatchPolicy
) -> bool:
    for root in policy.permitted_checkout_paths:
        try:
            relative = path.relative_to(root)
        except ValueError:
            continue
        return relative == _MANDATED_CLOSEOUT_PREFIX or (
            _MANDATED_CLOSEOUT_PREFIX in relative.parents
        )
    return False


def validate_mutation_ceiling(
    path: Path | str,
    *,
    policy: DispatchPolicy,
    cwd: Path | str,
    changed_paths: Sequence[Path | str],
) -> Path:
    """Refuse the first mutation that would exceed the source-file budget."""

    target = validate_mutation_path(path, policy=policy, cwd=cwd)
    changed = _validated_paths(changed_paths, policy=policy, cwd=Path(cwd))
    prospective = set(changed)
    prospective.add(target)
    counted = tuple(
        item
        for item in prospective
        if not _is_mandated_closeout_artifact(item, policy=policy)
    )
    if len(counted) > policy.source_file_ceiling:
        raise PolicyViolation(
            f"source-file ceiling {policy.source_file_ceiling} exceeded by "
            f"prospective mutation of {target} ({len(counted)} distinct source paths)"
        )
    return target


def _validated_paths(
    paths: Sequence[Path | str], *, policy: DispatchPolicy, cwd: Path
) -> tuple[Path, ...]:
    return tuple(
        sorted(
            {
                validate_mutation_path(path, policy=policy, cwd=cwd)
                for path in paths
            },
            key=str,
        )
    )


def validate_completion_evidence(
    policy: DispatchPolicy,
    *,
    changed_paths: Sequence[Path | str],
    generated_paths: Sequence[Path | str] = (),
    cwd: Path | str | None = None,
) -> CompletionEvidence:
    """Validate final path evidence and enforce the configured source ceiling."""

    base = Path.cwd() if cwd is None else Path(cwd)
    changed = _validated_paths(changed_paths, policy=policy, cwd=base)
    generated = _validated_paths(generated_paths, policy=policy, cwd=base)
    changed_set = set(changed)
    unobserved = tuple(path for path in generated if path not in changed_set)
    if unobserved:
        raise PolicyViolation(
            "declared generated artifact is not present in changed-path evidence: "
            + ", ".join(map(str, unobserved))
        )

    if generated and policy.generated_artifact_treatment == "exclude_declared":
        unauthorized: list[Path] = []
        for path in generated:
            relative: Path | None = None
            for root in policy.permitted_checkout_paths:
                try:
                    relative = path.relative_to(root)
                except ValueError:
                    continue
                break
            if relative is None or not any(
                fnmatchcase(relative.as_posix(), pattern)
                for pattern in policy.allowed_generated_paths
            ):
                unauthorized.append(path)
        if unauthorized:
            raise PolicyViolation(
                "declared generated artifact is not operator-allowed: "
                + ", ".join(map(str, unauthorized))
            )

    declared_excluded = (
        generated
        if policy.generated_artifact_treatment == "exclude_declared"
        else ()
    )
    mandated_excluded = tuple(
        path for path in changed if _is_mandated_closeout_artifact(path, policy=policy)
    )
    excluded = tuple(sorted(set(declared_excluded) | set(mandated_excluded), key=str))
    excluded_set = set(excluded)
    counted = tuple(path for path in changed if path not in excluded_set)
    if len(counted) > policy.source_file_ceiling:
        raise PolicyViolation(
            f"source-file ceiling {policy.source_file_ceiling} exceeded by "
            f"{len(counted)} changed source path(s)"
        )
    return CompletionEvidence(
        counted_source_paths=counted,
        excluded_generated_paths=excluded,
    )
