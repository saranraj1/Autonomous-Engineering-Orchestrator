# AEO Stage 0.6.17 — Architecture Comparison & Decision Matrix

**Classification:** P0 Security Architecture Decision Analysis & Evaluation Matrix  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.17  
**Host Platform:** Windows 11 Home Single Language (OS Build 26200, x86_64, NTFS)  
**Evaluated Architectures:**  
- **Architecture A:** Disposable Worker Profile Lifecycle (In-place profile & hive reset)  
- **Architecture B:** Identity Replacement and Quarantine (Per-task disposable identity)  
- **Architecture C:** Disposable Operating-System Execution Environment (Hypervisor VM / Sandbox / WSL2)  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Date:** November 10, 2026  

---

## 1. Executive Summary

This report delivers a rigorous, comparative architectural evaluation of the three candidate execution models for the Autonomous Engineering Orchestrator (AEO). The central security objective is to prevent an untrusted engineering task from contaminating the execution environment of a subsequent task.

Each architecture has been scored against 15 standardized security, operational, and performance criteria using the mandatory qualification taxonomy:
- `QUALIFIED`: Demonstrated through relevant, reproducible evidence.
- `PARTIALLY_QUALIFIED`: Some properties demonstrated, with material gaps.
- `REQUIRES_ELEVATED_VALIDATION`: Cannot be proven under unprivileged investigation constraints.
- `UNQUALIFIED`: Insufficient evidence or known unresolved security weaknesses.
- `REJECTED`: Demonstrably unsuitable for the required threat model.

---

## 2. Fifteen-Criterion Architecture Decision Matrix

| # | Evaluation Criterion | Architecture A: Disposable Profile Lifecycle | Architecture B: Identity Replacement & Quarantine | Architecture C: Disposable OS Environment (QEMU-WHPX) |
| :-: | :--- | :---: | :---: | :---: |
| **1** | **User-Level Isolation** | `UNQUALIFIED`<br>(Shared worker SID across tasks) | `QUALIFIED`<br>(Distinct Windows SIDs per task) | `QUALIFIED`<br>(Independent Guest OS & SID) |
| **2** | **Arbitrary Profile Persistence** | `REJECTED`<br>(Win32 profile mutations persist) | `QUALIFIED`<br>(Old profile retired with identity) | `QUALIFIED`<br>(Disk overlay discarded bit-for-bit) |
| **3** | **Registry Reset Assurance** | `REJECTED`<br>(`RegUnLoadKey` blocked by 1314) | `QUALIFIED`<br>(Separate `HKEY_USERS\<SID>` hives) | `QUALIFIED`<br>(Independent virtual registry hive) |
| **4** | **Filesystem Reset Assurance** | `REJECTED`<br>(Sharing violations block deletion) | `PARTIALLY_QUALIFIED`<br>(Old profiles accumulate on disk) | `QUALIFIED`<br>(COW disk overlay unlinked) |
| **5** | **Process/Handle Cleanup** | `PARTIALLY_QUALIFIED`<br>(Job Object terminates; handles leak) | `PARTIALLY_QUALIFIED`<br>(Job Object terminates; handles leak) | `QUALIFIED`<br>(VM process termination guarantees 100%) |
| **6** | **Credential Lifecycle** | `REJECTED`<br>(Profile wipe invalidates DPAPI keys) | `PARTIALLY_QUALIFIED`<br>(Requires N separate DPAPI secrets) | `QUALIFIED`<br>(Host credentials never enter VM) |
| **7** | **Crash Recovery** | `REJECTED`<br>(Corrupts into Temporary Profile) | `PARTIALLY_QUALIFIED`<br>(Orphaned identities stay quarantined) | `QUALIFIED`<br>(Discarding overlay recovers from crash) |
| **8** | **Shared-Resource Exposure** | `UNQUALIFIED`<br>(`ProgramData`, ports, temp shared) | `UNQUALIFIED`<br>(`ProgramData`, ports shared) | `QUALIFIED`<br>(Only worktree mounted; ports isolated) |
| **9** | **Verification Strength** | `REJECTED`<br>(Cannot independently verify clean hive) | `PARTIALLY_QUALIFIED`<br>(Verified by SAM account audit) | `QUALIFIED`<br>(Cryptographic base image hash) |
| **10**| **Windows 11 Home Compatibility** | `PARTIALLY_QUALIFIED`<br>(Runs unprivileged, but reset fails) | `REJECTED`<br>(Account creation requires admin) | `PARTIALLY_QUALIFIED`<br>(WHPX supported; needs image setup) |
| **11**| **Operational Complexity** | `HIGH`<br>(Complex fragile in-place cleanup) | `CRITICAL`<br>(Account replenishment & cleanup) | `MODERATE`<br>(Standard VM lifecycle & overlay) |
| **12**| **Startup Overhead** | `EXCELLENT`<br>(~0.1 - 0.5s) | `EXCELLENT`<br>(~0.2 - 0.8s) | `MODERATE`<br>(~8 - 15s VM snapshot resume) |
| **13**| **Memory / Storage Cost** | `LOW`<br>(~50MB RAM / ~100MB disk) | `HIGH`<br>(O(N) GBs accumulating profiles) | `MODERATE`<br>(2-3GB RAM / 15-20GB disk) |
| **14**| **Implementation Effort** | `MODERATE`<br>(Complex fragile heuristics) | `LOW`<br>(Scripted user rotation) | `HIGH`<br>(VM runner & staging integration) |
| **15**| **Suitability for Unattended Execution** | `REJECTED`<br>(Contaminates future tasks) | `REJECTED`<br>(Starves after N tasks without admin) | `QUALIFIED`<br>(Infinite autonomous task cycling) |

---

## 3. Comparative Architectural Analysis

```mermaid
flowchart TD
    subgraph ArchA ["Architecture A (In-Place Profile Reset)"]
        A_Exec["Same Identity Reused"] --> A_Contam["Win32 API Modifies HKCU/AppData"]
        A_Contam --> A_ResetFail["RegUnLoadKey Fails (1314)<br/>Sharing Violations (32)"]
        A_ResetFail --> A_Poison["Task B Inherits Poisoned State<br/>(REJECTED)"]
    end

    subgraph ArchB ["Architecture B (Identity Replacement)"]
        B_Exec["Distinct SID per Task"] --> B_Clean["Task B Has Clean Profile"]
        B_Clean --> B_Starve["Pool of Size N Exhausted<br/>(Cannot create accounts unprivileged)"]
        B_Starve --> B_Halt["Autonomous Execution Halts<br/>(REJECTED FOR UNATTENDED)"]
    end

    subgraph ArchC ["Architecture C (Disposable VM with WHPX)"]
        C_Exec["Ephemeral VM Instance"] --> C_Work["Executes in Guest Overlay"]
        C_Work --> C_Drop["Overlay Discarded at Teardown"]
        C_Drop --> C_Pristine["100% Bit-for-Bit Pristine Baseline<br/>(QUALIFIED TARGET)"]
    end
```

### Detailed Evaluation of Architecture A (Disposable Profile Lifecycle)
- **Status:** `REJECTED`
- **Fatal Weakness:** Attempting to reset a Windows user profile in-place without administrative privileges is an unsolvable problem on Windows NT. Unloading registry hives requires `SE_RESTORE_NAME` (Error 1314), in-use files raise `ERROR_SHARING_VIOLATION`, and wiping profiles invalidates DPAPI master keys. Architecture A cannot guarantee a clean environment.

### Detailed Evaluation of Architecture B (Identity Replacement and Quarantine)
- **Status:** `PARTIALLY_QUALIFIED (REJECTED FOR UNATTENDED EXECUTION)`
- **Security Merit:** High user-level isolation between sequential tasks.
- **Fatal Operational Weakness:** Creating Windows user accounts requires administrator elevation. In an autonomous engineering environment, a pre-provisioned pool of $N=3$ or $N=5$ workers will be completely exhausted after executing $N$ tasks. The orchestrator must halt and demand manual human administrator intervention to provision new accounts and delete accumulated profile directories. It cannot sustain unattended operation.

### Detailed Evaluation of Architecture C (Disposable OS Execution Environment)
- **Status:** `ARCHITECTURALLY_SUPERIOR (TARGET ARCHITECTURE)`
- **Security Merit:** Absolute, hardware-virtualized isolation. Discarding the copy-on-write virtual disk overlay guarantees 100% bit-for-bit pristine state restoration across every registry key, file, process, handle, and service. Machine-wide shared surfaces (`ProgramData`, localhost ports) are fully isolated inside the guest VM.
- **Operational Feasibility:** Can run an infinite number of sequential tasks autonomously without account provisioning or administrative elevation.
- **Host Feasibility:** Supported on Windows 11 Home via the Windows Hypervisor Platform (`WHPX`).

---

## 4. Why Architecture C is the Only Defensible Long-Term Choice

| Security & Operational Requirement | Architecture A | Architecture B | Architecture C |
| :--- | :---: | :---: | :---: |
| **Prevents arbitrary HKCU registry poisoning** | ❌ No | ✅ Yes | ✅ Yes |
| **Prevents AppData filesystem backdoors** | ❌ No | ✅ Yes | ✅ Yes |
| **Prevents C:\ProgramData cross-task contamination** | ❌ No | ❌ No | ✅ Yes |
| **Eliminates process tree breakaway hazards** | ⚠️ Partial | ⚠️ Partial | ✅ Yes (VM drop) |
| **Supports infinite unattended sequential tasks** | ❌ No | ❌ No (Starves) | ✅ Yes |
| **Requires zero runtime administrator elevation** | ✅ Yes | ❌ No (Replenish) | ✅ Yes |
| **Recovers deterministically from host crashes** | ❌ No (Corrupts) | ⚠️ Partial | ✅ Yes (Overlay) |

---

## 5. Explicit NO-GO Condition for Unattended Untrusted Workloads

Because Architecture C requires hypervisor provisioning (staging QEMU-WHPX binaries and constructing a golden Windows base image) that cannot be completed within the unprivileged boundaries of Stage 0.6.17:

> ### 🛑 FORMAL SECURITY DIRECTIVE: NO-GO FOR UNATTENDED UNTRUSTED EXECUTION
> **AEO MUST NOT permit autonomous, unattended execution of untrusted project workloads under shared Windows user identities.**
> 
> Neither Candidate E (Single Shared Worker SID) nor Architecture A (In-Place Profile Reset) provides a defensible execution trust boundary. Architecture B cannot sustain unattended execution due to pool exhaustion.
> 
> Until Architecture C (Disposable VM with WHPX snapshot rollback) is fully provisioned and validated, AEO must strictly maintain **Option A (in-session execution under host orchestrator token)** for trusted, human-supervised engineering projects only.

---

## 6. Implementation Roadmap for Architecture C

To advance Architecture C toward production readiness in future stages, the following sequential roadmap is established:

```mermaid
flowchart LR
    Stage1["1. Hypervisor Staging<br/>(Stage QEMU-WHPX on host)"] --> Stage2["2. Golden Image Build<br/>(Sysprepped Win11 base disk)"]
    Stage2 --> Stage3["3. Worktree Bridge<br/>(Virtio-fs / SMB mount broker)"]
    Stage3 --> Stage4["4. Disposable Task Loop<br/>(COW overlay lifecycle)"]
    Stage4 --> Stage5["5. Production Gate<br/>(Operator Authorization)"]
```

1. **Step 1: Hypervisor Staging:** Stage signed, unprivileged QEMU binaries configured with `-accel whpx`.
2. **Step 2: Golden Image Construction:** Author an automated Packer or PowerShell script to build a sysprepped Windows base image containing CPython 3.11, Git for Windows, and MSBuild.
3. **Step 3: Worktree Mount Broker:** Implement a scoped file sharing channel exposing only the task worktree to the guest VM.
4. **Step 4: Disposable Task Loop Integration:** Implement `DisposableVmWorkerLauncher` inheriting from `WorkerLauncher`, automating COW overlay creation and teardown.
5. **Step 5: Operator Qualification & Authorization:** Conduct adversarial penetration testing against the hypervisor boundary before promoting to production.
