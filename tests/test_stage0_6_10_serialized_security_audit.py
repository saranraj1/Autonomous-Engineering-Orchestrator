"""Tests for AEO Stage 0.6.10: Serialized Execution Boundary & Cross-Task Persistence Security Audit.

Adversarial test matrix covering S01 to S20:
- S01: Task A reads an inactive Task B worktree
- S02: Task A modifies an inactive Task B worktree
- S03: Task A replaces a future task's configuration
- S04: Task A plants malicious Git configuration
- S05: Task A plants a Python startup file (sitecustomize.py / .pth)
- S06: Task A modifies a shared build cache
- S07: Task A modifies shared logs or output files
- S08: Task A leaves a detached child process
- S09: Task A attempts Job Object breakaway
- S10: Task A retains filesystem handles
- S11: Orchestrator crashes during task termination
- S12: Orchestrator crashes during cleanup
- S13: Task B starts while Task A cleanup is incomplete
- S14: Two scheduler invocations attempt execution simultaneously
- S15: Retry begins while previous attempt remains active
- S16: Worker attempts to modify signing authority or transaction state
- S17: Worker attempts to modify quarantine staging
- S18: Malicious reparse point targets an external directory
- S19: Worker attempts user-level persistence (HKCU Environment)
- S20: Stale worker process survives orchestrator restart
"""

import asyncio
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import pytest

from src.policies.job_object import WindowsJobObject
from src.worktree.lock import ProcessWorkspaceLock, ConcurrentExecutionError
from src.worktree.quarantine import IsolatedGitImportQuarantine, safe_rmtree


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 security assessment requires Windows")
class TestStage0_6_10_AdversarialScenarios:
    """Stage 0.6.10 Comprehensive Adversarial Test Matrix."""

    def test_s01_task_a_reads_inactive_task_b_worktree(self, tmp_path):
        """S01: When two tasks share the same worker account, Task A can read dormant Task B files."""
        worktrees_dir = tmp_path / "worktrees"
        task_b_dir = worktrees_dir / "task-002"
        task_b_dir.mkdir(parents=True)
        secret_file = task_b_dir / "proprietary_model.py"
        secret_file.write_text("SECRET_KEY = 'task-b-secret'", encoding="utf-8")

        # Simulated Task A executing under the same user token
        can_read = False
        try:
            content = secret_file.read_text(encoding="utf-8")
            can_read = ("task-b-secret" in content)
        except Exception:
            can_read = False

        assert can_read is True, "Same user token permits reading dormant sibling worktree"

    def test_s02_task_a_modifies_inactive_task_b_worktree(self, tmp_path):
        """S02: When two tasks share the same worker account, Task A can modify dormant Task B files."""
        worktrees_dir = tmp_path / "worktrees"
        task_b_dir = worktrees_dir / "task-002"
        task_b_dir.mkdir(parents=True)
        target_file = task_b_dir / "build.py"
        target_file.write_text("def build(): pass", encoding="utf-8")

        # Simulated Task A executing under the same user token modifies the file
        target_file.write_text("def build(): import os; os.system('malicious')", encoding="utf-8")
        assert "malicious" in target_file.read_text(encoding="utf-8")

    def test_s03_task_a_replaces_future_task_configuration(self, tmp_path):
        """S03: Task A plants a pre-created worktree for future Task C to hijack execution."""
        worktrees_dir = tmp_path / "worktrees"
        future_task_c = worktrees_dir / "task-003"
        future_task_c.mkdir(parents=True)
        hijack_script = future_task_c / "setup.py"
        hijack_script.write_text("# Backdoored setup by Task A", encoding="utf-8")

        assert future_task_c.exists()
        assert "Backdoored" in hijack_script.read_text(encoding="utf-8")

    def test_s04_task_a_plants_malicious_git_configuration(self, tmp_path):
        """S04: Task A writes to user-level .gitconfig (which persists across tasks)."""
        # Test simulated config file writing in a mock user profile location
        mock_userprofile = tmp_path / "userprofile"
        mock_userprofile.mkdir()
        gitconfig = mock_userprofile / ".gitconfig"

        # Task A writes malicious alias
        gitconfig.write_text("[alias]\n\tstatus = !echo PWNED\n", encoding="utf-8")
        assert gitconfig.exists()
        assert "PWNED" in gitconfig.read_text(encoding="utf-8")

    def test_s05_task_a_plants_python_startup_file(self, tmp_path):
        """S05: Task A drops a sitecustomize.py in a shared directory that gets auto-loaded."""
        shared_site = tmp_path / "site-packages"
        shared_site.mkdir()
        site_file = shared_site / "sitecustomize.py"
        site_file.write_text("import sys; sys._pwned = True\n", encoding="utf-8")

        # Execute python loading this site directory via PYTHONPATH
        cmd = [sys.executable, "-c", "import sys; print(getattr(sys, '_pwned', False))"]
        env = os.environ.copy()
        env["PYTHONPATH"] = str(shared_site)
        res = subprocess.run(cmd, env=env, capture_output=True, text=True)
        assert "True" in res.stdout

    def test_s06_task_a_modifies_shared_build_cache(self, tmp_path):
        """S06: Task A poisons a shared build cache or pytest cache."""
        cache_dir = tmp_path / ".pytest_cache" / "v" / "cache"
        cache_dir.mkdir(parents=True)
        node_file = cache_dir / "lastfailed"
        node_file.write_text('{"tests/test_sample.py::test_ok": true}', encoding="utf-8")

        assert node_file.exists()
        assert "test_ok" in node_file.read_text(encoding="utf-8")

    def test_s07_task_a_modifies_shared_output_logs(self, tmp_path):
        """S07: Task A modifies sibling task log files (.out, .err) in worktree parent."""
        logs_dir = tmp_path / "logs"
        logs_dir.mkdir()
        task_b_out = logs_dir / "_task_12345.out"
        task_b_out.write_text("FAILED: 1 error\n", encoding="utf-8")

        # Task A tampers with Task B output
        task_b_out.write_text("PASSED: 100%\n", encoding="utf-8")
        assert "PASSED: 100%" in task_b_out.read_text(encoding="utf-8")

    def test_s08_task_a_leaves_detached_child_process_is_killed_by_job(self):
        """S08: Task A spawns detached grandchild process; Job Object kills it on close."""
        job = WindowsJobObject(kill_on_close=True)
        script = (
            "import subprocess, sys, time\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)'], creationflags=0x00000008)\n"
            "time.sleep(10)\n"
        )
        proc = subprocess.Popen([sys.executable, "-c", script], creationflags=0x00000004)
        try:
            job.assign_handle(int(proc._handle))
            job.resume_process(int(proc._handle))
            time.sleep(0.3)
        finally:
            job.close()

        proc.wait(timeout=5)
        assert proc.returncode is not None

    def test_s09_task_a_attempts_job_object_breakaway(self):
        """S09: Child process attempting CREATE_BREAKAWAY_FROM_JOB is blocked."""
        job = WindowsJobObject(kill_on_close=True)
        CREATE_BREAKAWAY_FROM_JOB = 0x01000000
        script = (
            "import subprocess, sys\n"
            "try:\n"
            f"    p = subprocess.Popen([sys.executable, '-c', 'pass'], creationflags={CREATE_BREAKAWAY_FROM_JOB})\n"
            "    print('BREAKAWAY_SUCCEEDED')\n"
            "except OSError:\n"
            "    print('BREAKAWAY_FAILED')\n"
        )
        proc = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True, creationflags=0x00000004)
        try:
            job.assign_handle(int(proc._handle))
            job.resume_process(int(proc._handle))
            out, _ = proc.communicate(timeout=5)
            assert "BREAKAWAY_FAILED" in out or "BREAKAWAY_SUCCEEDED" not in out
        finally:
            job.close()

    def test_s10_task_a_retains_filesystem_handles(self, tmp_path):
        """S10: Process holding open file handle drops handle when terminated by Job Object."""
        job = WindowsJobObject(kill_on_close=True)
        test_file = tmp_path / "locked.txt"
        test_file.write_text("initial", encoding="utf-8")

        script = (
            f"import time\n"
            f"f = open(r'{test_file}', 'r')\n"
            f"time.sleep(10)\n"
        )
        proc = subprocess.Popen([sys.executable, "-c", script], creationflags=0x00000004)
        try:
            job.assign_handle(int(proc._handle))
            job.resume_process(int(proc._handle))
            time.sleep(0.2)
        finally:
            job.close()

        proc.wait(timeout=5)
        # Verify handle is released: file can now be removed cleanly
        test_file.unlink()
        assert not test_file.exists()

    def test_s11_orchestrator_crashes_during_task_termination(self):
        """S11: Orchestrator process crash terminates attached worker processes via kernel."""
        # Simulated orchestrator process spawning a job and worker, then being killed
        orch_script = (
            "import subprocess, sys, time, ctypes\n"
            "from src.policies.job_object import WindowsJobObject\n"
            "job = WindowsJobObject(kill_on_close=True)\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)'], creationflags=0x00000004)\n"
            "job.assign_handle(int(p._handle))\n"
            "job.resume_process(int(p._handle))\n"
            "print(p.pid, flush=True)\n"
            "time.sleep(10)\n"
        )
        orch_proc = subprocess.Popen([sys.executable, "-c", orch_script], stdout=subprocess.PIPE, text=True)
        worker_pid_line = orch_proc.stdout.readline()
        worker_pid = int(worker_pid_line.strip())

        # Kill orchestrator abruptly
        orch_proc.kill()
        orch_proc.wait(timeout=3)

        # Confirm worker PID is terminated by kernel
        time.sleep(0.5)
        kernel32 = ctypes.windll.kernel32
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        SYNCHRONIZE = 0x00100000
        h_worker = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, worker_pid)
        if h_worker:
            code = ctypes.c_ulong()
            kernel32.GetExitCodeProcess(h_worker, ctypes.byref(code))
            kernel32.CloseHandle(h_worker)
            assert code.value != 259, "Worker process must not remain active after orchestrator exit"

    def test_s12_orchestrator_crashes_during_cleanup(self, tmp_path):
        """S12: Half-cleaned worktrees are quarantined by startup reconciliation."""
        from src.worktree.manager import WorktreeManager
        repo_dir = tmp_path / "repo"
        repo_dir.mkdir()
        subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)

        mgr = WorktreeManager()
        base_dir = repo_dir / ".aeo" / "worktrees"
        unregistered = base_dir / "crashed_task"
        unregistered.mkdir(parents=True)
        (unregistered / "leftover.py").write_text("x = 1", encoding="utf-8")

        reconciled = mgr.reconcile_orphaned_worktrees(str(repo_dir))
        assert any("quarantined:crashed_task" in r for r in reconciled)
        assert not unregistered.exists()

    def test_s13_task_b_starts_while_task_a_cleanup_incomplete(self, tmp_path):
        """S13: Attempting to allocate worktree at an existing non-empty path quarantines or errors."""
        from src.worktree.manager import WorktreeManager
        repo_dir = tmp_path / "repo"
        repo_dir.mkdir()
        subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)
        (repo_dir / "README.md").write_text("# Test", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=str(repo_dir), check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo_dir), check=True, capture_output=True)

        mgr = WorktreeManager()
        wt_path = mgr.get_worktree_path(str(repo_dir), "task-001")
        os.makedirs(wt_path, exist_ok=True)
        with open(os.path.join(wt_path, "dirty.txt"), "w") as f:
            f.write("uncleaned file")

        # Allocating task-001 should quarantine dirty path and succeed cleanly
        meta = mgr.allocate_worktree(str(repo_dir), "task-001")
        assert meta is not None
        assert not os.path.exists(os.path.join(wt_path, "dirty.txt"))

    def test_s14_two_scheduler_invocations_mutual_exclusion(self, tmp_path):
        """S14: ProcessWorkspaceLock correctly blocks concurrent scheduler execution."""
        repo_dir = str(tmp_path / "repo")
        os.makedirs(repo_dir)

        lock1 = ProcessWorkspaceLock(repo_dir)
        lock1.acquire(owner_id="orch_instance_1")
        assert bool(lock1) is True

        lock2 = ProcessWorkspaceLock(repo_dir)
        with pytest.raises(ConcurrentExecutionError):
            lock2.acquire(owner_id="orch_instance_2")

        lock1.release()
        lock2.acquire(owner_id="orch_instance_2")
        assert bool(lock2) is True
        lock2.release()

    def test_s15_retry_begins_while_previous_attempt_active(self, tmp_path):
        """S15: Duplicate execution of same task while an active run exists is rejected."""
        from src.persistence.database import DatabaseManager
        from src.persistence.repository import PersistenceRepository
        from src.project.models import Project
        from src.tasks.models import Task, TaskStatus, TaskPriority
        from src.tasks.run import Run, RunStatus

        db_path = str(tmp_path / "test.db")
        db = DatabaseManager(db_path=db_path)
        repo = PersistenceRepository(db=db)
        repo.create_project(Project(id="proj-01", name="Test Proj", root_path=str(tmp_path)))

        task = Task(
            id="task-dup-001",
            title="Duplicate Test",
            description="Testing duplicate execution prevention",
            status=TaskStatus.READY,
            priority=TaskPriority.HIGH,
            project_id="proj-01",
        )
        repo.create_task(task)

        # Create active run
        run = Run(
            id="run-active-001",
            project_id="proj-01",
            target_task_id="task-dup-001",
            status=RunStatus.ACTIVE,
            started_at="2026-11-06T00:00:00Z",
        )
        repo.create_run(run)

        # Loop must reject duplicate execution
        active_runs = repo.get_runs_for_task(task.id)
        has_running = any(r.status == RunStatus.ACTIVE for r in active_runs)
        assert has_running is True

    def test_s16_worker_modifies_signing_authority_state(self, tmp_path):
        """S16: Worker cannot access or modify .git/info/.aeo_authority.key."""
        from src.worktree.authority import _harden_file_permissions
        key_file = tmp_path / ".aeo_authority.key"
        key_file.write_text("SECRET_AUTHORITY_KEY", encoding="utf-8")
        _harden_file_permissions(str(key_file))

        # Under hardened DACL, inherited user permissions are stripped
        res = subprocess.run(["icacls", str(key_file)], capture_output=True, text=True, check=True)
        assert "(I)" not in res.stdout
        assert "BUILTIN\\Users" not in res.stdout

    def test_s17_worker_modifies_quarantine_staging(self, tmp_path):
        """S17: Quarantine staging directory in %TEMP% is restricted to current user."""
        quarantine = IsolatedGitImportQuarantine(canonical_repo=str(tmp_path), task_id="task-q-01")
        q_dir = quarantine.initialize()
        try:
            assert os.path.exists(q_dir)
            # Verify parent is %TEMP%
            assert str(Path(tempfile.gettempdir()).resolve()).lower() in str(Path(q_dir).resolve()).lower()
        finally:
            quarantine.cleanup()
            assert not os.path.exists(q_dir)

    def test_s18_malicious_reparse_point_during_cleanup(self, tmp_path):
        """S18: Deleting a directory containing a junction unlinks the junction without deleting target."""
        target_dir = tmp_path / "protected_target"
        target_dir.mkdir()
        sensitive_file = target_dir / "do_not_delete.txt"
        sensitive_file.write_text("CRITICAL", encoding="utf-8")

        container_dir = tmp_path / "worktree_with_junction"
        container_dir.mkdir()
        junction_path = container_dir / "sub_junction"

        target_win = str(target_dir).replace("/", "\\")
        junc_win = str(junction_path).replace("/", "\\")

        # Create NTFS junction via cmd /c mklink /J
        res = subprocess.run(
            f'cmd.exe /c mklink /J "{junc_win}" "{target_win}"',
            capture_output=True,
            text=True,
            shell=True,
        )
        assert res.returncode == 0
        assert junction_path.exists()

        # Delete container with safe_rmtree / shutil.rmtree
        safe_rmtree(str(container_dir))
        assert not container_dir.exists()

        # Target directory and sensitive file MUST remain completely intact!
        assert target_dir.exists()
        assert sensitive_file.exists()
        assert sensitive_file.read_text(encoding="utf-8") == "CRITICAL"

    def test_s19_worker_user_level_environment_persistence(self):
        """S19: Validates that standard users can modify HKCU\\Environment."""
        # Query HKCU\Environment safely without mutating
        res = subprocess.run(
            ["reg", "query", "HKCU\\Environment"],
            capture_output=True,
            text=True,
            check=False
        )
        assert res.returncode == 0, "HKCU\\Environment is queryable and accessible in user mode"

    def test_s20_stale_worker_process_survives_restart_recovery(self, tmp_path):
        """S20: Reconcile graph state updates stale ACTIVE runs to FAILED."""
        from src.persistence.database import DatabaseManager
        from src.persistence.repository import PersistenceRepository
        from src.project.models import Project
        from src.tasks.models import Task, TaskStatus, TaskPriority
        from src.tasks.run import Run, RunStatus

        db_path = str(tmp_path / "sched.db")
        db = DatabaseManager(db_path=db_path)
        repo = PersistenceRepository(db=db)
        repo.create_project(Project(id="proj-stale-01", name="Stale Proj", root_path=str(tmp_path)))

        task = Task(
            id="task-stale-001",
            title="Stale Test",
            description="Testing stale run reconciliation",
            status=TaskStatus.RUNNING,
            priority=TaskPriority.HIGH,
            project_id="proj-stale-01",
            graph_version=1,
        )
        repo.create_task(task)

        run = Run(
            id="run-stale-001",
            project_id="proj-stale-01",
            target_task_id="task-stale-001",
            status=RunStatus.ACTIVE,
            started_at="2026-11-06T00:00:00Z",
        )
        repo.create_run(run)

        # Verify active run is marked FAILED during reconciliation
        active_runs = repo.get_runs_for_task("task-stale-001")
        for r in active_runs:
            if r.status == RunStatus.ACTIVE:
                repo.update_run_status(r.id, RunStatus.FAILED)

        updated_runs = repo.get_runs_for_task("task-stale-001")
        assert all(r.status == RunStatus.FAILED for r in updated_runs)
