# AEO Stage 0.6.19 — Worker Pool Execution Bridge Specification

**Module:** `src.policies.worker_pool_bridge`  
**Stage:** 0.6.19  
**Platform:** Windows 11 Home Single Language  
**Date:** November 11, 2026  

---

## 1. Class API Specification

### `ExecutionMode` (Enum)
```python
class ExecutionMode(str, enum.Enum):
    OPTION_A_STANDARD_USER = "OPTION_A_STANDARD_USER"
    OPTION_B_BOUNDED_POOL = "OPTION_B_BOUNDED_POOL"
```

### `BridgePoolStatus` (Dataclass)
```python
@dataclass
class BridgePoolStatus:
    mode: ExecutionMode
    pool_size: int
    available_count: int
    reserved_count: int
    running_count: int
    quarantined_count: int
    active_assignments: dict[str, str]  # task_id -> worker_id
```

### `WorkerPoolExecutionBridge`
```python
class WorkerPoolExecutionBridge:
    def __init__(
        self,
        repo_root: str,
        state_dir: Optional[str] = None,
        mode_override: Optional[ExecutionMode] = None,
        reset_manager: Optional[ProfileResetManager] = None,
    )
```

#### Core Methods:
1. `detect_execution_mode() -> ExecutionMode`  
   Inspects `provisioning_journal.json` and verifies local SAM accounts. Returns `OPTION_B_BOUNDED_POOL` if provisioned; returns `OPTION_A_STANDARD_USER` otherwise.
2. `acquire_worker(task_id: str) -> Optional[WorkerIdentityRecord]`  
   - If Mode A: returns `None`.  
   - If Mode B: reserves the next available worker in the pool. If no workers are available, raises `RuntimeError`.
3. `mark_worker_running(worker_id: str) -> None`  
   Transitions the worker from `RESERVED` to `RUNNING`.
4. `release_worker(task_id: str, worker_id: Optional[str] = None, worktree_path: Optional[str] = None, profile_root: Optional[str] = None) -> WorkerIdentityState`  
   Audits profile cleanliness against cryptographic baseline. If clean, transitions to `AVAILABLE`. If dirty, executes offline template restore (`NTUSER.DAT.clean`). If reset succeeds, returns `AVAILABLE`. If reset fails or file locks exist, transitions to `QUARANTINED`.
5. `quarantine_worker(worker_id: str, reason: str) -> None`  
   Manually isolates a worker identity and updates journal state.
6. `get_pool_status() -> BridgePoolStatus`  
   Returns a real-time metrics snapshot of all pool states.
7. `scoped_worker(task_id: str, worktree_path: Optional[str] = None, profile_root: Optional[str] = None)`  
   Context manager providing clean `with` block scoping for worker reservation and release.

---

## 2. Invariants & Safety Contracts

1. **Fail-Closed Default:** If any error occurs reading the journal or connecting to the helper, the bridge immediately falls back to Mode A.
2. **Crash-Resilient State:** Every state transition (`RESERVED`, `RUNNING`, `AVAILABLE`, `QUARANTINED`) is atomically flushed to `identity_journal.json` using write-and-replace (`.tmp` -> destination).
3. **Memory Hygiene:** Credential lookups decrypt via DPAPI into mutable bytearrays and are wiped via `wipe_buffer` (`ctypes.memset`) immediately after process creation.
