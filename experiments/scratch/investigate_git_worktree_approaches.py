"""Empirical investigation of Git linked-worktree approaches for Stage 0.6.2.

Tests Approach A (Detached HEAD) and Approach B (Isolated task references).
Tracks every filesystem modification inside primary repo, .git, and worktree.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time


def snapshot_dir(path: str) -> dict[str, dict]:
    """Snapshots file sizes and hashes in a directory tree."""
    res = {}
    if not os.path.exists(path):
        return res
    for root, dirs, files in os.walk(path):
        for f in files:
            full = os.path.join(root, f)
            rel = os.path.relpath(full, path)
            try:
                st = os.stat(full)
                with open(full, "rb") as fh:
                    h = hashlib.sha256(fh.read()).hexdigest()
                res[rel] = {
                    "size": st.st_size,
                    "mtime": st.st_mtime,
                    "sha256": h,
                }
            except Exception as e:
                res[rel] = {"error": str(e)}
    return res


def diff_snapshots(before: dict[str, dict], after: dict[str, dict]) -> dict[str, list[str]]:
    """Compares two snapshots and categorizes created, modified, deleted files."""
    created = [f for f in after if f not in before]
    deleted = [f for f in before if f not in after]
    modified = [
        f for f in after
        if f in before and after[f].get("sha256") != before[f].get("sha256")
    ]
    return {"created": sorted(created), "modified": sorted(modified), "deleted": sorted(deleted)}


def run_git(cwd: str, args: list[str]) -> tuple[int, str, str]:
    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = "AEO Worker"
    env["GIT_AUTHOR_EMAIL"] = "worker@aeo.local"
    env["GIT_COMMITTER_NAME"] = "AEO Worker"
    env["GIT_COMMITTER_EMAIL"] = "worker@aeo.local"
    proc = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, text=True, env=env)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def run_investigation():
    out_data = {"approach_a": {}, "approach_b": {}}

    print("=== STARTING STAGE 0.6.2 GIT INVESTIGATION ===")
    
    # -------------------------------------------------------------
    # INVESTIGATION A: DETACHED HEAD
    # -------------------------------------------------------------
    print("\n--- Investigating Approach A: Detached HEAD ---")
    with tempfile.TemporaryDirectory() as tmpdir:
        primary_repo = os.path.join(tmpdir, "primary_repo")
        os.makedirs(primary_repo)
        
        # 1. Initialize primary repo
        run_git(primary_repo, ["init", "-b", "master"])
        run_git(primary_repo, ["config", "user.name", "Orchestrator"])
        run_git(primary_repo, ["config", "user.email", "orch@aeo.local"])
        
        with open(os.path.join(primary_repo, "README.md"), "w") as f:
            f.write("# Primary Repo\n")
        run_git(primary_repo, ["add", "README.md"])
        run_git(primary_repo, ["commit", "-m", "Initial commit"])
        
        _, master_sha, _ = run_git(primary_repo, ["rev-parse", "HEAD"])
        print(f"Primary repo initialized with commit {master_sha[:8]}")

        # 2. Create linked worktree with detached HEAD
        worktree_path = os.path.join(tmpdir, "worktree_task_a")
        rc, out, err = run_git(primary_repo, ["worktree", "add", "--detach", worktree_path, "master"])
        assert rc == 0, f"Failed to add worktree: {err}"
        print(f"Linked worktree created at {worktree_path} (detached HEAD)")

        # Verify detached HEAD in worktree
        rc, head_content, _ = run_git(worktree_path, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "HEAD"])
        print(f"Worktree HEAD symbolic name: '{head_content}' (should be 'HEAD' indicating detached)")
        assert head_content == "HEAD"

        steps = [
            ("modify_source", lambda: open(os.path.join(worktree_path, "feature.py"), "w").write("def add(a, b): return a + b\n")),
            ("git_status", lambda: run_git(worktree_path, ["status", "--porcelain"])),
            ("git_diff", lambda: run_git(worktree_path, ["diff"])),
            ("git_add", lambda: run_git(worktree_path, ["add", "feature.py"])),
            ("git_commit", lambda: run_git(worktree_path, ["commit", "-m", "Task A implementation"])),
            ("git_log", lambda: run_git(worktree_path, ["log", "-n", "2", "--oneline"])),
            ("git_show", lambda: run_git(worktree_path, ["show", "--stat"])),
            ("git_diff_head_parent", lambda: run_git(worktree_path, ["diff", "HEAD~1"])),
        ]

        step_results = {}
        prev_snap_primary = snapshot_dir(primary_repo)
        prev_snap_wt = snapshot_dir(worktree_path)

        for step_name, action in steps:
            action_res = action()
            curr_snap_primary = snapshot_dir(primary_repo)
            curr_snap_wt = snapshot_dir(worktree_path)

            diff_primary = diff_snapshots(prev_snap_primary, curr_snap_primary)
            diff_wt = diff_snapshots(prev_snap_wt, curr_snap_wt)

            step_results[step_name] = {
                "action_output": action_res if isinstance(action_res, (str, tuple)) else "ok",
                "primary_repo_changes": diff_primary,
                "worktree_changes": diff_wt,
            }
            prev_snap_primary = curr_snap_primary
            prev_snap_wt = curr_snap_wt

        # Inspect resulting commit from primary repo
        rc, task_commit_sha, _ = run_git(worktree_path, ["rev-parse", "HEAD"])
        print(f"Task commit created: {task_commit_sha}")
        assert task_commit_sha != master_sha

        # Inspect from primary
        rc, primary_inspect_log, _ = run_git(primary_repo, ["log", "-n", "1", task_commit_sha, "--oneline"])
        print(f"Primary inspect log: {primary_inspect_log}")
        assert rc == 0

        # Check master branch reference in primary repo
        rc, current_master_sha, _ = run_git(primary_repo, ["rev-parse", "master"])
        print(f"Master branch SHA after worker commit: {current_master_sha}")
        assert current_master_sha == master_sha, "CRITICAL: Master branch was mutated!"

        # Read actual .git/worktrees/worktree_task_a/HEAD
        git_worktree_meta_dir = os.path.join(primary_repo, ".git", "worktrees", "worktree_task_a")
        head_file = os.path.join(git_worktree_meta_dir, "HEAD")
        with open(head_file, "r") as f:
            head_raw = f.read().strip()
        print(f".git/worktrees/worktree_task_a/HEAD raw content: '{head_raw}'")
        assert head_raw == task_commit_sha

        out_data["approach_a"] = {
            "initial_master_sha": master_sha,
            "final_master_sha": current_master_sha,
            "task_commit_sha": task_commit_sha,
            "master_preserved": (current_master_sha == master_sha),
            "step_results": step_results,
            "head_raw_content": head_raw,
        }

    # -------------------------------------------------------------
    # INVESTIGATION B: ISOLATED TASK REFERENCE
    # -------------------------------------------------------------
    print("\n--- Investigating Approach B: Isolated Task Reference ---")
    with tempfile.TemporaryDirectory() as tmpdir:
        primary_repo = os.path.join(tmpdir, "primary_repo")
        os.makedirs(primary_repo)
        
        run_git(primary_repo, ["init", "-b", "master"])
        run_git(primary_repo, ["config", "user.name", "Orchestrator"])
        run_git(primary_repo, ["config", "user.email", "orch@aeo.local"])
        
        with open(os.path.join(primary_repo, "README.md"), "w") as f:
            f.write("# Primary Repo\n")
        run_git(primary_repo, ["add", "README.md"])
        run_git(primary_repo, ["commit", "-m", "Initial commit"])
        
        _, master_sha, _ = run_git(primary_repo, ["rev-parse", "HEAD"])

        # We test custom ref namespace: refs/aeo/tasks/task-B
        task_ref = "refs/aeo/tasks/task-B"
        run_git(primary_repo, ["update-ref", task_ref, master_sha])

        worktree_path = os.path.join(tmpdir, "worktree_task_b")
        # git worktree add with custom branch/ref
        rc, out, err = run_git(primary_repo, ["worktree", "add", "-b", "aeo/tasks/task-B", worktree_path, "master"])
        assert rc == 0, f"Failed to add worktree: {err}"
        print(f"Linked worktree created at {worktree_path} on branch aeo/tasks/task-B")

        prev_snap_primary = snapshot_dir(primary_repo)
        
        # Modify & Commit
        with open(os.path.join(worktree_path, "task_b_code.py"), "w") as f:
            f.write("def solve(): return 100\n")
        run_git(worktree_path, ["add", "task_b_code.py"])
        run_git(worktree_path, ["commit", "-m", "Task B implementation"])

        curr_snap_primary = snapshot_dir(primary_repo)
        diff_primary = diff_snapshots(prev_snap_primary, curr_snap_primary)

        rc, current_master_sha, _ = run_git(primary_repo, ["rev-parse", "master"])
        rc, task_b_branch_sha, _ = run_git(primary_repo, ["rev-parse", "aeo/tasks/task-B"])

        print(f"Task B branch SHA: {task_b_branch_sha}")
        print(f"Master branch SHA: {current_master_sha}")
        print(f"Primary repo changes on commit in Approach B: {diff_primary}")

        out_data["approach_b"] = {
            "initial_master_sha": master_sha,
            "final_master_sha": current_master_sha,
            "task_branch_sha": task_b_branch_sha,
            "master_preserved": (current_master_sha == master_sha),
            "primary_repo_changes": diff_primary,
        }

    with open("scratch/git_investigation_results.json", "w") as f:
        json.dump(out_data, f, indent=2)
    print("\nSaved investigation results to scratch/git_investigation_results.json")


if __name__ == "__main__":
    run_investigation()
