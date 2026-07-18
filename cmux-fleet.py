#!/usr/bin/env python3
"""cmux-fleet: fast, reliable prompt dispatch to a SET of cmux terminals.

Hand-driving `cmux send` + `send-key enter` across many lanes is slow and
misfire-prone. This bakes in every reliability rule the orchestrator learned the
hard way (see cmux-orchestrate SKILL.md) and dispatches the whole set
PHASE-BY-PHASE, so N lanes take ~constant wall-time instead of N x (send+verify).

Rules encoded (each earned by a real misfire, 2026-07-12):
  1. `--workspace` is ALWAYS passed; without it cmux hits the caller's own
     workspace and fails "Surface is not a terminal".
  2. Prompt text is NEVER sent with an inline "\\n" (Codex pastes it as a composer
     newline and nothing submits). Text is sent, THEN a discrete `send-key enter`.
     Prompts go to cmux as subprocess ARGV, never through a shell, so apostrophes,
     $, backticks and = need zero escaping (the zsh minefield is gone).
  3. The prompt is verified to have LANDED in the composer before Enter (squished
     panes drop the paste itself); dropped text is re-sent.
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
  sweep      WORKING/IDLE for lanes or a group (truncation-proof), non-zero if any idle
  read       dump the tail of one lane's screen
  send       ONE prompt to one/many lanes (phase-batched), verify + retry
  send-each  per-lane prompts from a JSON file {lane: prompt} in one shot
  enter      press Enter on a set of lanes (nudge stuck composers)

Examples:
  cmux-fleet discover workspace:66 workspace:67 workspace:69
  cmux-fleet sweep                       # all lanes
  cmux-fleet send --lanes workspace66 --new --prompt "Do the thing."
  cmux-fleet send --lanes 241,245,256 --new --prompt-file task.txt
  echo "Do it." | cmux-fleet send --lanes 241 --new --prompt -
  cmux-fleet send-each jobs.json --new   # {"241":"review ...","245":"rebuild ..."}
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
import subprocess

from orch import lanes_registry as _lanes_registry
from orch.lanes_contract import empty_lanes_document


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


WORKING_RE = re.compile(r"Working.{0,2}\(")
TIMER_RE = re.compile(r"\b\d+m \d+s\b")

# orch capture backend (P15): stdlib-only here; the writer is reached via a
# subprocess to orch, which uses the pre-built skill venv (no network).
ORCH_CLI = os.path.join(PLUGIN_ROOT, "bin", "orch")
ATTEMPT_RE = re.compile(r"attempt=(\d+)")


def _orch(args: list[str], stdin_text: str | None = None) -> subprocess.CompletedProcess:
    # A hung or broken orch call must not crash the whole dispatch loop
    # and strand later lanes' capture/reconcile: bound it and turn a
    # timeout/OS error into a non-zero result, mirroring _cmux().
    try:
        return subprocess.run(
            [ORCH_CLI, *args], input=stdin_text, capture_output=True, text=True,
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


def _stage_dispatch_prep(node_map: dict, stage: str,
                         prompts: dict, orch_store: str):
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
        proc = _orch(["route", head, "--stage", stage, "--json",
                      "--store", orch_store])
        if proc.returncode != 0:
            print(
                f"ABORT: routing refused for {lane}/{head}:"
                f" {(proc.stderr or proc.stdout).strip()}",
                file=sys.stderr,
            )
            return None  # fail-closed: no dispatch without a routed profile
        ctx = tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False, encoding="utf-8")
        try:
            ctx.write(prompts[lane])
            ctx.close()
            proc = _orch(["template", "render", head, "--stage", stage,
                          "--json", "--context-file", ctx.name,
                          "--store", orch_store])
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


def _capture_all(targets, node_map: dict, orch_store: str,
                 snapshot_ref: str | None = None,
                 template_versions: dict[str, str] | None = None,
                 stage: str | None = None,
                 ) -> dict[tuple[str, str], int] | None:
    """Append dispatch_attempted for every (lane, node) BEFORE any cmux call.

    A lane may carry a multi-node slice; each node gets its own capture
    event carrying the full slice. Returns {(lane, node): attempt} on
    success, None when any append failed (capture-before-dispatch is
    fail-closed: the whole send aborts).
    """
    attempts: dict[tuple[str, str], int] = {}
    for lane, _ws, _surf, _pane, prompt in targets:
        nodes = node_map.get(lane) or []
        slice_arg = ",".join(nodes) if nodes else None
        if not nodes:
            print(
                f"  !! {lane}: no node mapping; capturing as 'unattributed'"
                " (shadow mode only)",
                file=sys.stderr,
            )
            nodes = ["unattributed"]
        for node in nodes:
            argv = ["capture", "dispatch", "--node", node, "--lane", lane,
                    "--store", orch_store]
            if snapshot_ref:
                argv += ["--snapshot", snapshot_ref]
            if slice_arg:
                argv += ["--slice", slice_arg]
            version = (template_versions or {}).get(lane)
            if version:
                argv += ["--template-version", version]
            if stage:
                argv += ["--stage", stage]
            proc = _orch(argv, stdin_text=prompt)
            if proc.returncode != 0:
                print(
                    f"ABORT: capture-before-dispatch failed for lane {lane}"
                    f" node {node}: {(proc.stderr or proc.stdout).strip()}",
                    file=sys.stderr,
                )
                return None
            match = ATTEMPT_RE.search(proc.stdout)
            if not match:
                print(
                    f"ABORT: capture returned no attempt for lane {lane}"
                    f" node {node}: {proc.stdout!r}",
                    file=sys.stderr,
                )
                return None
            attempts[(lane, node)] = int(match.group(1))
    return attempts


def _reconcile_all(targets, node_map: dict, orch_store: str,
                   attempts: dict[tuple[str, str], int], status: dict) -> None:
    for lane, *_ in targets:
        st = status.get(lane)
        outcome = "WORKING" if st else ("SENT" if st is None else "NOT-WORKING")
        for node in (node_map.get(lane) or ["unattributed"]):
            proc = _orch(
                ["capture", "result", "--node", node, "--lane", lane,
                 "--attempt", str(attempts[(lane, node)]), "--outcome", outcome,
                 "--store", orch_store],
            )
            if proc.returncode != 0:
                print(
                    f"  !! {lane}/{node}: capture reconcile failed:"
                    f" {(proc.stderr or proc.stdout).strip()}",
                    file=sys.stderr,
                )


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
            exc.cmd, returncode=124, stdout="",
            stderr=f"cmux timed out after {timeout}s",
        )


def read_screen(ws: str, surf: str) -> str:
    try:
        return _cmux("read-screen", "--workspace", ws, "--surface", surf).stdout
    except Exception:
        return ""


def send_text(ws: str, surf: str, text: str) -> None:
    _cmux("send", "--workspace", ws, "--surface", surf, "--", text)


def send_enter(ws: str, surf: str) -> None:
    _cmux("send-key", "--workspace", ws, "--surface", surf, "enter")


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


def landed(ws: str, surf: str, prompt: str) -> bool:
    """True if the TAIL of `prompt` is visible in the composer (paste stuck).

    The tail is what remains on the input line after a long paste, and
    whitespace-stripping both sides survives the composer's soft-wrapping.
    """
    anchor = re.sub(r"\s+", "", prompt)[-28:]
    if not anchor:
        return True
    return anchor in re.sub(r"\s+", "", read_screen(ws, surf))


# ---- registry --------------------------------------------------------------

def save_cfg(cfg: dict, path: str) -> None:
    """Publish through the extracted backend and local patchable seam."""

    _lanes_registry.save_cfg(
        cfg, path, atomic_replace_cfg=_atomic_replace_cfg
    )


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

def sweep(cfg: dict, tokens: list[str], orch_store: str | None = None,
          reconcile: bool = False) -> int:
    if tokens:
        lanes = expand(cfg, tokens)
    elif "all" in cfg.get("groups", {}):
        lanes = expand(cfg, ["all"])
    else:
        lanes = list(cfg.get("lanes", {}))
    working = 0
    idle: list[str] = []
    for lane in lanes:
        ws, surf, _ = lane_refs(cfg, lane)
        scr = read_screen(ws, surf)
        if is_working(scr):
            working += 1
            m = TIMER_RE.findall(scr)
            print(f"  {lane}: WORKING {m[-1] if m else ''}".rstrip())
        else:
            idle.append(lane)
            print(f"  {lane}: IDLE")
    print(f"WORKING {working}/{len(lanes)}")
    # Observation-driven recovery: a lane whose pane is IDLE is not working
    # its dispatch, so free the slot (ground truth beats the store's
    # wall-clock staleness guess). Only fires when the caller opted in with
    # --reconcile and an --orch-store.
    if reconcile and orch_store and idle:
        proc = _orch(["reconcile-observed", "--idle", ",".join(idle),
                      "--store", orch_store])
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
    return 0 if working == len(lanes) else 1


def read_lane(cfg: dict, lane: str, n: int) -> None:
    ws, surf, _ = lane_refs(cfg, lane)
    lines = [l for l in read_screen(ws, surf).splitlines() if l.strip()]
    print("\n".join(lines[-n:]))


# ---- dispatch (phase-batched) ----------------------------------------------

def _dispatch(cfg: dict, mapping: dict, do_new: bool, settle: float,
              tries: int, verify: bool, orch_store: str | None = None,
              node_map: dict | None = None, snapshot_ref: str | None = None,
              stage: str | None = None) -> int:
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
        ws, surf, pane = lane_refs(cfg, lane)
        targets.append((lane, ws, surf, pane, prompt))
    print(f"dispatching {len(targets)} lane(s) (new={do_new}, verify={verify}) ...")

    # Phase -1: capture-before-dispatch (fail-closed; no cmux call on failure).
    attempts: dict[tuple[str, str], int] = {}
    if orch_store:
        captured = _capture_all(targets, node_map, orch_store, snapshot_ref,
                                template_versions, stage=stage)
        if captured is None:
            return 2
        attempts = captured

    # Phase 0: focus narrow panes (ws69) so they accept the paste.
    focused = False
    for _l, ws, _s, pane, _p in targets:
        if pane:
            focus(ws, pane)
            focused = True
    if focused:
        time.sleep(1)

    # Phase 1: reset context on all lanes at once.
    if do_new:
        for _l, ws, surf, _pane, _p in targets:
            send_text(ws, surf, "/new")
            send_enter(ws, surf)
        time.sleep(max(settle, 3.0))  # reset animation eats keystrokes

    # Phase 2: paste the prompt text to all lanes.
    for _l, ws, surf, _pane, prompt in targets:
        send_text(ws, surf, prompt)
    time.sleep(settle)

    # Phase 3: verify the text LANDED; re-send only the drops.
    if verify:
        for _ in range(tries):
            drops = [(ws, surf, p) for _l, ws, surf, _pn, p in targets
                     if not landed(ws, surf, p)]
            if not drops:
                break
            for ws, surf, p in drops:
                send_text(ws, surf, p)
            time.sleep(settle)

    # Phase 4: submit (Enter) on all lanes.
    for _l, ws, surf, _pane, _p in targets:
        send_enter(ws, surf)
    time.sleep(settle)

    # Phase 5: verify Working; retry Enter only on stragglers.
    status: dict[str, bool | None] = {}
    if verify:
        for _ in range(tries):
            pending = [(l, ws, surf) for l, ws, surf, _pn, _p in targets
                       if not is_working(read_screen(ws, surf))]
            pend_ids = {p[0] for p in pending}
            for l, *_ in targets:
                status[l] = l not in pend_ids
            if not pending:
                break
            for _l, ws, surf in pending:
                send_enter(ws, surf)
            time.sleep(settle)
    else:
        for l, *_ in targets:
            status[l] = None

    ok = 0
    for lane, *_ in targets:
        st = status.get(lane)
        label = "WORKING" if st else ("SENT" if st is None else "NOT-WORKING")
        ok += st is True
        flag = "OK " if st is not False else "!! "
        print(f"  {flag}{lane}: {label}")
    rc = 0
    if verify:
        print(f"WORKING {ok}/{len(targets)}")
        rc = 0 if ok == len(targets) else 1
    if orch_store:
        _reconcile_all(targets, node_map, orch_store, attempts, status)
    return rc


def enter_cmd(cfg: dict, tokens: list[str]) -> int:
    lanes = expand(cfg, tokens)
    for lane in lanes:
        ws, surf, _ = lane_refs(cfg, lane)
        send_enter(ws, surf)
        time.sleep(0.5)
        wk = is_working(read_screen(ws, surf))
        print(f"  {lane}: {'WORKING' if wk else 'IDLE'}")
    return 0


# ---- prompt sourcing -------------------------------------------------------

def read_prompt(prompt: str | None, prompt_file: str | None) -> str:
    if prompt_file:
        return sys.stdin.read() if prompt_file == "-" else open(prompt_file).read()
    if prompt is not None:
        return sys.stdin.read() if prompt == "-" else prompt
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
        prog="cmux-fleet", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("discover")
    d.add_argument("workspaces", nargs="+")
    d.add_argument("--replace", action="store_true")

    s = sub.add_parser("sweep")
    s.add_argument("tokens", nargs="*")
    s.add_argument("--orch-store",
                   help="orch store; with --reconcile, free IDLE lanes")
    s.add_argument("--reconcile", action="store_true",
                   help="RELEASE open dispatches of lanes observed IDLE")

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
    sn.add_argument("--node", action="append", default=[],
                    help="lane=node_id mapping for orch capture (repeatable)")
    sn.add_argument("--orch-store",
                    help="orch store dir; enables capture-before-dispatch")
    sn.add_argument("--snapshot", help="frontier snapshot ref for this dispatch")
    sn.add_argument("--stage", help="dispatch stage: render the stage prompt"
                    " template and enforce routing (plan/impl/review/compound)")

    se = sub.add_parser("send-each")
    se.add_argument("spec", help="JSON {lane: prompt} or {do_new, lanes:{...}, nodes:{...}}")
    se.add_argument("--new", action="store_true")
    se.add_argument("--no-verify", action="store_true")
    se.add_argument("--settle", type=float, default=2.0)
    se.add_argument("--tries", type=int, default=3)
    se.add_argument("--orch-store",
                    help="orch store dir; enables capture-before-dispatch")
    se.add_argument("--snapshot", help="frontier snapshot ref for this dispatch")
    se.add_argument("--stage", help="dispatch stage: render the stage prompt"
                    " template and enforce routing (plan/impl/review/compound)")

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
    if a.cmd in {"send", "send-each", "enter"}:
        _require_dispatchable_registry(a.config)
    if a.cmd in {"sweep", "send", "send-each"} and a.orch_store is None:
        a.orch_store = _resolve_orch_store()
    if a.cmd == "sweep":
        return sweep(cfg, a.tokens, orch_store=a.orch_store,
                     reconcile=a.reconcile)
    if a.cmd == "read":
        read_lane(cfg, a.lane, a.n)
        return 0
    if a.cmd == "enter":
        return enter_cmd(cfg, a.lanes)
    if a.cmd == "send":
        toks = [t for t in re.split(r"[,\s]+", a.lanes) if t]
        prompt = read_prompt(a.prompt, a.prompt_file)
        mapping = {l: prompt for l in expand(cfg, toks)}
        node_map = {}
        for pair in a.node:
            lane, sep, node_spec = pair.partition("=")
            nodes = [n for n in node_spec.split(",") if n]
            if not sep or not nodes:
                raise SystemExit(
                    f"--node expects lane=node_id[,node_id...], got {pair!r}"
                )
            node_map.setdefault(lane, []).extend(nodes)
        return _dispatch(cfg, mapping, a.new, a.settle, a.tries, not a.no_verify,
                         orch_store=a.orch_store, node_map=node_map,
                         snapshot_ref=a.snapshot, stage=a.stage)
    if a.cmd == "send-each":
        spec = json.load(open(a.spec))
        do_new = a.new
        node_map = {}
        if isinstance(spec.get("lanes"), dict):
            do_new = spec.get("do_new", do_new)
            node_map = {
                lane: (v if isinstance(v, list)
                       else [n for n in str(v).split(",") if n])
                for lane, v in spec.get("nodes", {}).items()
            }
            spec = spec["lanes"]
        return _dispatch(cfg, spec, do_new, a.settle, a.tries, not a.no_verify,
                         orch_store=a.orch_store, node_map=node_map,
                         snapshot_ref=a.snapshot, stage=a.stage)
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except LanesConfigError as exc:
        print(f"cmux-fleet: {exc}", file=sys.stderr)
        sys.exit(2)
