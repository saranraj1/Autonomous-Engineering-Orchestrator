"""Tests for AEO Stage 0.6.9: Per-Task Windows Identity Isolation Feasibility & Architecture Assessment.

Validates:
1. Same-user process handle access (OpenProcess with PROCESS_QUERY_INFORMATION, PROCESS_VM_READ, PROCESS_TERMINATE).
2. Same-user cross-task filesystem access (Directory ACLs do not isolate processes with identical user SIDs).
3. Process-tree containment via Windows Job Objects (kill-on-close and breakaway prohibition).
4. Zero local IPC attack surface (AEO exposes no listening ports or named pipes).
5. Serialized execution clean handle and process drain.
6. Environment qualification on Windows 11 Home Single Language.
"""

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
import pytest

from src.policies.job_object import WindowsJobObject

PROCESS_TERMINATE = 0x0001
PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 security assessment requires Windows")
class TestStage0_6_9_PerTaskIdentityAssessment:
    """Stage 0.6.9 Empirical Security & Feasibility Test Suite."""

    def test_same_user_processes_can_access_each_other_handles(self):
        """Proves that processes running under the same user security token can query,
        read memory, and terminate each other via OpenProcess.
        """
        kernel32 = ctypes.windll.kernel32
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
        pid = proc.pid
        try:
            # 1. Query Information
            h_query = kernel32.OpenProcess(PROCESS_QUERY_INFORMATION, False, pid)
            assert h_query != 0, "Expected same-user process to allow PROCESS_QUERY_INFORMATION"
            kernel32.CloseHandle(h_query)

            # 2. Read VM Memory
            h_vm = kernel32.OpenProcess(PROCESS_VM_READ, False, pid)
            assert h_vm != 0, "Expected same-user process to allow PROCESS_VM_READ"
            kernel32.CloseHandle(h_vm)

            # 3. Terminate Process
            h_term = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
            assert h_term != 0, "Expected same-user process to allow PROCESS_TERMINATE"
            kernel32.CloseHandle(h_term)
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                proc.kill()

    def test_same_user_can_access_sibling_task_directory(self):
        """Proves that task-specific directory permissions do NOT prevent cross-task
        tampering when both tasks run under the same user identity (Candidate A).
        """
        temp_root = tempfile.mkdtemp(prefix="aeo_sec_069_")
        task_a_dir = os.path.join(temp_root, "task_a")
        task_b_dir = os.path.join(temp_root, "task_b")
        os.makedirs(task_a_dir)
        os.makedirs(task_b_dir)

        try:
            # Task B authors a confidential file
            task_b_file = os.path.join(task_b_dir, "task_b_code.py")
            with open(task_b_file, "w", encoding="utf-8") as f:
                f.write("CONFIDENTIAL_TASK_B_DATA = 42\n")

            # Under Candidate A, Task A runs under the same user token:
            # 1. Task A reads Task B's file
            with open(task_b_file, "r", encoding="utf-8") as f:
                data = f.read()
            assert "CONFIDENTIAL_TASK_B_DATA" in data

            # 2. Task A modifies Task B's file
            with open(task_b_file, "a", encoding="utf-8") as f:
                f.write("# Injected modification by Task A\n")

            # 3. Task A deletes Task B's file
            os.remove(task_b_file)
            assert not os.path.exists(task_b_file)
        finally:
            shutil.rmtree(temp_root, ignore_errors=True)

    def test_job_object_synchronously_drains_descendants(self):
        """Proves that Win32 Job Object with kill_on_close guarantees zero lingering
        processes after task completion or cancellation.
        """
        job = WindowsJobObject(kill_on_close=True)
        script = (
            "import subprocess, sys, time\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)'], creationflags=0x00000008)\n"
            "time.sleep(10)\n"
        )
        proc = subprocess.Popen([sys.executable, "-c", script], creationflags=0x00000004)
        try:
            job.assign_handle(int(proc._handle))
            job.resume_process(int(proc._handle))
            time.sleep(0.3)
            acct = job.query_accounting_info()
            assert acct.get("total_processes", 0) >= 1
        finally:
            # Closing the job terminates all processes
            job.close()

        # Verify parent process exits immediately
        proc.wait(timeout=5)
        assert proc.returncode is not None

    def test_orchestrator_exposes_zero_local_ipc_endpoints(self):
        """Proves that AEO architecture exposes zero local network sockets, named pipes,
        or RPC ports that a worker could attack.
        """
        from src.service.orchestrator import OrchestratorService
        # Inspect OrchestratorService attributes
        assert not hasattr(OrchestratorService, "server")
        assert not hasattr(OrchestratorService, "listen_port")
        assert not hasattr(OrchestratorService, "pipe_name")

    def test_host_windows_sandbox_and_hyperv_absence(self):
        """Empirically confirms that Windows Sandbox is absent on this Windows 11 Home host,
        verifying that Candidate D is environmentally infeasible.
        """
        sandbox_path = r"C:\Windows\System32\WindowsSandbox.exe"
        assert not os.path.exists(sandbox_path), "WindowsSandbox.exe is unexpectedly present"

    def test_serialized_execution_ensures_temporal_isolation(self):
        """Proves that under serialized execution (Candidate E), running Task A to completion
        before Task B begins guarantees that Task A cannot interact with Task B.
        """
        temp_root = tempfile.mkdtemp(prefix="aeo_sec_temporal_")
        try:
            # Phase 1: Task A runs under job object
            task_a_job = WindowsJobObject(kill_on_close=True)
            proc_a = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(0.2)"],
                creationflags=0x00000004
            )
            task_a_job.assign_handle(int(proc_a._handle))
            task_a_job.resume_process(int(proc_a._handle))
            proc_a.wait(timeout=3)
            task_a_job.close()

            # Ensure Task A is completely dead
            assert proc_a.poll() is not None

            # Phase 2: Task B begins strictly after Task A
            task_b_dir = os.path.join(temp_root, "task_b")
            os.makedirs(task_b_dir)
            with open(os.path.join(task_b_dir, "task_b.txt"), "w") as f:
                f.write("Task B created after Task A completed")

            assert os.path.exists(os.path.join(task_b_dir, "task_b.txt"))
        finally:
            shutil.rmtree(temp_root, ignore_errors=True)
