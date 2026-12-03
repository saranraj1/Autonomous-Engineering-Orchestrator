"""Disposable experimental investigation script for Stage 0.6.9.
Measures Win32 process security, handle access, and ACL inheritance behaviors
strictly in non-elevated user mode.
"""

import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes

kernel32 = ctypes.windll.kernel32
advapi32 = ctypes.windll.advapi32

PROCESS_TERMINATE = 0x0001
PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
SYNCHRONIZE = 0x00100000

def test_same_user_process_handle_access():
    """Measures whether two processes running under the same user identity can open,
    inspect memory, and terminate each other.
    """
    # Spawn a child process sleeping for 10s
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
    pid = proc.pid

    results = {}
    try:
        # 1. Test PROCESS_QUERY_INFORMATION
        h_query = kernel32.OpenProcess(PROCESS_QUERY_INFORMATION, False, pid)
        results["can_query_info"] = bool(h_query)
        if h_query:
            kernel32.CloseHandle(h_query)

        # 2. Test PROCESS_VM_READ
        h_vm = kernel32.OpenProcess(PROCESS_VM_READ, False, pid)
        results["can_read_vm"] = bool(h_vm)
        if h_vm:
            kernel32.CloseHandle(h_vm)

        # 3. Test PROCESS_TERMINATE
        h_term = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
        results["can_terminate"] = bool(h_term)
        if h_term:
            kernel32.CloseHandle(h_term)

        # Clean termination
        proc.terminate()
        proc.wait(timeout=3)
    except Exception as e:
        results["error"] = str(e)
        try:
            proc.kill()
        except Exception:
            pass

    return results

if __name__ == "__main__":
    res = test_same_user_process_handle_access()
    print("Same-User Process Access Results:", res)

def test_same_user_cross_task_filesystem_access():
    """Measures whether two task contexts running under the same user token can access
    each other's task-allocated worktrees when both grant Modify to that user.
    """
    import tempfile
    import shutil

    base_dir = tempfile.mkdtemp(prefix="aeo_investigation_")
    task1_dir = os.path.join(base_dir, "task-001")
    task2_dir = os.path.join(base_dir, "task-002")
    os.makedirs(task1_dir)
    os.makedirs(task2_dir)

    results = {}
    try:
        # Write task2 secret file
        secret_file = os.path.join(task2_dir, "confidential_code.py")
        with open(secret_file, "w", encoding="utf-8") as f:
            f.write("# Task 2 Source Code")

        # In a simulated Task 1 process executing under the same user:
        # Task 1 tries to read Task 2's secret file
        can_read = False
        try:
            with open(secret_file, "r", encoding="utf-8") as f:
                content = f.read()
                can_read = (content == "# Task 2 Source Code")
        except Exception:
            can_read = False
        results["can_read_sibling_worktree"] = can_read

        # Task 1 tries to tamper with Task 2's secret file
        can_write = False
        try:
            with open(secret_file, "a", encoding="utf-8") as f:
                f.write("\n# Tampered by Task 1!")
            can_write = True
        except Exception:
            can_write = False
        results["can_modify_sibling_worktree"] = can_write

        # Task 1 tries to delete Task 2's secret file
        can_delete = False
        try:
            os.remove(secret_file)
            can_delete = True
        except Exception:
            can_delete = False
        results["can_delete_sibling_file"] = can_delete

    finally:
        shutil.rmtree(base_dir, ignore_errors=True)

    return results

if __name__ == "__main__":
    fs_res = test_same_user_cross_task_filesystem_access()
    print("Same-User Filesystem Access Results:", fs_res)
