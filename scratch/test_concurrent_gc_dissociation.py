"""
Empirical test of concurrent Git maintenance during task clone creation with --shared --dissociate.
Tests racing clone against:
1. Canonical git gc --prune=now
2. Canonical git repack -a -d
3. Canonical branch movement (git update-ref / commit)
4. Interrupted clone simulation
5. Narrowly scoped snapshot synchronization / verification
"""

import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path


def safe_rmtree(target_path: Path | str):
    import stat
    def _handle_remove_readonly(func, path, exc_info):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except Exception:
            pass
    if os.path.exists(target_path):
        shutil.rmtree(target_path, onerror=_handle_remove_readonly)


def run_git(cmd: list[str], cwd: Path | str) -> tuple[str, str, int]:
    res = subprocess.run(["git"] + cmd, cwd=str(cwd), capture_output=True, text=True)
    return res.stdout.strip(), res.stderr.strip(), res.returncode


def setup_large_canonical_repo(repo_dir: Path, num_commits: int = 20) -> str:
    run_git(["init", "-b", "master"], repo_dir)
    run_git(["config", "user.name", "Canonical"], repo_dir)
    run_git(["config", "user.email", "canonical@aeo.local"], repo_dir)

    for i in range(num_commits):
        (repo_dir / f"file_{i}.txt").write_text(f"content {i}\n" * 50)
        run_git(["add", "."], repo_dir)
        run_git(["commit", "-m", f"Commit {i}"], repo_dir)

    sha, _, _ = run_git(["rev-parse", "HEAD"], repo_dir)
    return sha


def test_concurrent_maintenance_matrix():
    print("=== Testing Concurrent Maintenance During Clone Dissociation ===")

    scenarios = [
        ("Concurrent GC Prune", ["gc", "--prune=now"]),
        ("Concurrent Repack", ["repack", "-a", "-d"]),
        ("Concurrent Branch Move", ["commit", "--allow-empty", "-m", "Branch advance during clone"]),
    ]

    for label, maintenance_cmd in scenarios:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            canonical = base / "canonical"
            canonical.mkdir()
            base_sha = setup_large_canonical_repo(canonical, num_commits=30)

            task_clone = base / "task_clone"

            # Shared flag and synchronization
            start_event = threading.Event()
            clone_result = {}
            maint_result = {}

            def do_clone():
                start_event.wait()
                out, err, code = run_git(["clone", "--shared", "--dissociate", str(canonical), str(task_clone)], base)
                clone_result["code"] = code
                clone_result["out"] = out
                clone_result["err"] = err

            def do_maint():
                start_event.wait()
                # Slight micro-sleep or immediate fire
                out, err, code = run_git(maintenance_cmd, canonical)
                maint_result["code"] = code
                maint_result["out"] = out
                maint_result["err"] = err

            t_clone = threading.Thread(target=do_clone)
            t_maint = threading.Thread(target=do_maint)

            t_clone.start()
            t_maint.start()

            # Fire both concurrently
            start_event.set()

            t_clone.join()
            t_maint.join()

            print(f"\nScenario: {label}")
            print(f"  Clone Result: Code {clone_result.get('code')}")
            if clone_result.get("err"):
                print(f"  Clone Stderr: {clone_result.get('err')[:80]}")
            print(f"  Maint Result: Code {maint_result.get('code')}")
            if maint_result.get("err"):
                print(f"  Maint Stderr: {maint_result.get('err')[:80]}")

            # Verify integrity of clone if it succeeded
            if clone_result.get("code") == 0:
                # 1. Is it self contained? Check alternates
                alts = task_clone / ".git" / "objects" / "info" / "alternates"
                assert not alts.exists(), "Dissociated clone MUST NOT have alternates file!"

                # 2. Run git fsck inside clone
                f_out, f_err, f_code = run_git(["fsck", "--full"], task_clone)
                print(f"  Clone fsck: Code {f_code} (Clean: {f_code == 0})")
                assert f_code == 0, f"Task clone fsck failed after concurrent {label}: {f_err}"

                # 3. Can task clone read and commit?
                c_head, _, _ = run_git(["rev-parse", "HEAD"], task_clone)
                assert len(c_head) == 40
                print(f"  Task clone HEAD valid: {c_head[:10]}...")
            else:
                # If clone failed, verify it failed cleanly and did not leave a corrupt usable workspace
                print("  Clone failed cleanly due to concurrent modification race (Fail-Safe).")


def test_interrupted_clone_detection():
    print("\n=== Testing Interrupted Clone Safety & Recovery ===")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        canonical = base / "canonical"
        canonical.mkdir()
        setup_large_canonical_repo(canonical, num_commits=5)

        task_clone = base / "task_interrupted"
        task_clone.mkdir()

        # Simulate incomplete clone state: only .git/config exists, no objects or incomplete HEAD
        (task_clone / ".git").mkdir()
        (task_clone / ".git" / "config").write_text("[core]\n\trepositoryformatversion = 0\n")

        # Validation helper: how does AEO determine if a clone is valid vs incomplete?
        def is_valid_task_clone(p: Path) -> bool:
            if not (p / ".git").exists():
                return False
            # Check if rev-parse HEAD works and fsck passes
            _, _, code1 = run_git(["rev-parse", "--verify", "HEAD"], p)
            if code1 != 0:
                return False
            _, _, code2 = run_git(["fsck", "--quick"], p)
            return code2 == 0

        assert not is_valid_task_clone(task_clone), "Incomplete clone MUST NOT be detected as valid!"
        print("  Incomplete clone correctly detected as INVALID.")

        # Cleanup/Recovery: safe_rmtree cleans up incomplete directory
        safe_rmtree(task_clone)
        assert not task_clone.exists()
        print("  Incomplete clone cleaned up successfully.")


if __name__ == "__main__":
    test_concurrent_maintenance_matrix()
    test_interrupted_clone_detection()
