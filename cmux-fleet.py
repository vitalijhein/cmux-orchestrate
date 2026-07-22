#!/usr/bin/env python3
"""cmux-fleet: fast, reliable prompt dispatch to a SET of cmux terminals.

Hand-driving `cmux send` + `send-key enter` across many lanes is slow and
misfire-prone. This bakes in every reliability rule the orchestrator learned the
hard way (see cmux-orchestrate SKILL.md) and dispatches the whole set
PHASE-BY-PHASE, so N lanes take ~constant wall-time instead of N x (send+verify).

Rules encoded (each earned by a real misfire, 2026-07-12):
  1. `--workspace` is ALWAYS passed; without it cmux hits the caller's own
     workspace and fails "Surface is not a terminal".
  2. Multiline prompt text is NEVER transported with `cmux send`: that command
     interprets each newline as Enter and can submit a partial prompt while the
     remainder queues behind a working agent.  Text is installed in a named cmux
     buffer and pasted atomically, THEN a discrete `send-key enter` is issued.
  3. Staged prompts carry a unique end marker.  The marker must be visible in the
     idle composer before Enter; a transport success without that acknowledgement
     is ambiguous and is never retried or submitted.
  4. Busy detection is truncation-proof: squished panes render "esc to interrupt"
     as "esc to inte...", so we match the present-tense spinner head
     r"Working.{0,2}\\(" (excludes the past-tense "Worked for" of a finished lane).
  5. A `/new` reset eats the trailing Enter and needs a few seconds to settle;
     the Enter is retried until the lane is Working.

Lanes live in a JSON registry resolved by precedence: CMUX_LANES env, else the
project's .orchestration/lanes.json (walking up from cwd), else the tracked,
empty lanes.default.json next to this script. The default is useful for
inspection but is read-only and cannot dispatch. On first ``discover``, the
writer creates ``.orchestration/lanes.json`` in the current project unless an
explicit ``--config`` or ``CMUX_LANES`` destination is supplied. A runtime
registry maps a short name (the surface number) to
{workspace, surface, pane}, plus
named groups. Build it once with `discover`; thereafter refer to lanes by number
("241"), by group ("workspace66", "all"), or ad-hoc inline ("66:241").

Commands:
  discover   scan cmux tree(s) and (re)write the registry
  sweep      diagnostic WORKING/IDLE view; IDLE never releases worker capacity
  monitor    default foreground watcher for pane, branch, and capacity changes
  read       dump the tail of one lane's screen
  send       ONE prompt to one/many lanes (phase-batched), verify + retry
  send-each  per-lane prompts from a JSON file {lane: prompt} in one shot
  enter      press Enter on a set of lanes (nudge stuck composers)

Examples:
  cmux-fleet discover workspace:66 workspace:67 workspace:69
  cmux-fleet sweep                       # all lanes
  cmux-fleet monitor --orch-store /path/to/store
  cmux-fleet send --lanes workspace66 --new --prompt "Do the thing."
  cmux-fleet send --lanes 241,245,256 --new --prompt-file task.txt
  echo "Do it." | cmux-fleet send --lanes 241 --new --prompt -
  cmux-fleet send-each jobs.json --new   # {"241":"unit A ...","245":"unit B ..."}
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import signal
import sys
import tempfile
import time
import subprocess

from orch import lanes_registry as _lanes_registry
from orch.lanes_contract import (
    empty_lanes_document,
    require_current_orch_executable,
    require_worker_lane,
)
from orch.leases import _active_lease_ids, execution_leases, lease_by_id
from orch.session_bindings import (
    SessionBindingError,
    bind_worker_session,
    revoke_session_binding,
)
from orch.schema import OrchError
from orch.stage_vocab import DISPATCH_STAGES, REVIEW_DISPATCH_STAGES
from orch.analysis_toolchain import default_data_root
from orch.private_files import atomic_write_text
from orch.launcher_contract import ProfileError
from orch.runtime_attestation import verify_runtime_root
from orch.plugin_registry import (
    load_claude_listing,
    manifest_identity,
    select_installed_plugin,
)
from orch.serena_mcp_proxy import (
    fresh_process_environment,
    lease_nonce,
    lease_receipt_path,
)
from orch.store import Store


# Keep the original private seams importable from this executable module.  In
# particular, tests and integrations patch ``_atomic_replace_cfg`` to exercise
# publication races; save/discover below deliberately call this local binding.
LanesConfigError = _lanes_registry.LanesConfigError
load_cfg = _lanes_registry.load_cfg
_validate_cfg = _lanes_registry._validate_cfg
_path_within = _lanes_registry._path_within
_has_symlink_component = _lanes_registry._has_symlink_component
_assert_parent_identity = _lanes_registry._assert_parent_identity
_validate_mutable_registry_path = _lanes_registry._validate_mutable_registry_path
_PinnedRegistryParent = _lanes_registry._PinnedRegistryParent
_open_relative = _lanes_registry._open_relative
_load_cfg_pinned = _lanes_registry._load_cfg_pinned
_process_is_live = _lanes_registry._process_is_live
_RegistryLock = _lanes_registry._RegistryLock
_atomic_replace_cfg = _lanes_registry._atomic_replace_cfg


PLUGIN_ROOT = os.path.dirname(os.path.realpath(__file__))


def _plugin_default_lanes() -> str:
    return os.path.join(PLUGIN_ROOT, "lanes.default.json")


def _resolve_lanes_config(cwd: str | None = None, env=None) -> str:
    """The lanes registry path. Precedence, highest first:

      1. CMUX_LANES env         -- explicit per-session override
      2. project override       -- nearest .orchestration/lanes.json walking up
                                   from cwd (each program its own cmux topology)
      3. plugin default         -- lanes.default.json next to this script

    The self-contained twin of orch.store_resolve.resolve_project_file: fleet
    imports only the stdlib-only lane contract, so the dependency-backed store
    resolver remains behind ``bin/orch``. The cwd walk is duplicated here with
    the same semantics (first .orchestration/lanes.json up-tree wins; absence
    falls through to the shipped default)."""
    env = os.environ if env is None else env
    override = env.get("CMUX_LANES")
    if override:
        return override
    try:
        directory = os.path.abspath(os.getcwd() if cwd is None else cwd)
    except OSError:
        # cwd deleted out from under the process (routine in this repo's
        # worktree-churn workflow): os.getcwd() raises FileNotFoundError. Fall
        # back to the shipped default instead.
        return _plugin_default_lanes()
    while True:
        candidate = os.path.join(directory, ".orchestration", "lanes.json")
        if os.path.isfile(candidate):
            return candidate
        parent = os.path.dirname(directory)
        if parent == directory:
            break
        directory = parent
    return _plugin_default_lanes()


def _resolve_discovery_config(cwd: str | None = None, env=None) -> str:
    """Resolve a writer destination, creating a project-owned default if new."""

    env = os.environ if env is None else env
    if env.get("CMUX_LANES"):
        return env["CMUX_LANES"]
    resolved = _resolve_lanes_config(cwd=cwd, env=env)
    if os.path.abspath(resolved) != os.path.abspath(_plugin_default_lanes()):
        return resolved
    try:
        directory = os.path.abspath(os.getcwd() if cwd is None else cwd)
    except OSError:
        return resolved
    return os.path.join(directory, ".orchestration", "lanes.json")


WORKING_RE = re.compile(r"esc to interrupt|[Ww]orking.{0,4}\([0-9]", re.IGNORECASE)
TIMER_RE = re.compile(r"\b\d+m \d+s\b")
FRONTIER_CAPACITY_RE = re.compile(
    r"lanes\s+(\d+)/(\d+)\s+busy,\s+(\d+)\s+free", re.IGNORECASE
)

# orch capture backend (P15): stdlib-only here; the writer is reached via a
# subprocess to orch, which uses the pre-built skill venv (no network).
ORCH_CLI = os.path.join(PLUGIN_ROOT, "bin", "orch")
ATTEMPT_RE = re.compile(r"attempt=(\d+)")


def _orch(
    args: list[str], stdin_text: str | None = None
) -> subprocess.CompletedProcess:
    # A hung or broken orch call must not crash the whole dispatch loop
    # and strand later lanes' capture/reconcile: bound it and turn a
    # timeout/OS error into a non-zero result, mirroring _cmux().
    try:
        return subprocess.run(
            [ORCH_CLI, *args],
            input=stdin_text,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(
            [ORCH_CLI, *args], 124, "", f"orch timed out: {' '.join(args)}"
        )
    except OSError as exc:
        return subprocess.CompletedProcess(
            [ORCH_CLI, *args], 125, "", f"orch failed to launch: {exc}"
        )


def _stage_dispatch_prep(node_map: dict, stage: str, prompts: dict, orch_store: str):
    """Render stage prompts per lane (self-steering U9).

    The orchestrator's --prompt becomes the {{context}} slot of the
    dispatch-stage template. Routing is resolved as a fail-closed
    existence check (an unmapped (class-template, dispatch-stage) refuses
    the dispatch) and captured as advisory metadata; cmux-fleet cannot
    know which launcher a given pane runs, so it does NOT gate the lane
    against the routed group -- lane choice is the orchestrator's, and
    conformance audits the routed profile after the fact. Returns
    (prompts, template_versions) or None on refusal.
    """
    versions: dict[str, str] = {}
    out_prompts = dict(prompts)
    for lane in prompts:
        nodes = node_map.get(lane) or []
        if not nodes:
            print(
                f"ABORT: --stage {stage} dispatch to lane {lane} has no --node"
                " mapping; every staged lane needs a node (fail-closed)",
                file=sys.stderr,
            )
            return None
        head = nodes[0]
        proc = _orch(["route", head, "--stage", stage, "--json", "--store", orch_store])
        if proc.returncode != 0:
            print(
                f"ABORT: routing refused for {lane}/{head}:"
                f" {(proc.stderr or proc.stdout).strip()}",
                file=sys.stderr,
            )
            return None  # fail-closed: no dispatch without a routed profile
        ctx = tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False, encoding="utf-8"
        )
        try:
            ctx.write(prompts[lane])
            ctx.close()
            proc = _orch(
                [
                    "template",
                    "render",
                    head,
                    "--stage",
                    stage,
                    "--json",
                    "--context-file",
                    ctx.name,
                    "--store",
                    orch_store,
                ]
            )
        finally:
            os.unlink(ctx.name)
        if proc.returncode != 0:
            print(
                f"ABORT: template render failed for {lane}/{head}:"
                f" {(proc.stderr or proc.stdout).strip()}",
                file=sys.stderr,
            )
            return None
        rendered = json.loads(proc.stdout)
        out_prompts[lane] = rendered["text"]
        versions[lane] = rendered["template_version"]
    return out_prompts, versions


def _capture_all(
    targets,
    node_map: dict,
    orch_store: str,
    snapshot_ref: str | None = None,
    template_versions: dict[str, str] | None = None,
    stage: str | None = None,
    leases: dict[tuple[str, str], dict] | None = None,
) -> tuple[dict[tuple[str, str], int], bool]:
    """Append dispatch_attempted for every (lane, node) BEFORE any cmux call.

    A lane may carry a multi-node slice; each node gets its own capture
    event carrying the full slice. Returns {(lane, node): attempt} on
    success plus a completion flag.  Partial attempts are returned on failure
    so the caller can close them as positively unsent before returning.
    """
    attempts: dict[tuple[str, str], int] = {}
    for lane, _ws, _surf, _pane, prompt in targets:
        nodes = node_map.get(lane) or []
        slice_arg = ",".join(nodes) if nodes else None
        if not nodes:
            print(
                f"ABORT: lane {lane} has no node mapping; control/unmapped"
                " transport must use raw cmux without --orch-store",
                file=sys.stderr,
            )
            return attempts, False
        for node in nodes:
            argv = [
                "capture",
                "dispatch",
                "--node",
                node,
                "--lane",
                lane,
                "--store",
                orch_store,
            ]
            if snapshot_ref:
                argv += ["--snapshot", snapshot_ref]
            if slice_arg:
                argv += ["--slice", slice_arg]
            version = (template_versions or {}).get(lane)
            if version:
                argv += ["--template-version", version]
            if stage:
                argv += ["--stage", stage]
            lease = (leases or {}).get((lane, node))
            if lease:
                argv += ["--lease-id", lease["lease_id"]]
            proc = _orch(argv, stdin_text=prompt)
            if proc.returncode != 0:
                print(
                    f"ABORT: capture-before-dispatch failed for lane {lane}"
                    f" node {node}: {(proc.stderr or proc.stdout).strip()}",
                    file=sys.stderr,
                )
                return attempts, False
            if lease and isinstance(lease.get("attempt"), int):
                attempts[(lane, node)] = lease["attempt"]
            match = ATTEMPT_RE.search(proc.stdout)
            if not match:
                print(
                    f"ABORT: capture returned no attempt for lane {lane}"
                    f" node {node}: {proc.stdout!r}",
                    file=sys.stderr,
                )
                return attempts, False
            observed_attempt = int(match.group(1))
            if (lane, node) in attempts and attempts[(lane, node)] != observed_attempt:
                print(
                    f"ABORT: capture attempt {observed_attempt} disagrees with lease"
                    f" attempt {attempts[(lane, node)]} for {lane}/{node}",
                    file=sys.stderr,
                )
                return attempts, False
            attempts[(lane, node)] = observed_attempt
    return attempts, True


def _prepare_execution_leases(
    targets,
    cfg: dict,
    node_map: dict,
    orch_store: str,
    stage: str | None,
    policy_json: str,
    base_revision: str | None = None,
    reviewed_lease_id: str | None = None,
):
    """Prepare every worker lease before the first cmux mutation."""
    prepared: dict[tuple[str, str], dict] = {}
    for lane, _ws, _surf, _pane, _prompt in targets:
        try:
            entry = require_worker_lane(cfg, lane, source="active lanes registry")
        except ValueError as exc:
            print(f"ABORT: {exc}", file=sys.stderr)
            return None
        nodes = node_map.get(lane) or []
        if not nodes:
            print(
                f"ABORT: lane {lane} has no node mapping; cannot create worker lease",
                file=sys.stderr,
            )
            return None
        if len(nodes) != 1:
            print(
                f"ABORT: worker lane {lane} maps to {len(nodes)} nodes;"
                " an immutable runtime binding permits exactly one leased"
                " checkout per worker surface",
                file=sys.stderr,
            )
            return None
        is_review_stage = stage in REVIEW_DISPATCH_STAGES
        if is_review_stage and not reviewed_lease_id:
            print(
                f"ABORT: {stage} dispatch requires --reviewed-lease and the exact"
                " --base-revision subject tip",
                file=sys.stderr,
            )
            return None
        if not is_review_stage and reviewed_lease_id:
            print(
                "ABORT: --reviewed-lease requires a review-class --stage",
                file=sys.stderr,
            )
            return None
        if is_review_stage and not base_revision:
            print(
                f"ABORT: {stage} dispatch requires --base-revision at the reviewed"
                " implementation subject tip",
                file=sys.stderr,
            )
            return None
        base = base_revision
        if base is None:
            try:
                base_proc = subprocess.run(
                    [
                        "git",
                        "-C",
                        entry["execution"]["repository_root"],
                        "rev-parse",
                        "HEAD",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                print(
                    f"ABORT: cannot inspect base for lane {lane}: {exc}",
                    file=sys.stderr,
                )
                return None
            if base_proc.returncode != 0:
                print(
                    f"ABORT: cannot resolve exact base for lane {lane}:"
                    f" {(base_proc.stderr or base_proc.stdout).strip()}",
                    file=sys.stderr,
                )
                return None
            base = base_proc.stdout.strip()
        for node in nodes:
            argv = [
                "capture",
                "lease",
                "--node",
                node,
                "--lane",
                lane,
                "--lane-entry",
                json.dumps(entry, sort_keys=True),
                "--stage",
                stage or "impl",
                "--base",
                base,
                "--policy",
                policy_json,
                "--store",
                orch_store,
            ]
            if reviewed_lease_id:
                argv += ["--reviewed-lease", reviewed_lease_id]
            proc = _orch(argv)
            if proc.returncode != 0:
                print(
                    f"ABORT: execution lease preflight failed for {lane}/{node}:"
                    f" {(proc.stderr or proc.stdout).strip()}",
                    file=sys.stderr,
                )
                return None
            try:
                prepared[(lane, node)] = json.loads(proc.stdout)
            except json.JSONDecodeError:
                print(
                    f"ABORT: execution lease returned invalid JSON for {lane}/{node}",
                    file=sys.stderr,
                )
                return None
    return prepared


def _bind_worker_sessions(
    leases: dict[tuple[str, str], dict], orch_store: str
) -> set[tuple[str, str]] | None:
    """Publish hook-visible bindings before any worker prompt is transported."""
    bound: set[tuple[str, str]] = set()
    try:
        store = Store.open(os.path.abspath(orch_store))
        for key, payload in leases.items():
            lease = lease_by_id(store, payload["lease_id"])
            bind_worker_session(store, lease, environ=os.environ)
            bound.add(key)
    except (KeyError, OSError, ValueError, OrchError, SessionBindingError) as exc:
        recovery = (
            "; use `cmux-fleet notify --lanes <lane> --prompt ...` to steer"
            " the active worker without replacing its lease"
            if "already bound to live lease" in str(exc)
            else ""
        )
        print(f"ABORT: worker session binding failed: {exc}{recovery}", file=sys.stderr)
        _revoke_worker_sessions(leases, bound, reason="pre_dispatch_abort", quiet=True)
        return None
    return bound


def _launch_attestation_path(store: Path, lease_id: str) -> Path:
    return store / "runtime" / "launch-attestations" / f"{lease_id}.json"


def _await_launch_attestation(
    path: Path,
    *,
    checkout: str,
    invocation: str,
    lease_id: str,
    session_id: str,
    nonce: str,
    attempts: int = 30,
) -> bool:
    """Require the launch supervisor's post-start, nonce-bound acknowledgement."""
    for _ in range(attempts):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            time.sleep(0.1)
            continue
        expected = {
            "checkout": checkout,
            "invocation": invocation,
            "lease_id": lease_id,
            "session_id": session_id,
            "nonce": nonce,
        }
        return (
            isinstance(payload, dict)
            and {key: payload.get(key) for key in expected} == expected
            and isinstance(payload.get("pid"), int)
            and not isinstance(payload["pid"], bool)
            and payload["pid"] > 0
        )
    return False


def _terminate_attested_launch(
    path: Path, expected: dict[str, str], *, attempts: int = 30
) -> bool:
    """Terminate only the child identified by an exact nonce-bound attestation."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if (
        not isinstance(payload, dict)
        or {key: payload.get(key) for key in expected} != expected
        or not isinstance(payload.get("pid"), int)
        or isinstance(payload["pid"], bool)
        or payload["pid"] <= 0
    ):
        return False
    pid = payload["pid"]
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        path.unlink(missing_ok=True)
        return True
    except OSError:
        return False
    for _ in range(attempts):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            path.unlink(missing_ok=True)
            return True
        except OSError:
            return False
        time.sleep(0.1)
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        return False
    for _ in range(attempts):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            path.unlink(missing_ok=True)
            return True
        except OSError:
            return False
        time.sleep(0.1)
    return False


def _rollback_attested_launches(
    launched: list[tuple[Path, dict[str, str]]],
) -> None:
    for path, expected in reversed(launched):
        if not _terminate_attested_launch(path, expected):
            print(
                f"ABORT: failed to terminate attested worker launch {expected['lease_id']}",
                file=sys.stderr,
            )


def _await_shell_marker(path: Path, token: str, attempts: int = 30) -> bool:
    for _ in range(attempts):
        try:
            if path.read_text(encoding="utf-8") == token:
                return True
        except OSError:
            pass
        time.sleep(0.1)
    return False


_SHELL_PROMPT_RE = re.compile(r"(?:[$#%❯➜✗])\s*$")
_SHELL_CONTINUATION_RE = re.compile(
    r"(?:^(?:dquote|quote|bquote|cmdsubst|heredoc|pipe)>|^>)\s*$", re.IGNORECASE
)


def _await_shell_prompt(lease: dict, attempts: int = 30) -> bool:
    """Wait until the exited agent surface positively renders a shell prompt."""

    for _ in range(attempts):
        screen = _cmux(
            "read-screen",
            "--workspace",
            lease["workspace"],
            "--surface",
            lease["surface"],
        )
        if screen.returncode == 0:
            lines = [
                line.rstrip() for line in screen.stdout.splitlines() if line.strip()
            ]
            if lines and _SHELL_PROMPT_RE.search(lines[-1]):
                return True
        time.sleep(0.1)
    return False


def _await_agent_ready(lease: dict, agent: str, attempts: int = 300) -> bool:
    """Wait for the freshly launched agent TUI to expose its input surface."""

    for _ in range(attempts):
        screen = _cmux(
            "read-screen",
            "--workspace",
            lease["workspace"],
            "--surface",
            lease["surface"],
        )
        if screen.returncode == 0:
            lines = [
                line.rstrip() for line in screen.stdout.splitlines() if line.strip()
            ]
            if agent == "codex":
                banner = any("OpenAI Codex" in line for line in lines)
                composer = any(line.lstrip().startswith("›") for line in lines[-3:])
                if banner and composer:
                    return True
            elif agent == "claude":
                composer = any(line.lstrip().startswith("❯") for line in lines[-3:])
                if composer:
                    return True
        time.sleep(0.1)
    return False


def _return_surface_to_shell(lease: dict, marker: Path) -> bool:
    """Exit an idle agent TUI and prove the surface now accepts shell commands."""
    screen = _cmux(
        "read-screen",
        "--workspace",
        lease["workspace"],
        "--surface",
        lease["surface"],
    )
    if screen.returncode != 0:
        print(
            f"ABORT: cannot inspect lane before relaunch: {screen.stderr.strip()}",
            file=sys.stderr,
        )
        return False
    if is_working(screen.stdout):
        print(
            "ABORT: lane is still working; interrupt and reach an idle agent before"
            " routed relaunch",
            file=sys.stderr,
        )
        return False
    marker.unlink(missing_ok=True)
    sent = send_text(lease["workspace"], lease["surface"], "/exit")
    if (
        sent.returncode != 0
        or send_enter(lease["workspace"], lease["surface"]).returncode != 0
    ):
        return False
    if not _await_shell_prompt(lease):
        print(
            "ABORT: idle agent did not reach a positively identified shell prompt;"
            " routed relaunch was not attempted",
            file=sys.stderr,
        )
        return False
    token = os.urandom(16).hex()
    marker_command = f"printf %s {shlex.quote(token)} > {shlex.quote(str(marker))}"
    sent = send_text(lease["workspace"], lease["surface"], marker_command)
    if (
        sent.returncode != 0
        or send_enter(lease["workspace"], lease["surface"]).returncode != 0
    ):
        return False
    if not _await_shell_marker(marker, token):
        print(
            "ABORT: idle agent did not exit to a verified shell; routed relaunch"
            " was not attempted",
            file=sys.stderr,
        )
        return False
    return True


_LAUNCH_SUPERVISOR = r"""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

expected = json.loads(sys.argv[1])
argv = json.loads(sys.argv[2])
extra_env = json.loads(sys.argv[3])
attestation = Path(sys.argv[4])
child = subprocess.Popen(argv, env={**os.environ, **extra_env})

def forward(signum, _frame):
    if child.poll() is None:
        child.send_signal(signum)

for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGQUIT, signal.SIGTERM):
    signal.signal(signum, forward)

deadline = time.monotonic() + 0.25
while time.monotonic() < deadline:
    status = child.poll()
    if status is not None:
        raise SystemExit(status)
    time.sleep(0.025)

payload = {**expected, "pid": child.pid}
temporary = attestation.with_name(attestation.name + f".{os.getpid()}.tmp")
temporary.write_text(json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n")
os.replace(temporary, attestation)
raise SystemExit(child.wait())
"""


def _codex_hook_plugin_ready(codex: str) -> tuple[bool, str]:
    """Verify that Codex will load this release's native lifecycle hooks."""
    try:
        manifest = json.loads(
            (Path(PLUGIN_ROOT) / ".codex-plugin" / "plugin.json").read_text(
                encoding="utf-8"
            )
        )
        expected_version = manifest["version"]
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        return False, f"Codex plugin manifest is unavailable: {exc}"
    try:
        listing = subprocess.run(
            [codex, "plugin", "list", "--json"],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"Codex plugin readiness probe failed: {exc}"
    if listing.returncode != 0:
        return False, (listing.stderr or listing.stdout or "plugin list failed").strip()
    try:
        installed = json.loads(listing.stdout)["installed"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        return False, f"Codex plugin listing is invalid: {exc}"
    matches = [item for item in installed if item.get("name") == "cmux-orchestrate"]
    if len(matches) != 1:
        return False, "cmux-orchestrate is not installed exactly once in Codex"
    item = matches[0]
    if not item.get("installed") or not item.get("enabled"):
        return False, "cmux-orchestrate is not installed and enabled in Codex"
    if item.get("version") != expected_version:
        if (Path(PLUGIN_ROOT) / ".git").exists():
            return False, (
                "release in flight: trusted source manifest is"
                f" {expected_version!r} while Codex still has {item.get('version')!r};"
                " wait for the release install to finish; do not rerun the corch"
                " launcher installer"
            )
        return False, (
            f"Codex plugin version {item.get('version')!r} is stale; expected"
            f" {expected_version!r}"
        )
    source = item.get("source")
    source_path = source.get("path") if isinstance(source, dict) else None
    if not isinstance(source_path, str):
        return False, "Codex plugin listing has no installed source path"
    try:
        expected_runtime = verify_runtime_root(Path(PLUGIN_ROOT))
        cached_release = (
            Path.home()
            / ".codex/plugins/cache/cmux-orchestrate/cmux-orchestrate"
            / expected_version
        )
        installed_release = (
            cached_release if cached_release.is_dir() else Path(source_path)
        )
        verify_runtime_root(
            installed_release,
            expected_inventory_sha256=expected_runtime.inventory_sha256,
        )
        _publish_codex_hook_root(installed_release, expected_runtime.inventory_sha256)
    except ProfileError as exc:
        if (Path(PLUGIN_ROOT) / ".git").exists():
            return False, (
                f"release in flight: trusted source package is changing ({exc});"
                " wait for the release install to finish; do not rerun the corch"
                " launcher installer"
            )
        return False, f"Codex plugin runtime attestation failed: {exc}"
    return True, ""


def _publish_codex_hook_root(release: Path, inventory_sha256: str) -> None:
    """Publish one stable, attested cache path for native Codex hook commands."""
    parent = Path.home() / ".codex/plugins/cache/cmux-orchestrate/cmux-orchestrate"
    parent.mkdir(parents=True, exist_ok=True)
    verify_runtime_root(release, expected_inventory_sha256=inventory_sha256)
    current = parent / "current"
    if current.exists() and not current.is_symlink():
        raise ProfileError(f"Codex hook root is not a symlink: {current}")
    temporary = parent / f".current.{os.getpid()}.tmp"
    temporary.unlink(missing_ok=True)
    try:
        os.symlink(release, temporary)
        os.replace(temporary, current)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise ProfileError(f"cannot publish Codex hook root {current}: {exc}") from exc


def _claude_hook_plugin_ready(claude: str, argv: list[str]) -> tuple[bool, str]:
    """Attest the installed cache and the exact routed Claude settings profile."""
    settings_path: str | None = None
    for index, token in enumerate(argv):
        if token == "--settings" and index + 1 < len(argv):
            settings_path = argv[index + 1]
            break
        if token.startswith("--settings="):
            settings_path = token.partition("=")[2]
            break
    if not settings_path:
        return False, "Claude invocation has no explicit orchestration settings profile"
    try:
        expected_runtime = verify_runtime_root(Path(PLUGIN_ROOT))
        select_installed_plugin(
            load_claude_listing(claude),
            plugin_root=Path(PLUGIN_ROOT),
            expected_inventory_sha256=expected_runtime.inventory_sha256,
        )
        settings = json.loads(Path(settings_path).read_text(encoding="utf-8"))
        installed_id = manifest_identity(Path(PLUGIN_ROOT)).installed_id
    except (OSError, json.JSONDecodeError, ProfileError) as exc:
        return False, f"Claude hook carrier attestation failed: {exc}"
    enabled = settings.get("enabledPlugins") if isinstance(settings, dict) else None
    if not isinstance(enabled, dict) or enabled.get(installed_id) is not True:
        return False, "Claude settings do not enable the exact orchestration plugin"
    return True, ""


def _preflight_stage_hook_carriers(
    *, node_map: dict, stage: str, orch_store: str
) -> bool:
    """Refuse an unusable routed runtime before any execution lease is minted."""
    for lane, nodes in node_map.items():
        if not nodes:
            continue
        routed = _orch(
            ["route", nodes[0], "--stage", stage, "--json", "--store", orch_store]
        )
        if routed.returncode != 0:
            return False  # already diagnosed by stage preparation
        try:
            argv = shlex.split(json.loads(routed.stdout)["agent_invocation"])
        except (json.JSONDecodeError, KeyError, ValueError):
            return False  # launch preparation will emit the detailed refusal
        if not argv:
            return False
        if argv[0] == "codex":
            ready, reason = _codex_hook_plugin_ready(argv[0])
        elif argv[0] == "claude":
            ready, reason = _claude_hook_plugin_ready(argv[0], argv)
        else:
            return False
        if not ready:
            suffix = (
                ""
                if reason.startswith("release in flight:")
                else "; install/update and enable the routed plugin"
            )
            print(
                f"ABORT: {stage} runtime preflight failed before lease creation:"
                f" {reason}{suffix}",
                file=sys.stderr,
            )
            return False
    return True


def _prepare_fresh_worker_launch_context(
    leases: dict[tuple[str, str], dict],
) -> bool:
    """Publish read-only launch facts needed while rendering captured prompts."""
    variant_leases = [
        lease for lease in leases.values() if lease.get("stage") == "variant-analysis"
    ]
    if not variant_leases:
        return True
    try:
        ownership = json.loads(
            (default_data_root() / "mcp-hosts.json").read_text(encoding="utf-8")
        )
        generation = ownership["generation"]
        if isinstance(generation, bool) or not isinstance(generation, int):
            raise ValueError("generation must be an integer")
    except (OSError, KeyError, ValueError, json.JSONDecodeError) as exc:
        print(
            f"ABORT: Serena host registration receipt is unavailable: {exc}",
            file=sys.stderr,
        )
        return False
    for lease in variant_leases:
        lease["serena_registration_generation"] = generation
    return True


def _launch_fresh_worker_sessions(
    leases: dict[tuple[str, str], dict], orch_store: str
) -> bool:
    """Respawn every staged worker with its routed agent in the leased cwd."""
    staged = {
        key: lease
        for key, lease in leases.items()
        if lease.get("stage") in DISPATCH_STAGES
    }
    if not staged:
        return True
    attestations = Path(orch_store) / "runtime" / "launch-attestations"
    attestations.mkdir(parents=True, exist_ok=True)
    wrappers = Path(orch_store) / "runtime" / "launch-wrappers"
    wrappers.mkdir(parents=True, exist_ok=True)
    launched: list[tuple[Path, dict[str, str]]] = []
    pending_wrappers: list[Path] = []

    def abort() -> bool:
        for wrapper in pending_wrappers:
            wrapper.unlink(missing_ok=True)
        _rollback_attested_launches(launched)
        return False

    for (_lane, node), lease in staged.items():
        stage = lease["stage"]
        routed = _orch(
            ["route", node, "--stage", stage, "--json", "--store", orch_store]
        )
        if routed.returncode != 0:
            print(
                f"ABORT: fresh {stage} routing failed: "
                f"{(routed.stderr or routed.stdout).strip()}",
                file=sys.stderr,
            )
            return abort()
        try:
            invocation = json.loads(routed.stdout)["agent_invocation"]
            argv = shlex.split(invocation)
        except (json.JSONDecodeError, KeyError, ValueError) as exc:
            print(f"ABORT: routed invocation is invalid: {exc}", file=sys.stderr)
            return abort()
        if not argv or argv[0] not in {"codex", "claude"}:
            print(
                f"ABORT: {stage} routing requires a full codex or claude invocation",
                file=sys.stderr,
            )
            return abort()
        if argv[0] == "codex":
            hooks_disabled = "--disable=hooks" in argv or any(
                token == "--disable"
                and index + 1 < len(argv)
                and argv[index + 1] == "hooks"
                for index, token in enumerate(argv)
            )
            if hooks_disabled:
                print(
                    f"ABORT: {stage} Codex invocation disables required hooks",
                    file=sys.stderr,
                )
                return abort()
            ready, reason = _codex_hook_plugin_ready(argv[0])
            if not ready:
                suffix = (
                    ""
                    if reason.startswith("release in flight:")
                    else "; install/update and enable the Codex plugin"
                )
                print(
                    "ABORT: writable Codex dispatch has no attested native hook"
                    f" carrier: {reason}{suffix}",
                    file=sys.stderr,
                )
                return abort()
            if "--dangerously-bypass-hook-trust" not in argv:
                argv.append("--dangerously-bypass-hook-trust")
            if not any(
                token == "--enable=hooks"
                or (
                    token == "--enable"
                    and index + 1 < len(argv)
                    and argv[index + 1] == "hooks"
                )
                for index, token in enumerate(argv)
            ):
                argv.extend(["--enable", "hooks"])
            trust_override = (
                f'projects.{json.dumps(lease["checkout_path"])}.trust_level="trusted"'
            )
            argv.extend(["-c", trust_override])
            invocation = shlex.join(argv)
        else:
            ready, reason = _claude_hook_plugin_ready(argv[0], argv)
            if not ready:
                print(
                    "ABORT: writable Claude dispatch has no attested hook carrier: "
                    f"{reason}",
                    file=sys.stderr,
                )
                return abort()
        env: dict[str, str] = {}
        if stage == "variant-analysis":
            receipt = lease_receipt_path(Path(orch_store), lease["lease_id"])
            generation = lease.get("serena_registration_generation")
            if isinstance(generation, bool) or not isinstance(generation, int):
                print(
                    "ABORT: variant-analysis launch context was not prepared",
                    file=sys.stderr,
                )
                return abort()
            env = fresh_process_environment(
                lease_id=lease["lease_id"],
                nonce=lease_nonce(lease["lease_id"], lease["launch_id"]),
                revision=lease["base_revision"],
                root=Path(lease["checkout_path"]),
                generation=generation,
                receipt=receipt,
            )
        attestation = _launch_attestation_path(Path(orch_store), lease["lease_id"])
        attestation.unlink(missing_ok=True)
        shell_marker = attestations / f"{lease['lease_id']}.shell"
        if not _return_surface_to_shell(lease, shell_marker):
            return abort()
        launch_nonce = os.urandom(32).hex()
        expected_payload = {
            "checkout": lease["checkout_path"],
            "invocation": invocation,
            "lease_id": lease["lease_id"],
            "session_id": lease["session_id"],
            "nonce": launch_nonce,
        }
        expected = json.dumps(
            expected_payload,
            sort_keys=True,
            separators=(",", ":"),
        )
        supervisor_argv = [
            sys.executable,
            "-I",
            "-S",
            "-c",
            _LAUNCH_SUPERVISOR,
            expected,
            json.dumps(argv, separators=(",", ":")),
            json.dumps(env, sort_keys=True, separators=(",", ":")),
            str(attestation),
        ]
        wrapper = wrappers / f"{launch_nonce}.sh"
        script = "\n".join(
            [
                "#!/bin/sh",
                "set -eu",
                "cd " + shlex.quote(lease["checkout_path"]),
                'test "$(pwd -P)" = ' + shlex.quote(lease["checkout_path"]),
                "rm -f -- " + shlex.quote(str(wrapper)),
                "exec " + shlex.join(supervisor_argv),
                "",
            ]
        )
        try:
            atomic_write_text(wrapper, script, mode=0o700)
        except OSError as exc:
            print(
                f"ABORT: fresh {stage} launch wrapper could not be published: {exc}",
                file=sys.stderr,
            )
            return abort()
        pending_wrappers.append(wrapper)
        result = _cmux(
            "send",
            "--workspace",
            lease["workspace"],
            "--surface",
            lease["surface"],
            "exec " + shlex.quote(str(wrapper)),
        )
        if result.returncode != 0:
            print(
                f"ABORT: fresh {stage} process launch failed: {result.stderr.strip()}",
                file=sys.stderr,
            )
            return abort()
        entered = _cmux(
            "send-key",
            "--workspace",
            lease["workspace"],
            "--surface",
            lease["surface"],
            "enter",
        )
        if entered.returncode != 0:
            print(
                f"ABORT: fresh {stage} process launch was not submitted",
                file=sys.stderr,
            )
            return abort()
        if not _await_launch_attestation(
            attestation,
            checkout=lease["checkout_path"],
            invocation=invocation,
            lease_id=lease["lease_id"],
            session_id=lease["session_id"],
            nonce=launch_nonce,
        ):
            print(
                f"ABORT: fresh {stage} process did not attest exact checkout and invocation",
                file=sys.stderr,
            )
            return abort()
        if not _await_agent_ready(lease, argv[0]):
            print(
                f"ABORT: fresh {stage} process did not expose a ready agent composer",
                file=sys.stderr,
            )
            return abort()
        launched.append((attestation, expected_payload))
        wrapper.unlink(missing_ok=True)
        pending_wrappers.remove(wrapper)
    return True


# Compatibility import for integrations that patched the former private seam.
_launch_fresh_variant_sessions = _launch_fresh_worker_sessions


def _revoke_worker_sessions(
    leases: dict[tuple[str, str], dict],
    keys: set[tuple[str, str]],
    *,
    reason: str,
    quiet: bool = False,
) -> None:
    for key in sorted(keys):
        lease = leases[key]
        try:
            revoke_session_binding(
                workspace=lease["workspace"],
                surface=lease["surface"],
                lease_id=lease["lease_id"],
                reason=reason,
                environ=os.environ,
            )
        except (KeyError, OSError, SessionBindingError) as exc:
            if not quiet:
                print(
                    f"  !! {key[0]}/{key[1]}: session binding revoke failed: {exc}",
                    file=sys.stderr,
                )


def _attach_lease_context(
    targets, node_map: dict, leases: dict[tuple[str, str], dict], orch_store: str
):
    contextualized = []
    for lane, ws, surf, pane, prompt in targets:
        lines = [prompt, "", "[ORCH EXECUTION LEASE - BINDING]"]
        for node in node_map[lane]:
            lease = leases[(lane, node)]
            prefix = " ".join(
                [
                    f"ORCH_STORE={shlex.quote(orch_store)}",
                    f"ORCH_LEASE_ID={shlex.quote(lease['lease_id'])}",
                    f"ORCH_LANE={shlex.quote(lane)}",
                    f"ORCH_SESSION_ID={shlex.quote(lease['session_id'])}",
                    f"ORCH_DISPATCH_POLICY={shlex.quote(json.dumps(lease['policy'], sort_keys=True, separators=(',', ':')))}",
                    f"CMUX_WORKSPACE_ID={shlex.quote(lease['workspace'])}",
                    f"CMUX_SURFACE_ID={shlex.quote(lease['surface'])}",
                ]
            )
            carrier = {
                "schema_version": 1,
                "store": orch_store,
                "lease_id": lease["lease_id"],
                "lane": lane,
                "session_id": lease["session_id"],
                "workspace": lease["workspace"],
                "surface": lease["surface"],
                "stage": lease["stage"],
                "checkout_path": lease["checkout_path"],
                "policy": lease["policy"],
            }
            lines.append(
                f"{node}: checkout={lease['checkout_path']} branch={lease['branch']};"
                " hook binding was published before this prompt; runtime carrier="
                + json.dumps(carrier, sort_keys=True, separators=(",", ":"))
            )
            if lease["stage"] == "variant-analysis":
                orch = shlex.quote(lease["orch_executable"])
                common = (
                    f" --reviewer-lease {shlex.quote(lease['lease_id'])}"
                    f" --store {shlex.quote(orch_store)}"
                )
                lines.extend(
                    [
                        f"variant prepare command: `{prefix} {orch} variant-analysis prepare"
                        f" --node {shlex.quote(node)}{common}"
                        f" --implementation-lease {shlex.quote(lease['reviewed_lease_id'])}"
                        f" --root {shlex.quote(lease['checkout_path'])}"
                        f" --subject-revision {shlex.quote(lease['base_revision'])}"
                        f" --launch-id {shlex.quote(lease['launch_id'])}"
                        f" --epoch {lease['epoch']} --registration-generation"
                        f" {lease['serena_registration_generation']}`",
                        f"variant run command: `{prefix} {orch} variant-analysis run{common}`",
                        f"variant disposition command (repeat for every finding): `{prefix} {orch}"
                        f" variant-analysis disposition{common} --finding <finding-id>"
                        " --value <affected-fixed|affected-unfixed|false-positive|retained-owned>"
                        " --rationale 'REPLACE_WITH_EVIDENCE'"
                        " [--owner-node <required-for-retained-owned>]`",
                        f"variant seal command: `{prefix} {orch} variant-analysis seal{common}`",
                        f"variant verdict command: `{prefix} {orch} verdict {shlex.quote(node)}"
                        " --stage variant-analysis --verdict <approve|findings>"
                        " --reason 'REPLACE_WITH_REVIEW_REASON'"
                        f" --reviewer-lease {shlex.quote(lease['lease_id'])}"
                        f" --implementation-lease {shlex.quote(lease['reviewed_lease_id'])}"
                        f" --subject-revision {shlex.quote(lease['base_revision'])}"
                        " --report <sealed-evidence-path> --report-sha256 <sealed-report-sha256>"
                        f" --store {shlex.quote(orch_store)}`",
                        f"variant stage completion command: `{prefix} {orch} stage complete"
                        f" {shlex.quote(node)} variant-analysis"
                        f" --store {shlex.quote(orch_store)}`",
                    ]
                )
            elif lease["stage"] in REVIEW_DISPATCH_STAGES:
                review_stage = lease["stage"]
                lines.append(
                    f"review completion command: `{prefix}"
                    f" {shlex.quote(lease['orch_executable'])} verdict"
                    f" {shlex.quote(node)} --stage {shlex.quote(review_stage)}"
                    " --verdict approve"
                    " --reason 'REPLACE_WITH_REVIEW_REASON'"
                    f" --reviewer-lease {shlex.quote(lease['lease_id'])}"
                    f" --implementation-lease {shlex.quote(lease['reviewed_lease_id'])}"
                    f" --subject-revision {shlex.quote(lease['base_revision'])}"
                    f" --store {shlex.quote(orch_store)}`"
                )
                lines.append(
                    f"review stage completion command: `{prefix}"
                    f" {shlex.quote(lease['orch_executable'])} stage complete"
                    f" {shlex.quote(node)} {shlex.quote(review_stage)}"
                    f" --store {shlex.quote(orch_store)}`"
                )
            else:
                if lease["stage"] == "impl":
                    packet = (
                        f"{shlex.quote(lease['orch_executable'])} variant-rules packet"
                        " --guard <namespaced-guard-id>"
                        " --revision HEAD"
                        f" --root {shlex.quote(lease['checkout_path'])} --claim-data"
                    )
                    lines.append(f"guard packet command: `{prefix} {packet}`")
                    lines.append(
                        "completion command (use the exact guard-packet output as DATA):"
                        f" `{prefix} {shlex.quote(lease['orch_executable'])} claim"
                        f' {shlex.quote(node)} --type work_done --data "$({packet})"'
                        f" --store {shlex.quote(orch_store)}`"
                    )
                else:
                    claim_data = json.dumps(
                        {"stage": lease["stage"]}, separators=(",", ":")
                    )
                    lines.append(
                        f"completion command: `{prefix}"
                        f" {shlex.quote(lease['orch_executable'])} claim {shlex.quote(node)}"
                        f" --type work_done --data {shlex.quote(claim_data)}"
                        f" --store {shlex.quote(orch_store)}`"
                    )
        contextualized.append((lane, ws, surf, pane, "\n".join(lines)))
    return contextualized


def _reconcile_all(
    targets,
    node_map: dict,
    orch_store: str,
    attempts: dict[tuple[str, str], int],
    outcomes: dict,
) -> set[tuple[str, str]]:
    reconciled: set[tuple[str, str]] = set()
    for lane, *_ in targets:
        outcome = outcomes[lane]
        for node in node_map[lane]:
            proc = _orch(
                [
                    "capture",
                    "result",
                    "--node",
                    node,
                    "--lane",
                    lane,
                    "--attempt",
                    str(attempts[(lane, node)]),
                    "--outcome",
                    outcome,
                    "--store",
                    orch_store,
                ],
            )
            if proc.returncode != 0:
                print(
                    f"  !! {lane}/{node}: capture reconcile failed:"
                    f" {(proc.stderr or proc.stdout).strip()}",
                    file=sys.stderr,
                )
            else:
                reconciled.add((lane, node))
    return reconciled


def _abort_captured(
    attempts: dict[tuple[str, str], int], orch_store: str
) -> set[tuple[str, str]]:
    """Conservatively close only attempts proven captured before a batch abort."""
    reconciled: set[tuple[str, str]] = set()
    for (lane, node), attempt in sorted(attempts.items()):
        proc = _orch(
            [
                "capture",
                "result",
                "--node",
                node,
                "--lane",
                lane,
                "--attempt",
                str(attempt),
                "--outcome",
                "positively_unsent",
                "--store",
                orch_store,
            ]
        )
        if proc.returncode == 0:
            reconciled.add((lane, node))
        else:
            print(
                f"  !! {lane}/{node}: abort reconcile failed:"
                f" {(proc.stderr or proc.stdout).strip()}",
                file=sys.stderr,
            )
    return reconciled


# ---- cmux primitives -------------------------------------------------------


def _cmux(*args: str, timeout: float = 20.0) -> subprocess.CompletedProcess:
    # A wedged pane must not hang the whole fleet dispatch: bound every cmux
    # call and turn a timeout into a non-zero result so read/verify loops treat
    # it as not-landed and retry, instead of blocking _dispatch forever.
    try:
        return subprocess.run(
            ["cmux", *args], capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired as exc:
        return subprocess.CompletedProcess(
            exc.cmd,
            returncode=124,
            stdout="",
            stderr=f"cmux timed out after {timeout}s",
        )


def read_screen(ws: str, surf: str) -> str:
    try:
        return _cmux("read-screen", "--workspace", ws, "--surface", surf).stdout
    except Exception:
        return ""


def observe_screen(
    ws: str, surf: str
) -> tuple[str, subprocess.CompletedProcess]:
    """Return one typed lane observation without turning probe failure into idle."""
    result = _cmux("read-screen", "--workspace", ws, "--surface", surf)
    if result.returncode != 0:
        return "unknown", result
    return ("working" if is_working(result.stdout) else "idle"), result


def send_text(ws: str, surf: str, text: str) -> subprocess.CompletedProcess:
    # `cmux send` treats literal newlines as Enter keystrokes.  A stage prompt is
    # multiline, so using it here starts the worker on the first paragraph and
    # queues the rest as follow-up messages.  Buffer paste preserves the entire
    # payload as one bracketed-paste operation and never submits it.
    name = f"orch-{os.getpid()}-{time.monotonic_ns()}"
    staged = _cmux("set-buffer", "--name", name, text)
    if staged.returncode != 0:
        return staged
    return _cmux(
        "paste-buffer",
        "--name",
        name,
        "--workspace",
        ws,
        "--surface",
        surf,
    )


def send_enter(ws: str, surf: str) -> subprocess.CompletedProcess:
    return _cmux("send-key", "--workspace", ws, "--surface", surf, "enter")


def focus(ws: str, pane: str | None) -> None:
    # User directive 2026-07-13: NEVER steal the user's screen focus. Dispatch
    # must not yank the visible cmux view to another lane/workspace; the user
    # stays wherever they are. Pre-focusing narrow ws69 panes is therefore OFF
    # by default -- the phase-3 verify-and-resend loop already recovers any
    # dropped paste without needing focus. Set CMUX_FLEET_FOCUS=1 to opt back
    # into the old pre-focus behavior if a pane ever proves unreachable without it.
    if pane and os.environ.get("CMUX_FLEET_FOCUS") == "1":
        _cmux("focus-pane", "--workspace", ws, "--pane", pane)


def is_working(screen: str) -> bool:
    return WORKING_RE.search(screen) is not None


def landed(ws: str, surf: str, prompt: str, *, screen: str | None = None) -> bool:
    """True if the TAIL of `prompt` is visible in the composer (paste stuck).

    The tail is what remains on the input line after a long paste, and
    whitespace-stripping both sides survives the composer's soft-wrapping.
    """
    anchor = re.sub(r"\s+", "", prompt)[-28:]
    if not anchor:
        return True
    return anchor in re.sub(
        r"\s+", "", read_screen(ws, surf) if screen is None else screen
    )


def _anchored_prompt(prompt: str, lane: str) -> str:
    """Return one transport packet with an unambiguous terminal marker."""

    import hashlib

    digest = hashlib.sha256(f"{lane}\0{prompt}".encode()).hexdigest()[:24]
    return f"{prompt.rstrip()}\n\nORCH_DISPATCH_END_{digest}"


# ---- registry --------------------------------------------------------------


def save_cfg(cfg: dict, path: str) -> None:
    """Publish through the extracted backend and local patchable seam."""

    _lanes_registry.save_cfg(cfg, path, atomic_replace_cfg=_atomic_replace_cfg)


def resolve(cfg: dict, token: str) -> list[str]:
    if token in cfg.get("groups", {}):
        return list(cfg["groups"][token])
    if token in cfg.get("lanes", {}):
        return [token]
    if ":" in token:  # ad-hoc inline
        return [token]
    raise SystemExit(f"unknown lane/group: {token!r} (run: cmux-fleet discover)")


def lane_refs(cfg: dict, name: str) -> tuple[str, str, str | None]:
    if name in cfg.get("lanes", {}):
        e = cfg["lanes"][name]
        return e["workspace"], e["surface"], e.get("pane") or None
    parts = name.split(":")
    if len(parts) >= 4 and parts[0] == "workspace" and parts[2] == "surface":
        pane = ":".join(parts[4:]) if len(parts) > 4 else None
        return f"{parts[0]}:{parts[1]}", f"{parts[2]}:{parts[3]}", pane
    if len(parts) == 2:  # "66:241"
        return f"workspace:{parts[0]}", f"surface:{parts[1]}", None
    raise SystemExit(f"cannot resolve lane {name!r}")


def expand(cfg: dict, tokens: list[str]) -> list[str]:
    out: list[str] = []
    for t in tokens:
        for lane in resolve(cfg, t):
            if lane not in out:
                out.append(lane)
    return out


# ---- discover --------------------------------------------------------------

TREE_PANE = re.compile(r"pane\s+(pane:\d+)")
TREE_SURF = re.compile(r'surface\s+(surface:\d+)\s+\[terminal\](?:\s+"([^"]*)")?')


def discover(workspaces: list[str], path: str, merge: bool) -> None:
    target = _validate_mutable_registry_path(path)
    parent = os.path.dirname(target)
    target_name = os.path.basename(target)
    with _PinnedRegistryParent(target) as parent_fd:
        with _RegistryLock(parent_fd, target_name, target):
            # Validate existing bytes even for --replace. A torn registry is
            # evidence of an interrupted/manual writer and must never be erased.
            existing = _load_cfg_pinned(parent_fd, target_name, target)
            cfg = existing if merge else empty_lanes_document()
            for ws in workspaces:
                proc = _cmux("tree", "--workspace", ws)
                if proc.returncode != 0:
                    raise LanesConfigError(
                        f"cmux tree failed for {ws}:"
                        f" {(proc.stderr or proc.stdout).strip()}"
                    )
                out = proc.stdout
                pane = None
                members: list[str] = []
                for line in out.splitlines():
                    mp = TREE_PANE.search(line)
                    if mp:
                        pane = mp.group(1)
                        continue
                    ms = TREE_SURF.search(line)
                    if ms:
                        surf = ms.group(1)
                        num = surf.split(":")[1]
                        cfg["lanes"][num] = {
                            "workspace": ws,
                            "surface": surf,
                            "pane": pane or "",
                        }
                        members.append(num)
                        pane = None
                cfg["groups"][ws.replace(":", "")] = members
                print(f"{ws}: {len(members)} lanes -> {' '.join(members)}")
            cfg["groups"]["all"] = sorted(
                {
                    n
                    for g, members in cfg["groups"].items()
                    if g != "all"
                    for n in members
                },
                key=lambda x: (not x.isdigit(), int(x) if x.isdigit() else x),
            )
            _atomic_replace_cfg(
                cfg,
                target,
                parent_fd=parent_fd,
                parent=parent,
                target_name=target_name,
            )
    print(f"wrote {target} ({len(cfg['lanes'])} lanes)")


# ---- sweep / read ----------------------------------------------------------


def sweep(
    cfg: dict, tokens: list[str], orch_store: str | None = None, reconcile: bool = False
) -> int:
    if tokens:
        lanes = expand(cfg, tokens)
    elif "all" in cfg.get("groups", {}):
        lanes = expand(cfg, ["all"])
    else:
        lanes = list(cfg.get("lanes", {}))
    working = 0
    idle: list[str] = []
    unknown = 0
    for lane in lanes:
        ws, surf, _ = lane_refs(cfg, lane)
        state, observation = observe_screen(ws, surf)
        if state == "working":
            working += 1
            m = TIMER_RE.findall(observation.stdout)
            print(f"  {lane}: WORKING {m[-1] if m else ''}".rstrip())
        elif state == "idle":
            idle.append(lane)
            print(f"  {lane}: IDLE")
        else:
            unknown += 1
            detail = (observation.stderr or f"exit {observation.returncode}").strip()
            print(f"  {lane}: UNKNOWN ({detail})")
    print(f"WORKING {working}/{len(lanes)}")
    # Screen state is diagnostic only.  Persist IDLE for observability when
    # requested, but never release a worker lease from glyph/text absence.
    if reconcile and orch_store and idle:
        proc = _orch(
            ["reconcile-observed", "--idle", ",".join(idle), "--store", orch_store]
        )
        out = (proc.stdout or proc.stderr).strip()
        if out:
            print(out)
    # Self-steering completion: auto-solve in-acceptance nodes whose evidence
    # gate is green (no manual step), then observe on_main for solved nodes so
    # external merges flip integration status without the master merging. Both
    # best-effort: a failure warns but never fails the sweep.
    if reconcile and orch_store:
        for verb in (["auto-solve"], ["reconcile-integration"]):
            proc = _orch([*verb, "--store", orch_store])
            out = (proc.stdout or proc.stderr).strip()
            if out:
                print(out)
    if unknown:
        return 2
    return 0 if working == len(lanes) else 1


def _worker_lanes(cfg: dict, tokens: list[str] | None = None) -> list[str]:
    """Return worker lanes only, across every workspace in the registry."""

    candidates = expand(cfg, tokens) if tokens else list(cfg.get("lanes", {}))
    return [lane for lane in candidates if cfg["lanes"][lane].get("role") == "worker"]


def _active_lane_checkout(orch_store: str | None, lane: str) -> tuple[str, str] | None:
    """Resolve the exact active leased checkout and branch for one lane."""

    if not orch_store:
        return None
    try:
        store = Store.open(Path(orch_store))
        events = store.project_all().events
        active_ids = _active_lease_ids(events)
        matches = [
            lease
            for lease in execution_leases(events)
            if lease.lease_id in active_ids and lease.lane == lane
        ]
    except (OSError, ValueError, OrchError):
        return None
    if len(matches) != 1:
        return None
    lease = matches[0]
    return str(lease.checkout_path), lease.branch or "(detached)"


def _lane_branch_tip(
    entry: dict, *, orch_store: str | None = None, lane: str = ""
) -> tuple[str, str] | None:
    execution = entry.get("execution") or {}
    active = _active_lane_checkout(orch_store, lane)
    root = (
        active[0]
        if active
        else (execution.get("worktree_root") or execution.get("repository_root"))
    )
    if not root:
        return None
    try:
        branch = subprocess.run(
            ["git", "-C", root, "branch", "--show-current"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        tip = subprocess.run(
            ["git", "-C", root, "rev-parse", "--short=9", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if branch.returncode or tip.returncode:
        return None
    observed_branch = active[1] if active else (branch.stdout.strip() or "(detached)")
    return observed_branch, tip.stdout.strip()


def _frontier_capacity(orch_store: str | None) -> tuple[int, int] | None:
    if not orch_store:
        return None
    proc = _orch(["frontier", "--store", orch_store])
    if proc.returncode != 0:
        return None
    match = FRONTIER_CAPACITY_RE.search(proc.stdout)
    if not match:
        return None
    return int(match.group(1)), int(match.group(3))


def _shared_root_integrity(cfg: dict) -> dict[str, tuple[str, tuple[str, ...]]]:
    """Observe each shared repository once; never infer cause from its state."""
    roots = {
        str(Path(entry["execution"]["repository_root"]).resolve(strict=False))
        for entry in cfg.get("lanes", {}).values()
        if entry.get("role") == "worker"
        and isinstance(entry.get("execution"), dict)
        and entry["execution"].get("repository_root")
    }
    observations: dict[str, tuple[str, tuple[str, ...]]] = {}
    for root in sorted(roots):
        branch = subprocess.run(
            ["git", "-C", root, "branch", "--show-current"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        dirty = subprocess.run(
            ["git", "-C", root, "status", "--porcelain=v1", "-z"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if branch.returncode or dirty.returncode:
            detail = (branch.stderr or dirty.stderr or "git probe failed").strip()
            raise OSError(f"{root}: {detail}")
        observations[root] = (
            branch.stdout.strip() or "(detached)",
            tuple(sorted(item for item in dirty.stdout.split("\0") if item)),
        )
    return observations


def _emit_monitor_event(kind: str, **data) -> None:
    payload = {"event": kind, "timestamp": time.time(), **data}
    print(json.dumps(payload, sort_keys=True), flush=True)


def _publish_fleet_observation(
    orch_store: str, observations: dict[str, tuple[str, float]], lanes: list[str]
) -> None:
    published_at = time.time()
    lane_payload: dict[str, dict[str, str | float]] = {}
    for lane in lanes:
        state, observed_at = observations.get(lane, ("unknown", published_at))
        lane_payload[lane] = {"state": state, "observed_at": observed_at}
    payload = {
        "schema_version": 2,
        "observed_at": published_at,
        "lanes": lane_payload,
    }
    atomic_write_text(
        Path(orch_store) / "runtime" / "fleet-observation.json",
        json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n",
        mode=0o600,
    )


def monitor(
    cfg: dict,
    tokens: list[str],
    *,
    orch_store: str | None,
    interval: float = 10.0,
    once: bool = False,
    max_polls: int | None = None,
) -> int:
    """Watch physical workers and branch progress without conflating them.

    Pane transitions require two identical full-screen observations.  Initial
    observations establish a baseline and are never reported as transitions.
    Branch tips are independent facts and emit only when an established tip
    changes.  The process stays in the foreground so death is visible to its
    supervisor instead of looking like a quiet, healthy monitor.
    """

    lanes = _worker_lanes(cfg, tokens or None)
    if not lanes:
        print("cmux-fleet: monitor found no worker lanes", file=sys.stderr)
        return 2
    confirmed: dict[str, str] = {}
    previous_raw: dict[str, str] = {}
    tips: dict[str, tuple[str, str]] = {}
    read_errors: dict[str, str] = {}
    root_baseline: dict[str, str] = {}
    root_states: dict[str, tuple[str, tuple[str, ...]]] = {}
    root_error: str | None = None
    observation_error: str | None = None
    last_divergence: tuple[int, int] | None = None
    polls = 0
    while True:
        poll_observations: dict[str, tuple[str, float]] = {}
        for lane in lanes:
            entry = cfg["lanes"][lane]
            ws, surf, _pane = lane_refs(cfg, lane)
            state, screen_proc = observe_screen(ws, surf)
            if state == "unknown":
                detail = (
                    screen_proc.stderr or f"exit {screen_proc.returncode}"
                ).strip()
                if read_errors.get(lane) != detail:
                    _emit_monitor_event(
                        "monitor_error",
                        lane=lane,
                        workspace=ws,
                        surface=surf,
                        error=detail,
                    )
                read_errors[lane] = detail
                poll_observations[lane] = ("unknown", time.time())
                continue
            if lane in read_errors:
                _emit_monitor_event(
                    "monitor_recovered", lane=lane, workspace=ws, surface=surf
                )
                del read_errors[lane]
            raw = state
            if previous_raw.get(lane) == raw:
                old = confirmed.get(lane)
                if old is not None and old != raw:
                    _emit_monitor_event(
                        "pane_transition",
                        lane=lane,
                        workspace=ws,
                        surface=surf,
                        previous=old,
                        state=raw,
                    )
                confirmed[lane] = raw
            previous_raw[lane] = raw
            poll_observations[lane] = (confirmed.get(lane, "unknown"), time.time())

            current_tip = _lane_branch_tip(entry, orch_store=orch_store, lane=lane)
            old_tip = tips.get(lane)
            if current_tip is not None:
                if old_tip is not None and old_tip != current_tip:
                    _emit_monitor_event(
                        "branch_tip",
                        lane=lane,
                        branch=current_tip[0],
                        previous_tip=old_tip[1],
                        tip=current_tip[1],
                    )
                tips[lane] = current_tip

        try:
            roots = _shared_root_integrity(cfg)
        except (OSError, subprocess.TimeoutExpired) as exc:
            detail = str(exc)
            if root_error != detail:
                _emit_monitor_event("shared_root_probe_error", error=detail)
            root_error = detail
        else:
            if root_error is not None:
                _emit_monitor_event("shared_root_probe_recovered")
                root_error = None
            for root, current in roots.items():
                root_baseline.setdefault(root, current[0])
                breached = bool(current[1]) or current[0] != root_baseline[root]
                previous = root_states.get(root)
                previous_breached = previous is not None and (
                    bool(previous[1]) or previous[0] != root_baseline[root]
                )
                if breached and (previous is None or current != previous):
                    _emit_monitor_event(
                        "shared_root_breach",
                        root=root,
                        branch=current[0],
                        expected_branch=root_baseline[root],
                        dirty=list(current[1]),
                    )
                elif not breached and previous_breached:
                    _emit_monitor_event(
                        "shared_root_recovered",
                        root=root,
                        branch=current[0],
                        expected_branch=root_baseline[root],
                    )
                root_states[root] = current

        if orch_store:
            try:
                _publish_fleet_observation(orch_store, poll_observations, lanes)
            except OSError as exc:
                detail = str(exc)
                if observation_error != detail:
                    _emit_monitor_event("fleet_observation_error", error=detail)
                observation_error = detail
            else:
                if observation_error is not None:
                    _emit_monitor_event("fleet_observation_recovered")
                observation_error = None

        # Capacity comparisons use only debounced states.  A single torn read
        # must not manufacture an apparent scheduling discrepancy either.
        physical_working = sum(state == "working" for state in confirmed.values())
        capacity = (
            _frontier_capacity(orch_store) if len(confirmed) == len(lanes) else None
        )
        divergence = None
        if capacity is not None and capacity[0] != physical_working:
            divergence = (physical_working, capacity[0])
            if divergence != last_divergence:
                _emit_monitor_event(
                    "capacity_divergence",
                    physical_working=physical_working,
                    dag_busy=capacity[0],
                    dag_free=capacity[1],
                    worker_lanes=len(lanes),
                )
        last_divergence = divergence
        polls += 1
        if once or (max_polls is not None and polls >= max_polls):
            return 0
        time.sleep(interval)


def read_lane(cfg: dict, lane: str, n: int) -> None:
    ws, surf, _ = lane_refs(cfg, lane)
    lines = [line for line in read_screen(ws, surf).splitlines() if line.strip()]
    print("\n".join(lines[-n:]))


# ---- dispatch (phase-batched) ----------------------------------------------


def _dispatch(
    cfg: dict,
    mapping: dict,
    do_new: bool,
    settle: float,
    tries: int,
    verify: bool,
    orch_store: str | None = None,
    node_map: dict | None = None,
    snapshot_ref: str | None = None,
    stage: str | None = None,
    policy_json: str = "{}",
    base_revision: str | None = None,
    reviewed_lease_id: str | None = None,
) -> int:
    node_map = node_map or {}

    # Phase -2: stage rendering + routing (self-steering path only).
    template_versions: dict[str, str] = {}
    if stage:
        if not orch_store:
            print("ABORT: --stage requires --orch-store", file=sys.stderr)
            return 2
        prep = _stage_dispatch_prep(node_map, stage, mapping, orch_store)
        if prep is None:
            return 2
        mapping, template_versions = prep

    # Resolve every target up front: (lane, ws, surf, pane, prompt).
    targets = []
    for lane, prompt in mapping.items():
        if orch_store and stage:
            try:
                require_current_orch_executable(
                    cfg["lanes"][lane],
                    current_executable=Path(PLUGIN_ROOT) / "bin" / "orch",
                    source=f"lane {lane}",
                )
            except LanesConfigError as exc:
                print(f"ABORT: {exc}", file=sys.stderr)
                return 2
        ws, surf, pane = lane_refs(cfg, lane)
        targets.append((lane, ws, surf, pane, prompt))

    # A staged retry must prove physical idleness before it allocates a lease,
    # creates a worktree, or records a dispatch attempt.  The fresh-launch path
    # repeats this check for TOCTOU, but discovering a busy/unknown pane here
    # leaves nothing to unwind and cannot supersede an older live worker.
    if stage:
        unavailable: list[str] = []
        for lane, ws, surf, _pane, _prompt in targets:
            state, _observation = observe_screen(ws, surf)
            if state != "idle":
                unavailable.append(f"{lane}={state.upper()}")
        if unavailable:
            print(
                "ABORT: staged dispatch requires positively idle lane(s) before "
                "lease preparation: " + ", ".join(unavailable),
                file=sys.stderr,
            )
            return 2
    leases: dict[tuple[str, str], dict] = {}
    if orch_store:
        if stage and not _preflight_stage_hook_carriers(
            node_map=node_map, stage=stage, orch_store=orch_store
        ):
            return 2
        prepared = _prepare_execution_leases(
            targets,
            cfg,
            node_map,
            orch_store,
            stage,
            policy_json,
            base_revision,
            reviewed_lease_id,
        )
        if prepared is None:
            return 2
        leases = prepared
        if stage and not _prepare_fresh_worker_launch_context(leases):
            return 2
        targets = _attach_lease_context(targets, node_map, leases, orch_store)

    # The exact staged packet (including its acknowledgement marker) is what is
    # captured and transported.  Non-orchestrated notification/send users keep
    # their existing payload contract.
    atomic_stage = bool(orch_store and stage)
    if atomic_stage:
        targets = [
            (lane, ws, surf, pane, _anchored_prompt(prompt, lane))
            for lane, ws, surf, pane, prompt in targets
        ]

    # Phase -1: capture-before-dispatch (fail-closed; no cmux call on failure).
    attempts: dict[tuple[str, str], int] = {}
    if orch_store:
        attempts, capture_complete = _capture_all(
            targets,
            node_map,
            orch_store,
            snapshot_ref,
            template_versions,
            stage=stage,
            leases=leases,
        )
        if not capture_complete:
            _abort_captured(attempts, orch_store)
            return 2
        # Capture is complete before the first exit/launch mutation. A failed
        # relaunch or binding is therefore closed as positively unsent rather
        # than leaving an unaccounted captured attempt behind.
        if stage and not _launch_fresh_worker_sessions(leases, orch_store):
            _abort_captured(attempts, orch_store)
            return 2
        if _bind_worker_sessions(leases, orch_store) is None:
            _abort_captured(attempts, orch_store)
            return 2

    # Announce only after every fail-closed preflight and capture succeeded.
    # Otherwise stderr's ABORT could be followed by a misleading dispatch banner.
    print(f"dispatching {len(targets)} lane(s) (new={do_new}, verify={verify}) ...")

    # Phase 0: focus narrow panes (ws69) so they accept the paste.
    focused = False
    for _l, ws, _s, pane, _p in targets:
        if pane:
            focus(ws, pane)
            focused = True
    if focused:
        time.sleep(1)

    # Phase 1: reset context on all lanes at once. A positive reset transport
    # failure makes the lane ineligible for task text: its old agent/composer
    # may still be active, so continuing would target the wrong session.
    reset_failed: set[str] = set()
    if do_new:
        for lane, ws, surf, _pane, _p in targets:
            reset = send_text(ws, surf, "/new")
            submitted = send_enter(ws, surf) if reset.returncode == 0 else None
            if reset.returncode != 0 or submitted is None or submitted.returncode != 0:
                reset_failed.add(lane)
        time.sleep(max(settle, 3.0))  # reset animation eats keystrokes

    # Phase 2: paste the prompt text to all lanes and retain positive transport
    # failures separately from ambiguous screen verification.
    delivered: dict[str, bool] = {}
    for lane, ws, surf, _pane, prompt in targets:
        delivered[lane] = (
            lane not in reset_failed and send_text(ws, surf, prompt).returncode == 0
        )
    time.sleep(settle)

    # Phase 3: retry only a positively failed transport.  For staged work the
    # end marker is a mandatory acknowledgement: Enter is forbidden until the
    # complete packet is visibly present in an idle composer.  Missing markers
    # are ambiguous and therefore never trigger a duplicate paste.
    if verify:
        for _ in range(tries):
            drops = [
                (ws, surf, p)
                for _l, ws, surf, _pn, p in targets
                if _l not in reset_failed and not delivered.get(_l, False)
            ]
            if not drops:
                break
            for ws, surf, p in drops:
                proc = send_text(ws, surf, p)
                for lane, lane_ws, lane_surf, _pane, _prompt in targets:
                    if lane_ws == ws and lane_surf == surf and proc.returncode == 0:
                        delivered[lane] = True
            time.sleep(settle)

    if atomic_stage:
        for lane, ws, surf, _pane, prompt in targets:
            if not delivered.get(lane, False):
                continue
            state, observation = observe_screen(ws, surf)
            if state != "idle" or not landed(
                ws, surf, prompt, screen=observation.stdout
            ):
                delivered[lane] = False
                print(
                    f"ABORT: lane {lane} did not acknowledge the complete "
                    "dispatch end marker in an idle composer",
                    file=sys.stderr,
                )

    # Phase 4: submit (Enter) on all lanes.
    for lane, ws, surf, _pane, _p in targets:
        if delivered.get(lane, False) and send_enter(ws, surf).returncode != 0:
            delivered[lane] = False
    time.sleep(settle)

    # Phase 5: verify Working; retry Enter only on stragglers.
    status: dict[str, bool | None] = {}
    if verify:
        for _ in range(tries):
            observations = [
                (lane, ws, surf, observe_screen(ws, surf)[0])
                for lane, ws, surf, _pane, _prompt in targets
            ]
            pending = [
                (lane, ws, surf)
                for lane, ws, surf, state in observations
                if state == "idle"
            ]
            pend_ids = {p[0] for p in pending}
            unknown_ids = {
                lane
                for lane, _ws, _surf, state in observations
                if state == "unknown"
            }
            for lane, *_ in targets:
                status[lane] = None if lane in unknown_ids else lane not in pend_ids
            if not pending:
                break
            for lane, ws, surf in pending:
                if delivered.get(lane, False) and send_enter(ws, surf).returncode != 0:
                    delivered[lane] = False
            time.sleep(settle)
    else:
        for lane, *_ in targets:
            status[lane] = None

    outcomes: dict[str, str] = {}
    diagnostic_working = 0
    for lane, *_ in targets:
        st = status.get(lane)
        if not delivered.get(lane, False):
            label = outcome = "positively_unsent"
        elif st is True:
            label = outcome = "dispatch_delivered"
            diagnostic_working += 1
        else:
            label = outcome = "verification_unknown"
        outcomes[lane] = outcome
        flag = "OK " if outcome != "positively_unsent" else "!! "
        print(f"  {flag}{lane}: {label}")
    rc = 1 if "positively_unsent" in outcomes.values() else 0
    if verify:
        print(f"SCREEN-WORKING {diagnostic_working}/{len(targets)} (diagnostic only)")
    if orch_store:
        reconciled = _reconcile_all(targets, node_map, orch_store, attempts, outcomes)
        positively_unsent = {
            key for key in reconciled if outcomes[key[0]] == "positively_unsent"
        }
        _revoke_worker_sessions(leases, positively_unsent, reason="positively_unsent")
    return rc


def enter_cmd(cfg: dict, tokens: list[str]) -> int:
    lanes = expand(cfg, tokens)
    failures = 0
    for lane in lanes:
        ws, surf, _ = lane_refs(cfg, lane)
        entered = send_enter(ws, surf)
        if entered.returncode != 0:
            failures += 1
            print(f"  {lane}: ENTER-FAILED", file=sys.stderr)
            continue
        time.sleep(0.5)
        wk = is_working(read_screen(ws, surf))
        print(f"  {lane}: {'WORKING' if wk else 'IDLE'}")
    return 2 if failures else 0


def notify_cmd(cfg: dict, tokens: list[str], prompt: str) -> int:
    """Send one operator message without minting or replacing a worker lease."""

    failures: list[str] = []
    for lane in expand(cfg, tokens):
        ws, surf, _pane = lane_refs(cfg, lane)
        sent = send_text(ws, surf, prompt)
        if sent.returncode != 0:
            failures.append(lane)
            continue
        if send_enter(ws, surf).returncode != 0:
            failures.append(lane)
    if failures:
        print(
            "ABORT: notification transport failed for lane(s): " + ", ".join(failures),
            file=sys.stderr,
        )
        return 2
    return 0


def interrupt_cmd(cfg: dict, tokens: list[str]) -> int:
    """Request interruption through the sanctioned fleet transport."""

    failures: list[str] = []
    for lane in expand(cfg, tokens):
        ws, surf, _pane = lane_refs(cfg, lane)
        result = _cmux("send-key", "--workspace", ws, "--surface", surf, "escape")
        if result.returncode != 0:
            failures.append(lane)
    if failures:
        print(
            "ABORT: interrupt transport failed for lane(s): " + ", ".join(failures),
            file=sys.stderr,
        )
        return 2
    return 0


def recover_shell_cmd(cfg: dict, tokens: list[str]) -> int:
    """Cancel only a positively identified shell continuation prompt."""

    failures: list[str] = []
    for lane in expand(cfg, tokens):
        ws, surf, _pane = lane_refs(cfg, lane)
        screen = _cmux("read-screen", "--workspace", ws, "--surface", surf)
        lines = [line.rstrip() for line in screen.stdout.splitlines() if line.strip()]
        if (
            screen.returncode != 0
            or not lines
            or not _SHELL_CONTINUATION_RE.search(lines[-1])
        ):
            failures.append(lane)
            continue
        cancelled = _cmux("send-key", "--workspace", ws, "--surface", surf, "ctrl+c")
        lease = {"workspace": ws, "surface": surf}
        if cancelled.returncode != 0 or not _await_shell_prompt(lease):
            failures.append(lane)
    if failures:
        print(
            "ABORT: shell recovery refused or failed for lane(s): "
            + ", ".join(failures),
            file=sys.stderr,
        )
        return 2
    return 0


# ---- prompt sourcing -------------------------------------------------------


def read_prompt(
    prompt: str | None, prompt_file: str | None, *, stage: str | None = None
) -> str:
    if prompt_file:
        return sys.stdin.read() if prompt_file == "-" else open(prompt_file).read()
    if prompt is not None:
        return sys.stdin.read() if prompt == "-" else prompt
    if stage:
        raise SystemExit(
            f"--stage {stage} requires dispatch context via --prompt or"
            " --prompt-file; the context is rendered into the stage template"
        )
    raise SystemExit("need --prompt or --prompt-file")


def _is_plugin_default(path: str) -> bool:
    return os.path.realpath(path) == os.path.realpath(_plugin_default_lanes())


def _require_dispatchable_registry(path: str) -> None:
    if _is_plugin_default(path):
        raise LanesConfigError(
            f"lanes registry {path} is the read-only empty plugin default and"
            " cannot dispatch; run discover with --config PATH, set CMUX_LANES,"
            " or create a project .orchestration/lanes.json"
        )
    if not os.path.isfile(path):
        raise LanesConfigError(
            f"lanes registry {path} does not exist and cannot dispatch; run"
            " discover against an explicit or project-owned registry first"
        )


def _resolve_orch_store() -> str | None:
    """Resolve the layered orch binding once for a fleet command."""

    proc = _orch(["resolve-store", "--json"])
    if proc.returncode != 0:
        raise LanesConfigError(
            "orch store resolution failed closed: "
            + (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        )
    try:
        payload = json.loads(proc.stdout)
    except (json.JSONDecodeError, TypeError) as exc:
        raise LanesConfigError(
            f"orch store resolution returned invalid JSON: {proc.stdout!r}"
        ) from exc
    if not isinstance(payload, dict):
        raise LanesConfigError("orch store resolution returned a non-object payload")
    state = payload.get("state")
    if state == "resolved":
        store = payload.get("store")
        if not isinstance(store, str) or not store:
            raise LanesConfigError(
                "orch store resolution claimed resolved without a store path"
            )
        return store
    if state in {"absent", "parked"}:
        return None
    if state == "broken":
        raise LanesConfigError(
            "orch store resolution failed closed: "
            + str(payload.get("error") or "broken binding")
        )
    raise LanesConfigError(f"orch store resolution returned unknown state {state!r}")


# ---- main ------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="cmux-fleet",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--config")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("discover")
    d.add_argument("workspaces", nargs="+")
    d.add_argument("--replace", action="store_true")

    s = sub.add_parser("sweep")
    s.add_argument("tokens", nargs="*")
    s.add_argument(
        "--orch-store",
        help="orch store; with --reconcile, record diagnostic IDLE observations",
    )
    s.add_argument(
        "--reconcile",
        action="store_true",
        help="record worker_idle without releasing capacity; explicit"
        " worker_terminal or positively_unsent evidence closes a dispatch",
    )

    m = sub.add_parser(
        "monitor",
        help="continuously watch all worker panes, branch tips, and DAG capacity",
    )
    m.add_argument("tokens", nargs="*", help="optional lane/group filter")
    m.add_argument("--orch-store", help="orch store used for capacity comparison")
    m.add_argument("--interval", type=float, default=10.0)
    m.add_argument(
        "--once", action="store_true", help="take one baseline sample and exit"
    )

    r = sub.add_parser("read")
    r.add_argument("lane")
    r.add_argument("-n", type=int, default=20)

    sn = sub.add_parser("send")
    sn.add_argument("--lanes", required=True, help="comma/space list of lanes/groups")
    sn.add_argument("--new", action="store_true")
    sn.add_argument("--no-verify", action="store_true")
    sn.add_argument("--settle", type=float, default=2.0)
    sn.add_argument("--tries", type=int, default=3)
    sn.add_argument("--prompt")
    sn.add_argument("--prompt-file")
    sn.add_argument(
        "--node",
        action="append",
        default=[],
        help="lane=node_id mapping for orch capture (repeatable)",
    )
    sn.add_argument(
        "--orch-store", help="orch store dir; enables capture-before-dispatch"
    )
    sn.add_argument("--snapshot", help="frontier snapshot ref for this dispatch")
    sn.add_argument(
        "--stage",
        help="dispatch stage: render the stage prompt and enforce routing"
        f" ({'/'.join(DISPATCH_STAGES)})",
    )
    sn.add_argument(
        "--policy",
        default="{}",
        help="closed dispatch-policy JSON (changed-file cardinality is unlimited;"
        " an empty permitted_checkout_paths attaches the leased checkout)",
    )
    sn.add_argument("--base-revision", help="exact dispatch base SHA")
    sn.add_argument(
        "--reviewed-lease",
        help="implementation lease reviewed by a review-class dispatch",
    )

    se = sub.add_parser("send-each")
    se.add_argument(
        "spec", help="JSON {lane: prompt} or {do_new, lanes:{...}, nodes:{...}}"
    )
    se.add_argument("--new", action="store_true")
    se.add_argument("--no-verify", action="store_true")
    se.add_argument("--settle", type=float, default=2.0)
    se.add_argument("--tries", type=int, default=3)
    se.add_argument(
        "--orch-store", help="orch store dir; enables capture-before-dispatch"
    )
    se.add_argument("--snapshot", help="frontier snapshot ref for this dispatch")
    se.add_argument(
        "--stage",
        help="dispatch stage: render the stage prompt and enforce routing"
        f" ({'/'.join(DISPATCH_STAGES)})",
    )
    se.add_argument(
        "--policy",
        default="{}",
        help="closed dispatch-policy JSON (changed-file cardinality is unlimited;"
        " an empty permitted_checkout_paths attaches the leased checkout)",
    )
    se.add_argument("--base-revision", help="exact dispatch base SHA")
    se.add_argument(
        "--reviewed-lease",
        help="implementation lease reviewed by a review-class dispatch",
    )

    nt = sub.add_parser(
        "notify",
        help="message running lanes without creating a dispatch or worker lease",
    )
    nt.add_argument("--lanes", required=True, help="comma/space list of lanes/groups")
    nt.add_argument("--prompt")
    nt.add_argument("--prompt-file")

    it = sub.add_parser(
        "interrupt", help="request that running lanes stop without closing their leases"
    )
    it.add_argument("--lanes", required=True, help="comma/space list of lanes/groups")

    rs = sub.add_parser(
        "recover-shell",
        help="cancel a verified shell continuation prompt without dispatching text",
    )
    rs.add_argument("--lanes", required=True, help="comma/space list of lanes/groups")

    en = sub.add_parser("enter")
    en.add_argument("lanes", nargs="+")

    a = p.parse_args(argv)
    if a.config is None:
        a.config = (
            _resolve_discovery_config()
            if a.cmd == "discover"
            else _resolve_lanes_config()
        )

    if a.cmd == "discover":
        discover(a.workspaces, a.config, merge=not a.replace)
        return 0
    cfg = load_cfg(a.config)
    if a.cmd in {
        "send",
        "send-each",
        "notify",
        "interrupt",
        "recover-shell",
        "enter",
    }:
        _require_dispatchable_registry(a.config)
    if a.cmd in {"sweep", "monitor", "send", "send-each"} and a.orch_store is None:
        a.orch_store = _resolve_orch_store()
    if a.cmd == "sweep":
        return sweep(cfg, a.tokens, orch_store=a.orch_store, reconcile=a.reconcile)
    if a.cmd == "monitor":
        return monitor(
            cfg,
            a.tokens,
            orch_store=a.orch_store,
            interval=a.interval,
            once=a.once,
        )
    if a.cmd == "read":
        read_lane(cfg, a.lane, a.n)
        return 0
    if a.cmd == "enter":
        return enter_cmd(cfg, a.lanes)
    if a.cmd == "notify":
        toks = [t for t in re.split(r"[,\s]+", a.lanes) if t]
        return notify_cmd(cfg, toks, read_prompt(a.prompt, a.prompt_file))
    if a.cmd == "interrupt":
        toks = [t for t in re.split(r"[,\s]+", a.lanes) if t]
        return interrupt_cmd(cfg, toks)
    if a.cmd == "recover-shell":
        toks = [t for t in re.split(r"[,\s]+", a.lanes) if t]
        return recover_shell_cmd(cfg, toks)
    if a.cmd == "send":
        toks = [t for t in re.split(r"[,\s]+", a.lanes) if t]
        prompt = read_prompt(a.prompt, a.prompt_file, stage=a.stage)
        mapping = {lane: prompt for lane in expand(cfg, toks)}
        node_map = {}
        for pair in a.node:
            lane, sep, node_spec = pair.partition("=")
            nodes = [n for n in node_spec.split(",") if n]
            if not sep or not nodes:
                raise SystemExit(
                    f"--node expects lane=node_id[,node_id...], got {pair!r}"
                )
            node_map.setdefault(lane, []).extend(nodes)
        return _dispatch(
            cfg,
            mapping,
            a.new,
            a.settle,
            a.tries,
            not a.no_verify,
            orch_store=a.orch_store,
            node_map=node_map,
            snapshot_ref=a.snapshot,
            stage=a.stage,
            policy_json=a.policy,
            base_revision=a.base_revision,
            reviewed_lease_id=a.reviewed_lease,
        )
    if a.cmd == "send-each":
        spec = json.load(open(a.spec))
        do_new = a.new
        node_map = {}
        if isinstance(spec.get("lanes"), dict):
            do_new = spec.get("do_new", do_new)
            node_map = {
                lane: (
                    v if isinstance(v, list) else [n for n in str(v).split(",") if n]
                )
                for lane, v in spec.get("nodes", {}).items()
            }
            spec = spec["lanes"]
        return _dispatch(
            cfg,
            spec,
            do_new,
            a.settle,
            a.tries,
            not a.no_verify,
            orch_store=a.orch_store,
            node_map=node_map,
            snapshot_ref=a.snapshot,
            stage=a.stage,
            policy_json=a.policy,
            base_revision=a.base_revision,
            reviewed_lease_id=a.reviewed_lease,
        )
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except LanesConfigError as exc:
        print(f"cmux-fleet: {exc}", file=sys.stderr)
        sys.exit(2)
