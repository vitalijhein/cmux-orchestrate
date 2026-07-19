"""Production-shaped worker setup for reserved-producer integration tests."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys

from orch.capture import capture_dispatch_attempted
from orch.dispatch_policy import DispatchPolicy
from orch.leases import ExecutionLease, prepare_execution_lease, record_worker_claim
from orch.lifecycle import project_lifecycle
from orch.stages import assign_template, stage_complete
from orch.store import Store


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@dataclass(frozen=True)
class WorkerHarness:
    """Create exact worker identities without bypassing producer validation."""

    store: Store
    repository: Path
    worktree_root: Path

    @classmethod
    def create(cls, store: Store, root: Path) -> WorkerHarness:
        repository = root / "repository"
        repository.mkdir()
        subprocess.run(
            ["git", "init", "-b", "main", str(repository)],
            check=True,
            capture_output=True,
        )
        _git(repository, "config", "user.email", "test@example.com")
        _git(repository, "config", "user.name", "Test Worker")
        (repository / "README.md").write_text("base\n", encoding="utf-8")
        _git(repository, "add", "README.md")
        _git(repository, "commit", "-m", "base")
        return cls(store, repository, root / "worktrees")

    def prepare(
        self,
        *,
        node: str,
        lane: str,
        stage: str = "impl",
    ) -> ExecutionLease:
        identity = f"{node}-{lane}"
        return prepare_execution_lease(
            self.store,
            node=node,
            lane=lane,
            lane_entry={
                "workspace": f"workspace:{identity}",
                "surface": f"surface:{identity}",
                "pane": "",
                "role": "worker",
                "session": {
                    "id": f"session:{identity}",
                    "launch_id": f"launch:{identity}",
                },
                "execution": {
                    "repository_root": str(self.repository),
                    "worktree_root": str(self.worktree_root),
                    "orch_executable": str(Path(sys.executable).resolve()),
                    "mode": "writable",
                },
            },
            stage=stage,
            base_revision=_git(self.repository, "rev-parse", "HEAD"),
            policy=DispatchPolicy(source_file_ceiling=10),
        )

    def environment(self, lease: ExecutionLease) -> dict[str, str]:
        return {
            "ORCH_STORE": str(self.store.root),
            "ORCH_LEASE_ID": lease.lease_id,
            "ORCH_LANE": lease.lane,
            "ORCH_SESSION_ID": lease.session_id,
            "CMUX_WORKSPACE_ID": lease.workspace,
            "CMUX_SURFACE_ID": lease.surface,
        }

    def dispatch(
        self,
        *,
        node: str,
        lane: str,
        prompt: str,
        stage: str = "impl",
        slice_nodes: list[str] | None = None,
    ) -> ExecutionLease:
        lease = self.prepare(node=node, lane=lane, stage=stage)
        capture_dispatch_attempted(
            self.store,
            node=node,
            lane=lane,
            prompt=prompt,
            stage=stage,
            slice_nodes=slice_nodes,
            lease_id=lease.lease_id,
        )
        return lease

    def complete_impl(self, *, node: str, lease: ExecutionLease | None = None) -> None:
        if lease is None:
            epoch = project_lifecycle(self.store.project_node(node).events).epoch
            lease = self.prepare(node=node, lane=f"completion-{node}-{epoch}")
        self.claim_work_done(node=node, lease=lease)
        if not any(
            event.type == "template_assigned"
            for event in self.store.project_node(node).events
        ):
            assign_template(self.store, node, "tier2-impl")
        stage_complete(self.store, node, "impl")

    def claim_work_done(self, *, node: str, lease: ExecutionLease) -> None:
        record_worker_claim(
            self.store,
            node=node,
            event_type="work_done",
            data={"commits": [lease.base_revision]},
            environ=self.environment(lease),
        )
