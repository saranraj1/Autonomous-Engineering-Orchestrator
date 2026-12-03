# AEO Stage 0.6.15 — Worker Identity Operational Model

**Classification:** System Architecture Specification & Operational Runbook  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.15  
**Target Platform:** Windows 11 Home Single Language (OS Build 26100.1882, x86_64, NTFS)  
**Architecture:** Candidate E4R — Bounded Worker Identity Pool with Identity Quarantine and Trust Reset  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Date:** November 10, 2026  

---

## 1. Executive Summary & Operational Invariants

This document specifies the end-to-end **Operational Model** for Candidate E4R in the Autonomous Engineering Orchestrator (AEO).

Candidate E4R establishes an operating model designed around four foundational invariants:
1. **Zero Runtime Elevation:** After initial host setup, daily orchestration runs entirely within an unprivileged standard user token. No UAC prompts, administrator privileges, or elevated sessions are ever required during normal operation.
2. **Mutual Exclusion & Single Concurrency:** To guarantee deterministic resource bounds and eliminate race conditions on workstation hardware, exactly one task executes at any given time (`concurrency = 1`).
3. **Fail-Closed Sanitization & Quarantine:** If any worker execution leaves residual processes, locked files, dirty hives, or unhandled exceptions, the affected identity transitions to `QUARANTINED` and is immediately removed from the active allocation pool.
4. **Durable Atomic State Tracking:** Every identity state transition is journaled to disk using atomic write-and-replace before any action is initiated, enabling deterministic crash recovery.

---

## 2. Initial Elevated Provisioning Specification

Initial setup is a one-time administrative action performed by the human operator using an elevated PowerShell script (`provision_aeo_worker_pool.ps1`).

```mermaid
sequenceDiagram
    autonumber
    actor Admin as System Administrator (Elevated)
    participant Script as provision_aeo_worker_pool.ps1
    participant WinOS as Windows OS (SAM / SecLogon / NTFS)
    participant DPAPI as Windows DPAPI (Orchestrator Context)
    participant Journal as identity_journal.json

    Admin->>Script: Execute with Administrator Privileges
    Script->>WinOS: Create local accounts (aeo-worker-01..03)
    Script->>WinOS: Exclude from Administrators; Add to BUILTIN\Users
    Script->>WinOS: Set random 32-char high-entropy passwords
    Script->>WinOS: Set Secondary Logon (seclogon) to 'Manual'
    Script->>WinOS: Apply Discrete Deny ACE to Canonical Repo
    Script->>DPAPI: Encrypt passwords under Orchestrator User Token
    Script->>Journal: Initialize identity_journal.json (All AVAILABLE)
    Script-->>Admin: Provisioning Complete (Exit Elevation)
```

### 2.1 Provisioning Checklist
- **Account Generation:** Create $N = 3$ local standard user accounts:
  - `aeo-worker-01`
  - `aeo-worker-02`
  - `aeo-worker-03`
- **Security Hardening:**
  - `PasswordNeverExpires = True`
  - `UserCannotChangePassword = True`
  - Excluded from `Administrators` group.
- **Service Configuration:**
  - Set `seclogon` service startup type to `Manual` (allows unprivileged orchestrator to invoke `CreateProcessWithLogonW`).
- **Canonical Repository Access Deny:**
  - Apply `NTFS_DISCRETE_DENY_MASK` (`0x00010046`) for each worker SID on the canonical repository directory.
- **Credential Storage:**
  - Store encrypted credentials in `config/credentials/worker_identities.enc` using Windows DPAPI user-scoped encryption.

---

## 3. Worker Identity Allocation & State Machine

### 3.1 Identity Pool Sizing & Selection Algorithm

AEO maintains a bounded pool of $N=3$ pre-provisioned identities:
- **Selection Policy:** Round-robin with health filtering.
- **Filtering Rule:** An identity is eligible for selection if and only if its state in `identity_journal.json` is `AVAILABLE`.
- **Exclusion Rule:** Any identity in `RESERVED`, `RUNNING`, `TERMINATING`, or `QUARANTINED` is excluded.
- **Pool Exhaustion:** If zero identities are `AVAILABLE`, the orchestrator raises `WorkerPoolExhaustedError` and aborts the task queue.

```mermaid
stateDiagram-v2
    [*] --> AVAILABLE
    AVAILABLE --> RESERVED: Orchestrator reserves identity
    RESERVED --> RUNNING: Process spawned & assigned to Job
    RUNNING --> TERMINATING: Task completes / times out
    TERMINATING --> CLEANUP_VERIFICATION: Job drained & handles closed
    CLEANUP_VERIFICATION --> AVAILABLE: Sanitization passed
    CLEANUP_VERIFICATION --> QUARANTINED: Sanitization failed
    QUARANTINED --> AVAILABLE: Operator manual reset
```

### 3.2 State Definitions

| State | Definition | Permitted Operations |
| :--- | :--- | :--- |
| **`AVAILABLE`** | Clean, idle, and verified free of persistent state. | Can be reserved by orchestrator for a new task. |
| **`RESERVED`** | Bound to a pending task; worktree ACL being configured. | Cannot be allocated to any other task. |
| **`RUNNING`** | Worker process tree actively executing inside Job Object. | Monitor process tree; stream logs; await completion. |
| **`TERMINATING`** | Process exit detected; Job Object draining and killing tree. | Wait for active process count to reach zero. |
| **`CLEANUP_VERIFICATION`** | Boundary sanitizer verifying zero processes, ACLs, caches, hives. | Execute 5-point post-execution sanitization checklist. |
| **`QUARANTINED`** | Sanitization failed or residual state detected; identity offline. | Excluded from pool; requires operator manual intervention. |

---

## 4. Task Execution & Containment Flow

The end-to-end task execution lifecycle follows a strict sequence:

```mermaid
sequenceDiagram
    autonumber
    participant Orch as AEO Orchestrator (Standard User)
    participant Journal as identity_journal.json
    participant ACL as ACL Manager (icacls)
    participant Launcher as Process Launcher (advapi32)
    participant Job as Win32 Job Object
    participant Worker as Worker Process (aeo-worker-XX)

    Note over Orch: Task Triggered
    Orch->>Journal: Acquire ProcessWorkspaceLock
    Orch->>Journal: Select & Mark Identity 'RESERVED'
    Orch->>ACL: Provision Task Worktree DACL for aeo-worker-XX
    Orch->>Launcher: Decrypt Password via DPAPI
    Orch->>Job: Create Win32 Job Object (KillOnClose=True)
    Launcher->>Worker: advapi32.CreateProcessWithLogonW
    Launcher->>Launcher: Wipe Plaintext Password Buffer (ctypes.memset)
    Orch->>Job: AssignProcessToJobObject(hJob, hProcess)
    Orch->>Journal: Mark Identity 'RUNNING'
    Worker->>Worker: Execute Engineering Workload (Build / Test)
    Worker-->>Orch: Process Exits (Success / Error / Timeout)
    Orch->>Journal: Mark Identity 'TERMINATING'
    Orch->>Job: TerminateJobObject & Verify Zero Processes
    Orch->>Job: CloseHandle(hJob)
    Note over Orch: Sanitization & Verification Phase
```

### 4.1 Execution Invariants
1. **DPAPI In-Memory Lifetime:** Plaintext passwords exist in memory for < 5 milliseconds and are wiped via `ctypes.memset` immediately following the `CreateProcessWithLogonW` call.
2. **Breakaway Denial:** The Job Object explicitly disallows `JOB_OBJECT_LIMIT_BREAKAWAY_OK`. Any child process spawned with breakaway flags is denied by the Windows kernel.
3. **Working Directory & Caches:** Working directory is strictly the isolated task worktree (`worktrees/task-XXX`). Environment variables force all build caches into task-local paths.

---

## 5. Teardown, Sanitization & Reset Protocol

Upon task termination, the orchestrator executes the **5-Point Boundary Sanitization Checklist**:

1. **Kernel Process Drainage Verification:**
   - Query Job Object to verify active process count is 0.
   - Execute Windows Toolhelp32 snapshot to verify no processes owned by the worker SID remain active.
2. **Task Worktree Quarantine / Cleanup:**
   - If task succeeded: Remove worktree directory after fetching commits to quarantine ref.
   - If task failed: Invoke `isolate_retained_worktree` to strip all worker Modify ACEs and purge `BUILTIN\Users`.
3. **NTFS Junction & Reparse Point Neutralization:**
   - Scan task directory for reparse points and directory junctions.
   - Safely unlink junctions using `unlink_directory_junction` without traversing into target directories.
4. **Task Cache Directory Deletion:**
   - Recursively delete task-specific cache directories (`PIP_CACHE_DIR`, `CARGO_HOME`, `npm_config_cache`).
5. **Worker Profile & Registry Hive Unload Check:**
   - Query `HKEY_USERS\<Worker-SID>` to verify user registry hive is unloaded.
   - If locked files or active hive keys persist, trigger quarantine.

---

## 6. Quarantine Management & Remediation Procedures

### 6.1 Quarantine Triggers
An identity is immediately marked `QUARANTINED` if:
- Process drainage fails to reach 0 within 5.0 seconds.
- A lingering process owned by the worker SID is detected on the host.
- A locked file or unremovable directory is detected in the task worktree.
- A reparse point cannot be safely unlinked.
- The worker registry hive remains locked after process termination.
- An unhandled exception occurs in the orchestrator during task execution.

### 6.2 Operator Remediation Runbook
When an identity is quarantined:
1. Orchestrator logs a critical alert to `logs/security_alerts.log`.
2. The remaining $N-1$ identities continue servicing subsequent tasks.
3. To restore a quarantined identity, an administrator runs:
   ```powershell
   # Elevated Operator Shell
   powershell -ExecutionPolicy Bypass -File scratch/reset_quarantined_worker.ps1 -WorkerName "aeo-worker-01"
   ```
4. The script:
   - Terminates any residual worker processes.
   - Unloads the `NTUSER.DAT` hive if mounted.
   - Purges the worker's `%TEMP%` directory.
   - Resets the identity state to `AVAILABLE` in `identity_journal.json`.

---

## 7. Crash Recovery & Journal Invariants

### 7.1 Atomic Write-and-Replace
All updates to `identity_journal.json` are executed using an atomic replacement pattern:
1. Serialize updated state to temporary file `identity_journal.json.tmp`.
2. Flush and sync buffer to physical disk.
3. Replace original file via `os.replace` (atomic Win32 `MoveFileExW` with `MOVEFILE_REPLACE_EXISTING`).

### 7.2 Startup Reconciliation Protocol
When the AEO orchestrator initializes:
1. Acquire `ProcessWorkspaceLock` on the repository root.
2. Read `identity_journal.json`.
3. If any worker is marked `RUNNING` or `TERMINATING` (indicating an orchestrator crash during execution):
   - Terminate any running processes matching the worker SID.
   - Isolate any uncleaned worktrees.
   - Transition the worker to `QUARANTINED` (fail-closed recovery).
   - Write updated journal.
4. Log recovery actions and resume queue processing with remaining `AVAILABLE` workers.

---

## 8. Unattended Operation & Monitoring

### 8.1 Health Metrics & Telemetry
The orchestrator maintains continuous runtime metrics in `metrics/identity_pool_health.json`:
- `total_workers`: Total configured pool size ($N=3$).
- `available_workers`: Count of clean, ready workers.
- `quarantined_workers`: Count of offline workers.
- `total_tasks_executed`: Cumulative tasks run.
- `quarantine_events_total`: Total quarantine triggers.

### 8.2 Operational Safeguards Summary
- **No Shared SIDs:** Sequential tasks never run under the same SID back-to-back.
- **Fail-Closed:** Any ambiguity or error removes the identity from service.
- **Zero Operator Fatigue:** Normal clean tasks recycle automatically in < 200 milliseconds.
