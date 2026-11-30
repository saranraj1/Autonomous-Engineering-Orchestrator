"""Three-Tier State Recovery Subsystem enforcing non-destructive primary workspace policies."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, TYPE_CHECKING
from src.checkpoints.models import (
    Checkpoint,
    CheckpointTier,
    RecoveryResult,
    RecoveryStatus,
    WorkspaceOwnership,
)
from src.checkpoints.git_utils import (
    capture_git_snapshot,
    safe_worktree_reconcile,
)

if TYPE_CHECKING:
    from src.persistence.repository import PersistenceRepository


@dataclass
class ReconstructedTaskContext:
    """Authoritative Tier B task context reconstructed from SQLite persistence."""

    task_id: str = ""
    project_id: str = ""
    task_title: str = ""
    task_status: str = "CHECKPOINTED"
    attempt_count: int = 0
    checkpoint_id: str = ""
    baseline_commit_sha: str = ""
    verification_result_id: str | None = None
    evidence_hash: str | None = None
    resume_notes: str = ""
    budget_consumed_wall_clock: float = 0.0
    budget_consumed_attempts: int = 0
    raw_metadata: dict[str, Any] | None = None


class ThreeTierRecoveryEngine:
    """Coordinates Tier A (native session), Tier B (authoritative SQLite), and Tier C (Git) recovery."""

    def __init__(self, repository: PersistenceRepository):
        self.repository = repository

    def reconstruct_tier_b(self, task_id: str) -> ReconstructedTaskContext | None:
        """Reconstructs authoritative task context and history from SQLite persistence (Tier B)."""
        task = self.repository.get_task(task_id)
        if not task:
            return None

        # Fetch latest checkpoint
        checkpoint = self.repository.get_latest_checkpoint_for_task(task_id)

        # Fetch project and budget metrics
        consumed_time = 0.0
        consumed_attempts = checkpoint.attempt_count if checkpoint else task.attempt_count
        if task.project_id:
            budget = self.repository.get_budget_by_project(task.project_id)
            if budget:
                consumed_time = budget.wall_clock_consumed_seconds

        checkpoint_id = checkpoint.id if checkpoint else ""
        baseline_sha = checkpoint.git_commit_sha if checkpoint else ""
        verif_id = checkpoint.verification_result_id if checkpoint else None
        evidence_hash = checkpoint.evidence_hash if checkpoint else None
        resume_notes = checkpoint.resume_notes if checkpoint else ""
        metadata = checkpoint.metadata if checkpoint else None

        return ReconstructedTaskContext(
            task_id=task.id,
            project_id=task.project_id,
            task_title=task.title,
            task_status=task.status.value,
            attempt_count=consumed_attempts,
            checkpoint_id=checkpoint_id,
            baseline_commit_sha=baseline_sha,
            verification_result_id=verif_id,
            evidence_hash=evidence_hash,
            resume_notes=resume_notes,
            budget_consumed_wall_clock=consumed_time,
            budget_consumed_attempts=consumed_attempts,
            raw_metadata=metadata,
        )

    def reconcile_tier_c(
        self,
        checkpoint: Checkpoint,
        current_workspace_path: str | None = None,
    ) -> RecoveryResult:
        """Reconciles physical Git state with checkpoint baseline adhering strictly to ownership invariants.

        INVARIANT:
        If workspace is PRIMARY_USER_WORKSPACE:
        - NEVER perform git reset --hard or git clean -fd.
        - If workspace differs from baseline, detect mismatch and report PAUSE_ESCALATE.

        If workspace is ORCHESTRATOR_OWNED_WORKTREE:
        - Validate recorded worktree path.
        - Destructive recovery permitted to return worktree to clean baseline.
        """
        target_path = current_workspace_path or checkpoint.workspace_path or checkpoint.worktree_path
        current_snap = capture_git_snapshot(target_path)

        expected_sha = checkpoint.git_snapshot.commit_sha or checkpoint.git_commit_sha

        # 1. Primary User Workspace Handling (Non-destructive)
        if checkpoint.workspace_ownership == WorkspaceOwnership.PRIMARY_USER_WORKSPACE:
            # Check SHA mismatch
            if expected_sha and current_snap.commit_sha != expected_sha:
                return RecoveryResult(
                    status=RecoveryStatus.MISMATCH_DETECTED,
                    tier_used=CheckpointTier.TIER_C_GIT,
                    safe_to_resume=False,
                    diagnostic=(
                        f"Primary workspace HEAD SHA mismatch (current: {current_snap.commit_sha}, "
                        f"checkpoint: {expected_sha}). Destructive reset prohibited on primary user workspace."
                    ),
                    reconciled_commit_sha=current_snap.commit_sha,
                    mismatch_details={
                        "current_sha": current_snap.commit_sha,
                        "expected_sha": expected_sha,
                        "is_dirty": current_snap.is_dirty,
                        "ownership": checkpoint.workspace_ownership.value,
                    },
                )

            # Check dirty state
            if current_snap.is_dirty:
                return RecoveryResult(
                    status=RecoveryStatus.DIRTY_WORKSPACE_BLOCKED,
                    tier_used=CheckpointTier.TIER_C_GIT,
                    safe_to_resume=False,
                    diagnostic=(
                        "Primary workspace contains uncommitted changes or untracked files. "
                        "Automated destructive cleanup is prohibited on primary user workspace."
                    ),
                    reconciled_commit_sha=current_snap.commit_sha,
                    mismatch_details={
                        "status_porcelain": current_snap.status_porcelain,
                        "untracked_files": current_snap.untracked_files,
                        "ownership": checkpoint.workspace_ownership.value,
                    },
                )

            # Both SHA matches and clean
            return RecoveryResult(
                status=RecoveryStatus.SAFE_TO_RESUME,
                tier_used=CheckpointTier.TIER_C_GIT,
                safe_to_resume=True,
                diagnostic="Primary workspace is clean and matches checkpoint baseline.",
                reconciled_commit_sha=current_snap.commit_sha,
            )

        # 2. Orchestrator-Owned Worktree Handling (Safe automated reconciliation)
        elif checkpoint.workspace_ownership == WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE:
            # Check if reconciliation needed
            needs_reconciliation = (
                (expected_sha and current_snap.commit_sha != expected_sha)
                or current_snap.is_dirty
            )

            if not needs_reconciliation:
                return RecoveryResult(
                    status=RecoveryStatus.SAFE_TO_RESUME,
                    tier_used=CheckpointTier.TIER_C_GIT,
                    safe_to_resume=True,
                    diagnostic="Orchestrator worktree matches checkpoint baseline cleanly.",
                    reconciled_commit_sha=current_snap.commit_sha,
                )

            # Perform safe worktree reset/clean
            success, message = safe_worktree_reconcile(
                worktree_path=target_path,
                target_sha=expected_sha,
                ownership=checkpoint.workspace_ownership,
            )

            if success:
                return RecoveryResult(
                    status=RecoveryStatus.RECONCILED,
                    tier_used=CheckpointTier.TIER_C_GIT,
                    safe_to_resume=True,
                    diagnostic=message,
                    reconciled_commit_sha=expected_sha,
                )
            else:
                return RecoveryResult(
                    status=RecoveryStatus.RECOVERY_FAILED,
                    tier_used=CheckpointTier.TIER_C_GIT,
                    safe_to_resume=False,
                    diagnostic=f"Failed to reconcile orchestrator worktree: {message}",
                    reconciled_commit_sha=current_snap.commit_sha,
                )

        else:
            return RecoveryResult(
                status=RecoveryStatus.PAUSE_ESCALATE,
                tier_used=CheckpointTier.TIER_C_GIT,
                safe_to_resume=False,
                diagnostic=f"Unknown workspace ownership '{checkpoint.workspace_ownership}'",
            )
