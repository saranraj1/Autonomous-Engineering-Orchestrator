# AEO Stage 0.6.17 — Seven-State Worker Lifecycle Specification

**Classification:** System Architecture & Formal State Machine Specification  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.17  
**Platform:** Windows 11 Home Single Language (OS Build 26100.1882, x86_64, NTFS)  
**Python Runtime:** CPython 3.11.5  
**Candidate Architecture:** E4R — Bounded Worker Identity Pool ($N = 3$)  
**Date:** November 10, 2026  

---

## 1. Executive Summary

Stage 0.6.15 introduced a 6-state finite-state machine (`AVAILABLE`, `RESERVED`, `RUNNING`, `TERMINATING`, `CLEANUP_VERIFICATION`, `QUARANTINED`). Under that model, any profile mutation or residual lock immediately transitioned the identity to `QUARANTINED`, permanently excluding it from the pool.

Stage 0.6.17 extends the model to **7 formal lifecycle states**, introducing the **`RESETTING`** state to coordinate automated offline hive restoration and profile directory sanitization:

```mermaid
stateDiagram-v2
    [*] --> UNPROVISIONED
    UNPROVISIONED --> AVAILABLE: One-Time Provisioning
    AVAILABLE --> RESERVED: reserve_worker(task_id)
    RESERVED --> RUNNING: mark_running(worker_id)
    RUNNING --> TERMINATING: Task Exit / Timeout / Cancel
    TERMINATING --> CLEANUP_VERIFICATION: Job Object Process Drainage
    
    CLEANUP_VERIFICATION --> AVAILABLE: Clean Profile & Worktree
    CLEANUP_VERIFICATION --> RESETTING: Dirty Profile (Mutations Detected)
    CLEANUP_VERIFICATION --> QUARANTINED: Unkillable Process / Unclean Worktree
    
    RESETTING --> AVAILABLE: Successful Template Restore & Verified SHA-256
    RESETTING --> QUARANTINED: Locked Hive / Corrupted Template / Helper Timeout
    
    QUARANTINED --> AVAILABLE: Operator Elevated Recovery & Re-baseline
```

---

## 2. State Definitions & Invariants

| State | Invariant & Permitted Operations | Entry Trigger | Exit Conditions |
| :--- | :--- | :--- | :--- |
| **`UNPROVISIONED`** | Account does not exist in local SAM; credential uninitialized. | Host initialization. | Elevated provisioning script executed. |
| **`AVAILABLE`** | Profile verified pristine; 0 processes active; worktree detached. | Successful task completion or verified reset. | Reserved for an incoming task (`reserve_worker`). |
| **`RESERVED`** | Identity bound to `current_task_id`; worktree ACL assigned. | Task scheduler allocation. | Transition to `RUNNING` on process spawn. |
| **`RUNNING`** | Active processes executing inside `WindowsJobObject`. | Process spawn via `CreateProcessWithLogonW`. | Task finishes, fails, or times out. |
| **`TERMINATING`** | Job Object terminating all child processes (`kill_on_close`). | Task completion or watchdog abort. | Active process count confirmed = 0. |
| **`CLEANUP_VERIFICATION`** | Auditing process counts, worktree caches, and profile integrity. | Double-drainage confirmation. | Route to `AVAILABLE`, `RESETTING`, or `QUARANTINED`. |
| **`RESETTING`** | Restoring template hive (`NTUSER.DAT.clean`) and purging temp. | Profile contamination detected. | Route to `AVAILABLE` (success) or `QUARANTINED` (fail). |
| **`QUARANTINED`** | Identity locked out permanently; excluded from pool. | Unkillable lock, corrupt hive, or crash. | Operator manual elevated re-baseline. |

---

## 3. Atomic Journal Durability & Crash Recovery

All lifecycle transitions are recorded atomically in `identity_journal.json`:
1. **Atomic Write-and-Replace:** The journal is written to a temporary file (`identity_journal.json.tmp_<pid>_<ts>`), flushed to disk via `os.fsync`, and replaced using `os.replace`.
2. **Startup Crash Recovery:**
   - On orchestrator startup, `reconcile_on_startup()` inspects `identity_journal.json`.
   - Any identity discovered in an uncommitted active state (`RUNNING`, `TERMINATING`, or `RESETTING`) is immediately transitioned to `QUARANTINED`:
     ```python
     w.state = WorkerIdentityState.QUARANTINED
     w.quarantine_reason = f"Startup crash recovery: worker was in uncommitted state {w.state.value}"
     ```
   - This prevents an interrupted reset or partially-drained worker from ever being assigned to subsequent tasks.
