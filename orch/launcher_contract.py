"""Leaf contracts shared by the dependency-free corch launch path."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath


COMPOUND_ENGINEERING_ID = "compound-engineering@compound-engineering-plugin"
LEGACY_PLUGIN_IDS = frozenset({"cmux-orchestrate@skills-dir"})
DEFAULT_PLUGIN_LIST_TIMEOUT_SECONDS = 30
MAX_PLUGIN_LIST_TIMEOUT_SECONDS = 300

DEFAULT_SETTINGS = Path.home() / ".claude" / "settings.json"
DEFAULT_REGISTRY = Path.home() / ".claude" / "plugins" / "installed_plugins.json"
DEFAULT_PROFILE = Path.home() / ".claude" / "profiles" / "orchestration.json"
PLUGIN_ROOT = Path(__file__).resolve().parent.parent
RUNTIME_INVENTORY = PurePosixPath(".claude-plugin/runtime.json")
RUNTIME_INVENTORY_VERSION = 2


class ProfileError(RuntimeError):
    """Typed, user-actionable refusal on the pre-activation path."""


@dataclass(frozen=True)
class ManifestIdentity:
    plugin_name: str
    marketplace_name: str
    version: str

    @property
    def installed_id(self) -> str:
        return f"{self.plugin_name}@{self.marketplace_name}"


@dataclass(frozen=True)
class InstalledPlugin:
    installed_id: str
    version: str
    install_path: Path
