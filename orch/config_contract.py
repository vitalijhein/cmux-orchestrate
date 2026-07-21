"""Canonical typed contracts for orchestration config and routing JSON.

The project binding, job endpoint, and per-store tuning fields intentionally
share one closed document because the project root may also be the store root.
Readers accept the historical unversioned closed shape as v1; generated schemas
and every writer use the explicit current version.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import tempfile
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    RootModel,
    StringConstraints,
    ValidationError,
    WithJsonSchema,
)

from orch.schema import OrchError


CONFIG_SCHEMA_VERSION = 1
DEFAULT_MAX_LANES = 5
DEFAULT_LANE_STALE_SECONDS = 1800


def _json_schema_integer(value: object) -> int:
    """Normalize exactly the values Draft 2020-12 calls integers.

    JSON Schema's ``integer`` type includes mathematically integral JSON
    numbers such as ``2.0``.  Normalizing those to ``int`` keeps the runtime
    model and the published schema equivalent without admitting strings or
    booleans through Pydantic coercion.
    """

    if isinstance(value, bool):
        raise ValueError("booleans are not JSON integers")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    raise ValueError("must be a JSON integer")


JsonSchemaVersion = Annotated[
    Literal[CONFIG_SCHEMA_VERSION],
    BeforeValidator(_json_schema_integer),
]
PositiveJsonInteger = Annotated[
    int,
    Field(gt=0),
    BeforeValidator(_json_schema_integer),
]
_STORE_PATH_PATTERN = r"^/[^\x00-\x1f\x7f]*\S$"
SafeAbsoluteStorePath = Annotated[
    str,
    StringConstraints(
        strict=True,
        # Persisted bindings are deliberately absolute: their meaning must not
        # change with the session cwd.  Controls and trailing whitespace are
        # rejected before a value ever reaches pathlib.
        pattern=_STORE_PATH_PATTERN,
    ),
    # ECMA-style ``$`` may match before a final newline.  This independent
    # negative constraint keeps real Draft validators aligned with Pydantic.
    WithJsonSchema(
        {
            "type": "string",
            "pattern": _STORE_PATH_PATTERN,
            "not": {"pattern": r"[\x00-\x1f\x7f]|\s$"},
        }
    ),
]
_HTTP_PORT_PATTERN = (
    r"(?:[1-9][0-9]{0,3}|[1-5][0-9]{4}|6[0-4][0-9]{3}|"
    r"65[0-4][0-9]{2}|655[0-2][0-9]|6553[0-5])"
)
_HTTP_BASE_PATTERN = (
    r"^https?://[^\s\x00-\x1f\x7f:/?#\[\]]+"
    rf"(?::{_HTTP_PORT_PATTERN})?"
    r"(?:/[^\s\x00-\x1f\x7f?#]*)?$"
)
HttpBaseUrl = Annotated[
    str,
    StringConstraints(
        strict=True,
        # A urllib-safe HTTP(S) authority plus optional path. Query/fragment
        # suffixes are excluded because the client appends /api/... paths.
        pattern=_HTTP_BASE_PATTERN,
    ),
    WithJsonSchema(
        {
            "type": "string",
            "pattern": _HTTP_BASE_PATTERN,
            "not": {"pattern": r"[\x00-\x1f\x7f]|\s"},
        }
    ),
]


class OrchestrationConfigDocument(BaseModel):
    """The complete shape allowed in any orchestration ``config.json``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: JsonSchemaVersion
    store: SafeAbsoluteStorePath | None = None
    job_api: HttpBaseUrl | None = None
    max_lanes: PositiveJsonInteger = DEFAULT_MAX_LANES
    lane_stale_seconds: PositiveJsonInteger = DEFAULT_LANE_STALE_SECONDS


NonEmptyStrictString = Annotated[
    str,
    StringConstraints(strict=True, min_length=1, pattern=r"^.*\S.*$"),
]


class RoutingProfileDocument(BaseModel):
    """Closed structural profile; route-key semantics remain in routing.py."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_invocation: NonEmptyStrictString
    model: NonEmptyStrictString
    effort: NonEmptyStrictString


class RoutingDocument(RootModel[dict[str, RoutingProfileDocument]]):
    """A non-empty mapping of semantic route keys to strict profiles."""

    model_config = ConfigDict(frozen=True)
    root: dict[str, RoutingProfileDocument] = Field(min_length=1)


@dataclass(frozen=True)
class ContractIssue:
    path: str
    field: str
    message: str
    repair_hint: str

    def as_dict(self) -> dict[str, str]:
        return {
            "path": self.path,
            "field": self.field,
            "message": self.message,
            "repair_hint": self.repair_hint,
        }


class ConfigContractError(OrchError, ValueError):
    """One config artifact failed with all structural issues retained."""

    def __init__(self, source: str, issues: list[ContractIssue]):
        self.source = source
        self.issues = tuple(issues)
        detail = "; ".join(
            f"{issue.field}: {issue.message}" for issue in self.issues
        )
        super().__init__(f"orchestration config {source} is invalid: {detail}")


class RoutingContractError(OrchError, ValueError):
    """A routing document failed its closed structural model."""

    def __init__(self, source: str, issues: list[ContractIssue]):
        self.source = source
        self.issues = tuple(issues)
        detail = "; ".join(
            f"{issue.field}: {issue.message}" for issue in self.issues
        )
        super().__init__(f"routing config {source} is invalid: {detail}")


@dataclass(frozen=True)
class ParsedConfig:
    model: OrchestrationConfigDocument
    document: dict[str, Any]
    legacy_unversioned: bool


def _field_path(location: tuple[object, ...]) -> str:
    parts = [str(part) for part in location if str(part) not in {"__root__", "root"}]
    return ".".join(parts) or "$"


def _repair_hint(error_type: str, field: str) -> str:
    if error_type == "extra_forbidden":
        return (
            "remove the unknown field; allowed fields are schema_version, store,"
            " job_api, max_lanes, and lane_stale_seconds"
        )
    if field == "schema_version":
        return f"set schema_version to integer {CONFIG_SCHEMA_VERSION}"
    if field in {"max_lanes", "lane_stale_seconds"}:
        return (
            "use a positive JSON integer; booleans and fractional numbers are"
            " not integers"
        )
    if field == "store":
        return (
            "use an absolute, non-empty path without control or trailing"
            " whitespace, null, or remove the optional field"
        )
    if field == "job_api":
        return (
            "use an http(s) base URL without query or fragment, null, or"
            " remove the optional field"
        )
    if error_type == "json_invalid":
        return "repair the JSON syntax before retrying; the file was not modified"
    if error_type == "object_required":
        return "replace the top level with one closed JSON object"
    return "repair this field to match the generated schema before retrying"


def _validation_issues(
    source: str, exc: ValidationError, *, routing: bool = False
) -> list[ContractIssue]:
    issues = []
    for error in exc.errors(include_url=False):
        field = _field_path(error.get("loc", ()))
        error_type = str(error.get("type", "invalid"))
        message = str(error.get("msg", "invalid value"))
        if not routing and field in {"max_lanes", "lane_stale_seconds"}:
            message = (
                "must be a positive integer, got "
                f"{error.get('input')!r}"
            )
        hint = (
            "use non-empty JSON strings and remove unknown profile fields"
            if routing
            else _repair_hint(error_type, field)
        )
        issues.append(
            ContractIssue(
                path=source,
                field=field,
                message=message,
                repair_hint=hint,
            )
        )
    return issues


def parse_config_document(raw: object, *, source: str) -> ParsedConfig:
    if not isinstance(raw, dict):
        issue = ContractIssue(
            path=source,
            field="$",
            message="top level must be a JSON object",
            repair_hint=_repair_hint("object_required", "$"),
        )
        raise ConfigContractError(source, [issue])
    legacy = "schema_version" not in raw
    normalized = dict(raw)
    if legacy:
        # Historical writers used empty strings as optional-value sentinels.
        # Preserve that read compatibility only for unversioned documents;
        # explicit v1 documents remain strict and canonical writers emit null.
        for field in ("store", "job_api"):
            if normalized.get(field) == "":
                normalized[field] = None
        normalized["schema_version"] = CONFIG_SCHEMA_VERSION
    try:
        model = OrchestrationConfigDocument.model_validate(normalized)
    except ValidationError as exc:
        raise ConfigContractError(
            source, _validation_issues(source, exc)
        ) from exc
    return ParsedConfig(model=model, document=normalized, legacy_unversioned=legacy)


def load_config_document(path: Path) -> ParsedConfig:
    if path.is_symlink() or not path.is_file():
        issue = ContractIssue(
            path=str(path),
            field="$",
            message="artifact must be a regular, non-symlink file",
            repair_hint="replace the path with one regular JSON file",
        )
        raise ConfigContractError(str(path), [issue])
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        issue = ContractIssue(
            path=str(path),
            field="$",
            message=f"unreadable JSON: {exc}",
            repair_hint=_repair_hint("json_invalid", "$"),
        )
        raise ConfigContractError(str(path), [issue]) from exc
    return parse_config_document(raw, source=str(path))


def config_path_is_present(path: Path) -> bool:
    """Return true for every lexical artifact, including broken symlinks."""

    return os.path.lexists(path)


def _atomic_write_config(path: Path, content: str) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except BaseException:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        raise


@contextmanager
def edit_config_document(path: Path) -> Iterator[dict[str, Any]]:
    """Serialize one validated read-modify-write of a composite config.

    Every writer uses the same adjacent lock, so independent fields cannot
    overwrite one another. The yielded document is validated and atomically
    replaced only when the caller exits normally.
    """

    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(f".{path.name}.lock")
    with lock_path.open("a+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        current = (
            load_config_document(path).document
            if config_path_is_present(path)
            else {"schema_version": CONFIG_SCHEMA_VERSION}
        )
        candidate = dict(current)
        yield candidate
        validated = parse_config_document(
            candidate, source=str(path)
        ).document
        _atomic_write_config(
            path, json.dumps(validated, indent=2, sort_keys=True) + "\n"
        )


def parse_routing_document(raw: object, *, source: str) -> RoutingDocument:
    try:
        return RoutingDocument.model_validate(raw)
    except ValidationError as exc:
        raise RoutingContractError(
            source, _validation_issues(source, exc, routing=True)
        ) from exc


def _schema_with_identity(
    model: type[BaseModel], *, filename: str
) -> dict[str, Any]:
    schema = model.model_json_schema(mode="validation")
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://cmux-orchestrate.dev/schemas/{filename}",
        **schema,
    }


def orchestration_config_schema() -> dict[str, Any]:
    return _schema_with_identity(
        OrchestrationConfigDocument,
        filename="orchestration-config.schema.json",
    )


def routing_schema() -> dict[str, Any]:
    return _schema_with_identity(RoutingDocument, filename="routing.schema.json")
