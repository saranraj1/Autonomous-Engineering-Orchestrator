"""Checkpoint manager coordinating snapshot capture, SQLite persistence, and 3-tier recovery."""

from __future__ import annotations

from typing import Any, TYPE_CHECKING
from src.checkpoints.models import (
    Checkpoint,
    GitSnapshot,
    RecoveryResult,
    WorkspaceOwnership,
    utc_now_iso,
)
from src.checkpoints.git_utils import (
    capture_git_snapshot,
)
from src.checkpoints.recovery import (
    ThreeTierRecoveryEngine,
    ReconstructedTaskContext,
)

if TYPE_CHECKING:
    from src.persistence.repository import PersistenceRepository


class CheckpointManager:
    """Orchestrates checkpoint creation, persistence, and state recovery."""

    def __init__(self, repository: PersistenceRepository):
        self.repository = repository
        self.recovery_engine = ThreeTierRecoveryEngine(repository)

    def create_checkpoint(
        self,
        task_id: str,
        workspace_path: str,
        ownership: WorkspaceOwnership = WorkspaceOwnership.PRIMARY_USER_WORKSPACE,
        run_id: str | None = None,
        task_state: str = "CHECKPOINTED",
        run_status: str = "ACTIVE",
        attempt_count: int = 0,
        verification_result_id: str | None = None,
        evidence_hash: str | None = None,
        native_session_id: str | None = None,
        tier_a_available: bool = False,
        budget_snapshot: dict[str, Any] | None = None,
        resume_notes: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> Checkpoint:
        """Captures a baseline Git snapshot and authoritative execution state."""
        git_snap = capture_git_snapshot(workspace_path)

        meta = dict(metadata or {})
        meta["git_snapshot"] = {
            "commit_sha": git_snap.commit_sha,
            "branch": git_snap.branch,
            "is_dirty": git_snap.is_dirty,
            "status_porcelain": git_snap.status_porcelain,
            "staged_diff": git_snap.staged_diff,
            "unstaged_diff": git_snap.unstaged_diff,
            "untracked_files": git_snap.untracked_files,
        }
        meta["workspace_ownership"] = ownership.value
        meta["evidence_hash"] = evidence_hash
        meta["tier_a_available"] = tier_a_available
        meta["attempt_count"] = attempt_count
        if budget_snapshot:
            meta["budget_snapshot"] = budget_snapshot

        checkpoint = Checkpoint(
            task_id=task_id,
            run_id=run_id,
            task_state=task_state,
            run_status=run_status,
            attempt_count=attempt_count,
            workspace_path=workspace_path,
            workspace_ownership=ownership,
            git_snapshot=git_snap,
            git_commit_sha=git_snap.commit_sha,
            git_status="dirty" if git_snap.is_dirty else "clean",
            worktree_path=workspace_path,
            verification_result_id=verification_result_id,
            evidence_hash=evidence_hash,
            native_session_id=native_session_id,
            tier_a_available=tier_a_available,
            budget_snapshot=budget_snapshot,
            resume_notes=resume_notes,
            created_at=utc_now_iso(),
            metadata=meta,
        )

        return self.repository.create_checkpoint(checkpoint)

    def load_latest_checkpoint(self, task_id: str) -> Checkpoint | None:
        """Retrieves the most recent checkpoint for a task from SQLite."""
        return self.repository.get_latest_checkpoint_for_task(task_id)

    def reconstruct_task_context(self, task_id: str) -> ReconstructedTaskContext | None:
        """Reconstructs authoritative task context from Tier B SQLite persistence."""
        return self.recovery_engine.reconstruct_tier_b(task_id)

    def reconcile_git_workspace(
        self,
        checkpoint: Checkpoint,
        current_workspace_path: str | None = None,
    ) -> RecoveryResult:
        """Evaluates and reconciles physical Git workspace state according to ownership policies."""
        return self.recovery_engine.reconcile_tier_c(
            checkpoint=checkpoint,
            current_workspace_path=current_workspace_path,
        )
