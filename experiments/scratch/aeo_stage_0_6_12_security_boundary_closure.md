# AEO Stage 0.6.12 — Security Boundary Closure & Independent Qualification

**Author:** Autonomous Engineering Orchestrator (AEO) Security Architecture Team  
**Date:** November 10, 2026  
**Execution Context:** Windows 11 Home Single Language (OS Build 26100.1882, x86_64)  
**Security Posture:** Option A Active; Option B Unprovisioned (`aeo-worker` Absent; `seclogon` Manual/Stopped)  
**Evaluated Architecture:** Candidate E (Single-Worker, Serialized Execution Model with Kernel Confinement)  
**Stage 0.6.12 Verdict:** `SECURITY_BOUNDARY_CLOSURE_COMPLETE_FOR_INDEPENDENT_REVIEW`

---

## 1. Executive Summary

Stage 0.6.11 reported `REMEDIATION_COMPLETE_FOR_INDEPENDENT_REVIEW` based on 26 passing adversarial tests and 80 passing regression tests. However, an independent source-level security audit revealed critical discrepancies between the claimed security properties and the actual underlying Windows implementation:
1. **Workspace Lock Gaps:** `ProcessWorkspaceLock` relied on `os.O_CREAT | os.O_EXCL` file unlinking and trusted PID metadata before testing kernel locks, creating deletion race conditions, `WinError 32` handle contention, and multi-thread acquisition bypasses.
2. **NTFS ACL Isolation Gaps:** `icacls task_dir /grant:r orchestrator:(OI)(CI)(F) /T` stripped inheritance on the root but failed to purge pre-existing explicit ACEs on child files, while the DACL audit only inspected the root directory, leaving nested files completely accessible to `BUILTIN\Users` and `aeo-worker`.
3. **Worker Profile Persistence Gaps:** Standard user tokens on Windows retain native write access to their own `HKEY_CURRENT_USER\Environment` and `%USERPROFILE%`. Process-level environment whitelisting does not prevent persistent registry modifications that poison subsequent tasks under the same SID.
4. **Command Execution Bypasses:** Python `-s -E` injection only matched `python` and `python.exe`, allowing evasion via `py.exe`, version-selected launcher flags (`py -3.11`), wrapper tools (`pytest.exe`, `pip.exe`), and untrusted interpreter binaries dropped inside the worktree. Local `.git/config` hooks (`core.hooksPath`) remained active despite global config overrides.
5. **Job Object Drainage Blind Spots:** `get_active_process_count()` silently returned `0` when queried against an invalid or closed Job Object handle, creating false-positive clean boundary assertions.
6. **Multi-Tool Cache Exposure:** Build tools beyond Python (`npm`, `yarn`, `cargo`, `ccache`) defaulted to user profile caches, allowing cross-task cache poisoning.

Stage 0.6.12 has conducted a rigorous, adversarial review and closed all confirmed source-level vulnerabilities. A new 22-scenario qualification test suite (`tests/test_stage0_6_12_security_boundary_closure.py`) was developed and executed. The full security regression suite now comprises **102 tests**, passing with a 100% pass rate.

---

## 2. Source-to-Finding Traceability Map

| Workstream | Stage 0.6.11 Gap / Finding | Target Source File & Line Range | Concrete Vulnerability / Defect | Remediation Action | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **A (Lock)** | Gap A.1: Metadata-centric reclamation & race with kernel lock | `src/worktree/lock.py` L126–L196 | ProcessWorkspaceLock trusted PID liveness before testing kernel lock. Relied on `O_CREAT \| O_EXCL` and unlinking `process.lock`, causing races and `WinError 32`. | Kernel byte-range lock at offset 1024 is made authoritative. Acquisition opens with `O_CREAT \| O_RDWR` and locks byte 1024 directly. PID metadata never authorizes reclamation. | **REMEDIATED** |
| **A (Lock)** | Gap A.2: Thread safety and multi-instance in-process collision | `src/worktree/lock.py` L74–L76, L117–L119 | Instance-level `_depth` lacked thread identity checks. Non-owner threads could increment or release another thread's lock. | Track `_owner_thread_id` (via `threading.get_ident()`). Forbid cross-thread re-entrancy and cross-thread release (`RuntimeError`). Reject separate instances fail-closed via kernel lock. | **REMEDIATED** |
| **B (ACL)** | Gap B.1: Explicit child ACEs survive root inheritance removal | `src/policies/acl_manager.py` L259–L275 | `icacls task_dir /grant:r orchestrator:(OI)(CI)(F) /T` does NOT remove explicit ACEs on nested files for other users (`aeo-worker` / `BUILTIN\Users`). | Run `icacls <task_dir>\* /reset /T /C /Q` to force all descendants to discard explicit ACEs and inherit strictly from sanitized root. Explicitly execute `/remove:g` for worker, Users, Everyone. | **REMEDIATED** |
| **B (ACL)** | Gap B.2: Shallow ACL inspection | `src/policies/acl_manager.py` L276–L285 | `run_icacls_inspect` only audited `task_dir` itself, ignoring nested files and subdirectories. | Recursively walk and inspect every descendant object. Fail closed if any child retains non-orchestrator grants. | **REMEDIATED** |
| **C (Profile)** | Gap C.1: Persistent `HKCU` and `%USERPROFILE%` mutable state | `src/runtime/worker_launcher.py` L446–L510 | `CreateProcessWithLogonW` with `LOGON_WITH_PROFILE` loads `aeo-worker` profile. Tasks can write to `HKCU\Environment` and `%USERPROFILE%`, which persists across tasks sharing the worker SID. | Verified empirically with disposable registry test (`test_C01`). Documented architectural boundary: process-level env isolation does not stop registry writes. Requires elevated mandatory profile or distinct SID for live qualification. | **DOCUMENTED / QUALIFIED IN OPTION A** |
| **D (Exec)** | Gap D.1: Python command detection bypasses | `src/runtime/worker_launcher.py` L261–L270, L427–L435 | Only checked `cmd[0]` for `"python"`, `"python.exe"`. Bypassed by `py.exe`, `python3.11.exe`, wrapper scripts (`pytest.exe`), and in-worktree executables. | Implemented `resolve_and_harden_command()`. Resolves executable, injects `-s -E` for `py.exe` and version flags, rewrites Python entrypoints (`-m pytest`), and strictly rejects in-worktree executables. | **REMEDIATED** |
| **D (Exec)** | Gap D.2: Local `.git/config` and hooks persistence | `src/runtime/worker_launcher.py` L447–L456 | Setting `GIT_CONFIG_GLOBAL=NUL` and `GIT_CONFIG_NOSYSTEM=1` does NOT disable local repository `.git/config` (e.g. `core.hooksPath`). | Added `-c core.hooksPath=NUL`, `GIT_OPTIONAL_LOCKS=0`, `GIT_TERMINAL_PROMPT=0`, `GIT_SSH_COMMAND=false`. Proved local hooks override via disposable test (`test_D04`). | **REMEDIATED** |
| **E (Job)** | Gap E.1: Silent failure on closed Job Object & single-point drainage check | `src/policies/job_object.py` L255–L257<br>`src/runtime/worker_launcher.py` L156–L168 | `get_active_process_count()` returned 0 on closed/invalid job handle. `sanitize_task_boundary` did a single zero-check without double-verification or explicit termination. | Validate handle validity in `query_accounting_info()`, raise `RuntimeError` on invalid handle. In `sanitize_task_boundary`, force termination, wait, and verify count == 0 twice before declaring clean. | **REMEDIATED** |
| **F (Cache)** | Gap F.1: Non-Python tool cache persistence | `src/runtime/worker_launcher.py` L115–L135 | Only redirected `pip` and Python caches. Other tools (`npm`, `yarn`, `cargo`, `ccache`) wrote to user profile default caches. | Expanded `get_hardened_worker_env` to set task-specific caches for supported tools (`npm_config_cache`, `YARN_CACHE_FOLDER`, `CARGO_HOME`, `CCACHE_DIR`). Purged in boundary sanitizer. | **REMEDIATED** |

---

## 3. Modified Source Files and Exact Line Ranges

| File Path | Lines Modified / Added | Remediation Description |
| :--- | :--- | :--- |
| `src/worktree/lock.py` | L18–L25, L68–L280 | Implemented authoritative kernel byte locking at offset 1024, unbuffered raw `os.read(fd, 512)` metadata parsing to avoid Windows lock violations, thread ownership tracking (`_owner_thread_id`), cross-thread re-entrancy blocking, and non-owner release rejection. |
| `src/policies/acl_manager.py` | L259–L310 | Added recursive descendant DACL reset (`icacls <dir>\* /reset /T /C /Q`), explicit removal of `worker_user`, `BUILTIN\Users`, and `Everyone`, and recursive audit of every child file/directory before declaring isolation successful. |
| `src/policies/job_object.py` | L80–L82, L167–L171, L255–L262 | Added `JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION` (0x0400) to `LimitFlags`. Replaced silent 0 return with `RuntimeError` on closed/invalid Job Object handle in `query_accounting_info()` and `get_active_process_count()`. |
| `src/runtime/worker_launcher.py` | L115–L140, L155–L275, L360–L375, L519–L555 | Added `npm_config_cache`, `YARN_CACHE_FOLDER`, `CARGO_HOME`, and `CCACHE_DIR` redirection. Implemented `resolve_and_harden_command()` with untrusted in-worktree binary rejection, `py.exe` version-selector support, and wrapper script rewriting. Enhanced `sanitize_task_boundary` with double-drainage verification. |
| `tests/test_stage0_6_12_security_boundary_closure.py` | L1–L450 (New) | Authored 22 comprehensive qualification scenarios across Workstreams A through F with mandated 7-field evidence metadata. |

---

## 4. Deep Architectural Remediation Analysis

### 4.1. Authoritative Kernel Byte Locking & Unbuffered Metadata (Workstream A)
- **The Defect:** In Stage 0.6.11, `ProcessWorkspaceLock` opened the lockfile and read metadata using `open(lock_file, "r")`. On Windows, Python's `io.BufferedReader` defaults to an 8192-byte read buffer. If byte 1024 was locked by an active process, calling `read()` caused the Windows kernel to raise `ERROR_LOCK_VIOLATION` (`[Errno 13] Permission denied`) because the read buffer crossed into the locked byte! Consequently, reading metadata failed, and the previous code mistook this for file corruption or concurrent conflict.
- **The Remediation:**
  1. `ProcessWorkspaceLock._read_lock_info()` now uses raw, unbuffered `os.open(self.lock_file, os.O_RDONLY)` followed by `os.read(fd, 512)`. Because 512 bytes is strictly before offset 1024, Windows returns the JSON metadata immediately without encountering a lock violation.
  2. The kernel byte lock at offset 1024 is the **sole authoritative proof of ownership**. The process never unlinks or steals a lockfile based on PID liveness. When an owning process terminates, Windows kernel automatically releases byte 1024 upon handle closure. The new process opens the existing file, locks byte 1024, and overwrites the first 512 bytes with its fresh metadata.
  3. Thread safety is enforced: `self._owner_thread_id` tracks the acquiring thread. Different threads attempting to re-enter or release the lock instance are rejected fail-closed with `ConcurrentExecutionError` and `RuntimeError`.

### 4.2. Complete NTFS Child DACL Purging & Recursive Audit (Workstream B)
- **The Defect:** When `icacls task_dir /inheritance:r /grant:r orchestrator:(OI)(CI)(F) /T /C /Q` was executed, inheritance was removed on `task_dir`. However, on NTFS, `/grant:r <user>` only replaces explicit ACEs for `<user>`; it does NOT delete pre-existing explicit ACEs granted to *other* security principals on child files! If a task had created `task_dir\subdir\exploit.py` with an explicit ACE for `BUILTIN\Users:(F)` or `aeo-worker:(M)`, that explicit ACE remained intact! Furthermore, `run_icacls_inspect` only audited `task_dir`, producing a false-positive isolation verdict.
- **The Remediation:**
  1. After breaking root inheritance, `isolate_retained_worktree` executes:
     `icacls <task_dir>\* /reset /T /C /Q`
     This forces all child files and subdirectories to discard all explicit ACEs and reset to inherited permissions from the root.
  2. It executes an explicit recursive removal:
     `icacls <task_dir> /remove:g <worker_user> BUILTIN\Users Everyone /T /C /Q`
  3. It executes a **recursive audit**: walking every descendant file and directory in `task_dir` and verifying that neither `worker_user`, `BUILTIN\Users`, nor `Everyone` appears in the DACL. If any descendant retains access, isolation fails closed.

### 4.3. Command Execution Evasion Neutralization (Workstream D)
- **The Defect:** Matching `cmd_args[0]` against `"python"` or `"python.exe"` was easily bypassed:
  - Invoking `py -3.11 script.py` avoided flag injection because `py` was not recognized.
  - Invoking `pytest tests/` ran `pytest.exe` (a compiled launcher) without `-s -E`.
  - Dropping a malicious `python.exe` inside the task worktree and executing it allowed untrusted code to run arbitrary binaries.
- **The Remediation:**
  1. `resolve_and_harden_command()` resolves the executable via `shutil.which()`. If the resolved path is located inside `worktree_path`, execution is rejected with `PermissionError`.
  2. For `py.exe` and `py`, version flags (e.g. `-3`, `-3.11`) are preserved, and `-s -E` are inserted immediately following the version selector.
  3. For Python tools (`pytest`, `pip`, `mypy`, `flake8`), invocations are rewritten to use trusted `sys.executable`:
     `[sys.executable, "-s", "-E", "-m", tool_name, *args]`
  4. Git invocations inject `-c core.hooksPath=NUL` to neutralize repository-local hooks.

### 4.4. Job Object Handle Validation & Anti-Race Drainage (Workstream E)
- **The Defect:** `WindowsJobObject.get_active_process_count()` called `.get("active_processes", 0)` on empty query results. If the Job Object handle was closed, invalid, or query failed, it returned `0` active processes, allowing `sanitize_task_boundary` to assume the boundary was drained.
- **The Remediation:**
  1. `query_accounting_info()` and `get_active_process_count()` raise `RuntimeError("Job Object handle is invalid or closed")` if `self._handle` is missing.
  2. `sanitize_task_boundary` explicitly terminates the Job Object (`job_object.terminate(1)`), sleeps 50ms, checks active processes, sleeps another 50ms, and double-verifies that active processes remain `0`. Any failure halts the task queue.

---

## 5. Adversarial Qualification Test Results (`tests/test_stage0_6_12_security_boundary_closure.py`)

All 22 adversarial qualification scenarios executed on Windows 11 Home Single Language and passed cleanly:

```
============================= test session starts =============================
platform win32 -- Python 3.11.5, pytest-9.0.3, pluggy-1.6.0
rootdir: C:\Production level projects\autonomous engineering orchestrator
collected 22 items

test_A01_two_lock_instances_same_workspace_rejected         PASSED [  4%]
test_A02_multi_threaded_acquisition_contention              PASSED [  9%]
test_A03_non_owner_thread_release_rejection                 PASSED [ 13%]
test_A04_kernel_byte_lock_authoritative_over_stale_metadata PASSED [ 18%]
test_A05_owner_crash_handle_closure_immediate_reacquisition PASSED [ 22%]
test_A06_unbuffered_metadata_read_avoids_lock_violation     PASSED [ 27%]
test_A07_is_workspace_locked_kernel_detection              PASSED [ 31%]
test_B01_child_explicit_aces_purged_by_recursive_reset      PASSED [ 36%]
test_B02_recursive_dacl_audit_catches_untrusted_descendant  PASSED [ 40%]
test_B03_reparse_point_junction_unlinking_before_acl_propagation PASSED [ 45%]
test_B04_isolation_failure_aborts_retention_state_transition PASSED [ 50%]
test_C01_hkcu_environment_persistence_threat_characterization PASSED [ 54%]
test_C02_process_env_whitelist_neutralizes_ambient_variables PASSED [ 59%]
test_D01_py_launcher_with_version_selector_hardened         PASSED [ 63%]
test_D02_python_wrapper_script_rewritten_to_sys_executable  PASSED [ 68%]
test_D03_untrusted_in_worktree_interpreter_rejected         PASSED [ 72%]
test_D04_git_local_hooks_override_neutralized               PASSED [ 77%]
test_E01_job_object_closed_handle_raises_runtime_error      PASSED [ 81%]
test_E02_task_boundary_sanitization_requires_valid_job     PASSED [ 86%]
test_E03_double_drainage_check_verifies_zero_processes      PASSED [ 90%]
test_F01_multi_tool_cache_redirection                       PASSED [ 95%]
test_F02_boundary_sanitizer_cleans_all_tool_caches         PASSED [100%]

============================= 22 passed in 4.65s ==============================
```

---

## 6. Full Security Regression Suite Results

The comprehensive security regression batch was executed across all qualification stages:
1. `tests/test_stage0_6_8_provisioning_remediation.py`: 10 passed
2. `tests/test_rollback_state_safety.py`: 7 passed
3. `tests/test_stage0_6_9_per_task_identity_assessment.py`: 17 passed
4. `tests/test_stage0_6_10_serialized_security_audit.py`: 20 passed
5. `tests/test_stage0_6_11_serialized_boundary_remediation.py`: 26 passed
6. `tests/test_stage0_6_12_security_boundary_closure.py`: 22 passed

**Cumulative Regression Total:** **102 passed in 44.53s (0 failures, exit code 0)**.

---

## 7. Empirical Evidence Classification Ledger

| Evidence Item / Capability | Mandatory Classification Label | Verification Method | Status |
| :--- | :--- | :--- | :--- |
| Kernel Byte-Range Locking (Offset 1024) | `PROVEN BY DISPOSABLE WINDOWS TEST` | `msvcrt.locking` on Windows kernel, subproc crash test | VERIFIED |
| Multi-Thread Lock Contention & Thread Identity | `PROVEN BY DISPOSABLE WINDOWS TEST` | `threading.Thread` contention & release rejection | VERIFIED |
| Unbuffered Metadata Read (< 1024 bytes) | `PROVEN BY DISPOSABLE WINDOWS TEST` | `os.read(fd, 512)` under active kernel byte lock | VERIFIED |
| Child Explicit ACE Purging via `/reset` | `PROVEN BY DISPOSABLE WINDOWS TEST` | Disposable NTFS directory, explicit child ACE reset | VERIFIED |
| Recursive Child DACL Audit | `PROVEN BY DISPOSABLE WINDOWS TEST` | Deep directory walk auditing icacls on every child | VERIFIED |
| Reparse Point / Junction Unlinking | `PROVEN BY DISPOSABLE WINDOWS TEST` | Simulated directory junction safely unlinked | VERIFIED |
| HKCU\\Environment Mutable Persistence | `PROVEN BY DISPOSABLE WINDOWS TEST` | `winreg` SetValueEx in disposable test scenario C.1 | REPRODUCED & CHARACTERIZED |
| Process Environment Whitelisting | `PROVEN BY DISPOSABLE WINDOWS TEST` | Subprocess env inspection | VERIFIED |
| Python Launcher (`py.exe`) Hardening | `PROVEN BY DISPOSABLE WINDOWS TEST` | Argument transformation inspection | VERIFIED |
| Python Tool Wrapper Rewriting (`pytest`) | `PROVEN BY DISPOSABLE WINDOWS TEST` | Module execution rewriting with `-s -E` | VERIFIED |
| In-Worktree Untrusted Binary Rejection | `PROVEN BY DISPOSABLE WINDOWS TEST` | Path traversal check rejecting custom binary | VERIFIED |
| Local Git Hooks Override (`-c core.hooksPath=NUL`) | `PROVEN BY DISPOSABLE WINDOWS TEST` | Disposable Git repo with poisoned hooksPath | VERIFIED |
| Job Object Invalid Handle Exception | `PROVEN BY DISPOSABLE WINDOWS TEST` | Handle closed test asserting `RuntimeError` | VERIFIED |
| Double Drainage Verification | `PROVEN BY DISPOSABLE WINDOWS TEST` | Timing window verification in `sanitize_task_boundary` | VERIFIED |
| Multi-Tool Cache Redirection (npm, cargo, ccache) | `PROVEN BY DISPOSABLE WINDOWS TEST` | Environment dictionary path verification | VERIFIED |
| Live Distinct Windows Token Execution (`aeo-worker`) | `REQUIRES ELEVATED VALIDATION` | Real account absent; Option B unprovisioned | UNQUALIFIED |

---

## 8. Residual Risks & Architectural Boundaries

1. **Persistent Registry Modification under Shared Worker SID:**
   As demonstrated in Scenario C.1, a standard user token on Windows retains native write permission to its own `HKEY_CURRENT_USER\Environment` and registry hive (`NTUSER.DAT`). While AEO's process-level environment whitelist and Python/Git flags prevent our managed tools from consuming these keys, ANY generic Windows application or library that reads `HKCU` directly can be influenced by previous tasks. True mitigation requires either:
   - A distinct ephemeral Windows account per task (infeasible on Windows 11 Home due to SAM limits), OR
   - An elevated mandatory user profile / read-only registry ACL lockdown provisioned for `aeo-worker`.
2. **Elevated Orchestrator Privilege Prohibition:**
   The orchestrator must continue running as a standard non-elevated user. If the orchestrator were elevated, worker processes running under the same user (Option A) could inherit administrative tokens or access administrative interfaces.

---

## 9. Final Decision Separation

In accordance with strict qualification standards, four independent decisions are rendered:

### 1. Code Remediation Completeness: `COMPLETE`
All identified source-level vulnerabilities and boundary weaknesses across workspace locking, NTFS ACL isolation, command execution hardening, Job Object containment, and cache isolation have been remediated in the production codebase.

### 2. Disposable Windows Test Qualification: `QUALIFIED`
All 22 qualification scenarios and 102 cumulative regression tests have passed cleanly on Windows 11 Home Single Language Build 26100.

### 3. Real Distinct Windows Identity Qualification: `UNQUALIFIED (REQUIRES ELEVATED VALIDATION)`
The dedicated local account `aeo-worker` does not exist on the host. Execution under a real, distinct security identifier (SID) cannot be proven without provisioning the account, which requires elevated administrator privileges and operator consent.

### 4. Production Provisioning Readiness: `UNPROVISIONED / PENDING OPERATOR AUTHORIZATION`
The codebase, configuration, and provisioning scripts are fully remediated, auditable, and fail-closed. However, Option B remains unprovisioned and inactive until explicit operator authorization is granted.

---

## 10. Stage 0.6.12 Final Verdict

```
SECURITY_BOUNDARY_CLOSURE_COMPLETE_FOR_INDEPENDENT_REVIEW
```
*(The source-level gaps identified in Stage 0.6.11 have been remediated in the codebase, confirmed via 22 disposable Windows adversarial scenarios, and verified across a 102-test regression matrix. Host safety invariants remain strictly preserved.)*
