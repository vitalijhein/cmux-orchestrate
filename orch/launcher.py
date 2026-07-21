"""Post-preflight corch installation and launch orchestration."""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import re
import shlex
import sys
from collections.abc import Mapping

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
_MODEL_MISMATCH_OVERRIDE = "--corch-allow-model-mismatch"
_SETUP_MODE = "--setup"
# Corch-owned aliases live here, in versioned release code. An empty mapping is
# deliberate: Claude-owned aliases such as ``opusplan`` remain opaque to this
# wrapper and must be reported as unresolved instead of guessed.
_CORCH_MODEL_ALIASES: Mapping[str, str] = {}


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


def _orch_command_names() -> frozenset[str]:
    """Read the attested CLI command tuple without importing project deps."""

    try:
        cli_path = resolve_trusted_file(
            PLUGIN_ROOT / "orch" / "cli.py", label="orch CLI contract"
        )
        tree = ast.parse(cli_path.read_text(encoding="utf-8"), filename=str(cli_path))
    except (OSError, UnicodeDecodeError, SyntaxError) as exc:
        raise ProfileError(
            f"cannot read packaged orch command contract: {exc}"
        ) from exc
    for statement in tree.body:
        if not isinstance(statement, ast.Assign):
            continue
        if not any(
            isinstance(target, ast.Name) and target.id == "_COMMAND_ORDER"
            for target in statement.targets
        ):
            continue
        try:
            value = ast.literal_eval(statement.value)
        except (TypeError, ValueError) as exc:
            raise ProfileError("packaged orch command contract is not literal") from exc
        if (
            not isinstance(value, tuple)
            or not value
            or not all(isinstance(item, str) and item for item in value)
            or len(value) != len(set(value))
        ):
            raise ProfileError(
                "packaged orch command contract is not a unique string tuple"
            )
        return frozenset(value)
    raise ProfileError("packaged orch command contract has no _COMMAND_ORDER")


def _reject_orch_command_collision(claude_args: list[str]) -> None:
    if not claude_args or claude_args[0] == "--":
        return
    command = claude_args[0]
    if command not in _orch_command_names():
        return
    orch_path = PLUGIN_ROOT / "bin" / "orch"
    orch_command = shlex.join([str(orch_path), *claude_args])
    raise ProfileError(
        f"{command!r} is an orch command, not a Claude argument; run "
        f"`{orch_command}`. To send a literal Claude prompt beginning with "
        f"{command!r}, use `corch -- {command}`."
    )


def _prepare_launch_args(
    claude_args: list[str],
    *,
    aliases: Mapping[str, str] | None = None,
) -> tuple[list[str], dict[str, object]]:
    """Consume corch-only flags and return honest launch-intent evidence."""

    owned_aliases = _CORCH_MODEL_ALIASES if aliases is None else aliases
    prepared: list[str] = []
    requested_model: str | None = None
    model_location: tuple[int, bool] | None = None
    effort = "claude-default"
    permission_mode = "claude-default"
    mismatch_override = False
    setup_mode = False
    index = 0

    while index < len(claude_args):
        argument = claude_args[index]
        if argument == "--":
            prepared.extend(claude_args[index:])
            break
        if argument == _MODEL_MISMATCH_OVERRIDE:
            mismatch_override = True
            index += 1
            continue
        if argument == _SETUP_MODE:
            if setup_mode:
                raise ProfileError(f"{_SETUP_MODE} may be passed only once")
            setup_mode = True
            index += 1
            continue

        matched_option = None
        for option in ("--model", "--effort", "--permission-mode"):
            if argument == option or argument.startswith(f"{option}="):
                matched_option = option
                break
        if matched_option is not None:
            inline = argument.startswith(f"{matched_option}=")
            if inline:
                value = argument.split("=", 1)[1]
                if not value:
                    raise ProfileError(f"{matched_option} requires a non-empty value")
                prepared.append(argument)
                value_location = len(prepared) - 1
                index += 1
            else:
                if index + 1 >= len(claude_args) or claude_args[index + 1] == "--":
                    raise ProfileError(f"{matched_option} requires a value")
                value = claude_args[index + 1]
                if not value:
                    raise ProfileError(f"{matched_option} requires a non-empty value")
                prepared.extend((argument, value))
                value_location = len(prepared) - 1
                index += 2
            if matched_option == "--model":
                requested_model = value
                model_location = (value_location, inline)
            elif matched_option == "--effort":
                effort = value
            else:
                permission_mode = value
            continue

        prepared.append(argument)
        if argument == "--dangerously-skip-permissions":
            permission_mode = "bypassPermissions"
        index += 1

    if requested_model is None:
        resolved_model = "unresolved"
        profile_source = "claude-default"
        material_mismatch = False
    elif requested_model in owned_aliases:
        resolved_model = owned_aliases[requested_model]
        if not isinstance(resolved_model, str) or not resolved_model:
            raise ProfileError(
                f"corch-owned model alias {requested_model!r} has no valid target"
            )
        profile_source = f"corch-owned:{requested_model}"
        material_mismatch = resolved_model != requested_model
    else:
        resolved_model = "unresolved"
        profile_source = "claude-argument"
        material_mismatch = False

    preflight: dict[str, object] = {
        "effort": effort,
        "permission_mode": permission_mode,
        "profile_source": profile_source,
        "requested_token": requested_model,
        "resolved_model": resolved_model,
        "setup_mode": setup_mode,
    }
    if material_mismatch and not mismatch_override:
        raise ProfileError(
            "material model mismatch introduced by corch mapping; "
            f"launch intent is {json.dumps(preflight, sort_keys=True)}; rerun with "
            f"{_MODEL_MISMATCH_OVERRIDE} to accept it"
        )
    if mismatch_override and not material_mismatch:
        raise ProfileError(
            f"{_MODEL_MISMATCH_OVERRIDE} is only valid for a material corch-owned "
            "model mapping"
        )
    if material_mismatch:
        assert model_location is not None
        location, inline = model_location
        prepared[location] = f"--model={resolved_model}" if inline else resolved_model
    return prepared, preflight


def _discard_failed_launch(path: Path, primary: BaseException) -> None:
    try:
        discard_launch_profile(path)
    except Exception as discard_exc:
        primary.add_note(f"failed to discard launch profile: {discard_exc}")


def launch(claude_args: list[str], claude_bin: str) -> int:
    _reject_orch_command_collision(claude_args)
    _validate_claude_args(claude_args)
    prepared_args, preflight = _prepare_launch_args(claude_args)
    print(
        f"corch preflight: {json.dumps(preflight, sort_keys=True)}",
        file=sys.stderr,
        flush=True,
    )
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
        if preflight["setup_mode"]:
            os.environ["ORCH_SETUP_MODE"] = "1"
        os.execvp(
            claude_bin,
            [claude_bin, "--settings", str(launch_profile), *prepared_args],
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
                "usage: corch [--setup] [CLAUDE_ARGS...]\n"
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
