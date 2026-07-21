"""Per-program operator config in ``<store>/.orchestration/`` (self-steering).

Operator tuning knobs (lane concurrency now, more later) live in a plain
JSON file beside the store, NOT in the append-only event log: config is
mutable preference, not event-sourced state. The store path is the stable
anchor the hooks already have (``ORCH_STORE``), so config travels with the
program and the hooks always find it.

Fail-closed posture, split by absence vs corruption: an ABSENT config uses
safe defaults that keep enforcement active (a real cap, never 0); a
PRESENT-but-malformed config refuses rather than guessing.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from orch.config_contract import (
    DEFAULT_LANE_STALE_SECONDS,
    DEFAULT_MAX_LANES,
    ConfigContractError,
    config_path_is_present,
    edit_config_document,
    load_config_document,
)
from orch.schema import OrchError
from orch.store import Store

CONFIG_DIRNAME = ".orchestration"
CONFIG_FILENAME = "config.json"
_KNOWN_KEYS = frozenset({"max_lanes", "lane_stale_seconds"})


class ConfigError(OrchError):
    pass


@dataclass(frozen=True)
class OrchConfig:
    max_lanes: int = DEFAULT_MAX_LANES
    lane_stale_seconds: int = DEFAULT_LANE_STALE_SECONDS


def config_path(store: Store) -> Path:
    return store.root / CONFIG_DIRNAME / CONFIG_FILENAME


def _read_document(path: Path):
    try:
        return load_config_document(path)
    except ConfigContractError as exc:
        raise ConfigError(str(exc)) from exc


def _parse_positive_int(name: str, value: object) -> int:
    # bool is an int subclass; reject it so True never reads as 1
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ConfigError(
            f"{name} must be a positive integer, got {value!r}"
        )
    return value


def load_config(store: Store) -> OrchConfig:
    path = config_path(store)
    if not config_path_is_present(path):
        # absent -> safe defaults; enforcement stays active with a real cap
        return OrchConfig()
    parsed = _read_document(path)
    return OrchConfig(
        max_lanes=parsed.model.max_lanes,
        lane_stale_seconds=parsed.model.lane_stale_seconds,
    )


def set_config_value(store: Store, key: str, value: str) -> OrchConfig:
    if key not in _KNOWN_KEYS:
        raise ConfigError(
            f"unknown config key {key!r}; known: {sorted(_KNOWN_KEYS)}"
        )
    path = config_path(store)
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ConfigError(f"{key} must be an integer, got {value!r}") from exc
    try:
        with edit_config_document(path) as current:
            current[key] = _parse_positive_int(key, parsed)
    except ConfigContractError as exc:
        raise ConfigError(str(exc)) from exc
    return load_config(store)  # re-validate the written result
