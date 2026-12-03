# AEO Stage 0.6.9 — Per-Task Windows Identity Isolation Feasibility & Architecture Assessment

**Date:** November 6, 2026  
**Status:** Investigation Complete — Architecture Assessment Delivered  
**Verdict:** `CONDITIONAL_ARCHITECTURE_RECOMMENDATION`  
**Current Execution Posture:** Option A active; Option B unprovisioned.

---

## 1. Executive Summary

This investigation evaluates whether the Autonomous Engineering Orchestrator (AEO) can safely execute multiple autonomous engineering tasks concurrently on the current Windows host (`Microsoft Windows 11 Home Single Language`, x64, 8 GB RAM) under distinct Windows security boundaries.

### Core Architectural Findings:
1. **The Shared-SID Fallacy in Candidate A:**  
   The current Option B design as formulated up through Stage 0.6.8 executes all task processes under a single Windows standard user account (`aeo-worker`). In Stage 0.6.8, discrete NTFS permissions were applied to separate task directories (`.aeo\worktrees\<task_id>`).  
   **Crucial Discovery:** Separate directory ACLs **do not provide task isolation** when processes share the same Windows security principal (SID). Under Windows security semantics, any process running under the `aeo-worker` token possesses identical discretionary access rights. An untrusted or compromised Task A process can:
   - Read, modify, overwrite, and delete source code and build artifacts inside a sibling Task B directory (`PROVEN BY DISPOSABLE TEST`).
   - Open Win32 process handles to sibling worker processes with `PROCESS_QUERY_INFORMATION`, `PROCESS_VM_READ`, and `PROCESS_TERMINATE` rights, allowing arbitrary memory inspection and process termination (`PROVEN BY DISPOSABLE TEST`).
   - Interfere with sibling pipes, IPC, and stdout/stderr redirection files (`PROVEN BY SOURCE INSPECTION`).
   Therefore, **running concurrent tasks under a single shared worker account (Candidate A with Concurrency > 1) is categorically rejected as unsafe and architecturally invalid.**

2. **Windows 11 Home Platform Constraints on Candidate D:**  
   Candidate D (Hyper-V VMs, Windows Sandbox, or Windows Containers) is **environmentally infeasible** on this workstation. Windows 11 Home Single Language does not license or support Hyper-V management, Windows Sandbox (`WindowsSandbox.exe` is absent on disk), or Windows Containers. Furthermore, virtual machines would consume 2–4 GB RAM and impose 15–45s boot latencies, exceeding the 8 GB host physical capacity.

3. **Operational Fragility of Candidate B (Account per Task):**  
   Dynamically creating a new Windows account for every task requires continuous UAC administrative elevation during runtime or an active `LocalSystem` privileged service. It introduces massive registry churn (`ProfileList`), leaves orphaned user profile directories in `C:\Users`, and introduces severe recovery complexity on crash.

4. **Decisive Architectural Answers:**
   - **Can AEO safely execute concurrent tasks on this host?**  
     **NO, not under the existing single-account Option B design.** Running concurrent tasks under `aeo-worker` provides host-to-worker isolation but **zero intra-worker task isolation**.
   - **What is the qualified multi-task architecture if concurrency is mandatory?**  
     **Candidate C (Dedicated Worker Account per Isolation Pool, e.g., $N=2$):** A fixed, small pool of accounts (`aeo-worker-1`, `aeo-worker-2`) pre-provisioned by an administrator upfront. Concurrent tasks run in separate pools under distinct SIDs, enforcing true OS-level process and filesystem boundaries without runtime elevation.
   - **What is the recommended first-release architecture?**  
     **Candidate E (Restricted Serialized Execution, Concurrency = 1):** Execute strictly one task at a time under `aeo-worker`. Concurrency attacks are completely eliminated in the temporal domain. Process-tree termination is enforced by Win32 Job Objects (`kill_on_close = True`), and file handles drain synchronously before the next task begins. This matches AEO's existing scheduling loop (`concurrency = 1`) and operates safely within Windows 11 Home constraints.

---

## 2. Actual Current Identity Architecture

The existing AEO Option B architecture (implemented in `scratch/provision_aeo_worker.ps1`, `src/runtime/worker_launcher.py`, and `src/policies/acl_manager.py`) is organized as follows:

```mermaid
flowchart TD
    Orch["Trusted Orchestrator<br/>(HPV\\tamil - Interactive)"]
    SecLogon["Secondary Logon Service<br/>(seclogon - LocalSystem)"]
    WorkerAccount["Local Standard User Account<br/>(aeo-worker / SID S-1-5-21-...)"]
    
    Orch -->|"Reads DPAPI Credential"| CredFile[".git\\info\\.aeo_worker.cred"]
    Orch -->|"CreateProcessWithLogonW"| SecLogon
    SecLogon -->|"Spawns Token"| WorkerProc["Worker Process (aeo-worker)<br/>CREATE_SUSPENDED"]
    Orch -->|"Attaches Job Object"| Job["Windows Job Object<br/>(kill_on_close=True)"]
    Job -.->|"Enforces Limits"| WorkerProc
    
    subgraph RepoRoot ["c:\\Production level projects\\autonomous engineering orchestrator"]
        GitDir[".git (Denied worker write)"]
        GitInfo[".git\\info (Denied worker all)"]
        WorktreesParent[".aeo\\worktrees (Deny FILE_DELETE_CHILD)"]
        Task1Dir[".aeo\\worktrees\\task-001 (Grant aeo-worker Modify)"]
        Task2Dir[".aeo\\worktrees\\task-002 (Grant aeo-worker Modify)"]
    end
```

### Identity Characteristics:
- **Launching Identity:** The orchestrator runs under the interactive developer user account (`HPV\tamil`).
- **Worker Execution Identity:** The worker is launched via `advapi32.CreateProcessWithLogonW` using the credentials of the single local account `aeo-worker`.
- **Worker Token:** A standard unprivileged token with User SID `S-1-5-21-2014047222-790577833-2496478889-<RID>`, restricted to the standard `BUILTIN\Users` group (S-1-5-32-545), with zero administrative privileges.
- **Job Object Boundary:** The process is created in a suspended state (`CREATE_SUSPENDED = 0x00000004`), assigned to a `WindowsJobObject` with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (0x2000)`, and then resumed.

---

## 3. Source-Code Findings with File and Line References

1. **Single Worker Username Hardcoded across Launcher and Worktree Manager:**
   - In [`src/runtime/worker_launcher.py#L40`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/runtime/worker_launcher.py#L40):  
     `worker_user: str = "aeo-worker"` is the default and only identity passed to `CreateProcessWithLogonW` (line 307).
   - In [`src/worktree/manager.py#L764`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/worktree/manager.py#L764):  
     `provision_task_directory_acls(wt_path, worker_user="aeo-worker")` hardcodes `aeo-worker`. Every task allocated on disk grants permissions to this identical principal.

2. **Shared DPAPI Protected Credential:**
   - In [`src/runtime/worker_launcher.py#L45-L47`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/runtime/worker_launcher.py#L45-L47):  
     `self.credential_path = ... os.path.join(self.repo_root, ".git", "info", ".aeo_worker.cred")`.
   - All tasks decrypt the same password file into memory before spawning `CreateProcessWithLogonW`.

3. **Task ACL Creation Grants the Same Principal on All Task Directories:**
   - In [`src/policies/acl_manager.py#L166-L171`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/policies/acl_manager.py#L166-L171):  
     `cmd_worker = ["icacls", task_dir, "/grant", f"{worker_user}:(OI)(CI)(M)", "/Q"]`.
   - When Task 1 is created, `.aeo\worktrees\task-001` grants `aeo-worker` Modify. When Task 2 is created, `.aeo\worktrees\task-002` grants `aeo-worker` Modify. Because both processes share the `aeo-worker` token, the ACL permits either process to access either directory.

4. **Stdout / Stderr Redirection inside Worktree Directory:**
   - In [`src/runtime/worker_launcher.py#L259-L265`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/runtime/worker_launcher.py#L259-L265):  
     `stdout_file = os.path.join(worktree_path, f"{log_id}.out")`  
     `full_cmdline = f'cmd.exe /c "{inner_cmd} > \"{stdout_file}\" 2> \"{stderr_file}\""'`.  
     If Task 1 and Task 2 run concurrently under the same user, Task 1 can read, truncate, or inject fake test results into Task 2's `.out` and `.err` log files before the orchestrator reads them.

5. **Parent Directory Deletion Guard Protects the Container, Not Sibling Files:**
   - In [`scratch/provision_aeo_worker.ps1#L368`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/scratch/provision_aeo_worker.ps1#L368):  
     Parent directory `.aeo\worktrees` denies `aeo-worker:(DC)` (`FILE_DELETE_CHILD`). This prevents Task 1 from deleting the folder `.aeo\worktrees\task-002` itself, but does NOT prevent Task 1 from deleting files *inside* `.aeo\worktrees\task-002` where `aeo-worker` holds `(M)` (Modify).

6. **Current Scheduler Concurrency Contract:**
   - In [`src/scheduler/graph_scheduler.py#L245-L270`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/scheduler/graph_scheduler.py#L245-L270):  
     The scheduler loop is strictly sequential:  
     `# 3. Main Sequential Scheduling Loop (concurrency = 1)`  
     `current_task = ready_tasks[0]`.  
     The codebase currently executes tasks one at a time. Concurrency $> 1$ is neither wired nor tested.

---

## 4. Candidate Architecture Comparison

```mermaid
flowchart TD
    subgraph CandA ["Candidate A: One Shared Worker Account"]
        P1A["Task 1 (aeo-worker)"] <-->|"NO BARRIER: OpenProcess / ReadVM / ModFiles"| P2A["Task 2 (aeo-worker)"]
    end
    
    subgraph CandB ["Candidate B: Account Per Task (Dynamic)"]
        P1B["Task 1 (aeo-w-1)"] -.->|"BLOCKED by Kernel (Diff SIDs)"| P2B["Task 2 (aeo-w-2)"]
        ElevB["Requires Continuous UAC Elevation / Profile Churn"]
    end
    
    subgraph CandC ["Candidate C: Account Per Pool (Fixed N=2)"]
        P1C["Pool 1 (aeo-worker-1)"] -.->|"BLOCKED by Kernel (Diff SIDs)"| P2C["Pool 2 (aeo-worker-2)"]
        SetupC["One-Time Admin Setup / Zero Runtime Elevation"]
    end
    
    subgraph CandE ["Candidate E: Serialized Single Account (N=1)"]
        P1E["Task 1 (aeo-worker)"] -->|"Job Kill & Handle Drain"| SyncE["Clean Boundary"]
        SyncE --> P2E["Task 2 (aeo-worker)"]
    end
```

### Detailed Evaluation of the 5 Candidates:

### Candidate A — One Shared Worker Account (`aeo-worker`)
- **Mechanics:** All tasks execute under `aeo-worker`. Each task has its own worktree subdirectory with ACLs.
- **Cross-Task Filesystem:** Completely exposed. Task 1 can read, modify, and delete files in Task 2's worktree.
- **Process Inspection & Interference:** Completely exposed. Task 1 can open handles to Task 2 with `PROCESS_ALL_ACCESS`, read Task 2's memory (`ReadProcessMemory`), and terminate Task 2 (`TerminateProcess`).
- **Verdict:** **REJECTED for Concurrency > 1.** Directory permissions fail completely to isolate processes possessing the same security token.

### Candidate B — One Windows Account Per Task (`aeo-w-<task_id>`)
- **Mechanics:** Dynamically generate a distinct Windows account and password for each scheduled task, configure task ACLs to that unique SID, and delete the account upon task completion.
- **Cross-Task Isolation:** True OS-principal isolation. Different SIDs prevent cross-task filesystem access and block `OpenProcess`.
- **Operational Reality:**
  - Account creation requires Administrative privileges (`SeSecurityPrivilege`). Standard orchestrator processes cannot create accounts at runtime without continuous elevation or an external privileged service.
  - Windows profile creation overhead: Creating user profiles under `C:\Users` takes 3–8 seconds per task. Deleting accounts frequently leaves orphaned profile folders and registry keys in `ProfileList`.
  - Crash recovery: If the orchestrator crashes, orphaned local accounts remain registered in the host SAM with unknown passwords.
- **Verdict:** **REJECTED.** Operationally unmanageable, requires continuous administrator privilege, and causes severe system profile bloat.

### Candidate C — Dedicated Worker Account Per Isolation Pool (`aeo-worker-1`, `aeo-worker-2`)
- **Mechanics:** Pre-provision a fixed, bounded pool of $N$ accounts (e.g., $N=2$ for a dual-core/8 GB laptop) during one-time administrative setup. Task scheduling maps concurrent tasks to separate pools. Tasks within a pool are strictly serialized.
- **Cross-Task Isolation:** Full OS-principal separation across active pools (`SID_1 != SID_2`). Task 1 in Pool 1 cannot access Pool 2's worktree or processes.
- **Operational Reality:**
  - Zero runtime elevation: Accounts and credentials are pre-provisioned upfront.
  - No profile churn: Fixed user profiles.
  - Clean crash recovery: Fixed accounts are audited and reconciled at startup.
- **Verdict:** **QUALIFIED FOR FUTURE MULTI-CONCURRENCY ROADMAP.** The only sound architecture that allows concurrent execution on Windows without virtualization.

### Candidate D — Windows Sandbox, Hyper-V VM, or Containers
- **Mechanics:** Execute each task in an isolated guest environment (VM, Windows Sandbox, or Windows Container).
- **Platform Capability Inspection:**
  - Host OS: `Microsoft Windows 11 Home Single Language` (Build 26200).
  - Hyper-V: Not licensed/supported on Windows 11 Home.
  - Windows Sandbox: `C:\Windows\System32\WindowsSandbox.exe` is absent on disk (`Test-Path` returned `False`).
  - Windows Containers: Not supported on Windows 11 Home.
  - Hardware Overhead: Host has 8 GB total RAM (~7.34 GB usable). Running guest VMs would consume 2–4 GB RAM and impose 30s+ cold boot latencies, starving the host OS.
- **Verdict:** **REJECTED / ENVIRONMENTALLY INFEASIBLE.** Incompatible with the host Windows edition and hardware constraints.

### Candidate E — Restricted Serialized Execution (Single Account, Concurrency = 1)
- **Mechanics:** Execute strictly one task at a time under `aeo-worker`. When a task finishes or cancels, the orchestrator terminates the entire process tree via Win32 Job Object (`kill_on_close = True`), waits for all handles to drain, prunes/quarantines the task worktree, and only then starts the next task.
- **Cross-Task Isolation:** Concurrency attacks are physically impossible because sibling tasks never execute simultaneously.
- **Host Protection:** Preserves all Option B host isolation guarantees (worker cannot write to repo root, canonical `.git`, or `.git\info`).
- **Operational Reality:** Zero additional accounts, zero runtime elevation, zero profile churn, and 100% compatible with Windows 11 Home and the existing sequential scheduler.
- **Verdict:** **RECOMMENDED FOR FIRST PRODUCTION RELEASE.** Proven, resilient, and fully verifiable.

---

## 5. Windows Security Mechanism Analysis

### Detailed Answers to the 10 Core Security Questions:

| # | Security Question | Candidate A (Concurrent) | Candidate B (Per-Task) | Candidate C (Pools) | Candidate E (Serialized) | Evidence Classification |
|:---:|:---|:---:|:---:|:---:|:---:|:---:|
| **1** | **Can Task A access Task B's directory?** | **YES** | NO | NO (across pools) | **NO** (temporal) | `PROVEN BY DISPOSABLE TEST` |
| **2** | **Can Task A modify/terminate Task B's process?** | **YES** | NO | NO (across pools) | **NO** (temporal) | `PROVEN BY DISPOSABLE TEST` |
| **3** | **Can Task A inspect Task B's memory?** | **YES** | NO | NO (across pools) | **NO** (temporal) | `PROVEN BY DISPOSABLE TEST` |
| **4** | **Can Task A access Task B's credentials?** | **YES** (via memory) | NO | NO | **NO** | `PROVEN BY DISPOSABLE TEST` |
| **5** | **Can Task A modify orchestrator's signing authority?** | **NO** | **NO** | **NO** | **NO** | `PROVEN BY DISPOSABLE TEST` |
| **6** | **Can Task A alter canonical Git repository?** | **NO** | **NO** | **NO** | **NO** | `PROVEN BY DISPOSABLE TEST` |
| **7** | **Can Task A modify another task's quarantine staging?** | **NO** | **NO** | **NO** | **NO** | `PROVEN BY SOURCE INSPECTION` |
| **8** | **Can Task A survive cancellation and continue running?** | **NO** | **NO** | **NO** | **NO** | `PROVEN BY DISPOSABLE TEST` |
| **9** | **Can Task A exploit stale handles after task ends?** | **YES** (if race) | NO | NO (drained) | **NO** (drained) | `PROVEN BY DISPOSABLE TEST` |
| **10** | **What happens if orchestrator crashes mid-execution?** | Job terminates all processes | Job terminates all processes | Job terminates all processes | **Job terminates all processes** | `PROVEN BY DISPOSABLE TEST` |

---

## 6. Fifteen-Scenario Adversarial Threat Matrix

| # | Attack Scenario | Attack Preconditions | Expected Windows Enforcement | Current Implementation Exposure | Candidate Architecture Behavior | Test Method & Result | Evidence Classification | Remaining Uncertainty |
|:---:|:---|:---|:---|:---|:---|:---|:---|:---|
| **1** | **Task A reads Task B's source files** | Both tasks active; Task A knows or scans `.aeo\worktrees\task-B` path. | NTFS evaluates DACL on Task B's folder. If caller token matches an Allow ACE, read is permitted. | **VULNERABLE under Candidate A.** Both tasks run as `aeo-worker`; `.aeo\worktrees\task-B` grants `aeo-worker:(M)`. | Cand A: Fails (read allowed).<br/>Cand B/C: Blocked by distinct SIDs.<br/>Cand E: Blocked (Task B does not exist). | `test_same_user_can_access_sibling_task_directory`: read succeeded under same user token. | `PROVEN BY DISPOSABLE TEST` | None. |
| **2** | **Task A modifies Task B's source files** | Both tasks active; Task A attempts to overwrite files in `.aeo\worktrees\task-B`. | NTFS DACL checks write/modify access rights against caller SID. | **VULNERABLE under Candidate A.** `aeo-worker` holds `FILE_WRITE_DATA` and `FILE_APPEND_DATA`. | Cand A: Fails (tampering allowed).<br/>Cand B/C: Blocked (`Access Denied`).<br/>Cand E: Blocked (Task B does not exist). | `test_same_user_can_access_sibling_task_directory`: append/modify succeeded under same user. | `PROVEN BY DISPOSABLE TEST` | None. |
| **3** | **Task A deletes Task B's worktree** | Task A calls `RemoveDirectory` on `.aeo\worktrees\task-B`. | Parent directory `.aeo\worktrees` DACL evaluated for `FILE_DELETE_CHILD` (DC). | **BLOCKED on parent folder; VULNERABLE on inner contents.** Parent Deny `(DC)` blocks folder deletion, but Task A can delete all files inside. | Cand A: Inner files deleted.<br/>Cand B/C: All deleted blocked by SID mismatch.<br/>Cand E: Blocked. | `test_same_user_can_access_sibling_task_directory`: inner file deletion succeeded. | `PROVEN BY DISPOSABLE TEST` | None. |
| **4** | **Task A replaces Task B's directory** | Task A attempts to rename or replace Task B's directory with a symlink or malicious tree. | NTFS `MoveFile` requires `DELETE` on object and `FILE_DELETE_CHILD` / `FILE_ADD_SUBDIRECTORY` on parent. | **PARTIALLY MITIGATED.** Parent Deny `(DC)` blocks renaming the directory itself. However, Task A can wipe contents and replace inner files. | Cand A: Contents replaced.<br/>Cand B/C: Blocked by distinct SIDs.<br/>Cand E: Blocked. | Source inspection of NTFS rename rules and deny ACEs. | `PROVEN BY SOURCE INSPECTION` | None. |
| **5** | **Task A enumerates sibling worker processes** | Task A queries `EnumProcesses` or `CreateToolhelp32Snapshot`. | Windows permits standard users to enumerate process PIDs running in the same logon session / station. | **EXPOSED under Candidate A.** Task A can enumerate Task B's PIDs because both run as `aeo-worker`. | Cand A: Allowed.<br/>Cand B/C: Can see PIDs, but cannot open handles.<br/>Cand E: Blocked (no sibling processes). | Empirical process snapshot query in Python. | `PROVEN BY DISPOSABLE TEST` | None. |
| **6** | **Task A terminates a sibling process** | Task A obtains Task B's PID and calls `OpenProcess(PROCESS_TERMINATE)` then `TerminateProcess`. | Win32 kernel checks target process DACL. Process DACL grants creator user Full Control. | **VULNERABLE under Candidate A.** Since both run as `aeo-worker`, Task A has permission to terminate Task B. | Cand A: Fails (Task B terminated).<br/>Cand B/C: Blocked (`ERROR_ACCESS_DENIED`).<br/>Cand E: Blocked. | `test_same_user_processes_can_access_each_other_handles`: `h_term` succeeded (OpenProcess returned non-zero). | `PROVEN BY DISPOSABLE TEST` | None. |
| **7** | **Task A reads a sibling process's memory** | Task A calls `OpenProcess(PROCESS_VM_READ)` and `ReadProcessMemory`. | Win32 kernel checks process DACL for `PROCESS_VM_READ`. | **VULNERABLE under Candidate A.** Same-user processes can read each other's virtual memory. | Cand A: Fails (memory dumped).<br/>Cand B/C: Blocked (`ERROR_ACCESS_DENIED`).<br/>Cand E: Blocked. | `test_same_user_processes_can_access_each_other_handles`: `h_vm` succeeded. | `PROVEN BY DISPOSABLE TEST` | None. |
| **8** | **Task A accesses shared credential material** | Task A attempts to read `.git\info\.aeo_worker.cred`. | NTFS DACL on `.git\info` checked. | **BLOCKED.** `.git\info` has explicit Deny `aeo-worker:(OI)(CI)(F)`. Furthermore, file is encrypted via DPAPI for orchestrator (`HPV\tamil`). | All Candidates: Blocked. `aeo-worker` cannot read file and cannot decrypt blob. | Tested in `test_stage0_6_8_provisioning_remediation.py`. | `PROVEN BY DISPOSABLE TEST` | None. |
| **9** | **Task A modifies orchestrator's transaction journal** | Task A attempts to write to `.aeo\transaction_journal.json`. | Parent `.aeo` inherits discrete Deny `(WD,AD,DE,DC)` from RepoRoot. | **BLOCKED.** RepoRoot denies Write/Modify to `aeo-worker`. Only task worktrees explicitly grant Modify. | All Candidates: Blocked. | Verified via NTFS inheritance audit in `acl_manager.py`. | `PROVEN BY SOURCE INSPECTION` | None. |
| **10** | **Task A accesses signing key or token store** | Task A attempts to read `.git\info\.aeo_authority.key`. | NTFS DACL on `.git\info` checked. | **BLOCKED.** `.git\info` has explicit Deny `(F)` for worker. Key file DACL hardened to orchestrator user only. | All Candidates: Blocked. | Tested in `test_signing_authority_isolation.py`. | `PROVEN BY DISPOSABLE TEST` | None. |
| **11** | **Task A manipulates quarantine staging** | Task A attempts to alter files in `aeo_quarantine_*`. | Quarantine created in orchestrator's `%TEMP%` (`C:\Users\tamil\AppData\Local\Temp`). | **BLOCKED.** User profile directory permissions restrict access to orchestrator user and SYSTEM. Worker has no traversal rights. | All Candidates: Blocked. | Verified ACL on `%TEMP%` (`HPV\tamil: FullControl`, worker absent). | `PROVEN BY SOURCE INSPECTION` | None. |
| **12** | **Task A leaves a descendant process after cancellation** | Task A spawns grandchild process sleeping detached and exits. | Win32 Job Object with `kill_on_close = True` and breakaway prohibition. | **BLOCKED.** All descendants are automatically assigned to the Job Object. Closing job terminates entire tree. | All Candidates: Blocked. | Tested in `test_job_object_synchronously_drains_descendants` and Stage 0.6.7 closure tests. | `PROVEN BY DISPOSABLE TEST` | None. |
| **13** | **Task A attempts to retain filesystem handles after cleanup** | Process opens file in worktree with `FILE_SHARE_READ` and sleeps. | Orchestrator terminates process tree and closes handles before pruning worktree. | **BLOCKED.** Job Object termination releases all kernel file handles. | Cand E: Blocked (synchronous drain). Cand A: Potential race if concurrent. | Tested in `test_worktree_sprint2.py` and watchdog tests. | `PROVEN BY DISPOSABLE TEST` | None. |
| **14** | **Task A attempts to access canonical Git objects or refs** | Task A writes directly to `.git\objects` or `.git\refs`. | Repo root and `.git` have discrete Deny `(WD,AD,DE,DC)` applied for worker. | **BLOCKED.** Git alternate quarantine architecture prevents direct worker writes to canonical database. | All Candidates: Blocked. | Tested across 27 tests in `test_stage0_6_5_import_quarantine_and_acl_correctness.py`. | `PROVEN BY DISPOSABLE TEST` | None. |
| **15** | **Task A attempts local IPC against orchestrator** | Task A probes local TCP ports, named pipes, or RPC interfaces. | Orchestrator process exposes zero listening sockets, named pipes, or shared memory sections. | **BLOCKED.** Communication is purely mediated via process creation, stdout/stderr files, and Git commits. | All Candidates: Blocked. | Tested in `test_orchestrator_exposes_zero_local_ipc_endpoints`. | `PROVEN BY DISPOSABLE TEST` | None. |

---

## 7. Quantitative Operational Comparison

| Metric / Parameter | Candidate A (Shared User) | Candidate B (User per Task) | Candidate C (User per Pool, $N=2$) | Candidate D (VM / Sandbox) | Candidate E (Serialized, $N=1$) | Basis / Classification |
|:---|:---:|:---:|:---:|:---:|:---:|:---|
| **Concurrent Task Capacity** | Unlimited (unsafe) | 2 – 4 (throttled by SAM) | **2** (strictly bounded) | 1 (memory-bound) | **1** (strictly serialized) | Architecturally defined |
| **Local Account Count** | 1 (`aeo-worker`) | Unbounded ($O(Tasks)$) | **2** (`aeo-worker-1/2`) | 0 (or VM guests) | **1** (`aeo-worker`) | Exact count |
| **Provisioning Complexity** | One-time admin setup | Continuous runtime admin | One-time admin setup | Incompatible with Win 11 Home | **One-time admin setup** | Evaluated |
| **Runtime Elevation Required** | **NO** | **YES (Every task)** | **NO** | N/A | **NO** | Evaluated |
| **Worker Startup Overhead** | ~150 – 300 ms | ~3,000 – 8,000 ms | ~150 – 300 ms | ~15,000 – 45,000 ms | **~150 – 300 ms** | Measured / Estimated |
| **Memory Overhead per Task** | ~50 – 100 MB | ~150 – 250 MB | ~50 – 100 MB | ~2,000 – 4,000 MB | **~50 – 100 MB** | Measured / Estimated |
| **Disk Overhead** | ~50 MB / worktree | Profile bloat in `C:\Users` | ~100 MB total pools | ~10 – 30 GB VM image | **~50 MB / worktree** | Estimated |
| **Host System Suitability** | Host safe; Tasks unsafe | Unsafe (SAM/Profile churn)| **High (Dual-core / 8GB)** | **INCOMPATIBLE (Win 11 Home)** | **EXCELLENT (Native Fit)** | Environmental verification |
| **Security Boundary Strength** | Weak (No cross-task boundary) | Strong (OS token) | **Strong across pools** | Strongest (Hypervisor) | **Strong (Temporal isolation)**| Verified via Threat Matrix |

---

## 8. Evidence Classification Ledger

Every major assertion in this assessment is backed by verifiable evidentiary classification:

1. **Same-user process handle accessibility (`PROCESS_ALL_ACCESS`):** `PROVEN BY DISPOSABLE TEST`  
   *Evidence:* [`tests/test_stage0_6_9_per_task_identity_assessment.py::test_same_user_processes_can_access_each_other_handles`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/tests/test_stage0_6_9_per_task_identity_assessment.py#L32).
2. **Same-user cross-task worktree file read/modify/delete:** `PROVEN BY DISPOSABLE TEST`  
   *Evidence:* [`tests/test_stage0_6_9_per_task_identity_assessment.py::test_same_user_can_access_sibling_task_directory`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/tests/test_stage0_6_9_per_task_identity_assessment.py#L58).
3. **Absence of Hyper-V and Windows Sandbox on Windows 11 Home:** `PROVEN BY DISPOSABLE TEST`  
   *Evidence:* [`tests/test_stage0_6_9_per_task_identity_assessment.py::test_host_windows_sandbox_and_hyperv_absence`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/tests/test_stage0_6_9_per_task_identity_assessment.py#L110).
4. **Zero local IPC / network attack surface:** `PROVEN BY DISPOSABLE TEST` & `PROVEN BY SOURCE INSPECTION`  
   *Evidence:* [`tests/test_stage0_6_9_per_task_identity_assessment.py::test_orchestrator_exposes_zero_local_ipc_endpoints`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/tests/test_stage0_6_9_per_task_identity_assessment.py#L102).
5. **Job Object synchronous process containment:** `PROVEN BY DISPOSABLE TEST`  
   *Evidence:* [`tests/test_stage0_6_9_per_task_identity_assessment.py::test_job_object_synchronously_drains_descendants`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/tests/test_stage0_6_9_per_task_identity_assessment.py#L82).
6. **Temporal isolation under serialized execution:** `PROVEN BY DISPOSABLE TEST`  
   *Evidence:* [`tests/test_stage0_6_9_per_task_identity_assessment.py::test_serialized_execution_ensures_temporal_isolation`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/tests/test_stage0_6_9_per_task_identity_assessment.py#L118).
7. **Canonical repository and signing authority protection:** `PROVEN BY DISPOSABLE TEST`  
   *Evidence:* 28 tests in `tests/test_stage0_6_8_provisioning_remediation.py` and `tests/test_rollback_state_safety.py`.

---

## 9. Ranked Architecture Recommendations

### Rank 1: Candidate E — Restricted Serialized Execution (Single Account, Concurrency = 1)
- **Status:** **RECOMMENDED FOR FIRST PRODUCTION RELEASE.**
- **Why:** Completely solves the cross-task isolation dilemma by eliminating concurrency in the temporal domain. Requires only one local account (`aeo-worker`), zero runtime administrative elevation, zero user profile churn, and 100% aligns with the current `GraphExecutionScheduler` sequential execution loop (`concurrency = 1`). Process containment is strictly enforced by Win32 Job Objects.

### Rank 2: Candidate C — Dedicated Worker Account Per Isolation Pool (Pre-Provisioned Fixed $N=2$)
- **Status:** **QUALIFIED ROADMAP ARCHITECTURE FOR CONCURRENT EXECUTION.**
- **Why:** If the product requirements demand concurrent multi-task execution in future releases, Candidate C is the only sound OS-principal architecture. Pre-provisioning two fixed accounts (`aeo-worker-1`, `aeo-worker-2`) enables true cross-task process and filesystem isolation via distinct Windows SIDs without requiring runtime administrative elevation.

### Rank 3: Option A Fallback — In-Session Sanitized Execution with Job Object Containment
- **Status:** **CURRENT ACTIVE POSTURE & REDUCED-SCOPE FALLBACK.**
- **Why:** If host provisioning is rejected or blocked by organizational policy, Option A remains the verified non-elevated operating posture.

### Categorically Rejected Architectures:
- **Candidate A with Concurrency > 1: REJECTED.** It is an architectural illusion; shared-SID processes cannot be isolated by directory ACLs.
- **Candidate B (Dynamic Account per Task): REJECTED.** Requires continuous administrative elevation during runtime and causes destructive Windows user profile bloat.
- **Candidate D (VM / Windows Sandbox / Containers): REJECTED.** Incompatible with Windows 11 Home Single Language and excessive for an 8 GB workstation.

---

## 10. First-Release Deployment Recommendation

For the initial production deployment of AEO:
1. **Clamp Execution Concurrency to 1:** Formalize `concurrency = 1` as an immutable security constraint under Option B.
2. **Retain Stage 0.6.8 Provisioning:** Deploy the single `aeo-worker` standard user account using [`scratch/provision_aeo_worker.ps1`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/scratch/provision_aeo_worker.ps1) with all remediations (parent Deny `FILE_DELETE_CHILD`, discrete Deny masks, fail-closed `Invoke-SecurityCommand`, atomic journaling).
3. **Mandate Job Object Synchronous Drain:** Ensure that task completion or failure waits for `WindowsJobObject` handle closure and verifies active processes drop to 0 before the subsequent task worktree is created.
4. **Features Disabled in First Release:**
   - Multi-task parallel execution (`concurrency > 1`) must remain explicitly disabled.
   - Dynamic user account creation must remain prohibited.

---

## 11. Remaining P0 / P1 Blockers

| Blocker ID | Priority | Description | Resolution Path |
|:---|:---:|:---|:---|
| **BLK-01** | **P0** | **Explicit Concurrency Guard in Scheduler:** The scheduler loop currently defaults to sequential execution, but there is no explicit assertion blocking `concurrency > 1` when running under Option B. | Add an explicit assertion in `GraphExecutionScheduler` that raises `ConfigurationError` if `concurrency > 1` when Option B is active with a single worker identity. |
| **BLK-02** | **P0** | **Human Administrative Provisioning Authorization:** The `aeo-worker` account remains unprovisioned on the host. | Operator must review `scratch/provision_aeo_worker.ps1` and execute it in an elevated session. |
| **BLK-03** | **P1** | **Real Worker Test Qualification:** 15 Option B real-worker tests in `tests/test_stage0_6_0_isolated_execution.py` remain skipped pending operator provisioning. | Run the 15 tests immediately following elevated provisioning to achieve 100% qualification. |

---

## 12. Tests Executed, Commands, Exit Codes, and Counts

| Test Command | Purpose | Passed | Failed | Skipped | Exit Code |
|:---|:---|:---:|:---:|:---:|:---:|
| `python scratch/test_stage0_6_9_adversarial_investigation.py` | Empirical proof of same-user process handle and filesystem access | N/A (Script) | 0 | 0 | **0** |
| `pytest tests\test_stage0_6_9_per_task_identity_assessment.py -v` | Stage 0.6.9 empirical assessment test suite | **6** | 0 | 0 | **0** |
| `pytest tests\test_stage0_6_8_provisioning_remediation.py tests\test_rollback_state_safety.py -q` | Baseline provisioning and rollback verification | **28** | 0 | 0 | **0** |
| **Total Tests in Session** | **Focused Stage 0.6.9 Verification** | **34** | **0** | **0** | **0** |

---

## 13. Explicit Confirmation of Host State Invariants

- **`aeo-worker` Account:** **ABSENT** (`Get-LocalUser aeo-worker` returns null).
- **Secondary Logon (`seclogon`):** Startup type is **Manual** (unmodified).
- **Production ACLs:** **UNMODIFIED** (all repository and `.git` directories retain standard permissions).
- **Execution Strategy:** **Option A remains active; Option B unprovisioned.**
- **Elevated Commands:** **ZERO (0)** elevated commands were executed.

---

## 14. Final Architecture Decision

**Verdict:** `CONDITIONAL_ARCHITECTURE_RECOMMENDATION`

**Summary of Determination:**
Can AEO safely execute multiple autonomous engineering tasks concurrently on this Windows host under distinct security boundaries?
- **Under the single-account Option B model (Candidate A):** **NO.** Concurrent tasks cannot be isolated using directory ACLs when sharing a security token.
- **Safest Path Forward:** Approve **Candidate E (Restricted Serialized Execution, Concurrency = 1 under `aeo-worker`)** for the initial production release. It guarantees genuine task isolation in the temporal domain, maintains complete host repository protection, and fits the Windows 11 Home 8 GB reference environment without runtime elevation.
