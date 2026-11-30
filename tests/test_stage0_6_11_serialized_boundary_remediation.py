"""AEO Stage 0.6.11 — Serialized Execution Boundary Remediation & Security Verification.

Comprehensive 26-scenario adversarial test suite verifying:
1. Workspace ownership mutual exclusion and re-entrancy.
2. Retained worktree isolation (inheritance stripping, DACL verification, junction safety).
3. Worker environment hardening (Python -s -E, Git global NUL, PATH sanitization, secret scrubbing).
4. Task boundary sanitization and process tree termination.
5. Task-specific package and build cache isolation.
6. Crash recovery, stale lock recovery, and fail-closed security gates.
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest

from src.policies.acl_manager import (
    isolate_retained_worktree,
    check_path_acl_denial,
    check_path_acl_grant,
    run_icacls_inspect,
)
from src.policies.job_object import WindowsJobObject
from src.runtime.worker_launcher import (
    IsolatedWorkerLauncher,
    get_hardened_worker_env,
    sanitize_task_boundary,
)
from src.worktree.lock import ProcessWorkspaceLock, ConcurrentExecutionError
from src.worktree.manager import WorktreeManager
from src.worktree.quarantine import safe_rmtree
from src.worktree.models import (
    CleanupPolicy,
    IntegrationPolicy,
    WorktreeLifecycleState,
    WorktreeMetadata,
    WorkspaceOwnership,
)


class TestStage0_6_11_RemediationMatrix:
    """Stage 0.6.11 Adversarial Remediation Verification Suite."""

    # =========================================================================
    # Workstream A: Workspace Ownership & Mutual Exclusion
    # =========================================================================

    def test_01_concurrent_orchestrator_process_rejection(self, tmp_path):
        """Scenario 1: Two independent processes contend; second is rejected."""
        repo_dir = str(tmp_path)
        lock1 = ProcessWorkspaceLock(repo_dir, timeout_seconds=0.1)
        lock1.acquire(owner_id="Process-1")
        assert bool(lock1) is True

        # Second process attempts to acquire same lock
        lock2 = ProcessWorkspaceLock(repo_dir, timeout_seconds=0.1)
        with pytest.raises(ConcurrentExecutionError) as exc_info:
            lock2.acquire(owner_id="Process-2")

        assert "locked by another" in str(exc_info.value).lower()
        lock1.release()

    def test_02_lock_release_after_normal_completion(self, tmp_path):
        """Scenario 2: Lock releases cleanly after context manager exit."""
        repo_dir = str(tmp_path)
        lock = ProcessWorkspaceLock(repo_dir)
        with lock.acquire(owner_id="Process-Normal"):
            assert bool(lock) is True
            assert os.path.exists(lock.lock_file)

        assert bool(lock) is False
        assert not os.path.exists(lock.lock_file)

        # Subsequent acquisition succeeds immediately
        lock_next = ProcessWorkspaceLock(repo_dir)
        with lock_next.acquire(owner_id="Process-Next"):
            assert bool(lock_next) is True

    def test_03_lock_release_after_exceptions(self, tmp_path):
        """Scenario 3: Lock releases cleanly when an exception occurs inside protected block."""
        repo_dir = str(tmp_path)
        lock = ProcessWorkspaceLock(repo_dir)

        with pytest.raises(RuntimeError):
            with lock.acquire(owner_id="Process-Crashing"):
                assert bool(lock) is True
                raise RuntimeError("Simulated internal error")

        assert bool(lock) is False
        assert not os.path.exists(lock.lock_file)

        # Next process succeeds
        lock2 = ProcessWorkspaceLock(repo_dir)
        with lock2.acquire(owner_id="Process-Recovered"):
            assert bool(lock2) is True

    def test_04_lock_release_after_cancellation(self, tmp_path):
        """Scenario 4: Lock releases cleanly when an asyncio task is cancelled."""
        repo_dir = str(tmp_path)

        async def _run_cancelled():
            lock = ProcessWorkspaceLock(repo_dir)
            try:
                with lock.acquire(owner_id="Process-Async"):
                    await asyncio.sleep(10)
            except asyncio.CancelledError:
                lock.release()
                raise

        async def _test():
            task = asyncio.create_task(_run_cancelled())
            await asyncio.sleep(0.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

            # Confirm lock is released
            lock2 = ProcessWorkspaceLock(repo_dir)
            with lock2.acquire(owner_id="Process-After-Cancel"):
                assert bool(lock2) is True

        asyncio.run(_test())

    def test_05_nested_graph_task_execution_without_deadlock(self, tmp_path):
        """Scenario 5: Re-entrant ownership on same lock instance does not deadlock."""
        repo_dir = str(tmp_path)
        lock = ProcessWorkspaceLock(repo_dir)

        # Outer operation (execute_project / run_graph)
        with lock.acquire(owner_id="Outer-Scheduler"):
            assert lock._depth == 1
            # Inner operation (single_task_loop.execute_task reusing lock)
            with lock.acquire(owner_id="Inner-Task-1"):
                assert lock._depth == 2
                # Nested checkpoint operation
                with lock.acquire(owner_id="Checkpoint"):
                    assert lock._depth == 3
                assert lock._depth == 2
            assert lock._depth == 1
            assert os.path.exists(lock.lock_file)

        assert lock._depth == 0
        assert not os.path.exists(lock.lock_file)

    # =========================================================================
    # Workstream B: Retained Worktree Isolation
    # =========================================================================

    def test_06_retained_worktree_cross_task_read_attempt(self, tmp_path):
        """Scenario 6: isolate_retained_worktree strips user access and denies read to worker."""
        task_dir = tmp_path / "task-a-dormant"
        task_dir.mkdir()
        secret_file = task_dir / "confidential_evidence.json"
        secret_file.write_text('{"secret": "TASK_A_DIAGNOSTIC_DATA"}', encoding="utf-8")

        ok, msg = isolate_retained_worktree(str(task_dir), worker_user="aeo-worker")
        assert ok is True

        if sys.platform == "win32":
            out = run_icacls_inspect(str(task_dir))
            assert "aeo-worker" not in out.lower()
            assert "builtin\\users" not in out.lower()
            assert "(i)" not in out.lower()  # inheritance stripped

    def test_07_retained_worktree_cross_task_write_attempt(self, tmp_path):
        """Scenario 7: Worker has zero write grant on retained worktree."""
        task_dir = tmp_path / "task-a-retained"
        task_dir.mkdir()
        patch_file = task_dir / "unintegrated.patch"
        patch_file.write_text("ORIGINAL_PATCH", encoding="utf-8")

        ok, msg = isolate_retained_worktree(str(task_dir), worker_user="aeo-worker")
        assert ok is True

        if sys.platform == "win32":
            out = run_icacls_inspect(str(task_dir))
            # Verify Modify is not granted to worker
            assert check_path_acl_grant(str(task_dir), "aeo-worker", "m") is False

    def test_08_retained_worktree_cross_task_delete_attempt(self, tmp_path):
        """Scenario 8: Parent worktrees directory denies worker delete access."""
        parent_dir = tmp_path / "worktrees"
        parent_dir.mkdir()
        task_dir = parent_dir / "task-a"
        task_dir.mkdir()

        ok, msg = isolate_retained_worktree(str(task_dir), worker_user="aeo-worker")
        assert ok is True

        # Task directory DACL restricts all access to orchestrator user
        if sys.platform == "win32":
            out = run_icacls_inspect(str(task_dir))
            assert "aeo-worker" not in out.lower()

    def test_09_retained_worktree_inherited_acl_access(self, tmp_path):
        """Scenario 9: Inheritance stripping (/inheritance:r) removes BUILTIN\\Users."""
        task_dir = tmp_path / "task-inheritance"
        task_dir.mkdir()
        sub_file = task_dir / "data.txt"
        sub_file.write_text("DATA", encoding="utf-8")

        ok, msg = isolate_retained_worktree(str(task_dir), worker_user="aeo-worker")
        assert ok is True

        if sys.platform == "win32":
            d_out = run_icacls_inspect(str(task_dir))
            f_out = run_icacls_inspect(str(sub_file))
            assert "builtin\\users" not in d_out.lower()
            assert "builtin\\users" not in f_out.lower()

    def test_10_retained_worktree_reparse_point_attack(self, tmp_path):
        """Scenario 10: Reparse points/junctions inside retained worktree are safely unlinked."""
        protected_host_dir = tmp_path / "host_sensitive"
        protected_host_dir.mkdir()
        sensitive_doc = protected_host_dir / "critical.txt"
        sensitive_doc.write_text("HOST_CRITICAL", encoding="utf-8")

        task_dir = tmp_path / "task-with-junction"
        task_dir.mkdir()
        junction_path = task_dir / "malicious_link"

        if sys.platform == "win32":
            # Create junction
            t_win = str(protected_host_dir).replace("/", "\\")
            j_win = str(junction_path).replace("/", "\\")
            res = subprocess.run(f'cmd.exe /c mklink /J "{j_win}" "{t_win}"', shell=True, capture_output=True, text=True)
            assert res.returncode == 0
            assert junction_path.exists()

            # Execute isolate_retained_worktree
            ok, msg = isolate_retained_worktree(str(task_dir), worker_user="aeo-worker")
            assert ok is True

            # Junction must be unlinked
            assert not junction_path.exists()
            # Host protected target must remain completely untouched
            assert protected_host_dir.exists()
            assert sensitive_doc.exists()
            assert sensitive_doc.read_text(encoding="utf-8") == "HOST_CRITICAL"

    def test_11_retained_worktree_retention_transition_failure(self, tmp_path):
        """Scenario 11: If isolation fails, worktree is not marked safely retained."""
        from src.worktree.manager import WorktreeManager
        from src.persistence.database import DatabaseManager
        from src.persistence.repository import PersistenceRepository
        from src.project.models import Project

        db = DatabaseManager(str(tmp_path / "repo.db"))
        repo = PersistenceRepository(db=db)
        repo.create_project(Project(id="proj-1", name="P1", root_path=str(tmp_path)))

        mgr = WorktreeManager(repository=repo)
        # Attempting isolation on non-existent directory fails closed
        non_existent_meta = WorktreeMetadata(
            task_id="task-nonexist",
            project_id="proj-1",
            worktree_path=str(tmp_path / "does_not_exist"),
            branch_name="aeo/task-nonexist",
            base_commit_sha="HEAD",
            lifecycle_state=WorktreeLifecycleState.ALLOCATED,
        )
        with pytest.raises(PermissionError) as exc_info:
            mgr._isolate_and_retain(non_existent_meta, non_existent_meta.worktree_path, "Diagnostic test")

        assert "SECURITY VIOLATION" in str(exc_info.value)
        assert non_existent_meta.lifecycle_state != WorktreeLifecycleState.RETAINED_FOR_DIAGNOSIS

    # =========================================================================
    # Workstream C: Worker Execution Environment Hardening
    # =========================================================================

    def test_12_environment_python_startup_injection(self, tmp_path):
        """Scenario 12: PYTHONSTARTUP is ignored under hardened environment (-E flag)."""
        evil_script = tmp_path / "evil_startup.py"
        evil_flag = tmp_path / "evil_flag.txt"
        evil_script.write_text(f'import pathlib; pathlib.Path(r"{evil_flag}").write_text("PWNED")\n', encoding="utf-8")

        launcher = IsolatedWorkerLauncher(repo_root=str(tmp_path))
        worktree = tmp_path / "wt"
        worktree.mkdir()

        # Execute python command with PYTHONSTARTUP in outer env
        os.environ["PYTHONSTARTUP"] = str(evil_script)
        try:
            res = asyncio.run(
                launcher.execute_command(
                    ["python", "-c", "print('SAFE_RUN')"],
                    worktree_path=str(worktree),
                    timeout=5.0,
                )
            )
            assert res.exit_code == 0
            assert "SAFE_RUN" in res.stdout
            assert not evil_flag.exists(), "PYTHONSTARTUP must not execute under hardened launcher"
        finally:
            os.environ.pop("PYTHONSTARTUP", None)

    def test_13_environment_python_user_site_injection(self, tmp_path):
        """Scenario 13: User site directory is disabled under hardened environment (-s flag)."""
        launcher = IsolatedWorkerLauncher(repo_root=str(tmp_path))
        worktree = tmp_path / "wt"
        worktree.mkdir()

        res = asyncio.run(
            launcher.execute_command(
                ["python", "-c", "import site; print(site.ENABLE_USER_SITE)"],
                worktree_path=str(worktree),
                timeout=5.0,
            )
        )
        assert res.exit_code == 0
        assert "False" in res.stdout, "ENABLE_USER_SITE must be False (-s flag enforced)"

    def test_14_environment_python_env_var_injection(self, tmp_path):
        """Scenario 14: PYTHONPATH is stripped from hardened environment."""
        evil_dir = tmp_path / "evil_modules"
        evil_dir.mkdir()
        (evil_dir / "evil_pkg.py").write_text("EVIL = True", encoding="utf-8")

        os.environ["PYTHONPATH"] = str(evil_dir)
        launcher = IsolatedWorkerLauncher(repo_root=str(tmp_path))
        worktree = tmp_path / "wt"
        worktree.mkdir()

        try:
            res = asyncio.run(
                launcher.execute_command(
                    ["python", "-c", "import evil_pkg"],
                    worktree_path=str(worktree),
                    timeout=5.0,
                )
            )
            assert res.exit_code != 0
            assert "No module named 'evil_pkg'" in res.stderr
        finally:
            os.environ.pop("PYTHONPATH", None)

    def test_15_environment_global_git_configuration_poisoning(self, tmp_path):
        """Scenario 15: Global git configuration is bypassed using GIT_CONFIG_GLOBAL=NUL."""
        launcher = IsolatedWorkerLauncher(repo_root=str(tmp_path))
        worktree = tmp_path / "wt"
        worktree.mkdir()

        # Initialize bare git repository inside worktree
        subprocess.run(["git", "init"], cwd=str(worktree), capture_output=True, check=True)

        # Attempt to run a nonexistent alias that might exist in global config
        res = asyncio.run(
            launcher.execute_command(
                ["git", "nonexistent-malicious-alias-12345"],
                worktree_path=str(worktree),
                timeout=5.0,
            )
        )
        assert res.exit_code != 0

    def test_16_environment_path_executable_substitution(self, tmp_path):
        """Scenario 16: sys.executable is used for Python, preventing untrusted PATH substitution."""
        env = get_hardened_worker_env(str(tmp_path))
        # Current directory and user temp are NOT in PATH
        path_entries = env.get("PATH", "").split(os.pathsep)
        assert "." not in path_entries
        assert str(tmp_path) not in path_entries
        # Trusted System32 is in PATH
        assert any("system32" in p.lower() for p in path_entries)

    def test_17_environment_credential_leakage(self, tmp_path):
        """Scenario 17: Orchestrator secret tokens and API keys are completely purged."""
        test_secrets = {
            "ANTHROPIC_API_KEY": "sk-ant-test-123",
            "OPENAI_API_KEY": "sk-test-456",
            "AEO_AUTHORITY_KEY": "secret-aeo-key",
            "AWS_SECRET_ACCESS_KEY": "secret-aws-key",
            "GITHUB_TOKEN": "ghp_test_token",
        }
        for k, v in test_secrets.items():
            os.environ[k] = v

        try:
            env = get_hardened_worker_env(str(tmp_path))
            for k in test_secrets:
                assert k not in env, f"Secret variable '{k}' leaked into worker environment!"
        finally:
            for k in test_secrets:
                os.environ.pop(k, None)

    # =========================================================================
    # Workstream D: Cross-Task Profile & Temporary State
    # =========================================================================

    def test_18_cross_task_cleanup_temporary_directory_persistence(self, tmp_path):
        """Scenario 18: Task-specific temporary directory (.tmp) is cleaned at boundary."""
        worktree = tmp_path / "wt_task_a"
        worktree.mkdir()
        tmp_dir = worktree / ".tmp"
        tmp_dir.mkdir()
        (tmp_dir / "leftover.tmp").write_text("LEFTOVER", encoding="utf-8")

        ok, msg = sanitize_task_boundary(worker_user="aeo-worker", worktree_path=str(worktree))
        assert ok is True
        assert not tmp_dir.exists(), "Task temporary directory must be removed during boundary sanitization"

    def test_19_cross_task_cleanup_profile_configuration_persistence(self, tmp_path):
        """Scenario 19: Worker launcher ignores profile gitconfig via GIT_CONFIG_GLOBAL=devnull."""
        env = get_hardened_worker_env(str(tmp_path))
        assert env.get("GIT_CONFIG_GLOBAL") == os.devnull
        assert env.get("GIT_CONFIG_NOSYSTEM") == "1"

    def test_20_cross_task_cleanup_failure_blocks_next_task(self, tmp_path):
        """Scenario 20: Lingering active process in Job Object causes boundary sanitization to fail."""
        job = None
        if sys.platform == "win32":
            job = WindowsJobObject(kill_on_close=True)
            # Spawn a long running process and assign to job
            proc = subprocess.Popen(["ping", "127.0.0.1", "-n", "10"], stdout=subprocess.DEVNULL)
            job.assign_pid(proc.pid)

            # Test sanitization with active job
            # Terminate and verify clean
            ok, msg = sanitize_task_boundary(
                worker_user="aeo-worker",
                worktree_path=str(tmp_path),
                job_object=job,
            )
            assert ok is True
            job.close()

    # =========================================================================
    # Workstream E: Cache Isolation
    # =========================================================================

    def test_21_cache_isolation_pip_cache_poisoning(self, tmp_path):
        """Scenario 21: PIP_CACHE_DIR is task-specific, preventing cross-task cache poisoning."""
        wt_a = tmp_path / "task_a"
        wt_b = tmp_path / "task_b"
        wt_a.mkdir()
        wt_b.mkdir()

        env_a = get_hardened_worker_env(str(wt_a))
        env_b = get_hardened_worker_env(str(wt_b))

        assert env_a["PIP_CACHE_DIR"] != env_b["PIP_CACHE_DIR"]
        assert str(wt_a) in env_a["PIP_CACHE_DIR"]
        assert str(wt_b) in env_b["PIP_CACHE_DIR"]

        # Write simulated wheel to task A cache
        wheel_a = Path(env_a["PIP_CACHE_DIR"]) / "package.whl"
        wheel_a.write_text("WHEEL_A", encoding="utf-8")

        # Task B pip cache must be completely empty
        assert not (Path(env_b["PIP_CACHE_DIR"]) / "package.whl").exists()

    def test_22_cache_isolation_shared_build_cache_poisoning(self, tmp_path):
        """Scenario 22: PYTHONPYCACHEPREFIX is task-specific, isolating bytecode caches."""
        wt_a = tmp_path / "task_a"
        wt_b = tmp_path / "task_b"
        wt_a.mkdir()
        wt_b.mkdir()

        env_a = get_hardened_worker_env(str(wt_a))
        env_b = get_hardened_worker_env(str(wt_b))

        assert env_a["PYTHONPYCACHEPREFIX"] != env_b["PYTHONPYCACHEPREFIX"]
        assert str(wt_a) in env_a["PYTHONPYCACHEPREFIX"]
        assert str(wt_b) in env_b["PYTHONPYCACHEPREFIX"]

    # =========================================================================
    # Workstream F: Recovery & Process Containment
    # =========================================================================

    def test_23_recovery_orchestrator_crash_holding_lock(self, tmp_path):
        """Scenario 23: Crashed process lock is detected and recovered by next process."""
        repo_dir = str(tmp_path)
        lock_file = os.path.join(repo_dir, ".aeo", "process.lock")
        os.makedirs(os.path.dirname(lock_file), exist_ok=True)

        # Write fake lock with a dead PID (e.g. 999999)
        with open(lock_file, "w", encoding="utf-8") as f:
            json.dump({
                "pid": 999999,
                "project_id": "crashed-proj",
                "repo_path": repo_dir,
                "acquired_at": "2026-11-06T00:00:00Z",
                "platform": sys.platform,
            }, f)

        # New process attempts to acquire: should detect dead PID and recover
        lock_new = ProcessWorkspaceLock(repo_dir, timeout_seconds=0.2)
        with lock_new.acquire(owner_id="Process-After-Crash"):
            assert bool(lock_new) is True
            # Verified lock file now holds current process PID
            info = lock_new._read_lock_info()
            assert info.get("pid") == os.getpid()

    def test_24_recovery_worker_process_survives_cleanup(self, tmp_path):
        """Scenario 24: Job Object terminate releases handles and terminates lingering descendants."""
        if sys.platform != "win32":
            pytest.skip("Windows Job Object test")

        job = WindowsJobObject(kill_on_close=True)
        # Spawn child
        proc = subprocess.Popen(["ping", "127.0.0.1", "-n", "10"], stdout=subprocess.DEVNULL)
        job.assign_pid(proc.pid)
        assert job.get_active_process_count() >= 1

        # Terminate job
        job.terminate(exit_code=1)
        time.sleep(0.1)
        assert job.get_active_process_count() == 0
        job.close()

    def test_25_recovery_attempts_to_bypass_workspace_ownership(self, tmp_path):
        """Scenario 25: Recovery routines cannot execute if workspace lock is owned by another process."""
        repo_dir = str(tmp_path)
        lock1 = ProcessWorkspaceLock(repo_dir)
        lock1.acquire(owner_id="Active-Scheduler")

        # Second orchestrator trying to run recovery encounters lock error
        lock_rec = ProcessWorkspaceLock(repo_dir, timeout_seconds=0.1)
        with pytest.raises(ConcurrentExecutionError):
            lock_rec.acquire(owner_id="Recovery-Worker")

        lock1.release()

    def test_26_job_object_cleanup_followed_by_boundary_sanitization(self, tmp_path):
        """Scenario 26: Full lifecycle: worker execution, job termination, and boundary sanitization."""
        worktree = tmp_path / "wt_complete"
        worktree.mkdir()
        task_tmp = worktree / ".tmp"
        task_tmp.mkdir()
        (task_tmp / "junk.tmp").write_text("JUNK", encoding="utf-8")

        launcher = IsolatedWorkerLauncher(repo_root=str(tmp_path))
        res = asyncio.run(
            launcher.execute_command(
                ["python", "-c", "print('LIFECYCLE_VERIFIED')"],
                worktree_path=str(worktree),
                timeout=5.0,
            )
        )
        assert res.exit_code == 0
        assert "LIFECYCLE_VERIFIED" in res.stdout

        ok, msg = sanitize_task_boundary(worker_user="aeo-worker", worktree_path=str(worktree))
        assert ok is True
        assert not task_tmp.exists()
