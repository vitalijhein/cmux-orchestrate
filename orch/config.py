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

import json
from dataclasses import dataclass
from pathlib import Path

from orch.schema import OrchError
from orch.store import Store, _atomic_write_text

CONFIG_DIRNAME = ".orchestration"
CONFIG_FILENAME = "config.json"
DEFAULT_MAX_LANES = 5
# A dispatch that never reached WORKING and has seen no activity for this
# long is treated as never-picked-up (auto-recovered); a WORKING dispatch
# gone this quiet is surfaced for investigation, never auto-freed.
DEFAULT_LANE_STALE_SECONDS = 1800

_KNOWN_KEYS = frozenset({"max_lanes", "lane_stale_seconds"})


class ConfigError(OrchError):
    pass


@dataclass(frozen=True)
class OrchConfig:
    max_lanes: int = DEFAULT_MAX_LANES
    lane_stale_seconds: int = DEFAULT_LANE_STALE_SECONDS


def config_path(store: Store) -> Path:
    return store.root / CONFIG_DIRNAME / CONFIG_FILENAME


def _read_raw(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"orchestration config {path} is unreadable: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"orchestration config {path} must be a JSON object")
    return raw


def _parse_positive_int(name: str, value: object) -> int:
    # bool is an int subclass; reject it so True never reads as 1
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ConfigError(
            f"{name} must be a positive integer, got {value!r}"
        )
    return value


def load_config(store: Store) -> OrchConfig:
    path = config_path(store)
    if not path.is_file():
        # absent -> safe defaults; enforcement stays active with a real cap
        return OrchConfig()
    raw = _read_raw(path)
    return OrchConfig(
        max_lanes=_parse_positive_int(
            "max_lanes", raw.get("max_lanes", DEFAULT_MAX_LANES)
        ),
        lane_stale_seconds=_parse_positive_int(
            "lane_stale_seconds",
            raw.get("lane_stale_seconds", DEFAULT_LANE_STALE_SECONDS),
        ),
    )


def set_config_value(store: Store, key: str, value: str) -> OrchConfig:
    if key not in _KNOWN_KEYS:
        raise ConfigError(
            f"unknown config key {key!r}; known: {sorted(_KNOWN_KEYS)}"
        )
    path = config_path(store)
    current: dict = _read_raw(path) if path.is_file() else {}
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ConfigError(f"{key} must be an integer, got {value!r}") from exc
    current[key] = _parse_positive_int(key, parsed)
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(path, json.dumps(current, indent=2, sort_keys=True) + "\n")
    return load_config(store)  # re-validate the written result
