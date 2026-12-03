# AEO Stage 0.6.10 — Executive Security Findings & Decision Summary

**Date:** November 6, 2026  
**Evaluation Role:** Senior Windows Security Architect, Python Runtime Engineer & Adversarial Security Auditor  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Evaluation Target:** Candidate E (Dedicated Single Worker Account with Serialized Execution)  
**Selected Verdict:** **`SERIALIZED_BOUNDARY_CONDITIONALLY_ACCEPTABLE`**  

---

## 1. Executive Summary

Stage 0.6.10 evaluated whether AEO's proposed single-worker, serialized execution model (Candidate E) can safely prevent a compromised task from influencing subsequent tasks, the host environment, or the canonical repository on **Windows 11 Home Single Language**.

Through static code inspection and an automated 20-scenario adversarial test suite (`tests/test_stage0_6_10_serialized_security_audit.py`), the security audit established:

1. **Host & Canonical Boundary is Fully Proven:** The worker account cannot mutate the canonical `.git` repository, decrypt orchestrator DPAPI credentials, access the Ed25519 signing key, or breach the isolated import quarantine staging in `%TEMP%`.
2. **Win32 Job Object Containment is Fully Proven:** The kernel terminates all worker processes and child trees upon task completion, cancellation, or orchestrator crash (`kill_on_close = True`).
3. **Cross-Task Temporal Isolation is Structurally Flawed (P0):** Because all tasks execute sequentially under the same Windows account (`aeo-worker`), directory ACLs do not protect dormant worktrees from subsequent tasks. Furthermore, persistent user-profile artifacts (`~/.gitconfig`, `sitecustomize.py`, `HKCU\Environment`, shared pip cache) can be poisoned by Task A to hijack Task B.
4. **Runtime Concurrency Locking is Unenforced (P0):** `ProcessWorkspaceLock` exists but is never acquired during execution, leaving the system vulnerable to accidental concurrent orchestrator processes.

---

## 2. Proven vs. Unproven Guarantees

### What is PROVEN
- **Host Integrity:** Host secrets, signing keys, and DPAPI files are inaccessible to the worker (`icacls` DACL hardening verified).
- **Canonical Protection:** Worker is restricted to its task clone; direct push/fetch to canonical `.git` is blocked.
- **Process Containment:** Win32 Job Object with `kill_on_close = True` kills detached worker process trees and blocks `CREATE_BREAKAWAY_FROM_JOB`.
- **Import Quarantine:** Ingestion occurs in orchestrator's `%TEMP%`, completely isolated from worker access.
- **Crash Recovery:** Graph reconciliation detects stale `ACTIVE` runs and transitions them to `FAILED`. Reparse points/junctions are safely unlinked without deleting target directories.

### What is STRUCTURALLY FLAWED / UNPROVEN
- **Dormant Worktree Isolation:** Tasks retained for diagnostic review (`PRUNE_COMPLETED` policy) remain writable by `aeo-worker`. A subsequent task can read confidential data or tamper with code awaiting human review.
- **User Profile Sanitization:** Profile-level persistence vectors (`~/.gitconfig` alias/fsmonitor hooks, Python user site-packages, `HKCU\Environment`) are not sanitized between tasks.
- **Runtime Mutual Exclusion:** `ProcessWorkspaceLock` is defined in `src/worktree/lock.py` but never acquired in `OrchestratorService`, making `concurrency = 1` nominal rather than OS-enforced.

---

## 3. Decision on Candidate E

### Is Candidate E Acceptable for Production?
**YES, CONDITIONALLY ACCEPTABLE.**

Candidate E is the only viable architecture on Windows 11 Home Single Language. Full per-task ephemeral accounts (Candidate B) would require elevated UAC credentials for every task creation and deletion, introducing severe operational friction and potential service failures. AppContainer / Low Integrity (Candidate C) breaks Git and Python CLI tools, and Hyper-V Virtualization (Candidate D) is unavailable on Windows 11 Home.

Candidate E can provide robust production isolation provided that **cross-task state sanitization** is enforced at the time boundary between tasks.

---

## 4. Mandatory Pre-Provisioning Requirements (Stage 0.6.11)

Before requesting human operator authorization to run `scratch/provision_aeo_worker.ps1`, the following code and policy remediations must be implemented and verified in Stage 0.6.11:

1. **Enforce Runtime Workspace Locking (P0):**
   - Acquire `ProcessWorkspaceLock` in `OrchestratorService.run_task`, `execute_graph`, and `SingleTaskExecutionLoop`.
2. **Revoke Worker Access to Retained Worktrees (P0):**
   - In `WorktreeManager.cleanup_worktree`, strip `aeo-worker` from the worktree DACL when transitioning to `RETAINED_FOR_DIAGNOSIS`.
3. **Harden Worker Process Launch Environment (P0):**
   - Launch Python with `python.exe -s -E` to ignore user site-packages and `PYTHONSTARTUP`.
   - Set `GIT_CONFIG_GLOBAL=NUL` and `GIT_CONFIG_NOSYSTEM=1` in the worker environment block.
4. **Sanitize Worker Profile Between Tasks (P1):**
   - Clean `C:\Users\aeo-worker\AppData\Local\Temp` and check `~/.gitconfig` for modifications between task runs.
5. **Isolate Pip & Build Caches (P1):**
   - Set `PIP_CACHE_DIR` to a task-specific subdirectory inside `.aeo\worktrees\<task_id>\.cache`.

---

## 5. Host Security Posture Invariants

The current operating posture remains completely unchanged:
- **`aeo-worker` Account:** ABSENT.
- **`seclogon` Service:** Stopped (StartType = Manual).
- **Active Strategy:** Option A.
- **Option B Status:** Unprovisioned.
- **Production Code:** Unmodified.
