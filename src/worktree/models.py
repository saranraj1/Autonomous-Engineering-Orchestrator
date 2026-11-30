"""Domain models and data structures for isolated Git worktree management."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from src.checkpoints.models import WorkspaceOwnership


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class WorktreeLifecycleState(str, Enum):
    """Lifecycle progression states for an isolated Git worktree."""

    ALLOCATED = "ALLOCATED"
    ACTIVE = "ACTIVE"
    EXECUTION_COMPLETED = "EXECUTION_COMPLETED"
    VERIFIED = "VERIFIED"
    READY_FOR_INTEGRATION = "READY_FOR_INTEGRATION"
    INTEGRATED = "INTEGRATED"
    INTEGRATION_CONFLICT = "INTEGRATION_CONFLICT"
    RETAINED_FOR_DIAGNOSIS = "RETAINED_FOR_DIAGNOSIS"
    FAILED_RETAINED = "RETAINED_FOR_DIAGNOSIS"
    CLEANED_UP = "CLEANED_UP"
    REMOVED = "CLEANED_UP"
    CORRUPTED = "CORRUPTED"
    ABANDONED = "ABANDONED"


class IntegrationPolicy(str, Enum):
    """Configurable integration behavior for verified task branches."""

    MANUAL_REVIEW = "MANUAL_REVIEW"         # Conservative default: test mergeability, stage branch, do not touch target branch
    DIRECT_MERGE = "DIRECT_MERGE"           # Merge verified branch directly into project target branch if clean and authorized
    INTEGRATION_BRANCH = "INTEGRATION_BRANCH" # Merge into a separate staging/integration branch (e.g. aeo/staging)
    DRY_RUN = "DRY_RUN"                     # Dry-run merge check only; no branch or ref mutations


class CleanupPolicy(str, Enum):
    """Policy governing retention and pruning of orchestrator-managed worktrees."""

    PRUNE_COMPLETED = "PRUNE_COMPLETED"     # Prune worktrees for integrated tasks; retain failed/conflict worktrees for diagnosis
    RETAIN_ALL = "RETAIN_ALL"               # Retain all worktrees indefinitely
    PRUNE_ALL = "PRUNE_ALL"                 # Prune all worktrees regardless of success or failure
    ALWAYS = "PRUNE_ALL"


@dataclass
class UserRepoSnapshot:
    """Physical baseline snapshot of the user's primary repository before task execution."""

    repo_root: str
    initial_branch: str
    initial_head_sha: str
    is_dirty: bool
    status_porcelain: str
    untracked_files: list[str] = field(default_factory=list)
    captured_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "repo_root": self.repo_root,
            "initial_branch": self.initial_branch,
            "initial_head_sha": self.initial_head_sha,
            "is_dirty": self.is_dirty,
            "status_porcelain": self.status_porcelain,
            "untracked_files": self.untracked_files,
            "captured_at": self.captured_at,
        }


@dataclass
class WorktreeMetadata:
    """Persistent metadata recording the ownership, branch, and status of an isolated worktree."""

    task_id: str
    project_id: str
    worktree_path: str
    branch_name: str
    base_commit_sha: str
    head_commit_sha: str = ""
    lifecycle_state: WorktreeLifecycleState = WorktreeLifecycleState.ALLOCATED
    ownership: WorkspaceOwnership = WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE
    is_stale: bool = False
    diff_summary: str = ""
    files_changed: list[str] = field(default_factory=list)
    retained_reason: str | None = None
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def branch(self) -> str:
        return self.branch_name

    @property
    def commit_sha(self) -> str:
        return self.head_commit_sha or self.base_commit_sha

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "project_id": self.project_id,
            "worktree_path": self.worktree_path,
            "branch_name": self.branch_name,
            "base_commit_sha": self.base_commit_sha,
            "head_commit_sha": self.head_commit_sha,
            "lifecycle_state": self.lifecycle_state.value,
            "ownership": self.ownership.value,
            "is_stale": self.is_stale,
            "diff_summary": self.diff_summary,
            "files_changed": self.files_changed,
            "retained_reason": self.retained_reason,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WorktreeMetadata":
        return cls(
            task_id=data["task_id"],
            project_id=data["project_id"],
            worktree_path=data["worktree_path"],
            branch_name=data["branch_name"],
            base_commit_sha=data["base_commit_sha"],
            head_commit_sha=data.get("head_commit_sha", ""),
            lifecycle_state=WorktreeLifecycleState(data.get("lifecycle_state", "ALLOCATED")),
            ownership=WorkspaceOwnership(data.get("ownership", "ORCHESTRATOR_OWNED_WORKTREE")),
            is_stale=bool(data.get("is_stale", False)),
            diff_summary=data.get("diff_summary", ""),
            files_changed=list(data.get("files_changed", [])),
            retained_reason=data.get("retained_reason"),
            created_at=data.get("created_at", utc_now_iso()),
            updated_at=data.get("updated_at", utc_now_iso()),
            metadata=dict(data.get("metadata", {})),
        )


@dataclass
class DirectMergeAuthorization:
    """Explicit, cryptographically verifiable human authorization required to execute DIRECT_MERGE."""

    authorized_by: str
    token: str
    approved_at: str = field(default_factory=utc_now_iso)
    task_id: str = ""
    target_branch: str = "master"
    repo_root: str = ""
    operation: str = "DIRECT_MERGE"
    change_commit_sha: str = ""
    base_commit_sha: str = ""
    expected_target_head: str = ""
    policy_version: str = "1.0"
    issued_at: str = field(default_factory=utc_now_iso)
    expires_at: str = ""
    nonce: str = ""
    signature: str = ""
    notes: str = ""

    def is_valid_for(
        self,
        task_id: str,
        target_branch: str = "",
        repo_root: str = "",
        operation: str = "DIRECT_MERGE",
        change_commit_sha: str = "",
        base_commit_sha: str = "",
        expected_target_head: str = "",
        policy_version: str = "",
    ) -> bool:
        """Validates that the authorization is complete and matches the intended task, branch, repo, op, change, base, target HEAD, and policy."""
        if not self.authorized_by or not self.token:
            return False
        if self.task_id and self.task_id != task_id:
            return False
        if target_branch and self.target_branch and self.target_branch != target_branch:
            return False
        if repo_root and self.repo_root:
            from src.policies.confinement import canonicalize_path
            if canonicalize_path(self.repo_root) != canonicalize_path(repo_root):
                return False
        if operation and self.operation and self.operation != operation:
            return False
        if change_commit_sha and self.change_commit_sha and self.change_commit_sha != change_commit_sha:
            return False
        if base_commit_sha and self.base_commit_sha and self.base_commit_sha != base_commit_sha:
            return False
        if expected_target_head and self.expected_target_head and self.expected_target_head != expected_target_head:
            return False
        if policy_version and self.policy_version and self.policy_version != policy_version:
            return False
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "authorized_by": self.authorized_by,
            "token": self.token,
            "approved_at": self.approved_at,
            "task_id": self.task_id,
            "target_branch": self.target_branch,
            "repo_root": self.repo_root,
            "operation": self.operation,
            "change_commit_sha": self.change_commit_sha,
            "base_commit_sha": self.base_commit_sha,
            "expected_target_head": self.expected_target_head,
            "policy_version": self.policy_version,
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "nonce": self.nonce,
            "signature": self.signature,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DirectMergeAuthorization":
        return cls(
            authorized_by=data.get("authorized_by", ""),
            token=data.get("token", ""),
            approved_at=data.get("approved_at", utc_now_iso()),
            task_id=data.get("task_id", ""),
            target_branch=data.get("target_branch", "master"),
            repo_root=data.get("repo_root", ""),
            operation=data.get("operation", "DIRECT_MERGE"),
            change_commit_sha=data.get("change_commit_sha", ""),
            base_commit_sha=data.get("base_commit_sha", ""),
            expected_target_head=data.get("expected_target_head", ""),
            policy_version=data.get("policy_version", "1.0"),
            issued_at=data.get("issued_at", utc_now_iso()),
            expires_at=data.get("expires_at", ""),
            nonce=data.get("nonce", ""),
            signature=data.get("signature", ""),
            notes=data.get("notes", ""),
        )


@dataclass
class IntegrationResult:
    """Outcome of attempting to integrate or verify mergeability of a task branch."""

    task_id: str
    success: bool
    target_branch: str
    merged_commit_sha: str | None = None
    conflicting_files: list[str] = field(default_factory=list)
    diff: str = ""
    diagnostic: str = ""
    integration_status: str = ""
    created_at: str = field(default_factory=utc_now_iso)

    @property
    def can_merge(self) -> bool:
        return self.success

    @property
    def conflict_files(self) -> list[str]:
        return self.conflicting_files

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "success": self.success,
            "target_branch": self.target_branch,
            "merged_commit_sha": self.merged_commit_sha,
            "conflicting_files": self.conflicting_files,
            "diff": self.diff,
            "diagnostic": self.diagnostic,
            "integration_status": self.integration_status,
            "created_at": self.created_at,
        }


class IntegrationTransactionState(str, Enum):
    """Discrete lifecycle states for durable integration transactions."""

    AUTHORIZED = "AUTHORIZED"
    CONSUMED = "CONSUMED"
    IMPORT_STAGED = "IMPORT_STAGED"
    INTEGRATION_STARTED = "INTEGRATION_STARTED"
    INTEGRATED = "INTEGRATED"
    FAILED = "FAILED"
    RECOVERY_REQUIRED = "RECOVERY_REQUIRED"


@dataclass
class IntegrationTransaction:
    """Durable transaction record binding human authorization, task identity, commits, and Git integration outcome."""

    transaction_id: str
    task_id: str
    worker_commit_sha: str
    base_commit_sha: str
    target_branch: str
    expected_target_head: str
    resulting_commit_sha: str | None = None
    authorization_id: str = ""
    policy_version: str = "1.0"
    state: IntegrationTransactionState = IntegrationTransactionState.AUTHORIZED
    failure_reason: str | None = None
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "transaction_id": self.transaction_id,
            "task_id": self.task_id,
            "worker_commit_sha": self.worker_commit_sha,
            "base_commit_sha": self.base_commit_sha,
            "target_branch": self.target_branch,
            "expected_target_head": self.expected_target_head,
            "resulting_commit_sha": self.resulting_commit_sha,
            "authorization_id": self.authorization_id,
            "policy_version": self.policy_version,
            "state": self.state.value if isinstance(self.state, IntegrationTransactionState) else str(self.state),
            "failure_reason": self.failure_reason,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "IntegrationTransaction":
        return cls(
            transaction_id=data["transaction_id"],
            task_id=data["task_id"],
            worker_commit_sha=data.get("worker_commit_sha", ""),
            base_commit_sha=data.get("base_commit_sha", ""),
            target_branch=data.get("target_branch", "master"),
            expected_target_head=data.get("expected_target_head", ""),
            resulting_commit_sha=data.get("resulting_commit_sha"),
            authorization_id=data.get("authorization_id", ""),
            policy_version=data.get("policy_version", "1.0"),
            state=IntegrationTransactionState(data.get("state", "AUTHORIZED")),
            failure_reason=data.get("failure_reason"),
            created_at=data.get("created_at", utc_now_iso()),
            updated_at=data.get("updated_at", utc_now_iso()),
            metadata=dict(data.get("metadata", {})),
        )

