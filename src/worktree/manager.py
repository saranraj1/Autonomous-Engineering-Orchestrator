"""Git worktree lifecycle management for isolated engineering task execution.

Enforces strict repository protection:
- User's primary repository is never modified destructively.
- Worktrees are strictly isolated per task.
- Changes are tracked, verified, and integrated according to explicit policies.
- Failed worktrees are preserved for diagnostics.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
import shutil
import subprocess
import sys
import threading
import uuid
from typing import Any, TYPE_CHECKING

from src.checkpoints.models import WorkspaceOwnership
from src.policies.confinement import canonicalize_path, get_sanitized_git_env, validate_git_ref_name
from src.worktree.authority import TrustedMergeAuthorizationAuthority, get_default_authority
from src.worktree.lock import CrossProcessAttributesLock, is_pid_alive
from src.worktree.models import (
    CleanupPolicy,
    DirectMergeAuthorization,
    IntegrationPolicy,
    IntegrationResult,
    IntegrationTransactionState,
    UserRepoSnapshot,
    WorktreeLifecycleState,
    WorktreeMetadata,
    utc_now_iso,
)
from src.worktree.transactions import IntegrationTransactionStore

if TYPE_CHECKING:
    from src.persistence.repository import PersistenceRepository


def _run_cmd(cwd: str, args: list[str], env: dict[str, str] | None = None) -> tuple[int, str, str]:
    """Runs a process command in cwd and returns (returncode, stdout, stderr) with sanitized git environment."""
    effective_env = get_sanitized_git_env(env)
    try:
        proc = subprocess.run(
            args,
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
            encoding="utf-8",
            errors="replace",
            env=effective_env,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except Exception as e:
        return -1, "", str(e)


AEO_ATTR_HEADER = "# [AEO-TEMPORARY-SAFE-ATTRIBUTES]"
AEO_ATTR_FOOTER = "# [/AEO-TEMPORARY-SAFE-ATTRIBUTES]"
AEO_SAFE_RULE = "* -filter !diff !merge -textconv"
ATTRIBUTES_JOURNAL_SCHEMA_VERSION = "1.0"
_ATTRIBUTES_GLOBAL_LOCK = threading.RLock()


def _strip_aeo_attributes_block(content: str) -> str:
    lines = content.splitlines(keepends=True)
    out = []
    in_block = False
    for line in lines:
        if AEO_ATTR_HEADER in line:
            in_block = True
            continue
        if AEO_ATTR_FOOTER in line:
            in_block = False
            continue
        if not in_block and line.strip() != AEO_SAFE_RULE:
            out.append(line)
    return "".join(out)


def get_git_common_dir(repo_root: str) -> str:
    """Resolves the canonical common git directory for repo_root (whether main repo or linked worktree)."""
    try:
        rc, out, _ = _run_cmd(repo_root, ["git", "rev-parse", "--git-common-dir"])
        if rc == 0 and out.strip():
            cd = out.strip()
            if not os.path.isabs(cd):
                cd = os.path.join(repo_root, cd)
            return canonicalize_path(cd)
    except Exception:
        pass
    # Fallback: check if .git is a file (linked worktree)
    dotgit = os.path.join(repo_root, ".git")
    if os.path.isfile(dotgit):
        try:
            with open(dotgit, "r", encoding="utf-8") as f:
                content = f.read().strip()
            if content.startswith("gitdir:"):
                gitdir = content[7:].strip()
                if not os.path.isabs(gitdir):
                    gitdir = os.path.join(repo_root, gitdir)
                commondir_file = os.path.join(gitdir, "commondir")
                if os.path.isfile(commondir_file):
                    with open(commondir_file, "r", encoding="utf-8") as cf:
                        cpath = cf.read().strip()
                    if not os.path.isabs(cpath):
                        cpath = os.path.join(gitdir, cpath)
                    return canonicalize_path(cpath)
                return canonicalize_path(gitdir)
        except Exception:
            pass
    return canonicalize_path(os.path.join(repo_root, ".git"))


def get_git_attributes_path(repo_root: str) -> str:
    """Resolves the active canonical info/attributes path for repo_root or linked worktree."""
    try:
        rc, out, _ = _run_cmd(repo_root, ["git", "rev-parse", "--git-path", "info/attributes"])
        if rc == 0 and out.strip():
            attr_path = out.strip()
            if not os.path.isabs(attr_path):
                attr_path = os.path.join(repo_root, attr_path)
            return canonicalize_path(attr_path)
    except Exception:
        pass
    common_dir = get_git_common_dir(repo_root)
    return canonicalize_path(os.path.join(common_dir, "info", "attributes"))


def get_git_attributes_lock_path(repo_root: str) -> str:
    """Resolves the canonical cross-process lockfile path for info/attributes."""
    common_dir = get_git_common_dir(repo_root)
    return os.path.join(common_dir, ".aeo_attributes.lock")


def get_git_attributes_journal_path(repo_root: str) -> str:
    """Resolves the canonical crash recovery journal path for info/attributes."""
    common_dir = get_git_common_dir(repo_root)
    return os.path.join(common_dir, ".aeo_attr_recovery.json")


@contextmanager
def scoped_safe_git_attributes(repo_root: str, timeout_seconds: float = 10.0):
    """Context manager that temporarily applies safe attributes to disarm external filters and drivers.

    Guarantees user-owned Git metadata integrity across threads and processes:
    - Coordinates processes via CrossProcessAttributesLock on the canonical common git directory.
    - Atomically writes and fsyncs the recovery journal BEFORE modifying any attributes file.
    - If info/attributes did not exist, it is deleted on exit (unless user added rules during execution).
    - If info/attributes existed, original content is restored byte-for-byte.
    - If concurrent user edits occurred, only AEO-injected rules are stripped.
    - Reconciles orphaned crash journals upon lock acquisition.
    """
    lock_path = get_git_attributes_lock_path(repo_root)
    with _ATTRIBUTES_GLOBAL_LOCK:
        with CrossProcessAttributesLock(lock_path, timeout_seconds=timeout_seconds):
            # Reconcile any orphaned journal from a previous crash before starting a new transaction
            reconcile_attributes_journal(repo_root, holding_lock=True)

            attr_path = get_git_attributes_path(repo_root)
            existed_before = os.path.exists(attr_path)
            original_content: str | None = None
            if existed_before:
                try:
                    with open(attr_path, "r", encoding="utf-8", errors="replace") as f:
                        original_content = f.read()
                except Exception:
                    original_content = ""

            modified_by_aeo = False
            new_content = ""

            if original_content is not None and AEO_SAFE_RULE in original_content:
                # Already contains the safe rule
                pass
            else:
                modified_by_aeo = True
                try:
                    os.makedirs(os.path.dirname(attr_path), exist_ok=True)
                    block = f"\n{AEO_ATTR_HEADER}\n{AEO_SAFE_RULE}\n{AEO_ATTR_FOOTER}\n"
                    if existed_before:
                        new_content = (original_content or "") + block
                    else:
                        new_content = f"{AEO_ATTR_HEADER}\n{AEO_SAFE_RULE}\n{AEO_ATTR_FOOTER}\n"

                    # 1. ATOMIC JOURNAL PERSISTENCE BEFORE ATTRIBUTES MODIFICATION
                    journal_path = get_git_attributes_journal_path(repo_root)
                    os.makedirs(os.path.dirname(journal_path), exist_ok=True)
                    tmp_journal_path = journal_path + f".{os.getpid()}_{uuid.uuid4().hex[:8]}.tmp"

                    journal_payload = {
                        "schema_version": ATTRIBUTES_JOURNAL_SCHEMA_VERSION,
                        "attr_path": attr_path,
                        "existed_before": existed_before,
                        "original_content": original_content,
                        "timestamp": utc_now_iso(),
                        "common_dir": get_git_common_dir(repo_root),
                    }

                    with open(tmp_journal_path, "w", encoding="utf-8") as jf:
                        json.dump(journal_payload, jf)
                        jf.flush()
                        try:
                            os.fsync(jf.fileno())
                        except OSError:
                            pass
                    os.replace(tmp_journal_path, journal_path)

                    # 2. WRITE TEMPORARY ATTRIBUTES FILE (Atomic replace with flush/fsync)
                    tmp_attr_path = attr_path + f".{os.getpid()}_{uuid.uuid4().hex[:8]}.tmp"
                    with open(tmp_attr_path, "w", encoding="utf-8") as f:
                        f.write(new_content)
                        f.flush()
                        try:
                            os.fsync(f.fileno())
                        except OSError:
                            pass
                    os.replace(tmp_attr_path, attr_path)

                except Exception:
                    pass

            try:
                yield attr_path
            finally:
                if modified_by_aeo and os.path.exists(attr_path):
                    restoration_succeeded = False
                    try:
                        with open(attr_path, "r", encoding="utf-8", errors="replace") as f:
                            curr = f.read()

                        if not existed_before:
                            if curr == new_content:
                                try:
                                    os.remove(attr_path)
                                    restoration_succeeded = True
                                except OSError:
                                    pass
                            else:
                                # User or external tool added concurrent modifications
                                cleaned = _strip_aeo_attributes_block(curr)
                                if not cleaned.strip():
                                    try:
                                        os.remove(attr_path)
                                        restoration_succeeded = True
                                    except OSError:
                                        pass
                                else:
                                    with open(attr_path, "w", encoding="utf-8") as f:
                                        f.write(cleaned)
                                    restoration_succeeded = True
                        else:
                            cleaned = _strip_aeo_attributes_block(curr)
                            if curr == new_content or cleaned.strip() == (original_content or "").strip():
                                with open(attr_path, "w", encoding="utf-8") as f:
                                    f.write(original_content or "")
                                restoration_succeeded = True
                            else:
                                # User or external tool modified attributes concurrently
                                with open(attr_path, "w", encoding="utf-8") as f:
                                    f.write(cleaned)
                                restoration_succeeded = True
                    except Exception:
                        restoration_succeeded = False
                    finally:
                        journal_path = get_git_attributes_journal_path(repo_root)
                        legacy_journal = os.path.join(repo_root, ".aeo", "state", "attributes_journal.json")
                        for jp in (journal_path, legacy_journal):
                            if restoration_succeeded and os.path.exists(jp):
                                try:
                                    os.remove(jp)
                                except OSError:
                                    pass


def reconcile_attributes_journal(
    repo_root: str,
    holding_lock: bool = False,
    timeout_seconds: float = 10.0,
) -> tuple[bool, str]:
    """Restores any interrupted attributes state recorded in the crash recovery journal.

    Enforces strict safety, cross-process mutual exclusion, and validation:
    - Protects execution under CrossProcessAttributesLock on common git directory.
    - Verifies journal schema version and required fields.
    - Validates attr_path against repository boundary to prevent arbitrary file overwrites.
    - Restores byte-for-byte or deletes newly created file.
    - Preserves concurrent user modifications if present.
    - Preserves pre-existing 0-byte empty files without deleting them.
    - Leaves journal intact if restoration fails.
    """
    if not holding_lock:
        lock_path = get_git_attributes_lock_path(repo_root)
        with _ATTRIBUTES_GLOBAL_LOCK:
            with CrossProcessAttributesLock(lock_path, timeout_seconds=timeout_seconds):
                return _reconcile_attributes_journal_locked(repo_root)
    else:
        return _reconcile_attributes_journal_locked(repo_root)


def _reconcile_attributes_journal_locked(repo_root: str) -> tuple[bool, str]:
    # Check canonical common journal path first, then legacy fallback paths
    candidate_journals = [
        get_git_attributes_journal_path(repo_root),
        os.path.join(repo_root, ".aeo", "state", "attributes_journal.json"),
        os.path.join(repo_root, ".aeo_attr_recovery.json"),
    ]
    journal_path = None
    for jp in candidate_journals:
        if os.path.exists(jp):
            journal_path = jp
            break

    if not journal_path:
        return True, "No journal found"

    try:
        with open(journal_path, "r", encoding="utf-8") as jf:
            data = json.load(jf)
    except Exception as e:
        # Corrupted / malformed journal JSON - leave journal for inspection, do NOT corrupt repo
        return False, f"Journal JSON parse error: {e}"

    if not isinstance(data, dict):
        return False, "Malformed journal: root is not a dictionary"

    schema_version = data.get("schema_version", "1.0")
    if schema_version != "1.0":
        return False, f"Unsupported journal schema version: {schema_version}"

    attr_path = data.get("attr_path")
    existed_before = data.get("existed_before")
    original_content = data.get("original_content")

    if attr_path is None or existed_before is None or not isinstance(attr_path, str):
        return False, "Journal missing required fields (attr_path or existed_before)"

    # SECURITY VALIDATION: Validate attr_path strictly
    try:
        canon_attr = canonicalize_path(attr_path)
        canon_root = canonicalize_path(repo_root)
        common_dir = get_git_common_dir(repo_root)

        # Path traversal / outside repo & common dir check
        rel_root = os.path.relpath(canon_attr, canon_root)
        rel_common = os.path.relpath(canon_attr, common_dir)
        is_outside = (rel_root.startswith("..") or os.path.isabs(rel_root)) and (
            rel_common.startswith("..") or os.path.isabs(rel_common)
        )
        if is_outside:
            return False, f"Security violation: journal attr_path '{attr_path}' is outside repository root and common dir"

        expected_attr_path = canonicalize_path(get_git_attributes_path(repo_root))
        attr_norm = canon_attr.replace("\\", "/").lower()
        if canon_attr != expected_attr_path and not (
            attr_norm.endswith(".git/info/attributes") or attr_norm.endswith("info/attributes")
        ):
            return False, f"Security violation: journal attr_path '{attr_path}' is not a valid git attributes path"
    except Exception as e:
        return False, f"Path canonicalization error during journal validation: {e}"

    # Perform safe restoration
    try:
        if os.path.exists(attr_path):
            with open(attr_path, "r", encoding="utf-8", errors="replace") as f:
                curr = f.read()

            if not existed_before:
                cleaned = _strip_aeo_attributes_block(curr)
                if not cleaned.strip():
                    try:
                        os.remove(attr_path)
                    except OSError:
                        pass
                else:
                    with open(attr_path, "w", encoding="utf-8") as f:
                        f.write(cleaned)
            else:
                cleaned = _strip_aeo_attributes_block(curr)
                if cleaned.strip() == (original_content or "").strip():
                    with open(attr_path, "w", encoding="utf-8") as f:
                        f.write(original_content or "")
                else:
                    with open(attr_path, "w", encoding="utf-8") as f:
                        f.write(cleaned)
        elif existed_before:
            # File existed before crash but was somehow removed; restore it
            os.makedirs(os.path.dirname(attr_path), exist_ok=True)
            with open(attr_path, "w", encoding="utf-8") as f:
                f.write(original_content or "")

        os.remove(journal_path)
        return True, "Reconciliation successful"
    except Exception as e:
        return False, f"Restoration execution failed: {e}"


class WorktreeManager:
    """Manages the creation, verification, integration, and cleanup of isolated Git worktrees."""

    def __init__(
        self,
        repository: PersistenceRepository | None = None,
        base_worktrees_dir: str | None = None,
        require_direct_merge_authorization: bool = True,
        allow_unauthorized_direct_merge_for_testing: bool = False,
        authorization_authority: TrustedMergeAuthorizationAuthority | None = None,
        transaction_store: IntegrationTransactionStore | None = None,
    ):
        self.repository = repository
        self.base_worktrees_dir = base_worktrees_dir
        self.allow_unauthorized_direct_merge_for_testing = allow_unauthorized_direct_merge_for_testing
        if allow_unauthorized_direct_merge_for_testing:
            self.require_direct_merge_authorization = False
        else:
            self.require_direct_merge_authorization = require_direct_merge_authorization
        self.authorization_authority = authorization_authority or get_default_authority()
        self._transaction_store = transaction_store
        self._lock = threading.RLock()

    def get_transaction_store(self, repo_root: str) -> IntegrationTransactionStore:
        """Retrieves or initializes the durable IntegrationTransactionStore for repo_root."""
        if self._transaction_store is not None:
            return self._transaction_store
        return IntegrationTransactionStore(repo_root=repo_root)

    # -------------------------------------------------------------------------
    # Repository Validation & Snapshotting
    # -------------------------------------------------------------------------

    def is_git_repository(self, repo_path: str) -> bool:
        """Verifies if the specified directory is a valid Git repository root."""
        if not repo_path or not os.path.isdir(repo_path):
            return False
        if os.path.exists(os.path.join(repo_path, ".git")):
            return True
        rc, out, _ = _run_cmd(repo_path, ["git", "rev-parse", "--show-toplevel"])
        if rc == 0 and out.strip():
            return canonicalize_path(out.strip()) == canonicalize_path(repo_path)
        return False

    def get_repo_root(self, repo_path: str) -> str:
        """Resolves the canonical top-level root directory of a Git repository."""
        rc, out, err = _run_cmd(repo_path, ["git", "rev-parse", "--show-toplevel"])
        if rc != 0:
            raise ValueError(f"Path '{repo_path}' is not inside a Git repository: {err}")
        return canonicalize_path(out)

    def _ensure_exclude_aeo(self, repo_root: str) -> None:
        """Ensures the .aeo directory and cache artifacts are locally excluded in .git/info/exclude."""
        exclude_path = os.path.join(repo_root, ".git", "info", "exclude")
        try:
            if os.path.exists(exclude_path):
                with open(exclude_path, "r", encoding="utf-8") as f:
                    content = f.read()
                missing = []
                for entry in (".aeo", ".aeo/", "__pycache__/", "*.pyc", ".pytest_cache/"):
                    if entry not in content:
                        missing.append(entry)
                if missing:
                    with open(exclude_path, "a", encoding="utf-8") as f:
                        f.write("\n" + "\n".join(missing) + "\n")
            elif os.path.isdir(os.path.join(repo_root, ".git", "info")):
                with open(exclude_path, "w", encoding="utf-8") as f:
                    f.write(".aeo\n.aeo/\n__pycache__/\n*.pyc\n.pytest_cache/\n")
        except Exception:
            pass

    def _ensure_attributes_safe(self, repo_root: str) -> None:
        """Applies temporary safe attributes rule for the repo (backward compatibility)."""
        attr_path = get_git_attributes_path(repo_root)
        try:
            os.makedirs(os.path.dirname(attr_path), exist_ok=True)
            if os.path.exists(attr_path):
                with open(attr_path, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read()
                if AEO_SAFE_RULE not in content:
                    with open(attr_path, "a", encoding="utf-8") as f:
                        f.write(f"\n{AEO_ATTR_HEADER}\n{AEO_SAFE_RULE}\n{AEO_ATTR_FOOTER}\n")
            else:
                with open(attr_path, "w", encoding="utf-8") as f:
                    f.write(f"{AEO_ATTR_HEADER}\n{AEO_SAFE_RULE}\n{AEO_ATTR_FOOTER}\n")
        except Exception:
            pass

    def snapshot_user_repo(self, repo_path: str) -> UserRepoSnapshot:
        """Captures an immutable snapshot of the user's primary repository state."""
        root = self.get_repo_root(repo_path)
        self._ensure_exclude_aeo(root)
        reconcile_attributes_journal(root)

        # 1. HEAD commit SHA
        rc_sha, sha_out, _ = _run_cmd(root, ["git", "rev-parse", "HEAD"])
        head_sha = sha_out if rc_sha == 0 else ""

        # 2. Current branch
        rc_br, br_out, _ = _run_cmd(root, ["git", "branch", "--show-current"])
        branch = br_out if rc_br == 0 else ""

        # 3. Porcelain status (filtering out .aeo orchestrator internal workspace)
        rc_stat, stat_out, _ = _run_cmd(root, ["git", "status", "--porcelain"])
        raw_porcelain = stat_out if rc_stat == 0 else ""
        filtered_lines = []
        for line in raw_porcelain.splitlines():
            item = line[3:].strip() if len(line) >= 3 else line.strip()
            if not item.startswith(".aeo") and not item.startswith(".aeo/"):
                filtered_lines.append(line)
        status_porcelain = "\n".join(filtered_lines).strip()

        # 4. Untracked files (filtering out .aeo orchestrator internal workspace)
        rc_untr, untr_out, _ = _run_cmd(root, ["git", "ls-files", "--others", "--exclude-standard"])
        untracked = [
            f.strip()
            for f in untr_out.splitlines()
            if f.strip() and not f.strip().startswith(".aeo") and not f.strip().startswith(".aeo/")
        ] if rc_untr == 0 else []

        is_dirty = bool(status_porcelain.strip()) or len(untracked) > 0

        return UserRepoSnapshot(
            repo_root=root,
            initial_branch=branch,
            initial_head_sha=head_sha,
            is_dirty=is_dirty,
            status_porcelain=status_porcelain,
            untracked_files=untracked,
            captured_at=utc_now_iso(),
        )

    # -------------------------------------------------------------------------
    # Deterministic Path & Branch Naming
    # -------------------------------------------------------------------------

    def get_worktree_path(self, repo_path: str, task_id: str) -> str:
        """Computes the deterministic filesystem path for a task's isolated worktree.

        Strictly enforces workspace containment and prevents path traversal.
        """
        if not task_id or not isinstance(task_id, str):
            raise ValueError("Task ID must be a non-empty string.")

        # Check for traversal attempts
        if ".." in task_id or "/" in task_id or "\\" in task_id or "\0" in task_id:
            raise ValueError(f"Invalid task ID '{task_id}': path traversal characters are forbidden.")

        root = self.get_repo_root(repo_path)
        base_dir = canonicalize_path(
            self.base_worktrees_dir if self.base_worktrees_dir else os.path.join(root, ".aeo", "worktrees")
        )

        # Deterministic subdirectory name
        safe_name = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in task_id).lower()
        if not safe_name:
            raise ValueError(f"Task ID '{task_id}' yielded empty directory name after sanitization.")

        candidate_path = canonicalize_path(os.path.join(base_dir, safe_name))

        # Strict containment verification
        if not (candidate_path.startswith(base_dir + os.sep) or candidate_path.startswith(base_dir + "/")):
            raise PermissionError(f"Worktree path '{candidate_path}' escapes authorized base directory '{base_dir}'.")

        if candidate_path == base_dir or candidate_path == root:
            raise PermissionError(f"Worktree path '{candidate_path}' cannot be root or base directory.")

        return candidate_path

    def get_task_worktree(self, repo_path: str, task_id: str) -> WorktreeMetadata | None:
        """Returns the registered worktree metadata for a task, if any."""
        if self.repository:
            return self.repository.get_worktree(task_id)
        return None

    def get_task_branch_name(self, task_id: str) -> str:
        """Returns the deterministic Git branch name for a task."""
        # Sanitize task_id for valid git branch characters
        safe_id = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in task_id)
        return f"aeo/task/{safe_id}"

    def _branch_exists(self, repo_path: str, branch_name: str) -> bool:
        """Returns True if branch exists locally in git repository."""
        root = self.get_repo_root(repo_path)
        rc, _, _ = _run_cmd(root, ["git", "rev-parse", "--verify", f"refs/heads/{branch_name}"])
        return rc == 0

    def branch_exists(self, repo_path: str, branch_name: str) -> bool:
        """Public alias for _branch_exists."""
        return self._branch_exists(repo_path, branch_name)

    def commit_exists(self, repo_path: str, commit_sha: str) -> bool:
        """Returns True if the given commit SHA exists and is reachable in the repository."""
        if not commit_sha:
            return False
        root = self.get_repo_root(repo_path)
        rc, _, _ = _run_cmd(root, ["git", "rev-parse", "--verify", f"{commit_sha}^{{commit}}"])
        return rc == 0

    # -------------------------------------------------------------------------
    # Allocation & Idempotency
    # -------------------------------------------------------------------------

    def allocate_worktree(
        self,
        repo_path: str,
        task_id: str,
        project_id: str = "",
        base_ref: str = "HEAD",
        worker_user: str = "aeo-worker",
    ) -> WorktreeMetadata:
        """Allocates an isolated Git worktree and branch for the specified task.

        Idempotent: If a worktree already exists and is valid, returns the existing metadata.
        Crash-recoverable: Detects stale or interrupted worktrees and reconciles them.
        """
        root = self.get_repo_root(repo_path)
        self._ensure_exclude_aeo(root)
        wt_path = self.get_worktree_path(root, task_id)
        branch_name = self.get_task_branch_name(task_id)

        if not project_id and self.repository:
            try:
                projects = self.repository.list_projects()
                for p in projects:
                    if canonicalize_path(p.root_path) == canonicalize_path(root):
                        project_id = p.id
                        break
                if not project_id and projects:
                    project_id = projects[0].id
            except Exception:
                pass

        # Check existing metadata in SQLite
        existing_meta = self.repository.get_worktree(task_id) if self.repository else None

        # Check physical existence on disk
        dir_exists = os.path.exists(wt_path)

        # Check Git worktree registry
        rc_list, list_out, _ = _run_cmd(root, ["git", "worktree", "list", "--porcelain"])
        registered_worktrees = []
        if rc_list == 0:
            for line in list_out.splitlines():
                if line.startswith("worktree "):
                    registered_worktrees.append(canonicalize_path(line[9:].strip()))

        is_registered = canonicalize_path(wt_path) in registered_worktrees

        # Case 1: Valid existing worktree already allocated -> Idempotent return
        if dir_exists and is_registered:
            valid, _ = self.detect_worktree_status(
                existing_meta or WorktreeMetadata(
                    task_id=task_id,
                    project_id=project_id,
                    worktree_path=wt_path,
                    branch_name=branch_name,
                    base_commit_sha="",
                ),
                root,
            )
            if valid:
                rc_head, head_sha, _ = _run_cmd(wt_path, ["git", "rev-parse", "HEAD"])
                if existing_meta:
                    existing_meta.head_commit_sha = head_sha if rc_head == 0 else existing_meta.head_commit_sha
                    existing_meta.updated_at = utc_now_iso()
                    if self.repository:
                        self.repository.save_worktree(existing_meta)
                    return existing_meta
                else:
                    meta = WorktreeMetadata(
                        task_id=task_id,
                        project_id=project_id,
                        worktree_path=wt_path,
                        branch_name=branch_name,
                        base_commit_sha=head_sha if rc_head == 0 else "",
                        head_commit_sha=head_sha if rc_head == 0 else "",
                        lifecycle_state=WorktreeLifecycleState.ALLOCATED,
                    )
                    if self.repository:
                        self.repository.save_worktree(meta)
                    return meta

        # Case 2: Inconsistent state (registered but missing directory, or directory exists without git registration)
        if is_registered and not dir_exists:
            # Prune dead registration
            _run_cmd(root, ["git", "worktree", "prune"])

        if dir_exists and not is_registered:
            # Stale orphaned directory on disk without git registration.
            # INVARIANT F-S2-P0-1: Never delete uncommitted/valuable changes.
            has_files = False
            is_dirty = False
            try:
                entries = os.listdir(wt_path)
                has_files = len(entries) > 0
                if has_files:
                    rc_st, st_out, _ = _run_cmd(wt_path, ["git", "status", "--porcelain"])
                    if rc_st == 0 and st_out.strip():
                        is_dirty = True
            except Exception:
                pass

            if is_dirty or has_files:
                quarantine_dir = os.path.join(root, ".aeo", "quarantine")
                os.makedirs(quarantine_dir, exist_ok=True)
                ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                dest_dir = os.path.join(quarantine_dir, f"{ts}_{task_id}")
                try:
                    shutil.move(wt_path, dest_dir)
                except Exception as e:
                    raise RuntimeError(f"Cannot allocate worktree: path '{wt_path}' exists with non-empty contents and quarantine failed: {e}")
            else:
                try:
                    os.rmdir(wt_path)
                except Exception:
                    try:
                        shutil.rmtree(wt_path, ignore_errors=True)
                    except Exception:
                        pass

        # Resolve base commit SHA and verify existence
        if base_ref != "HEAD":
            if not validate_git_ref_name(base_ref):
                raise ValueError(f"Invalid or prohibited base reference '{base_ref}'")
            if not self.commit_exists(root, base_ref) and not self.branch_exists(root, base_ref):
                raise ValueError(f"Base reference '{base_ref}' does not exist or is unreachable in repo '{root}'")

        rc_base, base_sha, base_err = _run_cmd(root, ["git", "rev-parse", "--verify", f"{base_ref}^{{commit}}"])
        if rc_base != 0:
            rc_base, base_sha, base_err = _run_cmd(root, ["git", "rev-parse", base_ref])
            if rc_base != 0:
                raise ValueError(f"Failed to resolve base reference '{base_ref}' in '{root}': {base_err}")

        # Check if the branch already exists
        rc_check_br, _, _ = _run_cmd(root, ["git", "rev-parse", "--verify", f"refs/heads/{branch_name}"])
        branch_exists = (rc_check_br == 0)

        # Create worktree parent directory
        os.makedirs(os.path.dirname(wt_path), exist_ok=True)

        # Allocate worktree with git
        with scoped_safe_git_attributes(root):
            if branch_exists and (self.repository is None or existing_meta is not None):
                # Branch already exists for a tracked task or repo-only test: reuse branch
                rc_add, add_out, add_err = _run_cmd(root, ["git", "worktree", "add", wt_path, branch_name])
            elif branch_exists:
                # Stale leftover branch from an unrelated DB/run: reset cleanly to resolved base_ref
                rc_add, add_out, add_err = _run_cmd(
                    root, ["git", "worktree", "add", "-B", branch_name, wt_path, base_ref]
                )
            else:
                # Create new branch based on base_ref
                rc_add, add_out, add_err = _run_cmd(
                    root, ["git", "worktree", "add", "-b", branch_name, wt_path, base_ref]
                )

        if rc_add != 0:
            raise RuntimeError(
                f"Failed to create Git worktree at '{wt_path}' for branch '{branch_name}': {add_err or add_out}"
            )

        # Verify created worktree
        rc_verify, wt_head, _ = _run_cmd(wt_path, ["git", "rev-parse", "HEAD"])
        actual_head = wt_head if rc_verify == 0 else base_sha

        # Apply task-specific directory ACL provisioning for worker isolation (Workstream 1)
        if sys.platform == "win32":
            try:
                from src.policies.acl_manager import provision_task_directory_acls
                provision_task_directory_acls(wt_path, worker_user=worker_user)
            except Exception:
                pass

        meta = WorktreeMetadata(
            task_id=task_id,
            project_id=project_id,
            worktree_path=canonicalize_path(wt_path),
            branch_name=branch_name,
            base_commit_sha=base_sha,
            head_commit_sha=actual_head,
            lifecycle_state=WorktreeLifecycleState.ALLOCATED,
            ownership=WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE,
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
        )

        if self.repository:
            self.repository.save_worktree(meta)

        return meta

    # -------------------------------------------------------------------------
    # Verification & Health Inspection
    # -------------------------------------------------------------------------

    def detect_worktree_status(self, metadata: WorktreeMetadata, repo_path: str) -> tuple[bool, str]:
        """Detects whether a worktree is missing, stale, or externally modified."""
        wt_path = metadata.worktree_path

        # 1. Physical directory check
        if not os.path.exists(wt_path) or not os.path.isdir(wt_path):
            metadata.is_stale = True
            metadata.lifecycle_state = WorktreeLifecycleState.CORRUPTED
            if self.repository:
                self.repository.save_worktree(metadata)
            return False, f"Worktree directory missing on disk: {wt_path}"

        # 2. Git worktree check
        rc_wt, out_wt, _ = _run_cmd(wt_path, ["git", "rev-parse", "--is-inside-work-tree"])
        if rc_wt != 0 or out_wt.lower() != "true":
            metadata.is_stale = True
            metadata.lifecycle_state = WorktreeLifecycleState.CORRUPTED
            if self.repository:
                self.repository.save_worktree(metadata)
            return False, f"Directory is not a valid Git worktree: {wt_path}"

        # 3. Branch match check
        rc_br, current_br, _ = _run_cmd(wt_path, ["git", "branch", "--show-current"])
        if rc_br != 0 or current_br != metadata.branch_name:
            metadata.is_stale = True
            if self.repository:
                self.repository.save_worktree(metadata)
            return False, f"Worktree branch mismatch: expected '{metadata.branch_name}', found '{current_br}'"

        return True, "Worktree is valid and healthy"

    # -------------------------------------------------------------------------
    # Commit Worktree Changes
    # -------------------------------------------------------------------------

    def commit_worktree_changes(
        self,
        task_id: str,
        commit_message: str = "",
    ) -> tuple[bool, str, str]:
        """Stages all changes inside the task worktree and creates an attributed Git commit."""
        metadata = self.repository.get_worktree(task_id) if self.repository else None
        if not metadata:
            raise ValueError(f"Worktree metadata not found for task '{task_id}'")

        wt_path = metadata.worktree_path

        msg = commit_message or f"aeo(task): implement task {task_id}"
        with scoped_safe_git_attributes(wt_path):
            # Stage all changes
            rc_add, _, add_err = _run_cmd(wt_path, ["git", "add", "-A"])
            if rc_add != 0:
                return False, "", f"git add failed: {add_err}"

            # Check status
            rc_stat, stat_out, _ = _run_cmd(wt_path, ["git", "status", "--porcelain"])
            if not stat_out.strip():
                # No changes to commit
                rc_head, head_sha, _ = _run_cmd(wt_path, ["git", "rev-parse", "HEAD"])
                return True, head_sha if rc_head == 0 else metadata.base_commit_sha, "No changes detected"

            rc_commit, commit_out, commit_err = _run_cmd(
                wt_path, ["git", "commit", "--no-gpg-sign", "-m", msg]
            )
            if rc_commit != 0:
                return False, "", f"git commit failed: {commit_err or commit_out}"

        # Capture new HEAD commit SHA
        rc_head, head_sha, _ = _run_cmd(wt_path, ["git", "rev-parse", "HEAD"])
        new_sha = head_sha if rc_head == 0 else ""

        # Capture diff
        rc_diff, diff_out, _ = _run_cmd(
            wt_path, ["git", "diff", "--no-ext-diff", "--no-textconv", "--stat", metadata.base_commit_sha, new_sha]
        )
        diff_summary = diff_out if rc_diff == 0 else ""

        # Capture changed files
        rc_files, files_out, _ = _run_cmd(
            wt_path, ["git", "diff", "--no-ext-diff", "--no-textconv", "--name-only", metadata.base_commit_sha, new_sha]
        )
        files_changed = [f.strip() for f in files_out.splitlines() if f.strip()] if rc_files == 0 else []

        # Update metadata
        metadata.head_commit_sha = new_sha
        metadata.diff_summary = diff_summary
        metadata.files_changed = files_changed
        metadata.lifecycle_state = WorktreeLifecycleState.EXECUTION_COMPLETED
        metadata.updated_at = utc_now_iso()

        if self.repository:
            self.repository.save_worktree(metadata)

        return True, new_sha, diff_summary

    # -------------------------------------------------------------------------
    # Integration & Conflict Checking
    # -------------------------------------------------------------------------

    def check_integration(
        self,
        task_id: str,
        repo_path: str,
        target_branch: str = "master",
    ) -> IntegrationResult:
        """Checks if merging the task branch into target_branch would succeed without conflicts.

        Uses in-memory merge-tree so the user's primary working tree is NEVER touched.
        """
        root = self.get_repo_root(repo_path)
        if not validate_git_ref_name(target_branch):
            return IntegrationResult(
                task_id=task_id,
                success=False,
                target_branch=target_branch,
                diagnostic=f"Invalid or prohibited target branch name '{target_branch}'.",
                integration_status="INTEGRATION_CONFLICT",
                created_at=utc_now_iso(),
            )
        metadata = self.repository.get_worktree(task_id) if self.repository else None
        branch_name = metadata.branch_name if metadata else self.get_task_branch_name(task_id)

        # Run git merge-tree --write-tree target_branch branch_name
        with scoped_safe_git_attributes(root):
            rc, out, err = _run_cmd(root, ["git", "merge-tree", "--write-tree", target_branch, branch_name])

        if rc == 0:
            # Clean mergeable
            tree_sha = out.splitlines()[0].strip() if out.splitlines() else ""
            return IntegrationResult(
                task_id=task_id,
                success=True,
                target_branch=target_branch,
                merged_commit_sha=tree_sha,
                diff=out,
                diagnostic="Merge check passed: No conflicts detected.",
                integration_status="READY_FOR_INTEGRATION",
                created_at=utc_now_iso(),
            )
        else:
            # Conflict detected
            conflicts: list[str] = []
            for line in (out + "\n" + err).splitlines():
                if "CONFLICT" in line:
                    conflicts.append(line.strip())

            return IntegrationResult(
                task_id=task_id,
                success=False,
                target_branch=target_branch,
                conflicting_files=conflicts,
                diff=out,
                diagnostic=f"Merge conflict detected between '{target_branch}' and '{branch_name}': {'; '.join(conflicts[:5])}",
                integration_status="INTEGRATION_CONFLICT",
                created_at=utc_now_iso(),
            )

    def integrate_task(
        self,
        task_id: str,
        repo_path: str,
        target_branch: str = "master",
        policy: IntegrationPolicy = IntegrationPolicy.MANUAL_REVIEW,
        authorization: DirectMergeAuthorization | None = None,
    ) -> IntegrationResult:
        """Integrates a verified task branch into the repository according to the configured policy.

        Enforces repository preservation invariants:
        - NEVER integrates into a dirty user working tree under DIRECT_MERGE.
        - Defaults to MANUAL_REVIEW (verifies mergeability, leaves target branch untouched).
        - Explicitly reports conflicts as INTEGRATION_CONFLICT.
        - Enforces explicit human authorization when require_direct_merge_authorization is enabled.
        """
        root = self.get_repo_root(repo_path)
        if not validate_git_ref_name(target_branch):
            return IntegrationResult(
                task_id=task_id,
                success=False,
                target_branch=target_branch,
                diagnostic=f"Invalid or prohibited target branch name '{target_branch}'.",
                integration_status="INTEGRATION_CONFLICT",
                created_at=utc_now_iso(),
            )
        metadata = self.repository.get_worktree(task_id) if self.repository else None
        branch_name = metadata.branch_name if metadata else self.get_task_branch_name(task_id)
        rc_head, task_head_out, _ = _run_cmd(root, ["git", "rev-parse", branch_name])
        task_head_sha = task_head_out.strip() if rc_head == 0 else ""

        # 1. DIRECT_MERGE policy authorization gate (fail closed)
        snapshot = None
        txn = None
        tx_store = self.get_transaction_store(root)
        if policy == IntegrationPolicy.DIRECT_MERGE:
            rc_tgt_head, tgt_head_out, _ = _run_cmd(root, ["git", "rev-parse", target_branch])
            current_target_head = tgt_head_out.strip() if rc_tgt_head == 0 else ""
            expected_base = metadata.base_commit_sha if metadata and metadata.base_commit_sha else getattr(authorization, "base_commit_sha", "")

            # 1a. Explicit human authorization gate (fail closed)
            if self.require_direct_merge_authorization and not getattr(self, "allow_unauthorized_direct_merge_for_testing", False):
                if not authorization:
                    return IntegrationResult(
                        task_id=task_id,
                        success=False,
                        target_branch=target_branch,
                        diagnostic="DIRECT_MERGE rejected: explicit human authorization required but missing.",
                        integration_status="REJECTED_UNAUTHORIZED",
                        created_at=utc_now_iso(),
                    )

                auth_id = getattr(authorization, "auth_id", "") or getattr(authorization, "authorization_nonce", "")
                policy_ver = getattr(authorization, "policy_version", "1.0")
                txn = tx_store.create_transaction(
                    task_id=task_id,
                    worker_commit_sha=task_head_sha,
                    base_commit_sha=expected_base,
                    target_branch=target_branch,
                    expected_target_head=current_target_head,
                    authorization_id=auth_id,
                    policy_version=policy_ver,
                )

                ok, reason = self.authorization_authority.verify_and_consume(
                    auth=authorization,
                    expected_task_id=task_id,
                    expected_target_branch=target_branch,
                    expected_repo_root=root,
                    expected_operation="DIRECT_MERGE",
                    expected_change_commit_sha=task_head_sha,
                    expected_base_commit_sha=expected_base,
                    expected_target_head=current_target_head,
                    expected_policy_version=policy_ver,
                )
                if not ok:
                    if txn:
                        tx_store.update_transaction(
                            txn.transaction_id,
                            IntegrationTransactionState.FAILED,
                            failure_reason=reason,
                        )
                    return IntegrationResult(
                        task_id=task_id,
                        success=False,
                        target_branch=target_branch,
                        diagnostic=reason,
                        integration_status="REJECTED_UNAUTHORIZED",
                        created_at=utc_now_iso(),
                    )

                tx_store.update_transaction(
                    txn.transaction_id,
                    IntegrationTransactionState.CONSUMED,
                )
            elif getattr(self, "allow_unauthorized_direct_merge_for_testing", False) or not self.require_direct_merge_authorization:
                txn = tx_store.create_transaction(
                    task_id=task_id,
                    worker_commit_sha=task_head_sha,
                    base_commit_sha=expected_base,
                    target_branch=target_branch,
                    expected_target_head=current_target_head,
                    authorization_id="test_authorized",
                    policy_version="1.0",
                )
                tx_store.update_transaction(
                    txn.transaction_id,
                    IntegrationTransactionState.CONSUMED,
                )

        # 1b. Check user repo dirty state
        if policy == IntegrationPolicy.DIRECT_MERGE:
            snapshot = self.snapshot_user_repo(root)
            if snapshot.is_dirty:
                diag = (
                    "User working tree has uncommitted modifications; "
                    "refusing DIRECT_MERGE to prevent data loss or silent overwriting."
                )
                if txn:
                    tx_store.update_transaction(
                        txn.transaction_id,
                        IntegrationTransactionState.FAILED,
                        failure_reason=diag,
                    )
                if metadata:
                    metadata.lifecycle_state = WorktreeLifecycleState.READY_FOR_INTEGRATION
                    metadata.updated_at = utc_now_iso()
                    if self.repository:
                        self.repository.save_worktree(metadata)
                return IntegrationResult(
                    task_id=task_id,
                    success=False,
                    target_branch=target_branch,
                    diagnostic=diag,
                    integration_status="READY_FOR_INTEGRATION",
                    created_at=utc_now_iso(),
                )

        # 2. Pre-merge conflict check
        check_result = self.check_integration(task_id, root, target_branch)
        if not check_result.success:
            if txn:
                tx_store.update_transaction(
                    txn.transaction_id,
                    IntegrationTransactionState.FAILED,
                    failure_reason=check_result.diagnostic,
                )
            if metadata:
                metadata.lifecycle_state = WorktreeLifecycleState.INTEGRATION_CONFLICT
                metadata.updated_at = utc_now_iso()
                if self.repository:
                    self.repository.save_worktree(metadata)
            return check_result

        # 3. DRY_RUN or MANUAL_REVIEW policy
        if policy in (IntegrationPolicy.MANUAL_REVIEW, IntegrationPolicy.DRY_RUN):
            if metadata:
                metadata.lifecycle_state = WorktreeLifecycleState.READY_FOR_INTEGRATION
                metadata.updated_at = utc_now_iso()
                if self.repository:
                    self.repository.save_worktree(metadata)
            check_result.integration_status = "READY_FOR_INTEGRATION"
            check_result.diagnostic = (
                f"Verified clean mergeability with '{target_branch}'. "
                f"Policy '{policy.value}' held target branch intact awaiting review."
            )
            return check_result

        # 4. DIRECT_MERGE execution
        if policy == IntegrationPolicy.DIRECT_MERGE:
            if snapshot is None:
                snapshot = self.snapshot_user_repo(root)
            branch_name = metadata.branch_name if metadata else self.get_task_branch_name(task_id)
            branch_switched = False
            try:
                with scoped_safe_git_attributes(root):
                    if snapshot.initial_branch and snapshot.initial_branch != target_branch:
                        rc_co, _, co_err = _run_cmd(root, ["git", "checkout", target_branch])
                        if rc_co != 0:
                            return IntegrationResult(
                                task_id=task_id,
                                success=False,
                                target_branch=target_branch,
                                diagnostic=f"Failed to checkout target branch '{target_branch}': {co_err}",
                                integration_status="INTEGRATION_CONFLICT",
                            )
                        branch_switched = True

                    # Secondary cleanliness verification immediately before merge
                    rc_post_check, stat_post_check, _ = _run_cmd(root, ["git", "status", "--porcelain"])
                    if rc_post_check != 0 or stat_post_check.strip():
                        if branch_switched and snapshot.initial_branch:
                            _run_cmd(root, ["git", "checkout", snapshot.initial_branch])
                        return IntegrationResult(
                            task_id=task_id,
                            success=False,
                            target_branch=target_branch,
                            diagnostic="Working tree became dirty after initial check; DIRECT_MERGE aborted before merge.",
                            integration_status="READY_FOR_INTEGRATION",
                            created_at=utc_now_iso(),
                        )

                    if txn:
                        tx_store.update_transaction(
                            txn.transaction_id,
                            IntegrationTransactionState.INTEGRATION_STARTED,
                        )

                    rc_merge, merge_out, merge_err = _run_cmd(
                        root,
                        [
                            "git",
                            "merge",
                            "--no-ff",
                            "--no-gpg-sign",
                            branch_name,
                            "-m",
                            f"aeo(merge): integrate task {task_id}",
                        ],
                    )
                    if rc_merge != 0:
                        # RECONCILIATION: Abort conflicted merge immediately so primary repo is not corrupted!
                        _run_cmd(root, ["git", "merge", "--abort"])
                        if txn:
                            tx_store.update_transaction(
                                txn.transaction_id,
                                IntegrationTransactionState.FAILED,
                                failure_reason=f"Direct merge failed: {merge_err or merge_out}",
                            )
                        if metadata:
                            metadata.lifecycle_state = WorktreeLifecycleState.INTEGRATION_CONFLICT
                            metadata.updated_at = utc_now_iso()
                            if self.repository:
                                self.repository.save_worktree(metadata)
                        return IntegrationResult(
                            task_id=task_id,
                            success=False,
                            target_branch=target_branch,
                            diagnostic=f"Direct merge failed: {merge_err or merge_out}",
                            integration_status="INTEGRATION_CONFLICT",
                        )

                    rc_head, merged_sha, _ = _run_cmd(root, ["git", "rev-parse", "HEAD"])
                    new_sha = merged_sha if rc_head == 0 else ""

                    if txn:
                        tx_store.update_transaction(
                            txn.transaction_id,
                            IntegrationTransactionState.INTEGRATED,
                            resulting_commit_sha=new_sha,
                        )

                    if metadata:
                        metadata.lifecycle_state = WorktreeLifecycleState.INTEGRATED
                        metadata.head_commit_sha = new_sha
                        metadata.updated_at = utc_now_iso()
                        if self.repository:
                            self.repository.save_worktree(metadata)

                    is_already_up_to_date = "already up to date" in merge_out.lower()
                    diag = (
                        f"Task branch '{branch_name}' is already integrated into '{target_branch}'."
                        if is_already_up_to_date
                        else f"Successfully integrated task branch '{branch_name}' into '{target_branch}'."
                    )
                    return IntegrationResult(
                        task_id=task_id,
                        success=True,
                        target_branch=target_branch,
                        merged_commit_sha=new_sha,
                        diff=merge_out,
                        diagnostic=diag,
                        integration_status="INTEGRATED",
                        created_at=utc_now_iso(),
                    )
            finally:
                if branch_switched and snapshot.initial_branch:
                    _run_cmd(root, ["git", "checkout", snapshot.initial_branch])

        # 4. INTEGRATION_BRANCH policy
        if policy == IntegrationPolicy.INTEGRATION_BRANCH:
            integration_branch = "aeo/integration"
            branch_name = metadata.branch_name if metadata else self.get_task_branch_name(task_id)

            # Check if integration branch exists
            rc_chk, _, _ = _run_cmd(root, ["git", "rev-parse", "--verify", f"refs/heads/{integration_branch}"])
            if rc_chk != 0:
                # Create integration branch off target_branch
                rc_cb, _, cb_err = _run_cmd(root, ["git", "branch", integration_branch, target_branch])
                if rc_cb != 0:
                    return IntegrationResult(
                        task_id=task_id,
                        success=False,
                        target_branch=integration_branch,
                        diagnostic=f"Failed to create integration branch: {cb_err}",
                        integration_status="INTEGRATION_CONFLICT",
                    )

            # Create temporary worktree to merge into integration branch without touching user workspace
            scratch_wt = canonicalize_path(os.path.join(root, ".aeo", "scratch_integ"))
            try:
                _run_cmd(root, ["git", "worktree", "remove", "--force", scratch_wt])
                _run_cmd(root, ["git", "worktree", "prune"])
            except Exception:
                pass

            with scoped_safe_git_attributes(root):
                rc_swt, _, swt_err = _run_cmd(
                    root, ["git", "worktree", "add", scratch_wt, integration_branch]
                )
            if rc_swt != 0:
                return IntegrationResult(
                    task_id=task_id,
                    success=False,
                    target_branch=integration_branch,
                    diagnostic=f"Failed to allocate staging worktree: {swt_err}",
                    integration_status="INTEGRATION_CONFLICT",
                )

            try:
                with scoped_safe_git_attributes(scratch_wt):
                    rc_m, m_out, m_err = _run_cmd(
                        scratch_wt,
                        [
                            "git",
                            "merge",
                            "--no-ff",
                            "--no-gpg-sign",
                            branch_name,
                            "-m",
                            f"aeo(stage): integrate task {task_id}",
                        ],
                    )
                if rc_m != 0:
                    return IntegrationResult(
                        task_id=task_id,
                        success=False,
                        target_branch=integration_branch,
                        diagnostic=f"Merge into integration branch failed: {m_err or m_out}",
                        integration_status="INTEGRATION_CONFLICT",
                    )

                rc_sha, integ_sha, _ = _run_cmd(scratch_wt, ["git", "rev-parse", "HEAD"])
                new_sha = integ_sha if rc_sha == 0 else ""

                if metadata:
                    metadata.lifecycle_state = WorktreeLifecycleState.INTEGRATED
                    metadata.head_commit_sha = new_sha
                    metadata.updated_at = utc_now_iso()
                    if self.repository:
                        self.repository.save_worktree(metadata)

                return IntegrationResult(
                    task_id=task_id,
                    success=True,
                    target_branch=integration_branch,
                    merged_commit_sha=new_sha,
                    diff=m_out,
                    diagnostic=f"Successfully integrated task branch '{branch_name}' into '{integration_branch}'.",
                    integration_status="INTEGRATED",
                    created_at=utc_now_iso(),
                )
            finally:
                _run_cmd(root, ["git", "worktree", "remove", "--force", scratch_wt])
                _run_cmd(root, ["git", "worktree", "prune"])

        return IntegrationResult(
            task_id=task_id,
            success=False,
            target_branch=target_branch,
            diagnostic=f"Unknown integration policy: {policy}",
            integration_status="FAILED",
        )

    # -------------------------------------------------------------------------
    # Safe Cleanup & Retention
    # -------------------------------------------------------------------------

    def _isolate_and_retain(
        self,
        metadata: WorktreeMetadata,
        wt_path: str,
        reason: str,
        state: WorktreeLifecycleState = WorktreeLifecycleState.RETAINED_FOR_DIAGNOSIS,
    ) -> tuple[bool, str]:
        """Secures retained worktree by revoking worker access before persisting lifecycle transition."""
        from src.policies.acl_manager import isolate_retained_worktree
        worker = getattr(self, "worker_user", "aeo-worker")
        ok_iso, iso_msg = isolate_retained_worktree(wt_path, worker_user=worker)
        if not ok_iso:
            raise PermissionError(
                f"SECURITY VIOLATION: Failed to securely isolate retained worktree at '{wt_path}': {iso_msg}"
            )
        metadata.lifecycle_state = state
        metadata.retained_reason = reason
        metadata.updated_at = utc_now_iso()
        if self.repository:
            self.repository.save_worktree(metadata)
        return True, f"Worktree '{wt_path}' securely isolated and retained ({reason})."

    def cleanup_worktree(
        self,
        task_id: str,
        repo_path: str,
        policy: CleanupPolicy = CleanupPolicy.PRUNE_COMPLETED,
        force: bool = False,
    ) -> tuple[bool, str]:
        """Safely cleans up an orchestrator-owned worktree adhering strictly to safety bounds.

        INVARIANT:
        Will NEVER delete the primary user workspace or non-orchestrator worktrees.
        Failed or conflicting worktrees are retained for diagnosis when policy is PRUNE_COMPLETED.
        """
        root = self.get_repo_root(repo_path)
        metadata = self.repository.get_worktree(task_id) if self.repository else None
        if not metadata:
            return False, f"No worktree metadata found for task '{task_id}'"

        # Idempotency: already cleaned up
        if metadata.lifecycle_state == WorktreeLifecycleState.CLEANED_UP:
            return True, f"Worktree for task '{task_id}' has already been cleaned up."

        wt_path = canonicalize_path(metadata.worktree_path)
        base_dir = canonicalize_path(
            self.base_worktrees_dir if self.base_worktrees_dir else os.path.join(root, ".aeo", "worktrees")
        )

        # STRICT SAFETY ASSERTION 1: Cannot delete primary user repo or any parent/ancestor
        if wt_path == root or root.startswith(wt_path + os.sep) or root.startswith(wt_path + "/"):
            raise PermissionError(
                f"SAFETY VIOLATION: Refusing to delete primary user repository or ancestor at '{wt_path}'!"
            )

        # STRICT SAFETY ASSERTION 2: Must be strictly inside the authorized worktrees base directory
        if not (wt_path.startswith(base_dir + os.sep) or wt_path.startswith(base_dir + "/")):
            raise PermissionError(
                f"SAFETY VIOLATION: Refusing to delete path '{wt_path}' outside authorized worktrees directory '{base_dir}'!"
            )

        # STRICT SAFETY ASSERTION 3: Cannot delete the base worktrees directory itself
        if wt_path == base_dir:
            raise PermissionError(
                f"SAFETY VIOLATION: Refusing to delete the base worktrees directory '{base_dir}'!"
            )

        # STRICT SAFETY ASSERTION 4: Must match expected deterministic path for task
        expected_wt_path = self.get_worktree_path(repo_path, task_id)
        if wt_path != expected_wt_path and not force:
            raise PermissionError(
                f"SAFETY VIOLATION: Metadata path '{wt_path}' does not match deterministic path '{expected_wt_path}' for task '{task_id}'!"
            )

        # STRICT SAFETY ASSERTION 5: Must be orchestrator owned
        if metadata.ownership != WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE and not force:
            raise PermissionError(
                f"SAFETY VIOLATION: Refusing to delete workspace with ownership '{metadata.ownership}'!"
            )

        # STRICT SAFETY ASSERTION 6: Cannot be a symlink or junction
        raw_meta_path = metadata.worktree_path
        if os.path.islink(raw_meta_path) or (
            os.path.exists(raw_meta_path)
            and os.path.realpath(raw_meta_path).lower() != os.path.abspath(raw_meta_path).lower()
        ):
            raise PermissionError(
                f"SAFETY VIOLATION: Worktree path '{raw_meta_path}' is a symlink or junction resolving to '{os.path.realpath(raw_meta_path)}'!"
            )

        # STRICT SAFETY ASSERTION 7: Must be registered in Git worktree list
        rc_list, list_out, _ = _run_cmd(root, ["git", "worktree", "list", "--porcelain"])
        registered_worktrees = []
        if rc_list == 0:
            for line in list_out.splitlines():
                if line.startswith("worktree "):
                    registered_worktrees.append(canonicalize_path(line[9:].strip()))

        is_registered = wt_path in registered_worktrees
        if os.path.exists(wt_path) and not is_registered and not force:
            raise PermissionError(
                f"SAFETY VIOLATION: Directory at '{wt_path}' exists on disk but is not registered in Git worktrees for repository '{root}'!"
            )

        # Check health & external modification status
        is_valid, status_msg = self.detect_worktree_status(metadata, root)
        if not is_valid and not force and policy != CleanupPolicy.PRUNE_COMPLETED:
            raise PermissionError(
                f"SAFETY VIOLATION: Refusing to clean up externally modified or invalid worktree: {status_msg}"
            )

        # Policy evaluation: RETAIN_ALL
        if policy == CleanupPolicy.RETAIN_ALL:
            return self._isolate_and_retain(metadata, wt_path, "Retained per RETAIN_ALL policy.")

        # Policy evaluation: PRUNE_COMPLETED (retains failed, conflicting, stale, or review-pending worktrees)
        if policy == CleanupPolicy.PRUNE_COMPLETED:
            if metadata.lifecycle_state == WorktreeLifecycleState.READY_FOR_INTEGRATION and not force:
                return self._isolate_and_retain(
                    metadata,
                    wt_path,
                    "Retained awaiting integration review.",
                    state=WorktreeLifecycleState.READY_FOR_INTEGRATION,
                )

            if (
                not is_valid
                or metadata.is_stale
                or metadata.lifecycle_state
                in (
                    WorktreeLifecycleState.INTEGRATION_CONFLICT,
                    WorktreeLifecycleState.ALLOCATED,
                    WorktreeLifecycleState.ACTIVE,
                    WorktreeLifecycleState.CORRUPTED,
                )
            ):
                reason = f"Retained for failure diagnosis: valid={is_valid}, stale={metadata.is_stale}, state={metadata.lifecycle_state.value}"
                return self._isolate_and_retain(metadata, wt_path, reason)

        # STRICT SAFETY INVARIANT (F-S2-P0-1): Do not remove worktrees containing dirty uncommitted changes or unintegrated commits unless force=True
        if os.path.exists(wt_path) and not force:
            rc_dirty, dirty_out, _ = _run_cmd(wt_path, ["git", "status", "--porcelain"])
            if rc_dirty == 0 and dirty_out.strip():
                return self._isolate_and_retain(
                    metadata,
                    wt_path,
                    "Retained for diagnosis: worktree contains uncommitted changes (dirty)",
                )

            rc_head, head_sha, _ = _run_cmd(wt_path, ["git", "rev-parse", "HEAD"])
            base_sha = metadata.base_commit_sha
            if rc_head == 0 and head_sha and base_sha and head_sha != base_sha:
                rc_anc, _, _ = _run_cmd(root, ["git", "merge-base", "--is-ancestor", head_sha, "HEAD"])
                is_integrated = (rc_anc == 0)
                if not is_integrated and metadata.project_id:
                    stg_ref = f"refs/heads/aeo/staging/{metadata.project_id}"
                    rc_stg, _, _ = _run_cmd(root, ["git", "rev-parse", "--verify", stg_ref])
                    if rc_stg == 0:
                        rc_anc_stg, _, _ = _run_cmd(root, ["git", "merge-base", "--is-ancestor", head_sha, f"aeo/staging/{metadata.project_id}"])
                        if rc_anc_stg == 0:
                            is_integrated = True

                if not is_integrated and metadata.lifecycle_state != WorktreeLifecycleState.INTEGRATED:
                    return self._isolate_and_retain(
                        metadata,
                        wt_path,
                        "Retained for diagnosis: worktree contains unintegrated commits",
                    )

        # Task boundary sanitization before removal
        try:
            from src.runtime.worker_launcher import sanitize_task_boundary
            sanitize_task_boundary(worker_user=getattr(self, "worker_user", "aeo-worker"), worktree_path=wt_path)
        except Exception:
            pass

        # Safe removal of orchestrator worktree
        rc_rm, rm_out, rm_err = _run_cmd(root, ["git", "worktree", "remove", "--force", wt_path])
        _run_cmd(root, ["git", "worktree", "prune"])

        # If on Windows file locks leave residual directory behind, safely clean directory
        if os.path.exists(wt_path):
            try:
                shutil.rmtree(wt_path, ignore_errors=True)
            except Exception:
                pass

        metadata.lifecycle_state = WorktreeLifecycleState.CLEANED_UP
        metadata.updated_at = utc_now_iso()
        if self.repository:
            self.repository.save_worktree(metadata)

        return True, f"Successfully cleaned up worktree at '{wt_path}'."

    def reconcile_orphaned_worktrees(self, repo_path: str) -> list[str]:
        """Prunes stale or dead worktree registrations and reconciles interrupted worktrees without data loss."""
        root = self.get_repo_root(repo_path)
        reconcile_attributes_journal(root)
        reconciled: list[str] = []

        # Check if primary repo was left with an uncompleted or abandoned merge (F-S02-INFO-1)
        merge_head_file = os.path.join(root, ".git", "MERGE_HEAD")
        if os.path.exists(merge_head_file):
            try:
                with open(merge_head_file, "r", encoding="utf-8") as f:
                    aborted_merge_head = f.read().strip()
                reconciled.append(f"aborted_merge:{aborted_merge_head}")
            except Exception:
                pass
            _run_cmd(root, ["git", "merge", "--abort"])

        if self.repository:
            recorded = self.repository.list_worktrees()
            for wt in recorded:
                if wt.lifecycle_state in (
                    WorktreeLifecycleState.ACTIVE,
                    WorktreeLifecycleState.ALLOCATED,
                    WorktreeLifecycleState.CORRUPTED,
                    WorktreeLifecycleState.EXECUTION_COMPLETED,
                    WorktreeLifecycleState.READY_FOR_INTEGRATION,
                ):
                    wt_dir = canonicalize_path(wt.worktree_path)
                    if os.path.exists(wt_dir) and os.path.isdir(wt_dir):
                        # 0. Check process liveness if a PID is associated with this worktree or task (F-S02-P1-2)
                        pid = None
                        if isinstance(wt.metadata, dict):
                            pid = wt.metadata.get("process_pid") or wt.metadata.get("pid") or wt.metadata.get("owner_pid")
                        if pid is None and self.repository:
                            task = self.repository.get_task(wt.task_id)
                            if task and isinstance(task.metadata, dict):
                                pid = task.metadata.get("process_pid") or task.metadata.get("pid") or task.metadata.get("worker_pid")

                        if pid is None:
                            lock_candidates = [
                                os.path.join(wt_dir, ".aeo", "task.lock"),
                                os.path.join(wt_dir, ".lock"),
                                os.path.join(root, ".aeo", "worktrees", f"{wt.task_id}.lock"),
                            ]
                            for lock_cand in lock_candidates:
                                if os.path.exists(lock_cand):
                                    try:
                                        with open(lock_cand, "r", encoding="utf-8") as lf:
                                            ldata = json.load(lf)
                                            if isinstance(ldata, dict) and "pid" in ldata:
                                                pid = ldata["pid"]
                                                break
                                    except Exception:
                                        pass

                        if pid is not None:
                            try:
                                pid_int = int(pid)
                                if is_pid_alive(pid_int):
                                    # Process is actively running: preserve worktree and do not disrupt live execution
                                    wt.retained_reason = f"Startup reconciliation: active process PID {pid_int} detected; execution in progress"
                                    wt.updated_at = utc_now_iso()
                                    self.repository.save_worktree(wt)
                                    reconciled.append(wt.task_id)
                                    continue
                            except (ValueError, TypeError):
                                pass

                        # 1. Check if worktree is dirty (contains uncommitted files)
                        rc_st, st_out, _ = _run_cmd(wt_dir, ["git", "status", "--porcelain"])
                        if rc_st == 0 and st_out.strip():
                            wt.lifecycle_state = WorktreeLifecycleState.RETAINED_FOR_DIAGNOSIS
                            wt.retained_reason = "Startup reconciliation: worktree contains uncommitted changes (dirty); retained for diagnosis"
                            wt.is_stale = True
                            wt.updated_at = utc_now_iso()
                            self.repository.save_worktree(wt)
                            reconciled.append(wt.task_id)
                            continue

                        # 2. Check if worktree has unintegrated commits
                        rc_head, head_sha, _ = _run_cmd(wt_dir, ["git", "rev-parse", "HEAD"])
                        base_sha = wt.base_commit_sha
                        if rc_head == 0 and head_sha and base_sha and head_sha != base_sha:
                            tx_store = self.get_transaction_store(root)
                            task_txns = [
                                t for t in tx_store.list_transactions(task_id=wt.task_id)
                                if t.worker_commit_sha == head_sha
                            ]
                            task_txns.sort(
                                key=lambda t: (
                                    1 if t.state in (IntegrationTransactionState.INTEGRATED, IntegrationTransactionState.INTEGRATION_STARTED) else 0,
                                    t.created_at,
                                ),
                                reverse=True,
                            )
                            is_integrated = False
                            for txn_cand in task_txns:
                                recon_state, diag = tx_store.reconcile_transaction_against_git(
                                    txn_cand.transaction_id, root
                                )
                                if recon_state == IntegrationTransactionState.INTEGRATED:
                                    is_integrated = True
                                    break

                            if not is_integrated and (not self.require_direct_merge_authorization or getattr(self, "allow_unauthorized_direct_merge_for_testing", False)):
                                # Fallback ancestry check for testing mode when no transaction record exists
                                rc_anc, _, _ = _run_cmd(root, ["git", "merge-base", "--is-ancestor", head_sha, "HEAD"])
                                is_integrated = (rc_anc == 0)
                                if not is_integrated and wt.project_id:
                                    stg_ref = f"refs/heads/aeo/staging/{wt.project_id}"
                                    rc_stg, _, _ = _run_cmd(root, ["git", "rev-parse", "--verify", stg_ref])
                                    if rc_stg == 0:
                                        rc_anc_stg, _, _ = _run_cmd(root, ["git", "merge-base", "--is-ancestor", head_sha, f"aeo/staging/{wt.project_id}"])
                                        if rc_anc_stg == 0:
                                            is_integrated = True

                            if is_integrated and wt.lifecycle_state != WorktreeLifecycleState.INTEGRATED:
                                wt.lifecycle_state = WorktreeLifecycleState.INTEGRATED
                                wt.head_commit_sha = head_sha
                                wt.updated_at = utc_now_iso()
                                self.repository.save_worktree(wt)
                                reconciled.append(f"integrated:{wt.task_id}")
                                continue

                            if not is_integrated and wt.lifecycle_state != WorktreeLifecycleState.INTEGRATED:
                                wt.lifecycle_state = WorktreeLifecycleState.RETAINED_FOR_DIAGNOSIS
                                wt.retained_reason = "Startup reconciliation: worktree contains unintegrated commits or unverified transaction; retained for diagnosis"
                                wt.is_stale = True
                                wt.updated_at = utc_now_iso()
                                self.repository.save_worktree(wt)
                                reconciled.append(wt.task_id)
                                continue

                    is_valid, _ = self.detect_worktree_status(wt, root)
                    if not is_valid:
                        wt.lifecycle_state = WorktreeLifecycleState.CORRUPTED
                        wt.is_stale = True
                    self.repository.save_worktree(wt)
                    reconciled.append(wt.task_id)

        # 3. Check for unrecorded / unregistered directories in base worktrees directory
        base_dir = canonicalize_path(
            self.base_worktrees_dir if self.base_worktrees_dir else os.path.join(root, ".aeo", "worktrees")
        )
        if os.path.exists(base_dir) and os.path.isdir(base_dir):
            try:
                entries = os.listdir(base_dir)
            except Exception:
                entries = []

            rc_list, list_out, _ = _run_cmd(root, ["git", "worktree", "list", "--porcelain"])
            reg_worktrees = set()
            if rc_list == 0:
                for line in list_out.splitlines():
                    if line.startswith("worktree "):
                        reg_worktrees.add(canonicalize_path(line[9:].strip()))

            for entry in entries:
                cand_path = canonicalize_path(os.path.join(base_dir, entry))
                if os.path.isdir(cand_path) and cand_path not in reg_worktrees:
                    # Check if an active process is associated with this unregistered directory
                    dir_pid = None
                    for cand_lock in [
                        os.path.join(cand_path, ".aeo", "task.lock"),
                        os.path.join(cand_path, ".lock"),
                        os.path.join(base_dir, f"{entry}.lock"),
                    ]:
                        if os.path.exists(cand_lock):
                            try:
                                with open(cand_lock, "r", encoding="utf-8") as lf:
                                    ldata = json.load(lf)
                                    if isinstance(ldata, dict) and "pid" in ldata:
                                        dir_pid = ldata["pid"]
                                        break
                            except Exception:
                                pass
                    if dir_pid is not None:
                        try:
                            if is_pid_alive(int(dir_pid)):
                                reconciled.append(f"active_process:{entry}")
                                continue
                        except (ValueError, TypeError):
                            pass

                    has_files = False
                    is_dirty = False
                    try:
                        files = os.listdir(cand_path)
                        has_files = len(files) > 0
                        if has_files:
                            rc_st, st_out, _ = _run_cmd(cand_path, ["git", "status", "--porcelain"])
                            if rc_st == 0 and st_out.strip():
                                is_dirty = True
                    except Exception:
                        pass

                    if is_dirty or has_files:
                        quar_dir = os.path.join(root, ".aeo", "quarantine")
                        os.makedirs(quar_dir, exist_ok=True)
                        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                        dest_dir = os.path.join(quar_dir, f"{ts}_{entry}")
                        try:
                            shutil.move(cand_path, dest_dir)
                            reconciled.append(f"quarantined:{entry}")
                        except Exception:
                            pass
                    else:
                        try:
                            os.rmdir(cand_path)
                        except Exception:
                            pass

        _run_cmd(root, ["git", "worktree", "prune", "-v"])
        return reconciled

    # -------------------------------------------------------------------------
    # Concurrency Locking & Review Inspection
    # -------------------------------------------------------------------------

    def workspace_lock(self, repo_path: str):
        """Returns a ProcessWorkspaceLock instance for the repository."""
        from src.worktree.lock import ProcessWorkspaceLock
        try:
            root = self.get_repo_root(repo_path)
        except (ValueError, Exception):
            root = os.path.abspath(repo_path)
        return ProcessWorkspaceLock(root)

    def get_task_diff(self, repo_path: str, task_id: str) -> dict[str, Any]:
        """Inspects the changed files, diffstat, and commit diff for a task worktree branch."""
        root = self.get_repo_root(repo_path)
        metadata = self.repository.get_worktree(task_id) if self.repository else None
        branch_name = metadata.branch_name if metadata else self.get_task_branch_name(task_id)
        base_ref = (metadata.base_commit_sha if metadata else "") or (metadata.base_ref if metadata else "") or "HEAD"

        if not self.branch_exists(root, branch_name):
            return {
                "task_id": task_id,
                "branch_name": branch_name,
                "exists": False,
                "base_ref": base_ref,
                "head_commit_sha": "",
                "lifecycle_state": "NON_EXISTENT",
                "stat": "",
                "diff": "",
                "commits": "",
                "changed_files": [],
            }

        rc_stat, stat_out, _ = _run_cmd(root, ["git", "diff", "--no-ext-diff", "--no-textconv", f"{base_ref}...{branch_name}", "--stat"])
        rc_files, files_out, _ = _run_cmd(root, ["git", "diff", "--no-ext-diff", "--no-textconv", f"{base_ref}...{branch_name}", "--name-only"])
        rc_diff, diff_out, _ = _run_cmd(root, ["git", "diff", "--no-ext-diff", "--no-textconv", f"{base_ref}...{branch_name}"])
        rc_log, log_out, _ = _run_cmd(root, ["git", "log", f"{base_ref}..{branch_name}", "--oneline"])

        changed_files = [f.strip() for f in files_out.splitlines() if f.strip()]
        return {
            "task_id": task_id,
            "branch_name": branch_name,
            "exists": True,
            "base_ref": base_ref,
            "head_commit_sha": metadata.head_commit_sha if metadata else "",
            "lifecycle_state": metadata.lifecycle_state.value if metadata else "UNKNOWN",
            "stat": stat_out if rc_stat == 0 else "",
            "diff": diff_out if rc_diff == 0 else "",
            "commits": log_out if rc_log == 0 else "",
            "changed_files": changed_files,
        }
