# AEO Stage 0.6.18 — Rollback & Disaster Recovery Specification

**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.18  
**Architecture:** Candidate E4R Bounded Worker Pool Rollback & State Reconciliation  
**Target Platform:** Windows 11 Home Single Language  
**Date:** November 10, 2026  

---

## 1. Overview & Principles

The AEO rollback engine (`scratch/rollback_aeo_worker_pool.ps1`) ensures that the host operating system can be cleanly and idempotently restored to its baseline posture (Option A active, Option B unprovisioned) at any time.

### Core Architectural Guarantees:
1. **Idempotence:** Running rollback multiple times, or running rollback when the system is already unprovisioned, succeeds safely without throwing errors.
2. **Partial-Failure Recovery:** If provisioning aborts midway (e.g., after creating `aeo-worker-01` but before `aeo-worker-02`), rollback inspects the journal and local SAM, removing partially created accounts, lingering credentials, and incomplete template directories.
3. **Non-Destructive Scoping:** Reverts ONLY accounts, credentials, and templates matching the exact prefix (`aeo-worker*`) and configured state directories. Preserves all unrelated local user accounts and system configuration.
4. **Process Cleanup Before SAM Deletion:** Queries for running processes owned by pool identities via CIM (`Win32_Process`) and terminates them before attempting account deletion, preventing file-in-use locks on user profiles.

---

## 2. Rollback Execution Sequence

```mermaid
sequenceDiagram
    autonumber
    actor Operator as Elevated Administrator
    participant Script as rollback_aeo_worker_pool.ps1
    participant CIM as Windows WMI/CIM
    participant SAM as Windows Local SAM
    participant FS as Local Filesystem
    participant Journal as provisioning_journal.json

    Operator->>Script: Execute (with -Force if necessary)
    Script->>Script: Verify Administrator Elevation
    Script->>CIM: Enumerate Win32_Process for aeo-worker-XX
    alt Active Processes Found
        Script->>CIM: Stop-Process -Id PID -Force
    end
    loop Each Pool Account (01..03)
        Script->>SAM: Query account existence
        opt Account Exists
            Script->>SAM: net.exe user aeo-worker-XX /delete
        end
    end
    Script->>FS: Remove DPAPI credentials (*.dpapi)
    Script->>FS: Remove Template directories (worker-XX/)
    Script->>Journal: Write state = UNPROVISIONED atomically
    Script-->>Operator: Emit SUCCESS summary
```

---

## 3. Disaster Recovery Scenarios & Handlers

### Scenario 1: Aborted Provisioning (Power Loss or Hard Crash)
- **Symptom:** `provisioning_journal.json` indicates `state: "PROVISIONING"`, with some workers provisioned and others pending.
- **Handler:** The rollback script reads the journal, identifies partially created accounts, queries the local SAM for any orphan accounts matching `aeo-worker*`, deletes the accounts, purges the templates, and writes `state: "UNPROVISIONED"`.

### Scenario 2: Corrupted or Missing Journal File
- **Symptom:** `provisioning_journal.json` is missing or corrupted JSON.
- **Handler:** The rollback script falls back to direct SAM and filesystem scanning: it iterates through `$WorkerPrefix-01` to `$WorkerPrefix-$PoolSize`, checking for their presence in SAM via `net.exe user <name>`. Any existing accounts are deleted, and all credential files in `$CredentialBaseDir` are purged.

### Scenario 3: User Profile File-In-Use Locks
- **Symptom:** `C:\Users\aeo-worker-XX\NTUSER.DAT` is locked by a lingering background process, preventing clean directory removal.
- **Handler:** The rollback script enumerates all running processes whose owner matches the target username via CIM/WMI and issues forceful process termination (`Stop-Process -Force`) before removing the account or files.

---

## 4. Rollback Verification Checklist

Following rollback execution, the operator or automated test verifies:
- [ ] `net user aeo-worker-01` returns `ERROR 2221 (The user name could not be found)`.
- [ ] `net user aeo-worker-02` returns `ERROR 2221`.
- [ ] `net user aeo-worker-03` returns `ERROR 2221`.
- [ ] `scratch/provisioning_state/credentials/` contains zero `.dpapi` files.
- [ ] `scratch/provisioning_state/templates/` contains zero template hives.
- [ ] `scratch/provisioning_state/provisioning_journal.json` records `state: "UNPROVISIONED"`.
- [ ] `Get-Service seclogon` remains `Status: Stopped`, `StartType: Manual`.
