"""Git snapshot capture, status inspection, and safe ownership-bounded worktree recovery."""

import os
import subprocess
from src.policies.confinement import get_sanitized_git_env
from src.checkpoints.models import (
    GitSnapshot,
    WorkspaceOwnership,
    utc_now_iso,
)


def _run_git_cmd(repo_path: str, args: list[str], env: dict[str, str] | None = None) -> tuple[int, str, str]:
    """Runs a git command in the target directory and returns (returncode, stdout, stderr) with sanitized env."""
    effective_env = get_sanitized_git_env(env)
    try:
        proc = subprocess.run(
            ["git"] + args,
            cwd=repo_path,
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


def capture_git_snapshot(repo_path: str) -> GitSnapshot:
    """Captures an exhaustive snapshot of the repository state (commit, branch, status, diffs)."""
    if not os.path.exists(repo_path):
        return GitSnapshot(
            commit_sha="",
            branch="",
            is_dirty=True,
            status_porcelain="REPOSITORY_PATH_NOT_FOUND",
            captured_at=utc_now_iso(),
        )

    # 1. Commit SHA
    rc_sha, sha_out, _ = _run_git_cmd(repo_path, ["rev-parse", "HEAD"])
    commit_sha = sha_out if rc_sha == 0 else ""

    # 2. Branch name
    rc_br, br_out, _ = _run_git_cmd(repo_path, ["branch", "--show-current"])
    branch = br_out if rc_br == 0 else ""

    # 3. Porcelain status
    rc_stat, stat_out, _ = _run_git_cmd(repo_path, ["status", "--porcelain"])
    if rc_stat == 0:
        stat_lines = [
            line for line in stat_out.splitlines()
            if not any(token in line for token in (".aeo/", ".aeo\\", ".aeo"))
        ]
        status_porcelain = "\n".join(stat_lines)
    else:
        status_porcelain = ""

    # 4. Staged diff
    rc_sdiff, sdiff_out, _ = _run_git_cmd(repo_path, ["diff", "--no-ext-diff", "--no-textconv", "--staged"])
    staged_diff = sdiff_out if rc_sdiff == 0 else ""

    # 5. Unstaged diff
    rc_udiff, udiff_out, _ = _run_git_cmd(repo_path, ["diff", "--no-ext-diff", "--no-textconv"])
    unstaged_diff = udiff_out if rc_udiff == 0 else ""

    # 6. Untracked files
    rc_untr, untr_out, _ = _run_git_cmd(repo_path, ["ls-files", "--others", "--exclude-standard"])
    untracked_files = [
        f.strip() for f in untr_out.splitlines()
        if f.strip() and not f.strip().startswith(".aeo")
    ] if rc_untr == 0 else []

    is_dirty = bool(status_porcelain.strip()) or len(untracked_files) > 0

    return GitSnapshot(
        commit_sha=commit_sha,
        branch=branch,
        is_dirty=is_dirty,
        status_porcelain=status_porcelain,
        staged_diff=staged_diff,
        unstaged_diff=unstaged_diff,
        untracked_files=untracked_files,
        captured_at=utc_now_iso(),
    )


def safe_worktree_reconcile(
    worktree_path: str,
    target_sha: str,
    ownership: WorkspaceOwnership,
) -> tuple[bool, str]:
    """Performs physical Git state reconciliation adhering strictly to workspace ownership rules.

    INVARIANT:
    THE ORCHESTRATOR MUST NEVER PERFORM DESTRUCTIVE GIT RECOVERY AGAINST A PRIMARY USER WORKSPACE.
    Destructive operations (git reset --hard, git clean -fd) are only permitted on ORCHESTRATOR_OWNED_WORKTREE.
    """
    if ownership == WorkspaceOwnership.PRIMARY_USER_WORKSPACE:
        return (
            False,
            "Destructive Git recovery (reset/clean) is strictly prohibited on PRIMARY_USER_WORKSPACE to prevent data loss.",
        )

    if ownership != WorkspaceOwnership.ORCHESTRATOR_OWNED_WORKTREE:
        return (
            False,
            f"Unknown workspace ownership '{ownership}'; refusing destructive reconciliation.",
        )

    if not os.path.exists(worktree_path):
        return (
            False,
            f"Orchestrator worktree path does not exist: {worktree_path}",
        )

    if not target_sha:
        return (
            False,
            "Target commit SHA is empty; cannot reconcile worktree.",
        )

    # 1. Execute git reset --hard <target_sha> inside isolated worktree
    rc_reset, reset_out, reset_err = _run_git_cmd(worktree_path, ["reset", "--hard", target_sha])
    if rc_reset != 0:
        return (
            False,
            f"Failed to reset worktree to commit {target_sha}: {reset_err or reset_out}",
        )

    # 2. Execute git clean -fd inside isolated worktree (excluding internal .aeo metadata)
    rc_clean, clean_out, clean_err = _run_git_cmd(worktree_path, ["clean", "-fd", "-e", ".aeo"])
    if rc_clean != 0:
        return (
            False,
            f"Failed to clean worktree untracked files: {clean_err or clean_out}",
        )

    # 3. Verify clean state
    snap = capture_git_snapshot(worktree_path)
    if snap.commit_sha != target_sha or snap.is_dirty:
        return (
            False,
            f"Worktree reconciliation verification failed: SHA is {snap.commit_sha} (expected {target_sha}), dirty={snap.is_dirty}",
        )

    return (
        True,
        f"Successfully reconciled orchestrator worktree to clean baseline at commit {target_sha}",
    )
