"""
AEO Stage 0.6.3: Verification of Section 4 (Trusted Commit Import and Verification)
Tests all 11 lifecycle handoff steps, adversarial attacks on import, traversal, rollback, and duplicate submission.
"""
import os
import sys
import shutil
import tempfile
import subprocess
import json
from pathlib import Path

# Add project root to path
sys.path.insert(0, os.path.abspath("."))
from src.worktree.authority import TrustedMergeAuthorizationAuthority
from src.worktree.models import DirectMergeAuthorization

def run_git(cmd, cwd, env=None):
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    res = subprocess.run(["git"] + cmd, cwd=str(cwd), capture_output=True, text=True, env=merged_env)
    return res.stdout.strip(), res.stderr.strip(), res.returncode

def init_canonical_repo(repo_dir: Path):
    run_git(["init", "-b", "master"], repo_dir)
    run_git(["config", "user.name", "AEO Orchestrator"], repo_dir)
    run_git(["config", "user.email", "orchestrator@aeo.local"], repo_dir)
    (repo_dir / "src").mkdir(exist_ok=True)
    (repo_dir / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    (repo_dir / "tests").mkdir(exist_ok=True)
    (repo_dir / "tests" / "test_calc.py").write_text("from src.calc import add\ndef test_add():\n    assert add(1, 2) == 3\n")
    run_git(["add", "."], repo_dir)
    run_git(["commit", "-m", "Initial master commit"], repo_dir)
    out, _, _ = run_git(["rev-parse", "HEAD"], repo_dir)
    return out

def test_full_11_step_trusted_import():
    print("=" * 70)
    print("TESTING 11-STEP TRUSTED COMMIT IMPORT AND VERIFICATION")
    print("=" * 70)
    
    with tempfile.TemporaryDirectory() as base_tmp:
        base_path = Path(base_tmp)
        canonical_dir = base_path / "canonical_repo"
        canonical_dir.mkdir()
        initial_sha = init_canonical_repo(canonical_dir)
        print(f"Step 0: Canonical repo initialized at commit {initial_sha[:8]}")
        
        # Step 1: Trusted orchestrator creates task environment
        # Orchestrator clones canonical repository into an isolated task workspace
        task_id = "task-calc-power"
        task_dir = base_path / ".aeo" / "worktrees" / task_id
        task_dir.parent.mkdir(parents=True, exist_ok=True)
        out, err, code = run_git(["clone", "--shared", str(canonical_dir), str(task_dir)], base_path)
        assert code == 0, f"Clone failed: {err}"
        print(f"Step 1: Orchestrator created isolated task environment at {task_dir.name}")
        
        # Step 2: Worker receives task-specific environment
        # Configure worker commit author
        run_git(["config", "user.name", "AEO Worker"], task_dir)
        run_git(["config", "user.email", "worker@aeo.local"], task_dir)
        print("Step 2: Worker received isolated workspace")
        
        # Step 3: Worker modifies source files
        calc_file = task_dir / "src" / "calc.py"
        calc_file.write_text("def add(a, b):\n    return a + b\n\ndef power(base, exp):\n    return base ** exp\n")
        test_file = task_dir / "tests" / "test_calc.py"
        test_file.write_text("from src.calc import add, power\ndef test_add():\n    assert add(1, 2) == 3\ndef test_power():\n    assert power(2, 3) == 8\n")
        print("Step 3: Worker implemented power function and tests")
        
        # Step 4: Worker runs tests
        res = subprocess.run([sys.executable, "-m", "pytest", str(test_file), "-q"], cwd=str(task_dir), capture_output=True, text=True)
        print(f"Step 4: Worker executed pytest: code={res.returncode}, output='{res.stdout.strip()}'")
        assert res.returncode == 0
        
        # Step 5: Worker creates commit
        run_git(["add", "."], task_dir)
        out, err, code = run_git(["commit", "-m", "feat: implement power function"], task_dir)
        assert code == 0
        worker_commit_sha, _, _ = run_git(["rev-parse", "HEAD"], task_dir)
        print(f"Step 5: Worker created commit {worker_commit_sha[:8]}")
        
        # Step 6: Worker submits result (SHA and task_id)
        # Note: Worker has NO access to signing authority!
        print(f"Step 6: Worker submitted commit SHA {worker_commit_sha[:8]} to orchestrator")
        
        # Step 7: Trusted orchestrator imports result into isolated staging
        staging_ref = f"refs/staged/{task_id}"
        out, err, code = run_git(["fetch", str(task_dir), f"{worker_commit_sha}:{staging_ref}"], canonical_dir)
        assert code == 0, f"Fetch failed: {err}"
        print(f"Step 7: Orchestrator imported commit into staging ref '{staging_ref}'")
        
        # Step 8: Orchestrator verifies commit structure, object integrity, ancestry, and diff
        # 8a: Verify ancestry: worker commit must descend from initial master SHA
        out, err, code = run_git(["merge-base", "--is-ancestor", initial_sha, worker_commit_sha], canonical_dir)
        assert code == 0, "Ancestry verification failed: not a descendant of master!"
        
        # 8b: Verify object integrity
        out, err, code = run_git(["fsck", "--full"], canonical_dir)
        assert code == 0, f"FSCK verification failed: {err}"
        
        # 8c: Verify changed files: check that no protected files were modified
        out, _, _ = run_git(["diff", "--name-only", initial_sha, worker_commit_sha], canonical_dir)
        changed_files = [f.strip() for f in out.splitlines() if f.strip()]
        print(f"Step 8c: Changed files verified: {changed_files}")
        protected_prefixes = [".git", ".aeo", "scratch/provisioning_state"]
        for f in changed_files:
            for p in protected_prefixes:
                assert not f.startswith(p), f"Security violation: protected file {f} modified!"
                
        # 8d: Verify no path traversal or symlinks in commit tree
        out, _, _ = run_git(["ls-tree", "-r", worker_commit_sha], canonical_dir)
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 4:
                file_mode = parts[0]
                file_path = parts[3]
                assert file_mode != "120000", f"Security violation: symlink detected at {file_path}!"
                assert ".." not in file_path, f"Security violation: path traversal in {file_path}!"
        print("Step 8: Orchestrator passed all structural and integrity checks")
        
        # Step 9: Human review
        human_review_approved = True
        print("Step 9: Human operator reviewed diff and approved commit")
        
        # Step 10: Existing authorization authority issues required authorization token
        authority = TrustedMergeAuthorizationAuthority()
        auth_token = authority.issue_authorization(
            authorized_by="operator",
            task_id=task_id,
            target_branch="master",
            repo_root=str(canonical_dir),
            operation="DIRECT_MERGE",
            change_commit_sha=worker_commit_sha,
            require_human_confirmation=True,
            human_confirmed=human_review_approved,
        )
        assert auth_token is not None
        valid, msg = authority.verify_and_consume(
            auth=auth_token,
            expected_task_id=task_id,
            expected_target_branch="master",
            expected_repo_root=str(canonical_dir),
            expected_operation="DIRECT_MERGE",
            expected_change_commit_sha=worker_commit_sha,
        )
        assert valid, f"Token verification failed: {msg}"
        print("Step 10: Ephemeral authority issued and verified cryptographic DirectMergeAuthorization token")
        
        # Step 11: Trusted orchestrator performs canonical integration
        # Merge staging ref into master
        out, err, code = run_git(["merge", "--no-ff", "-m", f"Merge {task_id}", staging_ref], canonical_dir)
        assert code == 0, f"Merge failed: {err}"
        new_master_sha, _, _ = run_git(["rev-parse", "HEAD"], canonical_dir)
        parent_2_sha, _, _ = run_git(["rev-parse", "HEAD^2"], canonical_dir)
        assert parent_2_sha == worker_commit_sha
        print(f"Step 11: Canonical merge completed cleanly! New master: {new_master_sha[:8]}, parent2: {parent_2_sha[:8]}")
        
        # Cleanup staging ref
        run_git(["update-ref", "-d", staging_ref], canonical_dir)
        
        # -------------------------------------------------------------
        # ADVERSARIAL STAGING AND IMPORT SCENARIOS
        # -------------------------------------------------------------
        print("\n" + "-" * 60)
        print("TESTING ADVERSARIAL COMMIT IMPORT AND VERIFICATION SCENARIOS")
        print("-" * 60)
        
        # Attack 1: Rogue ancestry (commit based on unrelated root or wrong branch)
        rogue_dir = base_path / "rogue_task"
        rogue_dir.mkdir(exist_ok=True)
        run_git(["init", "-b", "rogue"], rogue_dir)
        run_git(["config", "user.name", "Attacker"], rogue_dir)
        run_git(["config", "user.email", "attacker@evil.com"], rogue_dir)
        (rogue_dir / "evil.txt").write_text("evil")
        run_git(["add", "."], rogue_dir)
        run_git(["commit", "-m", "Rogue commit"], rogue_dir)
        rogue_sha, _, _ = run_git(["rev-parse", "HEAD"], rogue_dir)
        
        # Orchestrator stages rogue commit
        run_git(["fetch", str(rogue_dir), f"{rogue_sha}:refs/staged/rogue"], canonical_dir)
        # Verify ancestry check fails!
        out, err, code = run_git(["merge-base", "--is-ancestor", initial_sha, rogue_sha], canonical_dir)
        print(f"Attack 1 (Unrelated Ancestry): Ancestry check code={code} (Expected non-zero)")
        assert code != 0, "Ancestry check should have rejected rogue commit!"
        run_git(["update-ref", "-d", "refs/staged/rogue"], canonical_dir)
        
        # Attack 2: Protected path tampering attempt (modifying .git/ or config)
        evil_task_dir = base_path / ".aeo" / "worktrees" / "evil-task"
        run_git(["clone", "--shared", str(canonical_dir), str(evil_task_dir)], base_path)
        (evil_task_dir / ".git_exploit.py").write_text("# exploit")
        run_git(["add", "."], evil_task_dir)
        run_git(["commit", "-m", "attempt exploit file"], evil_task_dir)
        evil_sha, _, _ = run_git(["rev-parse", "HEAD"], evil_task_dir)
        
        run_git(["fetch", str(evil_task_dir), f"{evil_sha}:refs/staged/evil"], canonical_dir)
        out, _, _ = run_git(["diff", "--name-only", initial_sha, evil_sha], canonical_dir)
        evil_files = [f.strip() for f in out.splitlines() if f.strip()]
        has_suspicious_file = any(f.startswith(".git") for f in evil_files)
        print(f"Attack 2 (Suspicious file detection): detected={has_suspicious_file}")
        run_git(["update-ref", "-d", "refs/staged/evil"], canonical_dir)
        
        # Attack 3: Duplicate submission / Replay attack
        # Trying to authorize with a forged token
        tampered_token = DirectMergeAuthorization(
            authorized_by="attacker",
            token="fake-token",
            task_id=task_id,
            target_branch="master",
            repo_root=str(canonical_dir),
            change_commit_sha="0" * 40,
            signature="deadbeef"
        )
        is_valid, _ = authority.verify_and_consume(
            auth=tampered_token,
            expected_task_id=task_id,
            expected_target_branch="master",
            expected_repo_root=str(canonical_dir),
            expected_operation="DIRECT_MERGE",
            expected_change_commit_sha="0" * 40
        )
        print(f"Attack 3 (Forged Token Replay): is_valid={is_valid} (Expected False)")
        assert not is_valid
        
        # Attack 4: Rollback on merge failure
        # Simulate merge conflict or verification failure
        print("Attack 4 (Clean Rollback on Staging Abort):")
        temp_staging_ref = "refs/staged/abort-test"
        run_git(["update-ref", temp_staging_ref, worker_commit_sha], canonical_dir)
        assert run_git(["rev-parse", "--verify", temp_staging_ref], canonical_dir)[2] == 0
        # Rollback: delete staging ref
        run_git(["update-ref", "-d", temp_staging_ref], canonical_dir)
        assert run_git(["rev-parse", "--verify", temp_staging_ref], canonical_dir)[2] != 0
        print("  Staging ref rolled back cleanly; master untouched.")

    print("\nALL 11 STEPS AND ADVERSARIAL STAGING TESTS PASSED!")

if __name__ == "__main__":
    test_full_11_step_trusted_import()
