# AEO Stage 0.6.13 — Security Findings & Decision Summary

**Target:** Autonomous Engineering Orchestrator (AEO)  
**Date:** November 10, 2026  
**Stage:** 0.6.13  
**Architecture:** Candidate E (Single-Worker, Strictly Serialized Execution with Job Object Confinement)  
**Host Platform:** Windows 11 Home Single Language (Build 26100.1882, x86_64, NTFS, Python 3.11.5)  

---

## 1. Executive Decision Summary

Stage 0.6.13 evaluated whether AEO's single-worker serialized execution model can safely prevent cross-task compromise and persistence inheritance.

All identified implementation vulnerabilities across NTFS ACLs, command resolution, process containment, cache redirection, and state machine transitions have been successfully remediated and empirically verified on the native Windows 11 host.

### The Four Separate Decisions

| Evaluation Dimension | Decision | Rationale |
|---|---|---|
| **Code Remediation Completeness** | **`COMPLETE`** | All identified implementation defects, bypasses, and edge cases across `acl_manager.py`, `worker_launcher.py`, `lock.py`, and `job_object.py` are resolved and committed. |
| **Disposable Windows Test Qualification** | **`QUALIFIED`** | All 23 newly authored Stage 0.6.13 tests and 95 cumulative regression tests passed cleanly on Windows 11 NTFS host (**118 of 118 passed, 100% pass rate in 42.93s**). |
| **Real Distinct Windows Identity Qualification** | **`UNQUALIFIED_REQUIRES_ELEVATED_VALIDATION`** | Production account `aeo-worker` remains unprovisioned under unprivileged constraints. Full OS token isolation between distinct security principals requires elevated provisioning to qualify. |
| **Production Provisioning Readiness** | **`UNPROVISIONED_PENDING_OPERATOR_AUTHORIZATION`** | Operating posture remains Option A Active. Option B provisioning script remains unexecuted. Awaiting human operator review and explicit authorization. |

### Final Qualification Verdict

# **`SECURITY_QUALIFICATION_COMPLETE_FOR_INDEPENDENT_REVIEW`**

---

## 2. Key Forensic Findings & Remediation Matrix

### Workstream A: Persistent Worker Profile & Registry State
- **Finding:** On Windows, a standard user token possesses native write permissions to `HKCU\Environment` and its own profile folder (`%USERPROFILE%`). Registry keys and profile droppers written by Task A persist across processes running under the same SID.
- **Remediation:** In `src/runtime/worker_launcher.py`, `get_hardened_worker_env()` completely isolates managed subprocesses by deriving environment blocks strictly from a clean whitelist, discarding all ambient and user registry environment variables.
- **Verification:** Verified via `test_A01` through `test_A04`.

### Workstream B: Complete NTFS Effective Access & Inheritance Model
- **Finding:** Prior worktree isolation logic only stripped root inheritance and removed `worker_user` and `BUILTIN\Users`. Deeply nested child files retaining explicit ACEs or ACEs granted to `Authenticated Users` / `INTERACTIVE` remained accessible to subsequent worker tasks.
- **Remediation:** In `src/policies/acl_manager.py:isolate_retained_worktree()`, added recursive child DACL reset (`icacls <task_dir>\* /reset /T /C /Q`), added `Authenticated Users` and `INTERACTIVE` to `/remove:g`, and added a recursive DACL verification walk.
- **Verification:** Verified via `test_B01` through `test_B05`.

### Workstream C: Process Creation, Job Object Boundary & Handle Validation
- **Finding:** A compromised task could attempt background persistence via process breakaway, or exploit closed Job Object handles during cleanup.
- **Remediation:** Configured Win32 Job Object with `KILL_ON_JOB_CLOSE` and `DIE_ON_UNHANDLED_EXCEPTION`, rejecting breakaway flags. In `sanitize_task_boundary()`, added handle validity assertions and a double-checked two-pass process drainage loop with delays.
- **Verification:** Verified via `test_C01` through `test_C04`.

### Workstream D: Git, Python & General Command Execution Hardening
- **Finding:** Attackers could evade hardening via versioned Python executables (`python3.11`), Windows py launcher (`py -3.11`), shell AutoRun scripts (`cmd.exe /c`), or repository hooks (`.git/hooks`).
- **Remediation:** In `src/runtime/worker_launcher.py`, added regex-based Python command normalization, injected `-s -E`, added `/d` switch to `cmd.exe /d /c` to disable AutoRun, injected `-c core.hooksPath=NUL` on git commands, and strictly rejected in-worktree executables.
- **Verification:** Verified via `test_D01` through `test_D04`.

### Workstream E: Cross-Task Cache & Shared State Directory Isolation
- **Finding:** Build and package managers (`pip`, `npm`, `yarn`, `cargo`, `ccache`) default to user profile directories, allowing wheel/crate poisoning across tasks.
- **Remediation:** Explicitly redirected all tool cache variables inside the task-specific worktree directory (`.cache`, `.cargo`, `.tmp`). Enforced recursive cache purging in `sanitize_task_boundary()`.
- **Verification:** Verified via `test_E01` through `test_E03`.

### Workstream F: Serialization & Task Boundary State Machine
- **Finding:** A race condition or crash during task boundary cleanup could leave a worktree unlocked or dirty state accessible to a subsequent task.
- **Remediation:** Enforced Win32 kernel byte locking on `.aeo/workspace.lock` with unbuffered metadata reads and thread identity ownership. Enforced fail-closed abort if sanitization fails.
- **Verification:** Verified via `test_F01` through `test_F03`.

---

## 3. Host Invariant Verification Record

All tests and remediations adhered strictly to the immutable safety constraints:
- `aeo-worker` local user account: **ABSENT**
- `seclogon` service: **MANUAL & STOPPED**
- Option A operating posture: **ACTIVE**
- Option B provisioning: **UNPROVISIONED**
- Elevated commands executed: **ZERO**
- Production ACLs / credentials modified: **ZERO**

---

## 4. Recommendations for Human Security Officer / Operator

1. **Retain Option A in Production Today:**  
   Option A remains fully operational, fail-closed, and secure for single-user interactive use.
2. **Prior to Option B Activation:**  
   When operator authorizes Option B provisioning:
   - Execute `scratch/provision_aeo_worker.ps1` with Administrator privileges.
   - Run elevated verification to confirm `CreateProcessWithLogonW` token isolation under the real `aeo-worker` SID.
   - Consider configuring a Mandatory User Profile (`NTUSER.MAN`) for `aeo-worker` to provide OS-level user registry write immunity.
