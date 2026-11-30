# AEO Stage 0.6.17 — Architecture B: Identity Replacement & Quarantine Investigation

**Classification:** P0 Security Architecture Investigation & Lifecycle Analysis  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.17  
**Host Platform:** Windows 11 Home Single Language (OS Build 26200, x86_64, NTFS)  
**Evaluated Architecture:** Architecture B — Identity Replacement and Quarantine (Per-Task Disposable Identity)  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Qualification Decision:** `PARTIALLY_QUALIFIED (UNVIABLE FOR UNATTENDED EXECUTION)`  
**Date:** November 10, 2026  

---

## 1. Executive Summary

Architecture B solves the core vulnerability of Architecture A (same-identity persistent-state contamination) by enforcing a strict non-reuse invariant:
> **Every worker identity executes exactly ONE untrusted task, is immediately transitioned to `QUARANTINED`, and is NEVER reused for subsequent tasks.**

To support future tasks, the orchestrator replaces retired identities with newly provisioned worker identities (`aeo-worker-01`, `aeo-worker-02`, ..., `aeo-worker-N`).

This investigation evaluated the security guarantees, operational overhead, administrative boundaries, and failure modes of Architecture B on Windows 11 Home. The investigation established:
1. **Strong Isolation Between Tasks:** Because no two tasks ever execute under the same Windows SID, user registry (`HKCU`) poisoning, user profile `AppData` backdoors, and DPAPI contamination from Task 1 **cannot affect Task 2**.
2. **The Administrative Account Creation Barrier:** Creating a local user account on Windows (`net user /add` or `New-LocalUser`) requires administrative privileges (`BUILTIN\Administrators`). An unprivileged orchestrator **cannot provision new identities on the fly**.
3. **Pool Exhaustion & Autonomous Starvation:** A pre-provisioned pool of size $N$ is exhausted after exactly $N$ tasks. Once exhausted, unattended execution grinds to a halt, requiring human operator intervention.
4. **Orphaned Profile Storage Accumulation:** Retiring identities without deleting their profile directories causes disk bloat scaling as $O(N \times \text{profile\_size})$, consuming gigabytes of storage that cannot be reclaimed unprivileged.

---

## 2. Architecture B Lifecycle & State Transitions

Architecture B extends the worker identity lifecycle into a one-way retirement pipeline:

```mermaid
stateDiagram-v2
    [*] --> UNINITIALIZED: Elevated Pre-Provisioning
    UNINITIALIZED --> AVAILABLE: Verified Clean Baseline
    AVAILABLE --> ASSIGNED: Task Dispatched
    ASSIGNED --> EXECUTING: Process Spawned (CreateProcessWithLogonW)
    EXECUTING --> DRAINING: Job Object Kill On Close
    DRAINING --> QUARANTINED: Task Complete (Permanent Quarantine)
    QUARANTINED --> RETIRED: Discard Identity Credentials
    RETIRED --> [*]: Requires Elevated Operator Cleanup & Replenishment
```

### Invariant Enforcement
- `QUARANTINED` identities are permanently blacklisted from task allocation (`TEST-0617-C01`).
- An identity cannot transition from `QUARANTINED` back to `AVAILABLE` without elevated account deletion and recreation.
- Orchestrator journals state transitions atomically to `task_attributes.json` or `identity_journal.json`.

---

## 3. Threat Mitigation Analysis: What Architecture B Solves

By guaranteeing that each task executes under a distinct Windows security principal (SID), Architecture B eliminates the largest class of persistent-state threats:

| Attack Vector | Architecture A (Same Identity Reused) | Architecture B (Identity Replaced) |
| :--- | :---: | :---: |
| **HKCU Registry AutoRun** | **VULNERABLE**: Persists in worker hive | **IMMUNE**: Worker hive never mounted again |
| **Python User-Site (`.pth`)** | **VULNERABLE**: Persists in `%APPDATA%` | **IMMUNE**: New identity has separate `%APPDATA%` |
| **Git Global Config (`.gitconfig`)**| **VULNERABLE**: Persists in `%USERPROFILE%` | **IMMUNE**: New identity has separate `%USERPROFILE%` |
| **DPAPI Master Key Poisoning** | **VULNERABLE**: Reuses same credential vault | **IMMUNE**: Master keys bound strictly to old SID |
| **PowerShell Profile Injections** | **VULNERABLE**: Persists in `Documents` | **IMMUNE**: New profile has empty `Documents` |
| **Task Worktree Retained DACL** | **VULNERABLE**: Same SID retains access | **IMMUNE**: Distinct SIDs denied access |

---

## 4. What Architecture B Does NOT Solve (Residual Threat Surfaces)

While distinct SIDs isolate user-level state, they **do not isolate machine-wide operating system resources**:

1. **Shared Directory Contamination (`C:\ProgramData`):**
   - Standard Windows users have write permissions to create new subdirectories in `C:\ProgramData`.
   - Task 1 (under `aeo-worker-01`) can plant a payload in `C:\ProgramData\SharedBuildCache\`.
   - Task 2 (under `aeo-worker-02`) has read permissions to that directory and can be tricked into loading it if toolpaths intersect (`TEST-0616-F01`).

2. **System Temporary Directories (`C:\Windows\Temp`):**
   - While unprivileged workers cannot write to `C:\Windows\Temp`, system-wide environment variables (`%TEMP%`, `%TMP%`) will default to system temp if task environment overrides fail.

3. **Machine Registry (`HKLM`):**
   - Although standard users cannot write to `HKLM`, any readable machine keys, COM class registrations, or system-wide installed drivers are shared across all worker identities.

4. **Local Network Ports & IPC:**
   - Both `aeo-worker-01` and `aeo-worker-02` can bind loopback ports (`127.0.0.1:8080`) or establish outbound TCP connections, creating potential side-channel communication or external network exposure.

---

## 5. Critical Operational Bottlenecks on Windows 11 Home

The fatal limitations of Architecture B are operational and administrative:

### 1. The Autonomous Execution Ceiling (Pool Exhaustion)
As proven by `TEST-0617-C02`:
- An autonomous orchestrator running overnight or across a large DAG needs to execute dozens or hundreds of tasks.
- If $N=3$ identities are pre-provisioned, the orchestrator **can execute exactly 3 tasks before complete exhaustion**.
- Task 4 halts immediately with `POOL_EXHAUSTED`.
- The system cannot continue without a human administrator opening an elevated PowerShell prompt to run provisioning scripts.
- **This defeats the core north star of an *Autonomous* Engineering Orchestrator.**

### 2. Disk Bloat and Storage Exhaustion
As demonstrated by `TEST-0617-C03`:
- Each worker logon creates a user profile under `C:\Users\aeo-worker-XX`.
- Modern build toolchains (Cargo, npm, pip, Rust) download dependencies that rapidly balloon profile directories to 500MB - 5GB per worker.
- 50 executed tasks create 50 orphaned profile directories, consuming 25GB - 250GB of disk space.
- An unprivileged orchestrator cannot delete these profile directories because they are owned by distinct user SIDs.
- Disk exhaustion becomes inevitable without periodic elevated cleanup.

### 3. Account Provisioning Overhead
- Pre-provisioning 100 accounts in advance (`aeo-worker-01` to `aeo-worker-100`) pollutes the local SAM, bloats the Windows logon screen (unless hidden via SpecialAccounts registry keys), and complicates Windows Update and user management.
- Pre-generating and storing 100 DPAPI-encrypted credential files introduces substantial secret management overhead.

---

## 6. Qualification Verdict & Summary

| Dimension | Architectural Evaluation |
| :--- | :--- |
| **Task-to-Task Isolation** | **EXCELLENT**: Hardware/kernel token boundary prevents user-state contamination. |
| **Shared Resource Isolation** | **PARTIAL**: Machine-wide state (`ProgramData`, ports) remains shared. |
| **Autonomous Feasibility** | **FAILED**: Pool of size $N$ starves after $N$ tasks; cannot provision unprivileged. |
| **Storage Management** | **POOR**: Orphaned profiles accumulate indefinitely without elevated cleanup. |
| **Windows 11 Home Fit** | **POOR**: Requires recurring administrative intervention for account replenishment. |

### Formal Verdict
```text
PARTIALLY_QUALIFIED (UNVIABLE FOR UNATTENDED EXECUTION)
```
**Conclusion:** Architecture B provides genuine security isolation between sequential tasks, but cannot support continuous unattended execution on Windows 11 Home due to pool exhaustion and the administrative requirement for account creation and profile deletion.
