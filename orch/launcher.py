"""Post-preflight corch installation and launch orchestration."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import sys

from orch.launcher_contract import DEFAULT_PROFILE, PLUGIN_ROOT, ProfileError
from orch.plugin_registry import (
    load_claude_listing,
    manifest_identity,
    select_installed_plugin,
)
from orch.private_files import (
    AtomicWriteError,
    atomic_write_text,
    resolve_trusted_file,
)
from orch.profile_store import (
    ProfileCleanupError,
    cleanup_launch_profiles,
    discard_launch_profile,
    lease_launch_profile,
    write_launch_profile_from_listing,
)
from orch.runtime_attestation import verify_runtime_root


LAUNCHER_TEMPLATE = PLUGIN_ROOT / "scripts" / "corch-launcher.sh.tmpl"
_TEMPLATE_TOKEN = re.compile(r"__[A-Z0-9_]+__")


def _trusted_interpreter() -> Path:
    try:
        # Virtual-environment executables are normally symlinks. Pin the real
        # base executable exposed by CPython so validation can remain no-follow
        # for every component instead of resolving the venv path by name.
        base_executable = getattr(sys, "_base_executable", None) or sys.executable
        interpreter = resolve_trusted_file(
            Path(base_executable), label="trusted Python interpreter"
        )
    except OSError as exc:
        raise ProfileError(f"trusted Python interpreter is unavailable: {exc}") from exc
    if sys.version_info < (3, 12):
        raise ProfileError("corch launcher installation requires Python 3.12+")
    return interpreter


def _render_launcher(
    *, interpreter: Path, installed_id: str, version: str, inventory_sha256: str
) -> str:
    try:
        template = LAUNCHER_TEMPLATE.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ProfileError(f"cannot read trusted launcher template: {exc}") from exc
    replacements = {
        "__PYTHON_SHELL__": shlex.quote(str(interpreter)),
        "__PYTHON_LITERAL__": json.dumps(str(interpreter)),
        "__ID_LITERAL__": json.dumps(installed_id),
        "__VERSION_LITERAL__": json.dumps(version),
        "__INVENTORY_LITERAL__": json.dumps(inventory_sha256),
    }
    tokens = set(_TEMPLATE_TOKEN.findall(template))
    if tokens != set(replacements):
        raise ProfileError(
            "launcher template substitutions do not match the renderer: "
            f"expected {sorted(replacements)}, found {sorted(tokens)}"
        )
    for token, replacement in replacements.items():
        if template.count(token) != 1:
            raise ProfileError(f"launcher template must contain {token} exactly once")
        template = template.replace(token, replacement)
    if _TEMPLATE_TOKEN.search(template) is not None:
        raise ProfileError("launcher template contains unresolved substitutions")
    return template


def _validate_install_target(target: Path, cache_root: Path) -> Path:
    target = target.expanduser()
    if not target.is_absolute():
        raise ProfileError(f"launcher path must be absolute: {target}")
    candidate = Path(os.path.normpath(target))
    managed_roots = (
        PLUGIN_ROOT,
        cache_root,
        Path.home() / ".claude" / "plugins",
    )
    if any(
        candidate.is_relative_to(Path(os.path.normpath(root.expanduser())))
        for root in managed_roots
    ):
        raise ProfileError(
            "launcher path must be operator-controlled and outside plugin/cache trees"
        )
    return target


def install_launcher(target: Path, claude_bin: str) -> int:
    source_identity = manifest_identity(PLUGIN_ROOT)
    source_digest = verify_runtime_root(PLUGIN_ROOT).inventory_sha256
    listing = load_claude_listing(claude_bin)
    selected = select_installed_plugin(
        listing,
        plugin_root=PLUGIN_ROOT,
        expected_inventory_sha256=source_digest,
    )
    target = _validate_install_target(target, selected.install_path)
    interpreter = _trusted_interpreter()
    rendered = _render_launcher(
        interpreter=interpreter,
        installed_id=source_identity.installed_id,
        version=source_identity.version,
        inventory_sha256=source_digest,
    )
    try:
        atomic_write_text(target, rendered, mode=0o755)
    except AtomicWriteError as exc:
        if exc.committed:
            raise ProfileError(
                "launcher replacement committed, but directory durability "
                f"could not be confirmed: {exc}"
            ) from exc
        raise ProfileError(f"launcher was not changed: {exc}") from exc
    print(
        f"installed corch launcher at {target} for "
        f"{selected.installed_id} {selected.version}"
    )
    return 0


def _validate_claude_args(claude_args: list[str]) -> None:
    forbidden = (
        "--settings",
        "--safe-mode",
        "--bare",
        "--plugin-dir",
        "--plugin-url",
    )
    for argument in claude_args:
        if argument == "--":
            return
        for option in forbidden:
            if argument == option or argument.startswith(f"{option}="):
                raise ProfileError(
                    f"{option} cannot be passed through corch because it can "
                    "suppress or override orchestration activation"
                )


def _discard_failed_launch(path: Path, primary: BaseException) -> None:
    try:
        discard_launch_profile(path)
    except Exception as discard_exc:
        primary.add_note(f"failed to discard launch profile: {discard_exc}")


def launch(claude_args: list[str], claude_bin: str) -> int:
    _validate_claude_args(claude_args)
    listing = load_claude_listing(claude_bin)
    selected = select_installed_plugin(listing, plugin_root=PLUGIN_ROOT)
    if selected.install_path != PLUGIN_ROOT:
        raise ProfileError(
            "versioned launcher root does not match Claude's selected cache root: "
            f"{PLUGIN_ROOT} != {selected.install_path}"
        )
    profile_path = Path(
        os.environ.get("CORCH_PROFILE_PATH", str(DEFAULT_PROFILE))
    ).expanduser()
    allow_shrink = os.environ.get("CORCH_ALLOW_PROFILE_SHRINK") == "1"
    _, launch_profile = write_launch_profile_from_listing(
        listing,
        self_identity=selected.installed_id,
        baseline_path=profile_path,
        allow_shrink=allow_shrink,
    )
    try:
        lease_fd = lease_launch_profile(launch_profile)
    except BaseException as exc:
        _discard_failed_launch(launch_profile, exc)
        raise
    try:
        os.execvp(
            claude_bin,
            [claude_bin, "--settings", str(launch_profile), *claude_args],
        )
    except BaseException as exc:
        try:
            os.close(lease_fd)
        except OSError as close_exc:
            exc.add_note(f"failed to close launch-profile lease: {close_exc}")
        _discard_failed_launch(launch_profile, exc)
        raise
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    claude_bin = os.environ.get("CORCH_CLAUDE_BIN", "claude")
    try:
        if args == ["--corch-internal-help"]:
            print(
                "usage: corch [CLAUDE_ARGS...]\n"
                "The installed shim attests this versioned launcher, writes "
                "the authoritative orchestration profile, and starts Claude."
            )
            return 0
        if args[:1] == ["--install-launcher"]:
            if len(args) != 2:
                raise ProfileError("--install-launcher requires exactly one path")
            return install_launcher(Path(args[1]), claude_bin)
        if args in (
            ["--corch-profile-cleanup"],
            ["--corch-profile-cleanup-dry-run"],
        ):
            profile_path = Path(
                os.environ.get("CORCH_PROFILE_PATH", str(DEFAULT_PROFILE))
            ).expanduser()
            dry_run = args[-1].endswith("dry-run")
            try:
                candidates = cleanup_launch_profiles(profile_path, dry_run=dry_run)
            except OSError as exc:
                raise ProfileError(f"cannot clean launch profiles: {exc}") from exc
            action = "would remove" if dry_run else "removed"
            for candidate in candidates:
                print(f"{action} {candidate}")
            return 0
        return launch(args, claude_bin)
    except ProfileCleanupError as exc:
        print(f"corch: {exc}", file=sys.stderr)
        for removed in exc.removed:
            print(f"corch: removed before failure: {removed}", file=sys.stderr)
        return 2
    except ProfileError as exc:
        print(f"corch: {exc}", file=sys.stderr)
        return 2
