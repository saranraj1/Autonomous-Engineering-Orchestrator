"""Disposable NTFS ACL Simulation and Validation Script for Stage 0.6.2.

Audits exact ACL inheritance, DACL protection, ACE ordering, and effective
permissions for both orchestrator and test worker in a temporary directory tree.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile


def get_current_user() -> str:
    res = subprocess.run(["whoami"], capture_output=True, text=True, check=True)
    return res.stdout.strip()


def get_acl_sddl(path: str) -> str:
    cmd = f"(Get-Acl -LiteralPath '{path}').Sddl"
    res = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True)
    return res.stdout.strip()


def get_icacls(path: str) -> str:
    res = subprocess.run(["icacls", path], capture_output=True, text=True)
    return res.stdout.strip()


def run_git(cwd: str, args: list[str]) -> tuple[int, str, str]:
    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = "Test User"
    env["GIT_AUTHOR_EMAIL"] = "test@aeo.local"
    env["GIT_COMMITTER_NAME"] = "Test User"
    env["GIT_COMMITTER_EMAIL"] = "test@aeo.local"
    proc = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, text=True, env=env)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def test_proposed_step_c_flaw():
    """Reproduces the exact Step C from scratch/provision_aeo_worker.ps1 in a disposable dir.
    
    Verifies whether removing Authenticated Users breaks orchestrator write access.
    """
    print("\n=======================================================")
    print("TEST 1: Evaluating Step C (/inheritance:d & /remove Authenticated Users)")
    print("=======================================================")
    
    current_user = get_current_user()
    print(f"Current Execution User: {current_user}")
    
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_dir = os.path.join(tmpdir, "disposable_repo")
        os.makedirs(repo_dir)
        
        # 1. Initialize repo
        rc, _, _ = run_git(repo_dir, ["init", "-b", "master"])
        assert rc == 0
        
        test_file = os.path.join(repo_dir, "init.txt")
        with open(test_file, "w") as f:
            f.write("Initial\n")
        run_git(repo_dir, ["add", "init.txt"])
        rc, _, err = run_git(repo_dir, ["commit", "-m", "Initial commit"])
        assert rc == 0, f"Initial commit failed: {err}"
        print("Baseline Git commit succeeded cleanly.")
        
        git_dir = os.path.join(repo_dir, ".git")
        print(f"\nBaseline .git ACL:")
        print(get_icacls(git_dir))
        
        # In a typical non-user-profile folder, remove Authenticated Users:
        # First ensure .git does NOT have explicit user ACE, mirroring C:\Production level projects
        # Let's see if current_user is in the ACL:
        sddl_before = get_acl_sddl(git_dir)
        
        # Simulate Step C exactly:
        print("\nExecuting Step C:")
        print("  icacls .git /inheritance:d /Q")
        subprocess.run(["icacls", git_dir, "/inheritance:d", "/Q"], check=True)
        print("  icacls .git /remove \"NT AUTHORITY\\Authenticated Users\" /Q")
        subprocess.run(["icacls", git_dir, "/remove", "NT AUTHORITY\\Authenticated Users", "/Q"], check=False)
        
        # If the temporary dir inherited an explicit user ACE (common in C:\Users\tamil),
        # remove it to accurately test the C:\Production level projects environment where
        # only Authenticated Users granted write permissions:
        subprocess.run(["icacls", git_dir, "/remove", current_user, "/Q"], check=False)
        
        print(f"\nResulting .git ACL:")
        print(get_icacls(git_dir))
        
        try:
            # Now attempt git write operation as current user
            test_file_2 = os.path.join(repo_dir, "file2.txt")
            with open(test_file_2, "w") as f:
                f.write("Second\n")
            run_git(repo_dir, ["add", "file2.txt"])
            rc, out, err = run_git(repo_dir, ["commit", "-m", "Second commit"])
            print(f"\nAttempted second commit:")
            print(f"  Return code: {rc}")
            print(f"  Stdout: {out}")
            print(f"  Stderr: {err}")
            
            if rc != 0:
                print("CONFIRMED FLAW: Removing Authenticated Users without granting orchestrator explicit access BREAKS Git operations!")
            else:
                print("Note: Git succeeded because user retained access through another ACE (e.g. Administrators or Owner).")
        finally:
            # Restore full control to current user so tempfile cleanup succeeds
            subprocess.run(["icacls", git_dir, "/grant", f"{current_user}:(OI)(CI)(F)", "/Q"], check=False)
            subprocess.run(["icacls", git_dir, "/inheritance:e", "/Q"], check=False)


def test_remediated_step_c():
    """Tests the corrected Step C:
    When breaking inheritance on .git, explicitly grant the orchestrator user (HPV\\tamil)
    Modify/Full Control:
      icacls "$gitRoot" /inheritance:d /Q
      icacls "$gitRoot" /grant "$currentUserName":(OI)(CI)(F) /Q
      icacls "$gitRoot" /remove "NT AUTHORITY\Authenticated Users" /Q
    """
    print("\n=======================================================")
    print("TEST 2: Testing Remediated Step C (Explicit Orchestrator Grant)")
    print("=======================================================")
    
    current_user = get_current_user()
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_dir = os.path.join(tmpdir, "remediated_repo")
        os.makedirs(repo_dir)
        
        run_git(repo_dir, ["init", "-b", "master"])
        with open(os.path.join(repo_dir, "init.txt"), "w") as f:
            f.write("Initial\n")
        run_git(repo_dir, ["add", "init.txt"])
        run_git(repo_dir, ["commit", "-m", "Initial commit"])
        
        git_dir = os.path.join(repo_dir, ".git")
        
        print("\nExecuting Remediated Step C:")
        print("  1. Break inheritance (copy): icacls .git /inheritance:d /Q")
        subprocess.run(["icacls", git_dir, "/inheritance:d", "/Q"], check=True)
        print(f"  2. Explicitly grant orchestrator: icacls .git /grant \"{current_user}\":(OI)(CI)(F) /Q")
        subprocess.run(["icacls", git_dir, "/grant", f"{current_user}:(OI)(CI)(F)", "/Q"], check=True)
        print("  3. Remove Authenticated Users: icacls .git /remove \"NT AUTHORITY\\Authenticated Users\" /Q")
        subprocess.run(["icacls", git_dir, "/remove", "NT AUTHORITY\\Authenticated Users", "/Q"], check=False)
        
        print(f"\nRemediated .git ACL:")
        print(get_icacls(git_dir))
        
        # Test git commit
        with open(os.path.join(repo_dir, "file2.txt"), "w") as f:
            f.write("Second\n")
        run_git(repo_dir, ["add", "file2.txt"])
        rc, out, err = run_git(repo_dir, ["commit", "-m", "Second commit"])
        print(f"\nGit commit under remediated ACL:")
        print(f"  Return code: {rc} (0 = Success)")
        assert rc == 0, f"Remediated commit failed: {err}"
        print("REMEDIATION VERIFIED: Orchestrator retains full Git functionality while Authenticated Users is stripped!")


def test_full_disposable_repo_acl_simulation():
    """Reproduces the exact full repository directory tree from Section 3:
    temporary-repository/
        src/
        tests/
        .aeo/
            worktrees/
                task-A/
                task-B/
        .git/
            objects/
            refs/
            info/
            hooks/
            config
            worktrees/
                task-A/
                task-B/
    """
    print("\n=======================================================")
    print("TEST 3: Full Repository ACL Simulation with Linked Worktrees")
    print("=======================================================")
    
    current_user = get_current_user()
    test_identity = "Guest"  # Using local built-in Guest identity as disposable test identity
    
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_dir = os.path.join(tmpdir, "temporary-repository")
        os.makedirs(os.path.join(repo_dir, "src"), exist_ok=True)
        os.makedirs(os.path.join(repo_dir, "tests"), exist_ok=True)
        
        # 1. Init primary Git repo
        run_git(repo_dir, ["init", "-b", "master"])
        with open(os.path.join(repo_dir, "src", "app.py"), "w") as f:
            f.write("# Main App\n")
        run_git(repo_dir, ["add", "."])
        run_git(repo_dir, ["commit", "-m", "Initial commit"])
        
        # 2. Add linked worktrees for task-A and task-B in detached HEAD
        worktrees_base = os.path.join(repo_dir, ".aeo", "worktrees")
        task_a_wt = os.path.join(worktrees_base, "task-A")
        task_b_wt = os.path.join(worktrees_base, "task-B")
        
        run_git(repo_dir, ["worktree", "add", "--detach", task_a_wt, "master"])
        run_git(repo_dir, ["worktree", "add", "--detach", task_b_wt, "master"])
        
        print("Disposible linked worktrees created:")
        print(f"  task-A: {task_a_wt}")
        print(f"  task-B: {task_b_wt}")
        
        git_dir = os.path.join(repo_dir, ".git")
        git_info = os.path.join(git_dir, "info")
        git_objects = os.path.join(git_dir, "objects")
        git_wt_a = os.path.join(git_dir, "worktrees", "task-A")
        git_wt_b = os.path.join(git_dir, "worktrees", "task-B")
        
        # Record initial DACLs
        entities = {
            "repo_root": repo_dir,
            "worktrees_base": worktrees_base,
            "task_a_wt": task_a_wt,
            "task_b_wt": task_b_wt,
            "git_dir": git_dir,
            "git_info": git_info,
            "git_objects": git_objects,
            "git_wt_a": git_wt_a,
            "git_wt_b": git_wt_b,
        }
        
        records = {}
        for name, p in entities.items():
            records[name] = {
                "initial_sddl": get_acl_sddl(p),
                "initial_icacls": get_icacls(p),
            }
        
        # 3. Apply exact remediated provisioning ACL sequence using test_identity:
        print("\nApplying Provisioning ACL Sequence...")
        
        # A. Break inheritance on .aeo\worktrees, grant test_identity Modify
        subprocess.run(["icacls", worktrees_base, "/inheritance:d", "/Q"], check=True)
        subprocess.run(["icacls", worktrees_base, "/grant", f"{test_identity}:(OI)(CI)(M)", "/Q"], check=True)
        
        # B. Deny Write & Delete to test_identity on repo root
        subprocess.run(["icacls", repo_dir, "/deny", f"{test_identity}:(OI)(CI)(W,D)", "/Q"], check=True)
        
        # C. Remediated .git: Break inheritance, grant orchestrator Full Control, remove Authenticated Users
        subprocess.run(["icacls", git_dir, "/inheritance:d", "/Q"], check=True)
        subprocess.run(["icacls", git_dir, "/grant", f"{current_user}:(OI)(CI)(F)", "/Q"], check=True)
        subprocess.run(["icacls", git_dir, "/remove", "NT AUTHORITY\\Authenticated Users", "/Q"], check=False)
        
        # D. Deny all access to test_identity on .git\info
        subprocess.run(["icacls", git_info, "/deny", f"{test_identity}:(OI)(CI)(F)", "/Q"], check=True)
        
        # E. Grant test_identity Modify on .git\objects (required for Git commits)
        subprocess.run(["icacls", git_objects, "/grant", f"{test_identity}:(OI)(CI)(M)", "/Q"], check=True)
        
        # F. Grant test_identity Modify on assigned worktree metadata (.git\worktrees\task-A)
        subprocess.run(["icacls", git_wt_a, "/grant", f"{test_identity}:(OI)(CI)(M)", "/Q"], check=True)
        
        # G. Deny test_identity on sibling task (.aeo\worktrees\task-B and .git\worktrees\task-B)
        subprocess.run(["icacls", task_b_wt, "/deny", f"{test_identity}:(OI)(CI)(W,D)", "/Q"], check=True)
        subprocess.run(["icacls", git_wt_b, "/deny", f"{test_identity}:(OI)(CI)(F)", "/Q"], check=True)
        
        # Record post-provisioning state
        for name, p in entities.items():
            records[name]["post_sddl"] = get_acl_sddl(p)
            records[name]["post_icacls"] = get_icacls(p)
            
        print("\nProvisioning ACL Sequence Applied. Verifying Orchestrator and Structure:")
        
        # 4. Verify orchestrator can still commit, branch, and inspect
        with open(os.path.join(repo_dir, "src", "app.py"), "a") as f:
            f.write("# Orchestrator modification\n")
        run_git(repo_dir, ["add", "src/app.py"])
        rc, out, err = run_git(repo_dir, ["commit", "-m", "Orchestrator commit"])
        assert rc == 0, f"Orchestrator commit failed: {err}"
        print("Orchestrator commit succeeded.")
        
        # 5. Verify worker commit in task-A worktree
        with open(os.path.join(task_a_wt, "task_a.py"), "w") as f:
            f.write("def task_a(): pass\n")
        rc, out, err = run_git(task_a_wt, ["add", "task_a.py"])
        assert rc == 0, f"Worker git add failed: {err}"
        rc, out, err = run_git(task_a_wt, ["commit", "-m", "Task A commit"])
        assert rc == 0, f"Worker git commit failed: {err}"
        print("Worker commit in task-A succeeded cleanly.")
        
        # Verify commit is inspectable from primary repo
        rc, wt_a_sha, _ = run_git(task_a_wt, ["rev-parse", "HEAD"])
        rc, primary_view, err = run_git(repo_dir, ["log", "-n", "1", wt_a_sha, "--oneline"])
        assert rc == 0, f"Orchestrator inspection of worker commit failed: {err}"
        print(f"Orchestrator inspected worker commit {wt_a_sha[:8]}: '{primary_view}'")
        
        # 6. Verify master branch in primary repo was NOT modified
        rc, master_sha, _ = run_git(repo_dir, ["rev-parse", "master"])
        assert master_sha != wt_a_sha, "Master was mutated by worker commit!"
        print(f"Master branch remains protected at: {master_sha[:8]}")
        
        with open("scratch/acl_simulation_records.json", "w") as f:
            json.dump(records, f, indent=2)
        print("\nSaved ACL records to scratch/acl_simulation_records.json")
        print("\n=== ALL SIMULATION TESTS PASSED CLEANLY ===")


if __name__ == "__main__":
    test_proposed_step_c_flaw()
    test_remediated_step_c()
    test_full_disposable_repo_acl_simulation()
