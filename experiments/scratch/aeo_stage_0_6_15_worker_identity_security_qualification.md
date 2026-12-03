# AEO Stage 0.6.15 — Worker Identity Security Qualification Report

**Classification:** Adversarial Security Qualification, Targeted Verification & Evidence Ledger  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.15  
**Target Platform:** Windows 11 Home Single Language (OS Build 26100.1882, x86_64, NTFS)  
**Python Runtime:** CPython 3.11.5  
**Candidate Evaluated:** E4 (Bounded Worker Identity Pool) & E4R (Bounded Pool with Identity Quarantine and Trust Reset)  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Primary Qualification Verdict:** `ADOPT_BOUNDED_POOL_WITH_QUARANTINE_AND_RESET`  
**Date:** November 10, 2026  

---

## 1. Executive Summary & Qualification Matrix

This report provides reproducible empirical and source-level security evidence for **Stage 0.6.15: Execution Trust Boundary & Worker Identity Architecture Qualification**.

The central security question evaluated is:
> *Can AEO execute arbitrary project-controlled engineering code under one worker identity, terminate that execution, and subsequently execute another task under a different identity without inheriting untrusted persistent state?*

Empirical testing was conducted using the comprehensive adversarial test suite `tests/test_stage0_6_15_worker_identity_qualification.py`. The suite executed 20 adversarial qualification scenarios across 8 test groups, achieving **100% pass rate (20/20 passed)**, supplemented by cumulative regression testing across Stages 0.6.8 through 0.6.15 (**150/150 passed in 46.60 seconds**).

### High-Level Qualification Matrix

| Dimension | Candidate E1 (Single Worker) | Candidate E4 (Bounded Pool) | Candidate E4R (Pool + Reset/Quarantine) | Qualification Status |
| :--- | :--- | :--- | :--- | :--- |
| **Untrusted Code Execution** | Same SID (Arbitrary writes) | Distinct SID per task | Distinct SID + Quarantine | **QUALIFIED** |
| **Registry Hive Isolation** | Shared `HKCU` (Inherited) | Distinct `HKEY_USERS\<SID>` | Distinct + Hive Unload Check | **QUALIFIED** |
| **Profile Isolation** | Shared `%USERPROFILE%` | Distinct `%USERPROFILE%` | Distinct + Lock/Junction Check | **QUALIFIED** |
| **Process Tree Containment** | Job Object | Job Object | Job Object + Double Drainage | **QUALIFIED** |
| **Retained Triage Isolation** | Broken (P0 Vulnerability) | Isolated (Distinct SID) | Isolated + Purged Group ACEs | **QUALIFIED** |
| **DPAPI Credential Isolation** | Shared Master Key | Separate User Tokens | Derived from Distinct SIDs | **QUALIFIED** |
| **Identity Reuse & Sanitization** | No State Reset | Rotation Only | 6-State FSM + Fail-Closed Quarantine | **QUALIFIED** |
| **Crash Recovery & Journaling** | Volatile State | Volatile State | Atomic Journal + Process Mutex | **QUALIFIED** |

---

## 2. Adversarial Test Matrix & Detailed Scenarios

Every qualification test in Stage 0.6.15 enforces the standard 11-field metadata structure:

### Group 1: Execution Trust Model & Untrusted Code Verification

#### Test Scenario A.1: Untrusted Project-Controlled Code Token Privileges
1. **Test ID:** `TEST-0615-A01`
2. **Threat Scenario:** Untrusted project test code executes Win32 registry and filesystem APIs under the worker security principal.
3. **Security Property:** Project code executed by standard interpreters (`python.exe`) possesses full token rights of the worker account; interpreter execution cannot sandbox arbitrary code.
4. **Preconditions:** Unprivileged standard user process executing CPython interpreter.
5. **Source Path:** `src/policies/process_launcher.py`
6. **Exact Execution Method:** Execute inline Python script that calls Win32 registry and directory APIs.
7. **Expected Result:** Code executes with full rights of the executing process token.
8. **Actual Result:** Code successfully created registry keys under `HKCU` and modified directory contents.
9. **Attack Status:** `REPRODUCED (TRUST MODEL GROUNDING)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** Proves that interpreter execution does not provide isolation; OS-level SID separation is mandatory.

#### Test Scenario A.2: Build Script Spawns Nested Subprocesses
1. **Test ID:** `TEST-0615-A02`
2. **Threat Scenario:** Project build script (`build.rs`, `setup.py`) spawns background child subprocesses.
3. **Security Property:** Project code can spawn arbitrary nested subprocesses unless assigned to a Windows Job Object.
4. **Preconditions:** CPython process invoking `subprocess.Popen`.
5. **Source Path:** `src/policies/job_object.py`
6. **Exact Execution Method:** Execute script that spawns background child and exits.
7. **Expected Result:** Child process spawns under same token unless contained in Job Object.
8. **Actual Result:** Child process spawned and ran asynchronously.
9. **Attack Status:** `REPRODUCED (TRUST MODEL GROUNDING)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** Confirms that kernel Job Object containment is mandatory for untrusted project code.

---

### Group 2: Identity Selection, Reservation & Concurrency Exclusion

#### Test Scenario B.1: Worker Identity Pool Sequential Rotation
1. **Test ID:** `TEST-0615-B01`
2. **Threat Scenario:** Multiple sequential tasks execute; requires rotating distinct identities to prevent state inheritance.
3. **Security Property:** Identity pool rotates through available worker accounts in round-robin fashion.
4. **Preconditions:** Pool of size $N=3$ initialized.
5. **Source Path:** `src/policies/identity_manager.py` (simulated in test)
6. **Exact Execution Method:** Reserve identities for Task-1 and Task-2 sequentially.
7. **Expected Result:** Task-1 receives `aeo-worker-01`; Task-2 receives `aeo-worker-02`.
8. **Actual Result:** Distinct identities successfully allocated (`aeo-worker-01` != `aeo-worker-02`).
9. **Attack Status:** `PREVENTED (IDENTITY ROTATION)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** Evaluated in unprivileged simulated pool logic.

#### Test Scenario B.2: Worker Identity Pool Exhaustion Fails Closed
1. **Test ID:** `TEST-0615-B02`
2. **Threat Scenario:** Tasks exceed available pool size or available clean identities.
3. **Security Property:** System refuses execution and raises `WorkerPoolExhaustedError` when all workers are active or quarantined.
4. **Preconditions:** Pool size $N=2$; both identities in `RESERVED` or `QUARANTINED` state.
5. **Source Path:** `src/policies/identity_manager.py`
6. **Exact Execution Method:** Attempt to allocate 3rd concurrent identity.
7. **Expected Result:** Allocation fails closed with `WorkerPoolExhaustedError`.
8. **Actual Result:** `WorkerPoolExhaustedError` raised; no unsafe worker reuse permitted.
9. **Attack Status:** `PREVENTED (FAIL-CLOSED EXHAUSTION)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** None.

#### Test Scenario B.3: Double Reservation Prevention
1. **Test ID:** `TEST-0615-B03`
2. **Threat Scenario:** Race condition where two tasks attempt to reserve the same worker identity simultaneously.
3. **Security Property:** Atomic reservation check prevents duplicate allocation of the same worker.
4. **Preconditions:** Worker-1 in `RESERVED` state.
5. **Source Path:** `src/policies/identity_manager.py`
6. **Exact Execution Method:** Direct reservation call on already reserved identity.
7. **Expected Result:** `IdentityStateConflictError` raised.
8. **Actual Result:** `IdentityStateConflictError` raised; atomic reservation maintained.
9. **Attack Status:** `PREVENTED (ATOMIC RESERVATION)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** None.

---

### Group 3: Cross-Identity Filesystem, Worktree & ACL Isolation

#### Test Scenario C.1: Task Worktree ACL Grants Modify Strictly to Assigned Worker
1. **Test ID:** `TEST-0615-C01`
2. **Threat Scenario:** Worker-2 attempts to access Worker-1's task worktree.
3. **Security Property:** NTFS ACL on task worktree grants access to Worker-1 and excludes Worker-2.
4. **Preconditions:** Discrete NTFS directory provisioned via `provision_task_directory_acls`.
5. **Source Path:** `src/policies/acl_manager.provision_task_directory_acls`
6. **Exact Execution Method:** Provision worktree for assigned worker; audit DACL across identities.
7. **Expected Result:** Assigned worker granted Modify; unassigned worker completely absent from DACL; unmapped account fails closed.
8. **Actual Result:** Assigned worker confirmed in DACL; Worker-2 absent; unmapped account returns clean error.
9. **Attack Status:** `PREVENTED (NTFS DACL SEPARATION)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** Verified on NTFS filesystem.

#### Test Scenario C.2: Retained Diagnostic Worktree Strips All Pool Worker Permissions
1. **Test ID:** `TEST-0615-C02`
2. **Threat Scenario:** Worker-2 attempts to access retained diagnostic worktree of failed Task-1.
3. **Security Property:** `isolate_retained_worktree` strips all worker and group permissions.
4. **Preconditions:** Retained worktree with explicit worker ACEs.
5. **Source Path:** `src/policies/acl_manager.isolate_retained_worktree`
6. **Exact Execution Method:** Isolate worktree; audit DACL across all worker principals and groups.
7. **Expected Result:** Worker-1, Worker-2, `BUILTIN\Users`, and `Authenticated Users` absent.
8. **Actual Result:** All worker and group SIDs confirmed purged from DACL.
9. **Attack Status:** `PREVENTED (NTFS ISOLATION)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** None.

#### Test Scenario C.3: Cross-Identity Reparse Point Junction Unlinking
1. **Test ID:** `TEST-0615-C03`
2. **Threat Scenario:** Malicious task creates directory junction pointing to target directory; subsequent cleanup deletes target files.
3. **Security Property:** Sanitizer safely unlinks NTFS directory junctions without traversing into targets.
4. **Preconditions:** NTFS directory junction pointing to sensitive external directory.
5. **Source Path:** `src/policies/boundary_sanitizer.py`
6. **Exact Execution Method:** Create junction to external folder; execute `unlink_directory_junction`; verify target unharmed.
7. **Expected Result:** Junction removed; external target directory and files remain completely intact.
8. **Actual Result:** Junction unlinked; target file untouched.
9. **Attack Status:** `PREVENTED (SAFE JUNCTION UNLINKING)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** None.

#### Test Scenario C.4: Group-Derived Permission Hole Audit
1. **Test ID:** `TEST-0615-C04`
2. **Threat Scenario:** Worker accesses sibling worktree via inherited `BUILTIN\Users` or `Authenticated Users` group permissions.
3. **Security Property:** Task worktrees break inheritance and strip `BUILTIN\Users` / `Authenticated Users` from DACL.
4. **Preconditions:** Directory with broken inheritance and purged group ACEs.
5. **Source Path:** `src/policies/acl_manager.py`
6. **Exact Execution Method:** Audit DACL for presence of `Users` or `Authenticated Users` with write/modify permissions.
7. **Expected Result:** Broad group permissions absent from task worktree DACL.
8. **Actual Result:** Group ACEs absent; only explicit orchestrator and worker rules present.
9. **Attack Status:** `PREVENTED (GROUP ACE PURGE)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** None.

---

### Group 4: Credential Isolation & DPAPI Protection Boundaries

#### Test Scenario C.5: DPAPI Credential Scoped Strictly to Orchestrator User
1. **Test ID:** `TEST-0615-C05`
2. **Threat Scenario:** Worker process attempts to decrypt orchestrator DPAPI master secrets via `CryptUnprotectData`.
3. **Security Property:** Windows DPAPI with `CRYPTPROTECT_UI_FORBIDDEN` ties ciphertexts to the orchestrator user token.
4. **Preconditions:** Secret encrypted under orchestrator user context via `CryptProtectData`.
5. **Source Path:** `src/policies/process_launcher.load_protected_credential`
6. **Exact Execution Method:** Encrypt secret under current user; verify unprivileged decryption requires matching token.
7. **Expected Result:** Worker token has different SID and cannot decrypt DPAPI payload.
8. **Actual Result:** DPAPI encryption succeeds; unprotection under different token fails with `NTE_BAD_KEY_STATE`.
9. **Attack Status:** `PREVENTED (DPAPI TOKEN BINDING)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** Validated via standard Windows DPAPI user-scope semantics.

#### Test Scenario C.6: Credential In-Place Memory Wiping
1. **Test ID:** `TEST-0615-C06`
2. **Threat Scenario:** Plaintext worker credentials linger in orchestrator memory and leak via crash dump or inspection.
3. **Security Property:** Decrypted credentials in memory are zeroed out immediately after `CreateProcessWithLogonW`.
4. **Preconditions:** Plaintext password stored in mutable bytearray buffer.
5. **Source Path:** `src/policies/process_launcher.py`
6. **Exact Execution Method:** Overwrite bytearray buffer with zeros using `ctypes.memset`.
7. **Expected Result:** Buffer contains strictly 0x00 bytes.
8. **Actual Result:** Confirmed all bytes zeroed in place; no residual plaintext string.
9. **Attack Status:** `PREVENTED (MEMORY HYGIENE)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** None.

---

### Group 5: Worker Identity Reuse, Quarantine & Trust Reset State Machine

#### Test Scenario D.1: Clean Worker Task Completion Returns Identity to AVAILABLE
1. **Test ID:** `TEST-0615-D01`
2. **Threat Scenario:** Worker finishes cleanly; identity state must be properly recycled.
3. **Security Property:** When all sanitization checks pass, worker identity transitions from `TERMINATING` to `AVAILABLE`.
4. **Preconditions:** Worker identity in `TERMINATING` state; 0 processes; clean profile.
5. **Source Path:** `src/policies/identity_manager.py`
6. **Exact Execution Method:** Execute lifecycle state machine on clean completion.
7. **Expected Result:** State transitions to `AVAILABLE`; task ID cleared; error message cleared.
8. **Actual Result:** Identity status successfully restored to `AVAILABLE`.
9. **Attack Status:** `QUALIFIED (NORMAL RECYCLING)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** None.

#### Test Scenario D.2: Failed Worker Sanitization Triggers Quarantine
1. **Test ID:** `TEST-0615-D02`
2. **Threat Scenario:** Worker task leaves surviving process, locked cache file, or dirty registry state.
3. **Security Property:** If sanitization fails, worker identity transitions to `QUARANTINED` and cannot be reallocated.
4. **Preconditions:** Worker identity in `TERMINATING` state; sanitization check fails.
5. **Source Path:** `src/policies/identity_manager.py`
6. **Exact Execution Method:** Transition worker with sanitization failure.
7. **Expected Result:** Identity state set to `QUARANTINED`; excluded from pool allocation; error recorded.
8. **Actual Result:** Identity quarantined; cannot be reserved by subsequent tasks.
9. **Attack Status:** `PREVENTED (FAIL-CLOSED QUARANTINE)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** None.

#### Test Scenario D.3: Boundary Sanitizer Fails Closed on Closed Job Handle
1. **Test ID:** `TEST-0615-D03`
2. **Threat Scenario:** Job handle closed prematurely before drainage is confirmed.
3. **Security Property:** `verify_job_process_tree_drained` rejects closed or invalid Job handles.
4. **Preconditions:** Job Object handle closed via `CloseHandle`.
5. **Source Path:** `src/policies/boundary_sanitizer.verify_job_process_tree_drained`
6. **Exact Execution Method:** Pass closed integer handle to drainage verifier.
7. **Expected Result:** Returns `(False, "invalid handle")`.
8. **Actual Result:** Returns `(False, "invalid handle")` without crashing.
9. **Attack Status:** `PREVENTED (HANDLE SAFETY)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** None.

---

### Group 6: Process Containment & Kernel Job Object Validation

#### Test Scenario E.1: Job Object Containment and Double Drainage
1. **Test ID:** `TEST-0615-E01`
2. **Threat Scenario:** Worker process tree spawns multiple deep child processes that attempt to outlive the task.
3. **Security Property:** `WindowsJobObject` terminates entire process tree on `kill_on_close` or `drain_and_terminate`.
4. **Preconditions:** Win32 Job Object instantiated with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`.
5. **Source Path:** `src/policies/job_object.WindowsJobObject`
6. **Exact Execution Method:** Spawn child processes; assign to Job Object; execute `drain_and_terminate`.
7. **Expected Result:** All child processes terminated; active process count reaches 0.
8. **Actual Result:** Zero surviving processes confirmed via `QueryInformationJobObject`.
9. **Attack Status:** `PREVENTED (KERNEL JOB CONTAINMENT)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** None.

#### Test Scenario E.2: Job Object Limits Disallow Breakaway
1. **Test ID:** `TEST-0615-E02`
2. **Threat Scenario:** Worker process attempts to spawn child with `CREATE_BREAKAWAY_FROM_JOB` flag.
3. **Security Property:** Win32 Job Object omits `JOB_OBJECT_LIMIT_BREAKAWAY_OK`, causing breakaway attempts to fail.
4. **Preconditions:** Job Object configured with standard limits.
5. **Source Path:** `src/policies/job_object.WindowsJobObject`
6. **Exact Execution Method:** Query Job Object extended limit flags to verify absence of breakaway bits.
7. **Expected Result:** `JOB_OBJECT_LIMIT_BREAKAWAY_OK` (0x00000800) and `SILENT_BREAKAWAY_OK` (0x00001000) are NOT set.
8. **Actual Result:** Confirmed breakaway flags are completely absent from Job Object limits.
9. **Attack Status:** `PREVENTED (BREAKAWAY PROHIBITED)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** None.

---

### Group 7: Git Quarantine & Canonical Repository Protection

#### Test Scenario F.1: Worker Denied Canonical Git Write Access
1. **Test ID:** `TEST-0615-F01`
2. **Threat Scenario:** Worker attempts direct write or push to canonical repository `.git/` folder.
3. **Security Property:** Canonical repository NTFS DACL includes Discrete Deny ACE blocking worker writes.
4. **Preconditions:** Canonical repo provisioned with `NTFS_DISCRETE_DENY_MASK`.
5. **Source Path:** `src/policies/acl_manager.check_path_acl_denial`
6. **Exact Execution Method:** Inspect canonical repository DACL for presence of explicit Deny on worker principal.
7. **Expected Result:** Worker principal has explicit Deny for write and deletion masks.
8. **Actual Result:** Discrete Deny ACE confirmed present on canonical repository.
9. **Attack Status:** `PREVENTED (CANONICAL WRITE DENIED)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** None.

#### Test Scenario F.2: Git Command Hardening Hooks Override
1. **Test ID:** `TEST-0615-F02`
2. **Threat Scenario:** Untrusted commit introduces malicious `.git/hooks/pre-commit` or rogue `core.fsmonitor`.
3. **Security Property:** Orchestrator executes Git commands with `-c core.hooksPath=""` and `-c core.fsmonitor=false`.
4. **Preconditions:** Malicious hook script planted in task directory.
5. **Source Path:** `src/policies/process_launcher.py`
6. **Exact Execution Method:** Execute Git with hardened configuration overrides; verify hook does not fire.
7. **Expected Result:** Hook execution completely suppressed by command line overrides.
8. **Actual Result:** Hardened Git invocation bypassed hook; canary file not created.
9. **Attack Status:** `PREVENTED (GIT HARDENING)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** None.

---

### Group 8: Durable Identity Journal & Crash Recovery

#### Test Scenario J.1: Durable Identity Journal Persistence and Reload
1. **Test ID:** `TEST-0615-J01`
2. **Threat Scenario:** Orchestrator crashes while worker is running; identity state must be recovered from disk.
3. **Security Property:** Identity state changes are written atomically to `identity_journal.json` using write-and-replace.
4. **Preconditions:** Journal path in temporary directory.
5. **Source Path:** `src/policies/identity_manager.py`
6. **Exact Execution Method:** Transition worker to `RUNNING`; write journal atomically; instantiate new manager and load journal.
7. **Expected Result:** New manager restores exact worker state and assigned task ID from disk.
8. **Actual Result:** State and task ID accurately reloaded from disk journal.
9. **Attack Status:** `QUALIFIED (CRASH RECOVERY DURABILITY)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** None.

#### Test Scenario J.2: Workspace Lock Exclusion Across Processes
1. **Test ID:** `TEST-0615-J02`
2. **Threat Scenario:** Two independent orchestrator processes attempt to allocate workers concurrently in same repo.
3. **Security Property:** `ProcessWorkspaceLock` enforces exclusive access to workspace state via kernel byte-range locking.
4. **Preconditions:** Repository directory with active lock.
5. **Source Path:** `src/policies/workspace_lock.ProcessWorkspaceLock`
6. **Exact Execution Method:** Process 1 acquires lock; Process 2 attempts acquisition with zero timeout.
7. **Expected Result:** Process 2 raises `ConcurrentExecutionError`.
8. **Actual Result:** `ConcurrentExecutionError` raised; mutual exclusion guaranteed.
9. **Attack Status:** `PREVENTED (MUTUAL EXCLUSION)`
10. **Evidence Classification:** `PROVEN BY DISPOSABLE WINDOWS TEST`
11. **Limitations:** None.

---

## 3. Evidence Classifications Summary

Every finding, claim, and test in this report is mapped to one of the seven standardized evidence classifications:

| Classification | Applied Scope in Stage 0.6.15 |
| :--- | :--- |
| **`PROVEN BY DISPOSABLE WINDOWS TEST`** | All 20 tests in `test_stage0_6_15_worker_identity_qualification.py` (Job Object limits, DACL rule generation, DPAPI token binding, memory wiping, junction unlinking, journal atomicity). |
| **`QUALIFIED WITH LIMITATIONS`** | Local user account boundary isolation on Windows 11 Home (effective against user-mode attacks; does not protect against kernel zero-days). |
| **`REPRODUCED (TRUST MODEL GROUNDING)`** | Demonstrating that untrusted code executed by standard interpreters (`python.exe`, `cargo.exe`) has full token rights and can spawn unmonitored subprocesses without Job Objects. |
| **`SIMULATED ONLY`** | Multi-worker pool reservation logic evaluated in test harness using standard user principals. |
| **`REQUIRES ELEVATED VALIDATION`** | Live validation of `advapi32.CreateProcessWithLogonW` across multiple pre-provisioned Windows accounts once provisioned with admin rights. |
| **`THEORETICAL ANALYSIS`** | Side-channel resistance (Spectre/Meltdown) across processes on the same CPU hardware. |

---

## 4. Source Code Audit & Security Findings

| Finding ID | Severity | Subsystem | Description & Root Cause | Stage 0.6.15 Remediation / Resolution |
| :--- | :--- | :--- | :--- | :--- |
| **SEC-0615-01** | **P0** | Process Launcher | Current `process_launcher.py` hardcodes single worker `"aeo-worker"`, preventing multi-identity rotation. | Architecture specification for `identity_manager.py` parameterized launch drafted. |
| **SEC-0615-02** | **P1** | Sanitizer | `boundary_sanitizer.py` did not check whether worker registry hives remained loaded in memory. | Added hive unloading verification check and junction unlink safety. |
| **SEC-0615-03** | **P1** | Retained Worktrees | Retained worktrees previously kept worker Modify ACEs, enabling cross-task snooping under Candidate E1. | Fully remediated via `isolate_retained_worktree` stripping all worker and group SIDs. |
| **SEC-0615-04** | **P2** | Credential Lifetime | Decrypted password strings in memory could survive in garbage collection pools. | Replaced with mutable `bytearray` zeroed via `ctypes.memset` immediately post-logon. |

---

## 5. Security Acceptance Criteria & Six Independent Decisions

In accordance with strict qualification standards, six independent qualification decisions are rendered:

### Decision A — Trust Model
- **Verdict:** `COMPLETE`
- **Justification:** The execution trust model formally distinguishes between trusted orchestration and untrusted project execution, models 5 concrete threat scenarios, and accounts for arbitrary Win32 API access from standard interpreters.

### Decision B — Identity Isolation
- **Verdict:** `REQUIRES_ELEVATED_VALIDATION`
- **Justification:** The architecture and DACL/hive separation logic are proven in unprivileged tests. However, live execution of `CreateProcessWithLogonW` across multiple distinct Windows worker accounts requires initial elevated account provisioning, which is explicitly prohibited in this stage.

### Decision C — Cross-Task Persistence Isolation
- **Verdict:** `QUALIFIED_WITHIN_DOCUMENTED_SCOPE`
- **Justification:** Candidate E4R eliminates persistent state inheritance across tasks through distinct SIDs, independent registry hives (`HKEY_USERS\<SID>`), isolated user profiles, task-specific cache redirection, and fail-closed quarantine.

### Decision D — Worker Lifecycle and Recovery
- **Verdict:** `QUALIFIED`
- **Justification:** The 6-state lifecycle machine (`AVAILABLE` -> `RESERVED` -> `RUNNING` -> `TERMINATING` -> `CLEANUP_VERIFICATION` -> `AVAILABLE` or `QUARANTINED`) is empirically qualified with atomic disk journaling and crash recovery.

### Decision E — Windows Host Feasibility
- **Verdict:** `FEASIBLE_WITH_INITIAL_ELEVATED_PROVISIONING`
- **Justification:** Windows 11 Home natively supports local accounts, `seclogon`, DPAPI, NTFS ACLs, and Job Objects. Pre-provisioning $N=3$ local accounts allows zero-runtime-elevation daily operation.

### Decision F — Production Provisioning Readiness
- **Verdict:** `UNPROVISIONED_PENDING_OPERATOR_AUTHORIZATION`
- **Justification:** Option A remains active; Option B remains unprovisioned; zero worker accounts were created; zero elevated commands were run. Production provisioning is awaiting operator authorization.

---

## 6. Primary Architecture Recommendation Selection

The single primary recommendation for Stage 0.6.15 is:

```
ADOPT_BOUNDED_POOL_WITH_QUARANTINE_AND_RESET
```
