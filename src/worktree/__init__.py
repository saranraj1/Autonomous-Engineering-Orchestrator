"""Isolated engineering workspace management via Git worktrees."""

from src.worktree.models import (
    WorktreeLifecycleState,
    IntegrationPolicy,
    CleanupPolicy,
    UserRepoSnapshot,
    WorktreeMetadata,
    IntegrationResult,
)
from src.worktree.manager import WorktreeManager
from src.worktree.lock import ProcessWorkspaceLock, ConcurrentExecutionError, is_pid_alive
from src.worktree.git_plumbing import (
    QuarantineGitImporter,
    QuarantineImportResult,
    QuarantineGitError,
    MalformedObjectError,
    MissingReferencedObjectError,
    InvalidTreeStructureError,
    QuarantineFsckError,
    CanonicalIsolationViolationError,
)

__all__ = [
    "WorktreeLifecycleState",
    "IntegrationPolicy",
    "CleanupPolicy",
    "UserRepoSnapshot",
    "WorktreeMetadata",
    "IntegrationResult",
    "WorktreeManager",
    "ProcessWorkspaceLock",
    "ConcurrentExecutionError",
    "is_pid_alive",
    "QuarantineGitImporter",
    "QuarantineImportResult",
    "QuarantineGitError",
    "MalformedObjectError",
    "MissingReferencedObjectError",
    "InvalidTreeStructureError",
    "QuarantineFsckError",
    "CanonicalIsolationViolationError",
]
