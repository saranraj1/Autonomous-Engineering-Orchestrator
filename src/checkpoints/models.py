"""Checkpoint domain models, Git snapshots, workspace ownership, and 3-tier recovery data structures."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
import uuid


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class WorkspaceOwnership(str, Enum):
    """Explicit ownership designation for a workspace/repository directory."""

    PRIMARY_USER_WORKSPACE = "PRIMARY_USER_WORKSPACE"        # User-owned repository; NO destructive git operations permitted
    ORCHESTRATOR_OWNED_WORKTREE = "ORCHESTRATOR_OWNED_WORKTREE"  # Isolated worktree owned by orchestrator; safe recovery permitted


class CheckpointTier(str, Enum):
    """Tier category of state persistence."""

    TIER_A_NATIVE = "TIER_A_NATIVE"              # Native agent session memory (ephemeral/best-effort)
    TIER_B_ORCHESTRATOR = "TIER_B_ORCHESTRATOR"  # Authoritative SQLite DB task state & context
    TIER_C_GIT = "TIER_C_GIT"                    # Physical Git commit SHA & working tree state


class RecoveryStatus(str, Enum):
    """Outcome status of a state recovery and reconciliation evaluation."""

    SAFE_TO_RESUME = "SAFE_TO_RESUME"
    RECONCILED = "RECONCILED"
    MISMATCH_DETECTED = "MISMATCH_DETECTED"
    DIRTY_WORKSPACE_BLOCKED = "DIRTY_WORKSPACE_BLOCKED"
    CORRUPTED_WORKSPACE = "CORRUPTED_WORKSPACE"
    RECOVERY_FAILED = "RECOVERY_FAILED"
    PAUSE_ESCALATE = "PAUSE_ESCALATE"


@dataclass
class GitSnapshot:
    """Detailed snapshot of physical Git repository state at checkpoint creation."""

    commit_sha: str = ""
    branch: str = ""
    is_dirty: bool = False
    status_porcelain: str = ""
    staged_diff: str = ""
    unstaged_diff: str = ""
    untracked_files: list[str] = field(default_factory=list)
    captured_at: str = field(default_factory=utc_now_iso)


@dataclass
class Checkpoint:
    """Authoritative persistent snapshot of orchestrator, repository, and task state."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    task_id: str = ""
    run_id: str | None = None
    task_state: str = "CHECKPOINTED"
    run_status: str = "ACTIVE"
    attempt_count: int = 0
    workspace_path: str = ""
    workspace_ownership: WorkspaceOwnership = WorkspaceOwnership.PRIMARY_USER_WORKSPACE
    git_snapshot: GitSnapshot = field(default_factory=GitSnapshot)
    git_commit_sha: str = ""  # Flat field for query indexing
    git_status: str = "clean"
    worktree_path: str = ""
    verification_result_id: str | None = None
    evidence_hash: str | None = None
    native_session_id: str | None = None
    tier_a_available: bool = False
    budget_snapshot: dict[str, Any] | None = None
    runtime_version: str = "google-antigravity@0.1.12"
    orchestrator_version: str = "0.1.0"
    resume_notes: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] | None = None


@dataclass
class RecoveryResult:
    """Outcome of evaluating 3-tier recovery readiness for an interrupted task."""

    status: RecoveryStatus = RecoveryStatus.SAFE_TO_RESUME
    tier_used: CheckpointTier = CheckpointTier.TIER_B_ORCHESTRATOR
    safe_to_resume: bool = True
    diagnostic: str = ""
    reconciled_commit_sha: str | None = None
    mismatch_details: dict[str, Any] | None = None
    created_at: str = field(default_factory=utc_now_iso)
