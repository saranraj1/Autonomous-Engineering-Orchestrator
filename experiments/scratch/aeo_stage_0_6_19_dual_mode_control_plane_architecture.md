# AEO Stage 0.6.19 — Dual-Mode Control Plane Architecture Specification

**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.19  
**Architecture:** Dual-Mode Control Plane (Option A Standard User vs Option B Bounded Worker Pool)  
**Target Platform:** Windows 11 Home Single Language (OS Build 26100.1882, x86_64, NTFS)  
**Date:** November 11, 2026  
**Status:** QUALIFIED & INTEGRATED INTO PRODUCTION CONTROL PLANE  

---

## 1. Executive Summary

Stage 0.6.19 bridges AEO's core control plane (`SingleTaskExecutionLoop`, `GraphExecutionScheduler`, `WorktreeManager`, `OrchestratorService`) with the Candidate E4R Bounded Worker Pool lifecycle manager (`ProfileResetManager`, `WorkerIdentityRecord`, `WorkerIdentityState`).

The core control plane now natively supports **Dual-Mode Execution**:
1. **Mode A (`OPTION_A_STANDARD_USER`):** Active by default on unprovisioned hosts. Tasks execute under the operator's standard non-elevated Windows account (`tamil`), isolated via task-specific Git worktrees, process Job Object containment (`kill_on_close = True`), and strict command allowlists.
2. **Mode B (`OPTION_B_BOUNDED_POOL`):** Automatically activated when an operator provisions the $N = 3$ bounded worker pool (`aeo-worker-01..03`). Tasks dynamically acquire an available worker identity, bind task worktrees to the worker's SID via discrete NTFS DACLs, monitor user profile mutations, and execute automated offline profile resets (`NTUSER.DAT.clean`) upon task completion.

```mermaid
flowchart TD
    subgraph ControlPlane ["AEO Production Control Plane"]
        Scheduler["GraphExecutionScheduler"]
        Loop["SingleTaskExecutionLoop"]
        Bridge["WorkerPoolExecutionBridge<br/>(Auto-detects Mode)"]
    end

    subgraph ModeSelection ["Execution Mode Resolution"]
        ModeA["Mode A: Option A Standard User<br/>(Unprovisioned Fallback)<br/>- Job Object Containment<br/>- In-Process Confinement"]
        ModeB["Mode B: Option B Candidate E4R<br/>(Provisioned Worker Pool)<br/>- N=3 SIDs: aeo-worker-01..03<br/>- Discrete Worktree DACLs<br/>- DPAPI Credential Vault<br/>- 7-State Profile Reset FSM"]
    end

    subgraph Lifecycle ["Task Lifecycle & Teardown"]
        Acquire["acquire_worker(task_id)<br/>State: AVAILABLE -> RESERVED -> RUNNING"]
        Worktree["allocate_worktree(worker_user)<br/>icacls grant worker_user:(OI)(CI)M"]
        Release["release_worker(task_id)<br/>Audit Cleanliness -> (AVAILABLE | RESETTING | QUARANTINED)"]
    end

    Scheduler --> Loop
    Loop --> Bridge
    Bridge -->|Journal Unprovisioned| ModeA
    Bridge -->|Journal & SAM Validated| ModeB
    ModeB --> Acquire
    Acquire --> Worktree
    Worktree --> Release
```

---

## 2. Core Architectural Components

### A. The Execution Bridge (`WorkerPoolExecutionBridge`)
Located in [`src/policies/worker_pool_bridge.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/policies/worker_pool_bridge.py), the bridge manages:
- **Auto-Detection:** Reads `provisioning_journal.json`. If `state == "PROVISIONED"` and all worker accounts exist in SAM, activates `OPTION_B_BOUNDED_POOL`. If journal is absent, incomplete, or corrupted, safely falls back to `OPTION_A_STANDARD_USER`.
- **Mode Overrides:** Allows explicit configuration via `mode_override` parameter for test sandboxes and controlled operational regimes.
- **Worker Allocation:** Allocates worker identities (`worker-01`, `worker-02`, `worker-03`) via `reserve_worker()` and transitions them to `RUNNING`.
- **Worker Teardown & Reset:** Intercepts task completion in `finally:` blocks, inspects profile cleanliness, invokes `ProfileResetManager.complete_task_and_verify()`, and transitions clean workers to `AVAILABLE` or dirty/locked workers to `QUARANTINED`.

### B. SingleTaskExecutionLoop Integration
Located in [`src/scheduler/single_task_loop.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/scheduler/single_task_loop.py):
- Accepts `worker_bridge: WorkerPoolExecutionBridge | None`.
- In `execute_task`:
  - Acquires worker prior to entering `_execute_task_internal`.
  - Emits `WORKER_ALLOCATED` and `WORKER_RUNNING` observability events.
  - Passes allocated worker username (`worker_rec.username`) to `WorktreeManager.allocate_worktree()`.
  - In outer `finally:` block, calls `bridge.release_worker()`, emitting `WORKER_RELEASED` (if returned to `AVAILABLE`) or `WORKER_QUARANTINED` (if reset failed).

### C. Worktree Manager DACL Targeting
Located in [`src/worktree/manager.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/worktree/manager.py):
- `allocate_worktree` accepts optional `worker_user: str = "aeo-worker"`.
- Under Mode B, dynamically passes the allocated worker's username (e.g. `aeo-worker-01`), ensuring that NTFS ACL provisioning grants Modify permissions exclusively to the assigned task identity.

---

## 3. Observability & Lifecycle Event Schema

Five new structured observability events are emitted into the event stream (`OrchestrationEventType`):

| Event Type | Trigger | Payload Fields |
| :--- | :--- | :--- |
| `WORKER_ALLOCATED` | Worker reserved from pool for task | `{"worker_id": "worker-01", "username": "aeo-worker-01", "sid": "S-1-5-21-..."}` |
| `WORKER_RUNNING` | Worker transitioned to active execution | `{"worker_id": "worker-01"}` |
| `WORKER_RELEASED` | Worker completed task and returned to pool | `{"worker_id": "worker-01", "state": "AVAILABLE"}` |
| `WORKER_RESET_DISPATCHED` | Dirty profile detected; template restore initiated | `{"worker_id": "worker-01", "mode": "TEMPLATE_RESTORE"}` |
| `WORKER_QUARANTINED` | Verification failure, hash mismatch, or sharing lock | `{"worker_id": "worker-01", "state": "QUARANTINED", "reason": "..."}` |

---

## 4. Backwards Compatibility & Safety

1. **Host Safety Invariant:** When executed on the unprovisioned host, zero changes are made to local SAM. The orchestrator transparently uses Mode A.
2. **Graceful Fallback:** Corrupted journal files or partial provisioning states safely fall back to Mode A without crashing the orchestrator.
3. **Idempotent Resource Management:** The `finally:` block in `execute_task` guarantees that even if a task raises an uncaught exception, times out, or fails verification, the allocated worker identity is audited and released.
