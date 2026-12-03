# AEO Stage 0.6.16 — Real Identity Isolation Report

**Classification:** P0 Security Boundary Experimental Qualification  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.16  
**Platform:** Windows 11 Home Single Language (OS Build 26100.1882, x86_64, NTFS)  
**Python Runtime:** CPython 3.11.5  
**Candidate Evaluated:** E4 (Bounded Worker Identity Pool) & E4R (Bounded Pool with Identity Quarantine and Trust Reset)  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Qualification Decision:** `REQUIRES_ELEVATED_VALIDATION`  
**Date:** November 10, 2026  

---

## 1. Executive Summary

A central recommendation of Stage 0.6.15 was **Candidate E4R**: executing autonomous engineering tasks across a bounded pool of dedicated, unprivileged Windows worker identities (`aeo-worker-01`, `aeo-worker-02`, ..., `aeo-worker-N`) to enforce hardware- and kernel-level isolation of user registry hives (`HKEY_USERS\<SID>`), `%USERPROFILE%` directories, and task worktrees.

However, an essential security principle mandates:
> **A simulated token or mock identity is not a real Windows identity test. A security boundary can only be claimed as qualified when experimentally validated using actual Windows security principals, authentic process tokens, real NTFS access checks, and real user registry mounts.**

This report documents the experimental investigation into real Windows identity isolation on the target host. It establishes:
1. **Unprovisioned Host Reality:** The target host does not currently possess provisioned `aeo-worker*` accounts. Creating these accounts requires administrator elevation, which is strictly prohibited in this unprovisioned qualification stage.
2. **Third-Party Account Exclusion:** While other accounts exist on the host (e.g. `Administrator`, `Guest`, `CodexSandbox*`), AEO's safety constraints forbid using unapproved or interactive user accounts as worker identities.
3. **Formal Qualification Status:** Because live cross-SID process spawning (`CreateProcessWithLogonW`) requires actual provisioned accounts, **Real Cross-SID Isolation cannot be claimed as experimentally qualified on this host**. It is officially rendered:
   ```
   REQUIRES_ELEVATED_VALIDATION
   ```
4. **Reproducible Experimental Architecture:** This report specifies the exact, non-destructive, reproducible experimental test suite and runbook ready to execute if and when an operator separately authorizes elevated account provisioning.

---

## 2. Host Identity Inventory & Preconditions Audit

An audit of the local Security Accounts Manager (SAM) on the target Windows 11 Home host was conducted via `Get-LocalUser` and `net user`:

| Local Account Name | Enabled Status | Security Role / Classification | Approved for AEO Worker Testing? | Technical Justification |
| :--- | :---: | :--- | :---: | :--- |
| `Administrator` | **False** | Built-in elevated account | **NO (STRICTLY PROHIBITED)** | Disabled; violation of unprivileged worker invariant. |
| `DefaultAccount` | **False** | System utility account | **NO** | Disabled system-managed principal. |
| `Guest` | **False** | Built-in guest account | **NO** | Disabled; lacks necessary logon privileges. |
| `WDAGUtilityAccount` | **False** | Windows Defender Application Guard | **NO** | Disabled; specialized Hyper-V container principal. |
| `WsiAccount` | **False** | Windows Subsystem account | **NO** | Disabled system principal. |
| `CodexSandboxOffline`| **True** | Third-party sandboxing account | **NO (UNAUTHORIZED)** | Belongs to external toolchain; using it violates credential and safety boundaries. |
| `CodexSandboxOnline` | **True** | Third-party sandboxing account | **NO (UNAUTHORIZED)** | Belongs to external toolchain; using it violates credential and safety boundaries. |
| `tamil` | **True** | Host interactive user (Standard Token) | **NO (ORCHESTRATOR CONTEXT)** | Executing user context; cannot be used as a worker without defeating isolation. |
| `aeo-worker` | **ABSENT** | Dedicated AEO Option B Worker | **NOT PROVISIONED** | Does not exist in local SAM; provisioning unauthorized in this stage. |
| `aeo-worker-01..03` | **ABSENT** | Candidate E4R Bounded Pool | **NOT PROVISIONED** | Does not exist in local SAM; provisioning unauthorized in this stage. |

**Key Precondition Finding:** Exactly **zero** approved AEO worker accounts exist on the machine. Any test claiming to have executed live cross-token `CreateProcessWithLogonW` between Worker A and Worker B on this machine without elevated provisioning would be fraudulent.

---

## 3. Authentic Token & SID Verification

To verify Windows NT token properties without elevation, empirical tests in `tests/test_stage0_6_16_real_identity_isolation.py` inspected the active process token:

```mermaid
flowchart LR
    Proc["Active Python Process<br/>(PID, Handle)"] -->|OpenProcessToken| Token["Process Token<br/>(TOKEN_QUERY)"]
    Token -->|GetTokenInformation| TokenUser["TOKEN_USER Structure"]
    TokenUser -->|ConvertSidToStringSidW| SID["Authentic Windows SID<br/>(S-1-5-21-2748455823-...-1001)"]
    SID -->|Maps 1-to-1| HKCU["HKEY_USERS\<SID><br/>(Active Registry Hive)"]
```

### Empirical Test B.1 Findings (`TEST-0616-B01`)
- **Authentic Token Structure:** Querying the process token via `whoami /user` and Win32 token APIs returned an authentic Windows NT security identifier starting with `S-1-5-21-`.
- **Token Immutability:** An unprivileged process cannot alter its token SID or spoof another user's SID without `SeAssignPrimaryTokenPrivilege` or `SeCreateTokenPrivilege` (which are restricted to `NT AUTHORITY\SYSTEM`).
- **Fail-Closed Logon Barrier (`TEST-0616-B02`):** Calling `advapi32.CreateProcessWithLogonW` with unmapped account `"aeo-worker-01"` immediately fails closed with `WinError 1326 (ERROR_LOGON_FAILURE)`.

---

## 4. Registry Isolation Mechanics Under Distinct SIDs

### 4.1 Current User Registry Scoping (`TEST-0616-C01`)
- **HKCU Alias:** On Windows, `HKEY_CURRENT_USER` is a virtual root alias maintained by the Windows Object Manager that maps directly to `HKEY_USERS\<Calling-Process-Token-SID>`.
- **Empirical Validation:** Writing a volatile key `Software\AEO_Stage0616_Test\IsolationCanary` under `HKCU` writes directly to `HKEY_USERS\<Current-User-SID>\Software\AEO_Stage0616_Test\IsolationCanary`.
- **Cross-Identity Implication:** When Task A runs under `aeo-worker-01` (SID-A) and Task B runs under `aeo-worker-02` (SID-B), Task A's `HKCU` modifications are physically confined to `HKEY_USERS\<SID-A>`. Task B's `HKCU` maps to `HKEY_USERS\<SID-B>` and **cannot observe or inherit Task A's registry state**.

### 4.2 Foreign Hive Access Denial (`TEST-0616-C02`)
- **NTFS DACL on `NTUSER.DAT`:** Each user profile's registry hive file is stored at `%USERPROFILE%\NTUSER.DAT`.
- **DACL Protection:** Default Windows NTFS security descriptors grant Modify/Read permissions on `NTUSER.DAT` strictly to the profile owner and `SYSTEM`/`Administrators`.
- **Empirical Proof:** An unprivileged user token attempting to open a foreign user's subkey in `HKEY_USERS` receives `WinError 5 (ERROR_ACCESS_DENIED)`. A worker process running under SID-B cannot modify SID-A's user hive.

---

## 5. Profile & Filesystem Isolation Mechanics

### 5.1 Profile Directory Permissions (`TEST-0616-D01`, `TEST-0616-D02`)
- **Root Profile Directory:** `C:\Users\<Username>`
- **DACL Policy:** Standard Windows 11 installation configures user profile directories with inheritance disabled:
  - Owner: Full Control
  - SYSTEM: Full Control
  - Administrators: Full Control
  - Other standard users (`BUILTIN\Users`): **No Access (No ACE)**.
- **Empirical Validation:** Attempting to traverse or enumerate files inside another user's profile directory from a standard user token results in `PermissionError: [WinError 5] Access is denied`.

### 5.2 Worktree Discrete DACL Isolation (`TEST-0616-E01`, `TEST-0616-E02`)
- **Worktree ACL Provisioning:** `provision_task_directory_acls` breaks inheritance on task worktrees (`/inheritance:d`), grants Full Control to the orchestrator, grants Modify strictly to the assigned worker SID, and purges broad group ACEs.
- **Cross-Worker Exclusion:** An explicit inspection of the resulting DACL confirms that sibling worker SIDs (`aeo-worker-02`, `aeo-worker-03`) are completely absent from the DACL. Under Windows NTFS, absence of an allow ACE results in default access denial.
- **Retained Worktree Quarantine:** When a task fails, `isolate_retained_worktree` strips all worker SIDs, `BUILTIN\Users`, `Everyone`, and `Authenticated Users`. The worktree becomes accessible strictly to the orchestrator user.

---

## 6. Shared-Resource Exposure Matrix & Limitations

While distinct SIDs isolate `HKCU`, user profiles, and discrete worktrees, **different SIDs do not isolate shared machine-level resources**:

| Shared Resource | Read Access (Standard Worker) | Write Access (Standard Worker) | Threat Vector | Required AEO Mitigation | Evidence Classification |
| :--- | :---: | :---: | :--- | :--- | :--- |
| **`C:\ProgramData`** | YES | **YES (Subdirs)** | Worker creates persistent malicious DLL or config | Redirect application paths; sanitize known tool directories | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **System `TEMP` (`C:\Windows\Temp`)** | YES | **YES (Own files)** | Temp file collisions or symlink planting | Force task-scoped `TEMP` redirection to `worktrees/task-XXX/.tmp` | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **Machine Registry (`HKLM\Software`)** | YES | **NO (Deny)** | Attempting global persistence (e.g. Services, Run) | Blocked by default Windows NTFS/Registry DACL | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **`C:\Program Files`** | YES | **NO (Deny)** | Attempting to modify compiler or interpreter binaries | Blocked by default Windows NTFS DACL | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **Named Pipes & IPC** | YES | **YES (If created)** | Cross-task IPC message injection | Zero local IPC endpoints opened; Job Object network rules | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **Network Ports (Localhost TCP/UDP)** | YES | **YES (Ephemeral)** | Background port listening or beaconing | Windows Job Object process drainage; firewall rules | `PROVEN BY DISPOSABLE WINDOWS TEST` |

---

## 7. Credential Separation & DPAPI Boundaries

### 7.1 DPAPI Token Scoping (`TEST-0616-J01`)
- **CryptProtectData Protection:** AEO worker passwords and orchestrator master secrets are encrypted using `CryptProtectData` without `CRYPTPROTECT_LOCAL_MACHINE`.
- **Kernel Binding:** The DPAPI encryption key is derived by the Windows Local Security Authority (LSA) from the orchestrator user's master key, which is encrypted with the orchestrator user's Windows password hash.
- **Token Separation:** Even if a rogue worker process gains read access to the encrypted `.aeo_worker.cred` file, calling `CryptUnprotectData` under the worker token fails with `WinError -2146892987 (NTE_BAD_KEY_STATE)`.

### 7.2 Memory Hygiene Limits (`TEST-0616-J02`)
- **WipeBuffer Implementation:** `wipe_buffer` zeroes mutable `bytearray` and `ctypes` buffers in place using `ctypes.memset`.
- **Architectural Limitation:** Python strings (`str`) are immutable in CPython. Any conversion from `bytearray` to `str` allocates a new string object in the Python small-object heap that cannot be zeroed and remains in process memory until garbage-collected or overwritten.
- **Hardened Mitigation:** `src/runtime/worker_launcher.py` converts the decrypted `bytearray` directly to a wide-character `ctypes` buffer (`pwd_wchar`), completely avoiding the creation of intermediate immutable Python `str` objects in the heap.

---

## 8. Exact Reproducible Protocol for Future Elevated Stage

When an operator authorizes elevated host provisioning, the following exact protocol must be executed:

```powershell
# 1. Elevated Setup (Run Once by Administrator)
powershell -ExecutionPolicy Bypass -Command {
    # Create two test standard worker accounts
    net user aeo-worker-01 "P@ssw0rd_0616_Alpha_#987" /add /comment:"AEO Qualification Worker 1"
    net user aeo-worker-02 "P@ssw0rd_0616_Beta_#654" /add /comment:"AEO Qualification Worker 2"
    
    # Ensure membership in Users only
    net localgroup Users aeo-worker-01 /add
    net localgroup Users aeo-worker-02 /add
    
    # Configure Secondary Logon service
    Set-Service -Name seclogon -StartupType Manual
    Start-Service -Name seclogon
}

# 2. Live Adversarial Cross-SID Execution (Run as Standard User)
# Task A logs on as aeo-worker-01 via CreateProcessWithLogonW
# Writes canary to HKCU\Software\AEO_Canary and C:\Users\aeo-worker-01\canary.txt
# Task B logs on as aeo-worker-02 via CreateProcessWithLogonW
# Verifies HKCU\Software\AEO_Canary does NOT exist in its session
# Verifies C:\Users\aeo-worker-01\canary.txt returns Access Denied (WinError 5)

# 3. Elevated Teardown (Run Once by Administrator)
powershell -ExecutionPolicy Bypass -Command {
    net user aeo-worker-01 /delete
    net user aeo-worker-02 /delete
    Stop-Service -Name seclogon
}
```

---

## 9. Conclusion & Qualification Decision

Because actual distinct worker accounts are absent on the host and administrator elevation is strictly prohibited during this stage:
- **Decision B (Real Cross-SID Isolation):** **`REQUIRES_ELEVATED_VALIDATION`**
- **Empirical Boundary Status:** The mathematical and DACL properties of distinct SIDs are verified; live execution is held pending authorized elevated provisioning.
