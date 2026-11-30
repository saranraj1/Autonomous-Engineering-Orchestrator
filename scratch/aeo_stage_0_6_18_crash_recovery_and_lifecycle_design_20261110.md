# AEO Stage 0.6.18 — Reliability, Crash Recovery & Lifecycle Management Design

**Date:** November 10, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.18 — Disposable VM Execution Harness Specification  
**Classification:** P0 Execution Trust Boundary — Reliability, Crash Recovery & Teardown  
**Target Architecture:** Durable Journaling with Fail-Closed Quarantine Recovery  

---

## 1. Reliability Philosophy & Core Invariants

In an autonomous engineering system, system crashes, power interruptions, kernel panics, and unexpected process terminations are inevitable. The AEO Disposable VM Harness is designed to be **crash-consistent, leak-proof, and fail-closed**:

1. **Fail-Closed Gate:** An unverified task is never marked completed. A task is marked `TASK_COMPLETED` **only** after output validation passes and the human authorization gate approves it.
2. **Zero Orphaned Hypervisor Processes:** QEMU processes must never persist indefinitely across orchestrator crashes or restarts.
3. **Guaranteed Ephemeral Disk Cleanup:** Stale QCOW2 overlay files and incomplete quarantine staging directories are automatically identified and purged on orchestrator startup.
4. **Durable State Tracking:** Every lifecycle state transition is committed atomically to a durable write-ahead journal (`vm_lifecycle_journal.json`).

---

## 2. The Durable VM Lifecycle Journal

The orchestrator maintains an append-only JSON journal located on the host at `C:\AEO\state\vm_lifecycle_journal.json`.

### 2.1 Journal Entry Schema
```json
{
  "journal_version": "1.0",
  "task_id": "task-01b4c9e8",
  "vm_instance_id": "vm-inst-a77e",
  "qemu_pid": 14280,
  "job_object_name": "AEO_Job_task-01b4c9e8",
  "base_image_path": "C:\\AEO\\images\\base.qcow2",
  "base_image_sha256": "8a3f...",
  "overlay_path": "C:\\AEO\\overlays\\task-01b4c9e8.qcow2",
  "quarantine_staging_path": "C:\\AEO\\quarantine\\task-01b4c9e8",
  "current_state": "TASK_EXECUTING",
  "state_history": [
    {"state": "TASK_RECEIVED", "timestamp": 1794329400.12},
    {"state": "TASK_VALIDATED", "timestamp": 1794329401.05},
    {"state": "BASE_IMAGE_VERIFIED", "timestamp": 1794329402.50},
    {"state": "OVERLAY_CREATED", "timestamp": 1794329403.10},
    {"state": "VM_CONFIGURED", "timestamp": 1794329403.65},
    {"state": "VM_STARTED", "timestamp": 1794329406.80},
    {"state": "TASK_TRANSFERRED", "timestamp": 1794329408.20},
    {"state": "TASK_EXECUTING", "timestamp": 1794329408.95}
  ],
  "last_heartbeat": 1794329450.00,
  "is_active": true
}
```

---

## 3. Comprehensive Crash Scenario Analysis & Recovery Matrix

```mermaid
flowchart TD
    CrashDetected["Orchestrator Startup / Watchdog Trigger"] --> ReadJournal["Read vm_lifecycle_journal.json"]
    ReadJournal --> CheckActive{"Any Task Has is_active == true?"}
    
    CheckActive -->|No| CleanStartup["Normal Orchestrator Startup"]
    CheckActive -->|Yes| InspectPID["Query Recorded QEMU PID & Process Name"]
    
    InspectPID --> IsRunning{"QEMU Process Running?"}
    IsRunning -->|Yes| TerminateProc["Terminate via Job Object / TerminateProcess"]
    IsRunning -->|No| CheckDisk["Inspect Overlay & Quarantine Staging"]
    
    TerminateProc --> CheckDisk
    CheckDisk --> UnlinkFiles["Unlink Disposable Overlay & Delete Staging"]
    UnlinkFiles --> MarkQuarantined["Transition Task to QUARANTINED in Database"]
    MarkQuarantined --> SafeResume["Resume Scheduler in Safe State"]
```

### 3.1 Scenario-by-Scenario Recovery Table

| Crash Scenario | Immediate Manifestation | Orchestrator Detection Mechanism | Recovery & Cleanup Sequence | Final Task Status |
| :--- | :--- | :--- | :--- | :--- |
| **1. Orchestrator crashes during overlay creation** | Partial sparse file on disk (`.qcow2.tmp`). | Startup auditor finds unreferenced `.tmp` files in `C:\AEO\overlays\`. | Delete partial overlay file; clear staging lock. | `OVERLAY_CREATION_FAILED` $\to$ `QUARANTINED` |
| **2. QEMU fails during startup (e.g. WHPX init error)** | QEMU process exits immediately with non-zero exit code. | Orchestrator process monitor catches exit code $< 5$s from launch. | Read QEMU stderr; unlink overlay; release Job Object. | `VM_START_FAILED` $\to$ `QUARANTINED` |
| **3. Guest freezes or kernel panics** | Virtio-serial `HEARTBEAT` stops arriving. | Host Watchdog timer expires (no heartbeat for 30s). | Issue `TerminateJobObject`; unlink overlay; preserve logs. | `GUEST_UNRESPONSIVE` $\to$ `QUARANTINED` |
| **4. Host broker crashes or pipe disconnects** | Named pipe read returns `ERROR_BROKEN_PIPE`. | Broker event loop catches Win32 pipe exception. | Terminate QEMU process via Job Object; unlink overlay. | `BROKER_FAILURE` $\to$ `QUARANTINED` |
| **5. Host loses power during task execution** | Abrupt machine reboot; orchestrator and QEMU terminate simultaneously. | On reboot, startup auditor discovers journal with `is_active == true`. | Inspect PID (dead); unlink residual overlay; mark task quarantined. | `QUARANTINED` (Fail-Closed) |
| **6. QEMU process survives orchestrator crash (Orphan)** | Background QEMU consumes CPU on host after orchestrator dies. | Job Object `kill_on_close` terminates process automatically; startup auditor double-checks PID. | Startup auditor checks if PID is running `qemu-system-x86_64.exe` and calls `TerminateProcess` if found. | `FORCED_TERMINATION` $\to$ `QUARANTINED` |
| **7. Guest shuts down unexpectedly during execution** | QEMU exits before `EXECUTION_COMPLETE` verb is received. | Host process wait returns unexpected exit code. | Flag incomplete task; purge staging directory; delete overlay. | `VM_CRASHED` $\to$ `QUARANTINED` |
| **8. Overlay remains after a crash** | Stale `.qcow2` files consuming storage on `C:\`. | Startup auditor compares active task IDs with files in `C:\AEO\overlays\`. | Safely unlink and shred all unreferenced overlay files. | Cleaned up |
| **9. Output archive transfer interrupted** | Partial `.tar.gz` archive in quarantine staging. | Checksum verification fails; chunk count mismatch. | Discard partial archive; purge staging directory; delete overlay. | `BROKER_FAILURE` $\to$ `QUARANTINED` |
| **10. Host output validation fails** | Traversal `..`, symlinks, or regression test failure detected. | Host quarantine scanner or verification engine returns failure code. | Quarantine changes; notify human operator; retain diff for forensics. | `RESULT_VALIDATION_FAILED` $\to$ `QUARANTINED` |
| **11. VM shutdown hangs (ACPI ignore)** | Guest fails to power down within 15s of `REQUEST_SHUTDOWN`. | Shutdown timer expires in orchestrator. | Forcefully call `TerminateJobObject`; verify PID termination. | `FORCED_TERMINATION` $\to$ `OVERLAY_DISCARDED` |
| **12. Overlay deletion fails (Win32 lock)** | Win32 `ERROR_SHARING_VIOLATION` on unlinking overlay. | Retry loop with exponential backoff fails after 5 attempts. | Mark overlay path in `quarantine_orphans.json` for deferred background deletion; alert operator. | `CLEANUP_FAILED` $\to$ `QUARANTINED` |

---

## 4. Startup Recovery Engine Specification

When the AEO host orchestrator boots, the `VMCrashRecoveryManager` executes the following pre-flight sweep:

1. **Scan `vm_lifecycle_journal.json`:** Locate any record where `is_active == true` or `current_state != TASK_COMPLETED`.
2. **Process Sweeping:**
   - For each active record, check if `qemu_pid` exists in Windows process table via `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)`.
   - If process is running, verify image name equals `qemu-system-x86_64.exe`.
   - Terminate orphan process tree via Win32 API `TerminateProcess`.
3. **Storage Sweeping:**
   - Scan `C:\AEO\overlays\` for `.qcow2` files not belonging to a completed task.
   - Securely unlink all orphaned overlays.
   - Scan `C:\AEO\quarantine\` for unverified staging directories; purge temporary files.
4. **Durable Ledger Update:**
   - Update journal records to `current_state: QUARANTINED`, `is_active: false`.
   - Log crash recovery audit event with timestamp and PID details.
