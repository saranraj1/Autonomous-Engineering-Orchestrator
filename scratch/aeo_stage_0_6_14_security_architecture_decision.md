# Architecture Decision Record (ADR): Cross-Task Persistent State Isolation in AEO

**ADR Identifier:** ADR-AEO-0614-PERSISTENT-STATE  
**Status:** PROPOSED FOR INDEPENDENT OPERATOR REVIEW  
**Date:** November 10, 2026  
**Target Platform:** Windows 11 Home Single Language (OS Build 26100.1882, x86_64, NTFS)  
**Authors:** Senior Windows Security Architect & Python Runtime Engineer  

---

## 1. Title & Architectural Decision

### Title:
**Adoption of Single-Worker Serialized Execution with Explicit Workload and API Limitations (Candidate E1)**

### Decision:
# **`RETAIN_SHARED_SID_WITH_EXPLICIT_LIMITATIONS`**

AEO retains the single-worker, strictly serialized execution model under a dedicated standard local Windows account (`aeo-worker`), fortified by application-level environment whitelisting, task-local cache redirection, command-line interpreter hardening, and kernel Job Object containment.

Crucially, this architecture **explicitly acknowledges and documents** that it does not provide operating-system-enforced isolation against arbitrary native binaries that directly query Win32 registry APIs (`RegOpenKeyEx(HKEY_CURRENT_USER, ...)`) or drop persistence files in `%USERPROFILE%`. Execution of untrusted arbitrary native binaries is formally classified as **OUT OF SCOPE** under Candidate E.

---

## 2. Context & Problem Formulation

In Stage 0.6.13, AEO verified serialized task boundary controls (kernel byte locking, recursive DACL resets on retained worktrees, process drainage). However, an unresolved architectural question emerged:

> **"Can Task A modify persistent user-level state that influences, changes, or compromises the execution of Task B under the same Windows security principal?"**

On Windows, all processes executing under the same security principal (`aeo-worker`) share:
1. The user registry hive: `HKEY_CURRENT_USER` (mapped from `HKEY_USERS\<Worker-SID>`).
2. The user profile directory: `%USERPROFILE%` (`C:\Users\aeo-worker`), including `%APPDATA%` and `%LOCALAPPDATA%`.
3. The Windows Credential Manager store.

If Task A modifies `HKCU\Environment`, creates user-level registry keys, or drops files into `%USERPROFILE%`, the Windows kernel natively allows this access and preserves it across logons and process exits.

---

## 3. Security Requirements

1. **Deterministic Execution Independence:** A benign Task B must execute without inheriting poisoned environment variables, hijacked build caches, or malicious Git hooks from Task A.
2. **Fail-Closed Operation:** If boundary cleanup, process termination, or workspace locking fails, task execution must immediately halt.
3. **Windows 11 Home Compatibility:** The architecture must execute natively on Windows 11 Home Single Language without requiring unsupported hypervisor features.
4. **Unprivileged Runtime Execution:** The orchestrator must execute daily autonomous workloads as an unprivileged standard user without triggering UAC elevation prompts during task execution.

---

## 4. Evaluated Architectural Alternatives

| Option | Architecture | Key Mechanism | Evaluation on Windows 11 Home |
|---|---|---|---|
| **E1** | **Shared SID, Strict Serialization (Selected)** | Single `aeo-worker` account; process env whitelist; task-local cache redirection; kernel byte locking; Job Object. | **FEASIBLE & OPERATIONAL.** Provides strong isolation for supported developer tools; lacks OS-level registry boundary for direct Win32 APIs. |
| **E2** | **Shared SID + Disposable Profile** | Single `aeo-worker` with Mandatory Profile (`NTUSER.MAN`) or temporary profile. | **REJECTED.** Requires Administrator rights to configure in `HKLM`; does not prevent NTFS filesystem writes in `%USERPROFILE%`. |
| **E3** | **Dynamic Per-Task Windows Accounts** | Orchestrator creates a fresh Windows user account (`aeo-task-<uuid>`) for every task and deletes it on cleanup. | **REJECTED.** Creating Windows accounts requires Administrator elevation on every task, destroying unattended autonomous execution. |
| **E4** | **Bounded Identity Pool (`aeo-worker-01..02`)** | Operator provisions a small pool of N worker accounts upfront. Orchestrator rotates accounts sequentially. | **STRONG FUTURE CANDIDATE.** Solves same-SID persistence between consecutive tasks; requires multi-account provisioning upfront. |
| **E5** | **Stronger OS Virtualization (Hyper-V / Sandbox)** | Virtual machine or Windows Sandbox per task. | **REJECTED.** Not natively supported on Windows 11 Home Single Language; high resource overhead. |

---

## 5. Rationale for Rejection of Alternatives

### 1. Rejection of Dynamic Per-Task Accounts (E3)
While per-task accounts provide genuine OS-level security boundaries (separate SIDs, separate `HKCU`, separate `%USERPROFILE%`), Windows security architecture strictly reserves user account creation (`NetUserAdd` / `New-LocalUser`) to elevated administrators (`SeCreateTokenPrivilege` / Administrator group). Because AEO is designed to run unattended overnight without human elevation prompts, runtime account creation is fundamentally unviable.

### 2. Rejection of Profile-Free Execution (`LOGON_WITH_PROFILE` Omission)
Omitting `LOGON_WITH_PROFILE` in `CreateProcessWithLogonW` creates an interactive token without loading `NTUSER.DAT`. While this suppresses `HKCU`, it completely breaks the developer toolchain: Git, npm, Cargo, Python, and PowerShell all fail or crash when `%USERPROFILE%` is missing or unmapped.

### 3. Rejection of Disposable / Mandatory Profiles (E2)
Configuring `NTUSER.MAN` or temporary profiles requires elevated writes to `HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList`. Furthermore, `NTUSER.MAN` only discards registry writes; any file written to `%USERPROFILE%` persists on NTFS.

---

## 6. The Selected Architecture: Candidate E1 with Explicit Limitations

AEO adopts Candidate E1 with the following strict technical boundaries:

### A. Defenses Enforced by AEO
1. **Process Environment Whitelisting:** Subprocesses never inherit the ambient Windows environment or user registry variables. `get_hardened_worker_env` provides an explicit, sterile whitelist.
2. **Task-Local Cache Redirection:** All package and build caches (`PIP_CACHE_DIR`, `PYTHONPYCACHEPREFIX`, `npm_config_cache`, `YARN_CACHE_FOLDER`, `CARGO_HOME`, `CCACHE_DIR`, `TEMP`, `TMP`) are redirected strictly inside the task worktree.
3. **Interpreter & Tool Hardening:**
   - Python is always invoked with `-s` (no user-site packages) and `-E` (ignore environment).
   - Git is always invoked with `GIT_CONFIG_GLOBAL=nul`, `GIT_CONFIG_NOSYSTEM=1`, and `-c core.hooksPath=NUL`.
   - Option B launcher invokes `cmd.exe /d /c` to suppress `AutoRun` registry hijacking.
4. **In-Worktree Binary Rejection:** Any executable residing within the untrusted worktree path is strictly rejected.
5. **Deterministic Boundary Sanitization:** Job Objects enforce process termination with double-checked drainage; all task cache and temp directories are wiped upon task completion.
6. **Retained Worktree Lockdown:** If a worktree is retained for diagnostic inspection, all worker permissions are stripped via `isolate_retained_worktree` with recursive child DACL inheritance resets.

### B. Explicitly Documented Limitations (Out of Scope)
1. **Direct Win32 Registry API Queries:** Any untrusted native binary that calls `RegOpenKeyEx(HKEY_CURRENT_USER, ...)` can observe or modify user registry state under the worker SID.
2. **Arbitrary File Droppers in User Profile:** Files written directly to `%USERPROFILE%` outside redirected cache directories persist across tasks.
3. **Workload Acceptance Bound:** AEO Candidate E is certified **only** for managed development toolchains (Python, Git, Node.js, Rust, C/C++ compiler tools). Hostile or untrusted native binaries that execute arbitrary machine code must not be dispatched under Candidate E.

---

## 7. Operational & Migration Implications

1. **Immediate Operating Posture:** Option A remains active; Option B remains unprovisioned pending operator authorization.
2. **Future Path to Full OS Boundary (Candidate E4):**  
   If the operator requires OS-enforced isolation for untrusted native binaries, the recommended path is **Candidate E4 (Bounded Identity Pool)**:
   - Operator provisions 2 or 3 worker accounts during setup (`aeo-worker-01`, `aeo-worker-02`).
   - AEO rotates between Worker 01 and Worker 02 on sequential tasks.
   - Task B executes under a distinct SID from Task A, providing hardware-enforced token separation without requiring runtime elevation.

---

## 8. Final Decision Sign-off

- **Architecture Decision:** `RETAIN_SHARED_SID_WITH_EXPLICIT_LIMITATIONS`
- **Qualification Status:** `QUALIFIED_WITHIN_DOCUMENTED_SCOPE`
- **Host Security Invariants:** Preserved (0 elevated commands executed, Option A active, Option B unprovisioned).
