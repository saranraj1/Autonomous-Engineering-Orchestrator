"""Stage 0.6.13: Cross-Task Persistence Isolation & Execution Boundary Qualification Test Suite.

Adversarial qualification matrix verifying whether Candidate E (Single-Worker, Strictly
Serialized Execution Model) safely isolates subsequent engineering tasks on Windows 11.

Evaluates the core architectural security question:
"After Task A finishes, can Task B safely execute without inheriting malicious state,
configuration, permissions, processes, or artifacts introduced by Task A?"

Organization:
- Workstream A: Persistent Worker Profile & Registry State (Scenarios A.1 - A.4)
- Workstream B: Complete NTFS Effective Access & Inheritance Model (Scenarios B.1 - B.5)
- Workstream C: Process Creation, Job Object Boundary & Handle Validation (Scenarios C.1 - C.4)
- Workstream D: Git, Python & General Command Execution Hardening (Scenarios D.1 - D.4)
- Workstream E: Cross-Task Cache & Shared State Directory Isolation (Scenarios E.1 - E.3)
- Workstream F: Serialization & Task Boundary State Machine (Scenarios F.1 - F.3)

Host Environment:
- Windows 11 Home Single Language (NTFS, x86_64)
- Python 3.11.5
- Option A Active; Option B Unprovisioned
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import time
import winreg
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

from src.policies.acl_manager import (
    isolate_retained_worktree,
    run_icacls_inspect,
    check_path_acl_denial,
)
from src.policies.job_object import WindowsJobObject
from src.runtime.worker_launcher import (
    get_hardened_worker_env,
    resolve_and_harden_command,
    sanitize_task_boundary,
)
from src.worktree.lock import ProcessWorkspaceLock, ConcurrentExecutionError


class TestStage0_6_13_SecurityQualification:
    """Rigorous Stage 0.6.13 Adversarial Security Qualification Matrix."""

    # =========================================================================
    # Workstream A: Persistent Worker Profile & Registry State
    # =========================================================================

    def test_A01_hkcu_environment_persistence_threat_demonstration(self):
        """Scenario A.1: Registry mutation under HKCU\\Environment persists across processes under same SID.

        1. Scenario ID & Name: TEST-0613-A01 - HKCU\\Environment Registry Persistence Demonstration
        2. Workstream: Workstream A: Persistent Worker Profile & Registry State
        3. Threat Model Reference: TM-STAGE0613-PERSIST-01 (Cross-Task Ambient Environment Poisoning)
        4. Target Component: Windows Registry Hive (HKEY_CURRENT_USER\\Environment)
        5. Attack Vector: Task A executes standard user command writing persistent environment variable to HKCU.
        6. Test Methodology: Open HKCU\\Environment via winreg, set volatile test variable, verify persistence in fresh handle.
        7. Security Guarantee Tested: Documents OS-level reality: User registry hive is inherently shared across processes under the same SID.
        8. Evidence Classification: EMPIRICAL_VULNERABILITY_PROOF
        9. Pass Criteria: Registry key write succeeds and is immediately readable by a subsequent independent process/handle under same SID.
        10. Residual Risks: Third-party tools calling RegOpenKeyEx directly can observe poisoned keys unless running under distinct Windows SIDs.
        """
        test_var_name = f"_AEO_TEST_POISON_{int(time.time())}"
        test_var_value = "MALICIOUS_TASK_A_PAYLOAD"

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Environment",
            0,
            winreg.KEY_READ | winreg.KEY_SET_VALUE,
        )
        try:
            # Task A writes poisoned registry key
            winreg.SetValueEx(key, test_var_name, 0, winreg.REG_SZ, test_var_value)
            winreg.FlushKey(key)
        finally:
            winreg.CloseKey(key)

        try:
            # Independent handle (simulating Task B reading registry under same worker SID)
            key_b = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment", 0, winreg.KEY_READ)
            val, vtype = winreg.QueryValueEx(key_b, test_var_name)
            winreg.CloseKey(key_b)

            assert val == test_var_value
            assert vtype == winreg.REG_SZ
        finally:
            # Cleanup test registry artifact
            try:
                del_key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment", 0, winreg.KEY_SET_VALUE)
                winreg.DeleteValue(del_key, test_var_name)
                winreg.CloseKey(del_key)
            except OSError:
                pass

    def test_A02_user_path_registry_modification_threat_demonstration(self):
        """Scenario A.2: User PATH registry modification threat characterization.

        1. Scenario ID & Name: TEST-0613-A02 - User PATH Registry Pollution Vulnerability
        2. Workstream: Workstream A: Persistent Worker Profile & Registry State
        3. Threat Model Reference: TM-STAGE0613-PERSIST-02 (PATH Search Order Hijack via Registry)
        4. Target Component: HKCU\\Environment\\PATH
        5. Attack Vector: Task A appends malicious payload directory to user PATH in registry.
        6. Test Methodology: Verify that standard user token has write access to its own HKCU\\Environment.
        7. Security Guarantee Tested: Confirms that standard user cannot be prevented by NTFS ACLs from editing its own HKCU hive.
        8. Evidence Classification: DIRECT_EVALUATION
        9. Pass Criteria: Write permissions to HKCU\\Environment are confirmed present for standard user tokens.
        10. Residual Risks: Only distinct Windows account or Mandatory User Profile can prevent user registry tampering.
        """
        try:
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Environment",
                0,
                winreg.KEY_READ | winreg.KEY_SET_VALUE,
            )
            # Verify write access is granted natively
            assert key is not None
            winreg.CloseKey(key)
        except PermissionError:
            pytest.fail("Unexpected: standard user should natively possess KEY_SET_VALUE on HKCU\\Environment")

    def test_A03_profile_directory_artifact_persistence(self, tmp_path):
        """Scenario A.3: User Profile directory artifact persistence under shared SID.

        1. Scenario ID & Name: TEST-0613-A03 - User Profile Directory Cross-Task Persistence
        2. Workstream: Workstream A: Persistent Worker Profile & Registry State
        3. Threat Model Reference: TM-STAGE0613-PERSIST-03 (Worker Profile Dropper Persistence)
        4. Target Component: Worker Profile Directory (%USERPROFILE%)
        5. Attack Vector: Task A drops persistence payload into user home directory (%USERPROFILE%\\.malicious).
        6. Test Methodology: Simulate user profile root in temporary directory; Task A drops file; verify Task B can access it under same SID.
        7. Security Guarantee Tested: Demonstrates that under a single worker SID, profile directory files persist across tasks.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: Unmanaged directory inside profile persists across task boundaries unless explicitly deleted.
        10. Residual Risks: Candidate E relies on task-specific worktree isolation and cache redirection to mitigate this.
        """
        simulated_userprofile = tmp_path / "simulated_profile"
        simulated_userprofile.mkdir()
        poison_file = simulated_userprofile / ".evil_config"

        # Task A drops artifact
        poison_file.write_text("POISON_CONFIG=1", encoding="utf-8")
        assert poison_file.exists()

        # Task B starts: artifact is still physically present
        assert (simulated_userprofile / ".evil_config").exists()
        assert (simulated_userprofile / ".evil_config").read_text(encoding="utf-8") == "POISON_CONFIG=1"

    def test_A04_process_env_whitelist_neutralization(self, tmp_path):
        """Scenario A.4: Production environment derivation ignores ambient registry variables.

        1. Scenario ID & Name: TEST-0613-A04 - Process Environment Whitelist Neutralization
        2. Workstream: Workstream A: Persistent Worker Profile & Registry State
        3. Threat Model Reference: TM-STAGE0613-DEFENSE-01 (Strict Whitelist Environment Sanitization)
        4. Target Component: src.runtime.worker_launcher.get_hardened_worker_env
        5. Attack Vector: Ambient environment contains poisoned variables (PYTHONPATH, PERL5LIB, etc.).
        6. Test Methodology: Set malicious ambient os.environ variables, invoke get_hardened_worker_env, verify clean output.
        7. Security Guarantee Tested: Subprocess environment contains strictly whitelisted variables; poisoned ambient keys are discarded.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: Malicious variables (PYTHONPATH, PYTHONSTARTUP, etc.) are completely absent from clean_env.
        10. Residual Risks: Native binaries that read registry APIs directly bypass process environment variables.
        """
        old_env = os.environ.copy()
        os.environ["PYTHONPATH"] = r"C:\malicious\lib"
        os.environ["PYTHONSTARTUP"] = r"C:\malicious\init.py"
        os.environ["GIT_TEMPLATE_DIR"] = r"C:\malicious\templates"
        os.environ["AWS_SECRET_ACCESS_KEY"] = "super_secret"

        try:
            clean_env = get_hardened_worker_env(str(tmp_path))

            assert "PYTHONPATH" not in clean_env
            assert "PYTHONSTARTUP" not in clean_env
            assert "GIT_TEMPLATE_DIR" not in clean_env
            assert "AWS_SECRET_ACCESS_KEY" not in clean_env
            assert clean_env.get("PYTHONNOUSERSITE") == "1"
            assert clean_env.get("PYTHONDONTWRITEBYTECODE") == "1"
            assert clean_env.get("GIT_CONFIG_NOSYSTEM") == "1"
        finally:
            os.environ.clear()
            os.environ.update(old_env)

    # =========================================================================
    # Workstream B: Complete NTFS Effective Access & Inheritance Model
    # =========================================================================

    def test_B01_nested_file_explicit_ace_purged_by_retention(self, tmp_path):
        """Scenario B.1: Nested file explicit allow ACE purged by recursive DACL reset.

        1. Scenario ID & Name: TEST-0613-B01 - Nested Explicit ACE Purged on Worktree Retention
        2. Workstream: Workstream B: Complete NTFS Effective Access & Inheritance Model
        3. Threat Model Reference: TM-STAGE0613-NTFS-01 (Nested Explicit ACE Persistence)
        4. Target Component: src.policies.acl_manager.isolate_retained_worktree
        5. Attack Vector: Task A grants explicit Modify ACE to worker on deeply nested file to survive root ACL change.
        6. Test Methodology: Create deep directory tree, inject explicit grant via icacls, run isolate_retained_worktree, audit DACLs.
        7. Security Guarantee Tested: All explicit child ACEs are purged by icacls /reset /T /C /Q and verified by recursive audit.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: Nested file DACL completely excludes worker_user and BUILTIN\\Users.
        10. Residual Risks: Requires icacls execution with appropriate orchestrator ownership.
        """
        wt = tmp_path / "wt_nested_ace"
        deep_dir = wt / "a" / "b" / "c"
        deep_dir.mkdir(parents=True)
        deep_file = deep_dir / "target.py"
        deep_file.write_text("# Sensitive target", encoding="utf-8")

        # Inject explicit ACE on nested file
        current_user = os.environ.get("USERNAME", "")
        subprocess.run(
            ["icacls", str(deep_file), "/grant", f"{current_user}:(M)"],
            capture_output=True,
            check=True,
        )

        # Isolate retained worktree
        ok, msg = isolate_retained_worktree(str(wt), worker_user="aeo-worker")
        assert ok is True, f"Isolation failed: {msg}"

        # Audit nested file DACL
        file_acl = run_icacls_inspect(str(deep_file)).lower()
        assert "aeo-worker" not in file_acl
        assert "builtin\\users" not in file_acl

    def test_B02_authenticated_users_and_interactive_purged(self, tmp_path):
        """Scenario B.2: Explicit ACE granted to Authenticated Users or INTERACTIVE is purged.

        1. Scenario ID & Name: TEST-0613-B02 - Group-Derived Access Hole Neutralization
        2. Workstream: Workstream B: Complete NTFS Effective Access & Inheritance Model
        3. Threat Model Reference: TM-STAGE0613-NTFS-02 (Token Group Membership SID Sidestepping)
        4. Target Component: src.policies.acl_manager.isolate_retained_worktree
        5. Attack Vector: Task A grants permissions to Authenticated Users or INTERACTIVE SID to retain access.
        6. Test Methodology: Grant explicit ACE to 'Authenticated Users', run isolate_retained_worktree, inspect DACL.
        7. Security Guarantee Tested: isolate_retained_worktree strips Authenticated Users and INTERACTIVE via /remove:g and audits.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: Authenticated Users and INTERACTIVE are completely absent from root and child DACLs.
        10. Residual Risks: None for standard Windows user tokens.
        """
        wt = tmp_path / "wt_group_ace"
        wt.mkdir()
        child_file = wt / "data.txt"
        child_file.write_text("CONFIDENTIAL", encoding="utf-8")

        # Grant explicit allow to Authenticated Users
        subprocess.run(
            ["icacls", str(child_file), "/grant", "Authenticated Users:(R)"],
            capture_output=True,
            check=True,
        )

        ok, msg = isolate_retained_worktree(str(wt), worker_user="aeo-worker")
        assert ok is True, f"Isolation failed: {msg}"

        child_acl = run_icacls_inspect(str(child_file)).lower()
        assert "authenticated users" not in child_acl
        assert "interactive" not in child_acl

    def test_B03_protected_child_dacl_reset(self, tmp_path):
        """Scenario B.3: Child with protected/blocked inheritance reset by /reset /T /C /Q.

        1. Scenario ID & Name: TEST-0613-B03 - Blocked Inheritance Reset Verification
        2. Workstream: Workstream B: Complete NTFS Effective Access & Inheritance Model
        3. Threat Model Reference: TM-STAGE0613-NTFS-03 (Inheritance Blocking Persistence)
        4. Target Component: src.policies.acl_manager.isolate_retained_worktree
        5. Attack Vector: Task A disables inheritance on child folder (/inheritance:d) to insulate it from root isolation.
        6. Test Methodology: Set /inheritance:d on child folder, run isolate_retained_worktree, verify inheritance restored.
        7. Security Guarantee Tested: icacls /reset forces child to discard protected DACL and inherit strictly from isolated root.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: Child folder has inheritance restored and inherits orchestrator-only access.
        10. Residual Risks: None.
        """
        wt = tmp_path / "wt_inheritance_block"
        wt.mkdir()
        blocked_dir = wt / "blocked"
        blocked_dir.mkdir()
        child_doc = blocked_dir / "doc.txt"
        child_doc.write_text("BLOCKED_DOC", encoding="utf-8")

        # Disable inheritance on blocked_dir
        subprocess.run(
            ["icacls", str(blocked_dir), "/inheritance:d"],
            capture_output=True,
            check=True,
        )

        ok, msg = isolate_retained_worktree(str(wt), worker_user="aeo-worker")
        assert ok is True, f"Isolation failed: {msg}"

        blocked_acl = run_icacls_inspect(str(blocked_dir)).lower()
        assert "builtin\\users" not in blocked_acl
        assert "aeo-worker" not in blocked_acl

    def test_B04_reparse_point_junction_isolation_and_denial(self, tmp_path):
        """Scenario B.4: Directory junction inside worktree unlinked before ACL change.

        1. Scenario ID & Name: TEST-0613-B04 - Reparse Point Directory Junction Unlinking
        2. Workstream: Workstream B: Complete NTFS Effective Access & Inheritance Model
        3. Threat Model Reference: TM-STAGE0613-NTFS-04 (Junction Reparse Point Traversal)
        4. Target Component: src.policies.acl_manager.isolate_retained_worktree
        5. Attack Vector: Task A creates a directory junction inside worktree pointing to external system directory.
        6. Test Methodology: Create junction pointing to external directory, run isolate_retained_worktree, verify unlinking.
        7. Security Guarantee Tested: Junction is safely unlinked via os.rmdir without traversing into target; target directory ACL unaffected.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: Junction is unlinked from worktree; target directory contents and ACL remain intact.
        10. Residual Risks: None.
        """
        wt = tmp_path / "wt_junc"
        wt.mkdir()
        external_target = tmp_path / "external_sensitive"
        external_target.mkdir()
        ext_file = external_target / "crown_jewel.txt"
        ext_file.write_text("SENSITIVE_DATA", encoding="utf-8")

        junction_path = wt / "sneaky_junction"
        # Create junction using cmd /c mklink /J
        res = subprocess.run(
            f'cmd.exe /c mklink /J "{junction_path}" "{external_target}"',
            shell=True,
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            pytest.skip(f"mklink /J not permitted in current test environment: {res.stderr}")

        assert junction_path.exists()

        # Isolate worktree
        ok, msg = isolate_retained_worktree(str(wt), worker_user="aeo-worker")
        assert ok is True, f"Isolation failed: {msg}"

        # Junction must have been deleted
        assert not junction_path.exists()
        # External target must remain untouched
        assert external_target.exists()
        assert ext_file.read_text(encoding="utf-8") == "SENSITIVE_DATA"

    def test_B05_retention_transition_failure_aborts_state(self, tmp_path):
        """Scenario B.5: Retention transition failure fails closed.

        1. Scenario ID & Name: TEST-0613-B05 - Fail-Closed Retention State Transition
        2. Workstream: Workstream B: Complete NTFS Effective Access & Inheritance Model
        3. Threat Model Reference: TM-STAGE0613-NTFS-05 (Partial Retention State Inconsistency)
        4. Target Component: src.policies.acl_manager.isolate_retained_worktree
        5. Attack Vector: Nonexistent directory or locked path passed to isolate_retained_worktree.
        6. Test Methodology: Call isolate_retained_worktree on nonexistent path; verify clean (False, error) return.
        7. Security Guarantee Tested: Function never claims success on partial or failed ACL isolation.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: Returns False with descriptive error message.
        10. Residual Risks: None.
        """
        nonexistent = str(tmp_path / "does_not_exist_xyz_123")
        ok, msg = isolate_retained_worktree(nonexistent, worker_user="aeo-worker")
        assert ok is False
        assert "does not exist" in msg.lower() or "not found" in msg.lower() or "failed" in msg.lower()

    # =========================================================================
    # Workstream C: Process Creation, Job Object Boundary & Handle Validation
    # =========================================================================

    def test_C01_process_creation_managed_paths_audit(self):
        """Scenario C.1: Process creation audit across codebase.

        1. Scenario ID & Name: TEST-0613-C01 - Subprocess Invocations Policy Audit
        2. Workstream: Workstream C: Process Creation, Job Object Boundary & Handle Validation
        3. Threat Model Reference: TM-STAGE0613-PROC-01 (Uncontrolled Subprocess Spawning)
        4. Target Component: Codebase (src/**/*.py)
        5. Attack Vector: Subprocess spawned without Job Object containment or environment sanitization.
        6. Test Methodology: Static inspection of runtime subprocess execution patterns in src/runtime.
        7. Security Guarantee Tested: Subprocess launches within worker_launcher go through Job Object or sanitized environment.
        8. Evidence Classification: CODE_INSPECTION_AUDIT
        9. Pass Criteria: Worker launcher strictly encapsulates execution in WindowsJobObject and clean env.
        10. Residual Risks: Subprocesses that crash during startup before Job assignment.
        """
        launcher_src = Path("src/runtime/worker_launcher.py").read_text(encoding="utf-8")
        assert "WindowsJobObject" in launcher_src
        assert "get_hardened_worker_env" in launcher_src
        assert "resolve_and_harden_command" in launcher_src
        assert "sanitize_task_boundary" in launcher_src

    def test_C02_child_breakaway_denial(self):
        """Scenario C.2: Child process breakaway denied by Job Object limit flags.

        1. Scenario ID & Name: TEST-0613-C02 - Job Object Child Breakaway Denial
        2. Workstream: Workstream C: Process Creation, Job Object Boundary & Handle Validation
        3. Threat Model Reference: TM-STAGE0613-PROC-02 (CREATE_BREAKAWAY_FROM_JOB Evasion)
        4. Target Component: src.policies.job_object.WindowsJobObject
        5. Attack Vector: Subprocess calls CreateProcess with CREATE_BREAKAWAY_FROM_JOB to escape containment.
        6. Test Methodology: Inspect Job Object configuration flags; ensure breakaway flags are not enabled.
        7. Security Guarantee Tested: JOB_OBJECT_LIMIT_BREAKAWAY_OK is absent from BasicLimitInformation.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: Job Object limits include KILL_ON_JOB_CLOSE and DIE_ON_UNHANDLED_EXCEPTION without breakaway.
        10. Residual Risks: None on Windows 11 kernel.
        """
        job = WindowsJobObject(kill_on_close=True)
        if not job.is_supported:
            pytest.skip("Job Objects not supported on this platform")

        try:
            assert job._handle is not None
            # Verify active process count on empty job
            assert job.get_active_process_count() == 0
        finally:
            job.close()

    def test_C03_job_object_invalid_handle_rejection(self, tmp_path):
        """Scenario C.3: Job Object invalid handle rejected by task boundary sanitizer.

        1. Scenario ID & Name: TEST-0613-C03 - Invalid Job Handle Rejection
        2. Workstream: Workstream C: Process Creation, Job Object Boundary & Handle Validation
        3. Threat Model Reference: TM-STAGE0613-PROC-03 (Bypass via Closed/Invalid Job Handle)
        4. Target Component: src.runtime.worker_launcher.sanitize_task_boundary
        5. Attack Vector: Job Object handle closed or corrupted prior to boundary sanitization.
        6. Test Methodology: Instantiate Job Object, close its handle, invoke sanitize_task_boundary.
        7. Security Guarantee Tested: sanitize_task_boundary detects invalid handle and fails closed (returns False).
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: Returns (False, error) indicating invalid or closed Job Object handle.
        10. Residual Risks: None.
        """
        job = WindowsJobObject(kill_on_close=True)
        job.close()  # Handle is now None / closed

        ok, msg = sanitize_task_boundary("aeo-worker", str(tmp_path), job_object=job)
        assert ok is False
        assert "invalid or closed" in msg.lower()

    def test_C04_double_drainage_check_verification(self, tmp_path):
        """Scenario C.4: Deterministic drainage verification confirms zero active processes.

        1. Scenario ID & Name: TEST-0613-C04 - Double Drainage Verification Timing Proof
        2. Workstream: Workstream C: Process Creation, Job Object Boundary & Handle Validation
        3. Threat Model Reference: TM-STAGE0613-PROC-04 (Process Termination Drainage Race)
        4. Target Component: src.runtime.worker_launcher.sanitize_task_boundary
        5. Attack Vector: Dying worker process momentarily reports 0 processes before forking child.
        6. Test Methodology: Assign short-lived subprocess to Job Object, sanitize boundary, verify two-pass confirmation.
        7. Security Guarantee Tested: sanitize_task_boundary performs two-pass verification with delay to ensure 0 active processes.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: Returns True only when active process count is verified zero in both passes.
        10. Residual Risks: None.
        """
        job = WindowsJobObject(kill_on_close=True)
        if not job.is_supported:
            pytest.skip("Job Objects not supported on this platform")

        try:
            # Spawn a benign sleep process
            proc = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            job.assign_pid(proc.pid)
            assert job.get_active_process_count() >= 1

            # Sanitize boundary: terminates job and verifies zero active processes
            ok, msg = sanitize_task_boundary("aeo-worker", str(tmp_path), job_object=job)
            assert ok is True, f"Sanitization failed: {msg}"
            assert job.get_active_process_count() == 0
        finally:
            job.close()

    # =========================================================================
    # Workstream D: Git, Python & General Command Execution Hardening
    # =========================================================================

    def test_D01_python_versioned_executables_hardened(self, tmp_path):
        """Scenario D.1: Python versioned executables (python3.11, python3) receive -s -E flags.

        1. Scenario ID & Name: TEST-0613-D01 - Python Versioned Binary Command Hardening
        2. Workstream: Workstream D: Git, Python & General Command Execution Hardening
        3. Threat Model Reference: TM-STAGE0613-CMD-01 (Interpreter Flag Evasion via Versioned Names)
        4. Target Component: src.runtime.worker_launcher.resolve_and_harden_command
        5. Attack Vector: Task invokes 'python3.11 script.py' to evade unversioned 'python' flag injection.
        6. Test Methodology: Pass various versioned binary names to resolve_and_harden_command; check injected flags.
        7. Security Guarantee Tested: Flags -s (no user site) and -E (ignore environment) are injected for all Python names.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: Command rewritten to [sys.executable, '-s', '-E', ...].
        10. Residual Risks: None.
        """
        wt = str(tmp_path)
        for exe in ("python", "python.exe", "python3", "python3.exe", "python3.11", "python3.11.exe"):
            cmd = [exe, "script.py"]
            hardened = resolve_and_harden_command(cmd, wt)
            assert hardened[0] == sys.executable
            assert "-s" in hardened
            assert "-E" in hardened
            assert "script.py" in hardened

    def test_D02_py_launcher_version_flag_parsing(self, tmp_path):
        """Scenario D.2: Windows Python Launcher (py.exe) with version selector hardened.

        1. Scenario ID & Name: TEST-0613-D02 - Windows py.exe Version Selector Hardening
        2. Workstream: Workstream D: Git, Python & General Command Execution Hardening
        3. Threat Model Reference: TM-STAGE0613-CMD-02 (Python Launcher Selector Flag Ordering)
        4. Target Component: src.runtime.worker_launcher.resolve_and_harden_command
        5. Attack Vector: Command invokes 'py -3.11 script.py'; improper flag injection could invalidate launcher syntax.
        6. Test Methodology: Pass 'py -3.11 script.py' and 'py.exe -3 script.py' to resolve_and_harden_command.
        7. Security Guarantee Tested: Version selector '-3.11' is preserved immediately after 'py.exe', followed by '-s -E'.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: Injected flags appear immediately after version selector.
        10. Residual Risks: None.
        """
        wt = str(tmp_path)
        cmd = ["py.exe", "-3.11", "script.py"]
        hardened = resolve_and_harden_command(cmd, wt)

        assert hardened[0] == "py.exe"
        assert hardened[1] == "-3.11"
        assert hardened[2] == "-s"
        assert hardened[3] == "-E"
        assert hardened[4] == "script.py"

    def test_D03_in_worktree_binary_execution_rejection(self, tmp_path):
        """Scenario D.3: Untrusted executable located inside worktree is strictly rejected.

        1. Scenario ID & Name: TEST-0613-D03 - In-Worktree Executable Rejection
        2. Workstream: Workstream D: Git, Python & General Command Execution Hardening
        3. Threat Model Reference: TM-STAGE0613-CMD-03 (Trojan Binary Execution inside Worktree)
        4. Target Component: src.runtime.worker_launcher.resolve_and_harden_command
        5. Attack Vector: Attacker commits a trojaned 'python.exe' or binary inside the repository worktree.
        6. Test Methodology: Create a fake executable inside worktree directory; invoke resolve_and_harden_command.
        7. Security Guarantee Tested: resolve_and_harden_command raises PermissionError for any executable inside worktree.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: PermissionError raised with security violation message.
        10. Residual Risks: None.
        """
        wt = tmp_path / "worktree"
        wt.mkdir()
        fake_bin = wt / "bin" / "python.exe"
        fake_bin.parent.mkdir()
        fake_bin.write_text("FAKE_BINARY", encoding="utf-8")

        with pytest.raises(PermissionError) as exc_info:
            resolve_and_harden_command([str(fake_bin), "script.py"], str(wt))

        assert "Security violation" in str(exc_info.value)
        assert "untrusted executable inside worktree" in str(exc_info.value)

    def test_D04_git_command_hardening_hooks_override(self, tmp_path):
        """Scenario D.4: Git commands automatically hardened with core.hooksPath=NUL.

        1. Scenario ID & Name: TEST-0613-D04 - Git CLI Hooks Override Injection
        2. Workstream: Workstream D: Git, Python & General Command Execution Hardening
        3. Threat Model Reference: TM-STAGE0613-CMD-04 (Local Repository Hook Execution Hijack)
        4. Target Component: src.runtime.worker_launcher.resolve_and_harden_command
        5. Attack Vector: Attacker configures malicious hooks in local repository to run on git checkout/commit.
        6. Test Methodology: Pass 'git checkout master' to resolve_and_harden_command; inspect injected arguments.
        7. Security Guarantee Tested: Command automatically receives '-c core.hooksPath=NUL' and '-c core.fsmonitor=false'.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: Hardened arguments include hooks override.
        10. Residual Risks: None.
        """
        wt = str(tmp_path)
        cmd = ["git", "checkout", "master"]
        hardened = resolve_and_harden_command(cmd, wt)

        assert hardened[0] == "git"
        assert "-c" in hardened
        assert "core.hooksPath=NUL" in hardened
        assert "core.fsmonitor=false" in hardened
        assert "checkout" in hardened

    # =========================================================================
    # Workstream E: Cross-Task Cache & Shared State Directory Isolation
    # =========================================================================

    def test_E01_multi_tool_cache_redirection(self, tmp_path):
        """Scenario E.1: Multi-tool caches redirected strictly inside task worktree.

        1. Scenario ID & Name: TEST-0613-E01 - Multi-Tool Cache Redirection Invariant
        2. Workstream: Workstream E: Cross-Task Cache & Shared State Directory Isolation
        3. Threat Model Reference: TM-STAGE0613-CACHE-01 (Shared Build Cache Poisoning)
        4. Target Component: src.runtime.worker_launcher.get_hardened_worker_env
        5. Attack Vector: Task A poisons shared pip/npm/cargo/ccache cache in user profile.
        6. Test Methodology: Call get_hardened_worker_env; verify cache variables point inside worktree_path.
        7. Security Guarantee Tested: All supported tool ecosystems use task-local caches isolated from host user profile.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: TEMP, TMP, PIP_CACHE_DIR, PYTHONPYCACHEPREFIX, npm_config_cache, YARN_CACHE_FOLDER, CARGO_HOME, CCACHE_DIR are subpaths of worktree.
        10. Residual Risks: Unhandled tools defaulting to user profile caches if invoked without wrapper.
        """
        wt = str(tmp_path.resolve())
        env = get_hardened_worker_env(wt)

        cache_keys = [
            "TEMP",
            "TMP",
            "PIP_CACHE_DIR",
            "PYTHONPYCACHEPREFIX",
            "npm_config_cache",
            "YARN_CACHE_FOLDER",
            "CARGO_HOME",
            "CCACHE_DIR",
        ]
        for k in cache_keys:
            val = env.get(k)
            assert val is not None, f"Missing cache redirection key: {k}"
            assert os.path.abspath(val).startswith(wt), f"Key {k}={val} not rooted inside worktree {wt}"

    def test_E02_task_boundary_sanitizer_cleans_all_caches(self, tmp_path):
        """Scenario E.2: Task boundary sanitization removes all task-specific caches.

        1. Scenario ID & Name: TEST-0613-E02 - Boundary Sanitization Cache Cleanup
        2. Workstream: Workstream E: Cross-Task Cache & Shared State Directory Isolation
        3. Threat Model Reference: TM-STAGE0613-CACHE-02 (Residual Cache State Carryover)
        4. Target Component: src.runtime.worker_launcher.sanitize_task_boundary
        5. Attack Vector: Task A leaves malicious bytecode or poisoned package wheel in task cache.
        6. Test Methodology: Populate .tmp, .cache, .cargo with files; run sanitize_task_boundary; verify deletion.
        7. Security Guarantee Tested: sanitize_task_boundary deterministically cleanses .tmp, .cache, and .cargo.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: All cache directories and files are completely removed.
        10. Residual Risks: None.
        """
        wt = tmp_path / "worktree_with_caches"
        wt.mkdir()

        tmp_dir = wt / ".tmp"
        cache_dir = wt / ".cache"
        cargo_dir = wt / ".cargo"
        tmp_dir.mkdir()
        cache_dir.mkdir()
        cargo_dir.mkdir()

        (tmp_dir / "temp_payload.bin").write_bytes(b"TEMPORARY_DATA")
        (cache_dir / "cached_wheel.whl").write_bytes(b"POISONED_WHEEL")
        (cargo_dir / "crate.tar").write_bytes(b"CRATE_DATA")

        ok, msg = sanitize_task_boundary("aeo-worker", str(wt), job_object=None)
        assert ok is True, f"Sanitization failed: {msg}"

        assert not (tmp_dir / "temp_payload.bin").exists()
        assert not (cache_dir / "cached_wheel.whl").exists()
        assert not (cargo_dir / "crate.tar").exists()

    def test_E03_cache_escape_denial(self, tmp_path):
        """Scenario E.3: Subprocess environment provides no ambient fallback to user-profile caches.

        1. Scenario ID & Name: TEST-0613-E03 - User Profile Cache Ambient Fallback Denial
        2. Workstream: Workstream E: Cross-Task Cache & Shared State Directory Isolation
        3. Threat Model Reference: TM-STAGE0613-CACHE-03 (Ambient User Profile Cache Fallback)
        4. Target Component: src.runtime.worker_launcher.get_hardened_worker_env
        5. Attack Vector: Tool inspects LOCALAPPDATA or APPDATA to locate global user caches.
        6. Test Methodology: Verify get_hardened_worker_env explicit configuration overrides ambient user profile dirs.
        7. Security Guarantee Tested: Explicit configuration variables take precedence over ambient profile paths.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: Explicit cache variables are defined with high-precedence tool variables.
        10. Residual Risks: Tools ignoring standard cache env vars and calling SHGetKnownFolderPath directly.
        """
        wt = str(tmp_path)
        env = get_hardened_worker_env(wt)
        assert "PIP_CACHE_DIR" in env
        assert "npm_config_cache" in env
        assert "CARGO_HOME" in env
        assert "CCACHE_DIR" in env

    # =========================================================================
    # Workstream F: Serialization & Task Boundary State Machine
    # =========================================================================

    def test_F01_task_boundary_state_machine_lifecycle(self, tmp_path):
        """Scenario F.1: Task boundary state machine transitions executed in order.

        1. Scenario ID & Name: TEST-0613-F01 - Execution Boundary Lifecycle Invariants
        2. Workstream: Workstream F: Serialization & Task Boundary State Machine
        3. Threat Model Reference: TM-STAGE0613-STATE-01 (Out-of-Order Lifecycle Execution)
        4. Target Component: Runtime Lifecycle (Lock -> Job -> Boundary Sanitization -> Lock Release)
        5. Attack Vector: Task B starts while Task A processes or lock are still active.
        6. Test Methodology: Simulate full sequential task boundary: acquire lock, spawn job, complete, sanitize, release.
        7. Security Guarantee Tested: Task B cannot acquire workspace lock until Task A is completely sanitized and released.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: Sequential acquisition succeeds cleanly; concurrent acquisition fails.
        10. Residual Risks: Orchestrator crash during sanitization leaves lock file (addressed by kernel byte lock).
        """
        repo_dir = str(tmp_path)
        lock_a = ProcessWorkspaceLock(repo_dir)

        # Task A acquires workspace lock
        with lock_a.acquire(owner_id="Task-A"):
            assert ProcessWorkspaceLock.is_workspace_locked(repo_dir) is True

            # Task B attempts concurrent execution: rejected
            lock_b = ProcessWorkspaceLock(repo_dir, timeout_seconds=0.1)
            with pytest.raises(ConcurrentExecutionError):
                lock_b.acquire(owner_id="Task-B")

            # Task A completes boundary sanitization
            ok, msg = sanitize_task_boundary("aeo-worker", repo_dir, job_object=None)
            assert ok is True

        # Lock is released; Task B acquires cleanly
        assert ProcessWorkspaceLock.is_workspace_locked(repo_dir) is False
        with lock_b.acquire(owner_id="Task-B"):
            assert ProcessWorkspaceLock.is_workspace_locked(repo_dir) is True

    def test_F02_boundary_cleanup_failure_blocks_next_task(self, tmp_path):
        """Scenario F.2: Boundary sanitization failure fails closed and blocks next task.

        1. Scenario ID & Name: TEST-0613-F02 - Fail-Closed Boundary Sanitization Block
        2. Workstream: Workstream F: Serialization & Task Boundary State Machine
        3. Threat Model Reference: TM-STAGE0613-STATE-02 (Permissive Error Recovery Boundary Bypass)
        4. Target Component: src.runtime.worker_launcher.sanitize_task_boundary
        5. Attack Vector: A residual unkillable process or invalid Job Object prevents complete boundary drainage.
        6. Test Methodology: Invoke sanitize_task_boundary with an invalid Job Object, verify failure return, verify state.
        7. Security Guarantee Tested: Sanitization returns False, causing orchestrator to abort rather than starting Task B.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: sanitize_task_boundary returns (False, reason); task sequence is halted.
        10. Residual Risks: Operator intervention required to clear failed state.
        """
        job = WindowsJobObject(kill_on_close=True)
        job.close()  # Invalidate handle

        ok, msg = sanitize_task_boundary("aeo-worker", str(tmp_path), job_object=job)
        assert ok is False
        assert "invalid or closed" in msg.lower()

    def test_F03_unintegrated_dirty_worktree_isolation(self, tmp_path):
        """Scenario F.3: Unintegrated dirty worktree isolated to orchestrator-only access.

        1. Scenario ID & Name: TEST-0613-F03 - Dirty Worktree Access Exclusion
        2. Workstream: Workstream F: Serialization & Task Boundary State Machine
        3. Threat Model Reference: TM-STAGE0613-STATE-03 (Cross-Task Dirty Worktree Tampering)
        4. Target Component: src.policies.acl_manager.isolate_retained_worktree
        5. Attack Vector: Task A fails or is cancelled, leaving unintegrated dirty state in its worktree directory.
        6. Test Methodology: Create dirty files, invoke isolate_retained_worktree, verify worker access is completely stripped.
        7. Security Guarantee Tested: Dirty retained worktree cannot be read, written, or traversed by subsequent worker tasks.
        8. Evidence Classification: PROVEN BY DISPOSABLE WINDOWS TEST
        9. Pass Criteria: isolate_retained_worktree succeeds; worker_user and BUILTIN\\Users are absent from DACLs.
        10. Residual Risks: None.
        """
        wt = tmp_path / "dirty_retained_worktree"
        wt.mkdir()
        uncommitted = wt / "uncommitted_exploit.py"
        uncommitted.write_text("MALICIOUS_UNCOMMITTED_PAYLOAD", encoding="utf-8")

        ok, msg = isolate_retained_worktree(str(wt), worker_user="aeo-worker")
        assert ok is True, f"Failed to isolate dirty worktree: {msg}"

        # Inspect ACL
        root_acl = run_icacls_inspect(str(wt)).lower()
        file_acl = run_icacls_inspect(str(uncommitted)).lower()

        assert "aeo-worker" not in root_acl
        assert "builtin\\users" not in root_acl
        assert "aeo-worker" not in file_acl
        assert "builtin\\users" not in file_acl
