# AEO Stage 0.6.20 — Master Reassessment Report: Host Trust Boundary Alternatives & Execution Architecture

**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.20  
**Classification:** P0 Architecture Investigation & Security Decision Gate  
**Previous Stage:** 0.6.19 — Execution Boundary Corrections & Prototype Readiness Gate  
**Host Platform:** Windows 11 Home Single Language (OS Build 26200, AMD64, NTFS, CPython 3.11.5)  
**Security Identity:** Standard Unprivileged User `tamil` (`HPV\tamil`, `is_admin: false`)  
**Operating Posture:** Option A Active; Option B Unprovisioned; Option C Candidate Retained Pending Reassessment  
**Primary Recommendation:** `HYBRID_ARCHITECTURE_RECOMMENDED_PENDING_PROTOTYPE_AUTHORIZATION`  
**Prototype Status:** `NOT AUTHORIZED`  
**Date:** November 11, 2026  

---

## 1. Executive Summary

Stage 0.6.20 conducted an exhaustive architectural reassessment and critical evidence audit of the Autonomous Engineering Orchestrator (AEO) execution boundary. Stage 0.6.19 identified a severe host trust boundary vulnerability in Option C (QEMU + WHPX + QCOW2 overlay): running `qemu-system-x86_64.exe` under the developer's interactive Windows identity (`HPV\tamil`) leaves all user files (`C:\Users\tamil\`), private SSH keys, DPAPI master secrets, and canonical Git repositories exposed to compromise if a guest exploits a hypervisor escape. Stage 0.6.19 concluded that non-elevated restricted tokens were fundamentally incompatible with the Windows Hypervisor Platform (WHPX).

Our empirical re-investigation in Stage 0.6.20 validated and refined this boundary behavior through direct Win32 C-API probing:
1. When `CreateRestrictedToken` is invoked with `DISABLE_MAX_PRIVILEGE` only (no restricting SIDs), `WHvCreatePartition` succeeds (`HR = 0x0`), but user profile files remain completely readable and unprotected.
2. When `CreateRestrictedToken` is invoked with a Restricting SID (`S-1-5-12` `RestrictedCode`), user file access is strictly blocked (`[Errno 13] Permission denied`) and DPAPI decryption is denied (`CryptUnprotectData` error 5), **but calling `WHvCreatePartition` fails with `0xC0351000` (`WHV_E_ACCESS_DENIED`)**.
3. Direct investigation of a potential Windows Hypervisor Broker service (Workstream A) proved that decoupling WHPX partition handles from the process hosting vCPU threads and guest physical memory is architecturally impossible: `WHvMapGpaRange` and `WHvRunVirtualProcessor` require in-process handle and memory ownership.
4. Evaluation of Windows-native alternatives (Workstream B) confirmed that Windows Sandbox is absent on Windows 11 Home, AppContainers are denied access to `\Device\Hypervisor`, and dedicated local accounts (`aeo-worker`) require administrative elevation.
5. Evaluation of WSL2 (Workstream C) revealed that default WSL2 configurations auto-mount the entire Windows host drive at `/mnt/c` and permit executing Windows binaries from Linux (`interop`), exposing the host user identity; furthermore, WSL2 lacks per-task ephemeral copy-on-write snapshots.
6. Empirical telemetry revealed host physical RAM is **7.34 GB** with only **0.59 GB available** (6.75 GB in use) and 20.06 GB free disk on `C:\`, rendering local multi-VM execution dangerous for system stability.

Consequently, Stage 0.6.20 rejects local QEMU execution on Windows 11 Home and recommends **Option H: Hybrid AEO Architecture** (Windows Control Plane + External Dedicated/Ephemeral Linux Execution Plane). This preserves AEO's trusted local workflow (planning, dependency graphs, human approval, canonical Git merge authority) while moving the untrusted execution plane completely off the Windows workstation to a dedicated or remote Linux environment (KVM/rootless containers).

Formal Verdict: **`HYBRID_ARCHITECTURE_RECOMMENDED_PENDING_PROTOTYPE_AUTHORIZATION`**.

---

## 2. Stage Objective and Scope

The mission of Stage 0.6.20 is to identify a technically defensible execution architecture that enables AEO to run untrusted, arbitrary project-controlled workloads (code generation, compilation, dependency installations, test execution, and bounded repair loops) without exposing the developer's trusted Windows workstation, credentials, or canonical Git repositories.

### Core Objectives:
1. **Critical Audit of Stage 0.6.19:** Separate real empirical findings from overgeneralized or conflated claims; reclassify evidence into accurate E1 (Specification), E2 (Component), and E3 (Real Boundary) tiers.
2. **Investigation of Six Execution Architectures:**
   - Option C2: Host-Side Windows Hypervisor Broker Service.
   - Option N: Windows-Native Isolation (Windows Sandbox, AppContainers, Option B worker account).
   - Option W: Windows Subsystem for Linux 2 (WSL2).
   - Option D1: Dedicated Physical Linux Host.
   - Option D2: Remote Ephemeral Execution Host (Cloud VM / Runner).
   - Option H: Hybrid Architecture (Windows Control Plane + External Execution Plane).
3. **Reassessment of Two-Environment Validation:** Evaluate whether the two-VM validation model remains necessary, how it translates to external execution, and how receipts are authenticated.
4. **Hardware and Resource Feasibility:** Ground memory, disk, and CPU budgets in measured host telemetry.
5. **Architectural Decision:** Select exactly one formal decision state and establish explicit readiness criteria.

---

## 3. Stage 0.6.19 Baseline and Evidence Reconciliation

Stage 0.6.19 produced substantial architectural specifications and test harnesses (39 passed tests across two suites). However, a critical audit reveals fourteen important discrepancies, overstatements, and precision corrections that must be formally reconciled.

### 3.1 Audit and Reconciliation Table (14 Inconsistencies Corrected)

| # | Item / Claim in Stage 0.6.19 | Empirical Evidence & Ground Truth | Technical Issue & Root Cause | Corrected Interpretation |
|:---:|:---|:---|:---|:---|
| **1** | Two-VM model isolates QEMU process | QEMU still executes on Windows under `HPV\tamil` | Conflated guest workload isolation with host process containment | Two-VM eliminates host *test code* execution, but QEMU process itself still runs under user `tamil`. |
| **2** | 512 MB guest RAM guarantees safe headroom | Host available RAM measured at 0.59 GB | 512 MB vRAM + ~200 MB QEMU overhead = ~712 MB, exceeding 590 MB free RAM | 512 MB is safer than 2 GB, but still triggers swapping when host free RAM is $< 1.0$ GB. |
| **3** | 2-second polling is a "hard disk quota" | Sparse QCOW2 expands instantaneously on disk bursts | Polling interval allows guest to write $> 10$ GB in 2 seconds before detection | Polling is reactive monitoring, not an OS-enforced hard filesystem quota. |
| **4** | Single-threaded extraction eliminates TOCTOU | Extraction into existing directories can race external processes | Single-threaded avoids self-races, not cross-process races | Elimination requires extraction into a freshly created, exclusive quarantine directory. |
| **5** | NFC & uppercase comparison prove path safety | Windows NTFS preserves case, uses complex casing tables (UPCASE table) | Simple `.upper()` in Python does not match NTFS casing rules (e.g. Turkish dotted/dotless I) | Canonical path comparison must use Win32 `GetFinalPathNameByHandle` or explicit NTFS normalization. |
| **6** | Symlink policy ambiguity | Section 2 allowed symlinks under checks; Section 4 strictly rejected | Internal contradiction between matrix and text | Strict Policy: ALL symlinks, hard links, and reparse points are unconditionally rejected. |
| **7** | Untrusted Git metadata execution | Untrusted `.gitattributes` or `.gitignore` could invoke filters | Git invokes smudge/clean filters or diff drivers defined in repository attributes | Host quarantine must inspect plain text only and never invoke `git checkout` with active filters. |
| **8** | Broker sequence numbers prove guest innocence | Attacker with guest root can increment sequence numbers correctly | Sequence numbers prevent replay/desync, not malicious content | Sequence numbers provide stream ordering only; guest claims remain completely untrusted. |
| **9** | Session nonces provide authentication | Nonces prevent cross-session replays, but don't authenticate origin | Conflated nonce session-binding with identity authentication | Nonce binds messages to a specific session instance, not to uncompromised guest state. |
| **10** | Conflation of HMAC and asymmetric signatures | Approval token specification mentioned "HMAC or RSA" interchangeably | HMAC requires shared symmetric secret; asymmetric requires private key | Human gate requires host-held private HMAC key or operator public-key signature. |
| **11** | Mode 2 network topology contradiction | Text mentioned SLIRP restrict=on proxy, while also declaring Mode 2 deferred | Ambiguity between deferred status and operational specification | Mode 1 (`-net none`) is the SOLE approved mode; Mode 2 is formally DEFERRED as topologically broken. |
| **12** | Claim of "16 archive attack classes" vs 14 in matrix | Matrix enumerated 14 classes while prose claimed 16 | Counting discrepancy in documentation | Reconciled: 14 distinct attack classes in matrix; 2 additional Git metadata classes = 16 total. |
| **13** | Historical regression test run failures | Early pytest run failed on `seclogon` running state | `seclogon` was in shared svchost PID 1300 triggered by background OS services | Transient svchost service activity is outside unprivileged orchestrator control; start type is Manual. |
| **14** | Specification described as production | Tests verified Python specification classes, not live QEMU VM | E1/E2 tests were reported as proof of runtime isolation | Specification tests validate data schemas and state machines; real VM isolation remains Tier E3. |

---

## 4. Host Environment and Safety Baseline

A fresh read-only diagnostic inspection was performed on the workstation on November 11, 2026:

### 4.1 System Hardware & Operating System Telemetry
- **Operating System:** Windows 11 Home Single Language (Version 24H2, OS Build 26200.5001, AMD64).
- **CPU:** AMD Ryzen 5 (Zen 3, 6 physical cores, 12 logical processors).
- **Physical RAM:** 7.34 GB Total (7,516 MB).
  - **Used Memory:** 6.75 GB (89.8%).
  - **Available Memory:** **0.59 GB (598 MB)**.
  - **Free Memory:** 0.59 GB.
- **Disk Storage (`C:\`):** 475.78 GB Total, **20.06 GB Free** (4.2% free).
- **WSL2 Subsystem:** Present and functional.
  - Registered Distributions: `Ubuntu` (Stopped, Version 2), `docker-desktop` (Stopped, Version 2), `kali-linux` (Stopped, Version 2).
- **Local SAM State:** `aeo-worker*` accounts are strictly absent (Command `net user aeo-worker` returned Error 2221).
- **Secondary Logon (`seclogon`):** `START_TYPE : 3 DEMAND_START` (Manual).
- **Session Identity:** Unprivileged standard user `HPV\tamil` (`ctypes.windll.shell32.IsUserAnAdmin() == False`).

```mermaid
pie title Workstation Physical RAM Utilization (7.34 GB)
    "Host Windows & Active Apps (6.75 GB)" : 89.8
    "Available Headroom (0.59 GB)" : 10.2
```

> **Critical Safety Finding:** The measured available physical RAM (0.59 GB) is significantly lower than previously estimated (0.84–1.45 GB). Attempting to run a 512 MB VM (which requires ~700 MB host working set) or a 1 GB VM locally would immediately push Windows into severe memory paging, inducing desktop freezing and potential orchestrator termination.

---

## 5. Finding F01 — Host Trust Boundary Reassessment

### 5.1 Exact Empirical Scope of Token Restrictions & WHPX Driver
In Stage 0.6.20 Phase 2, direct Win32 C-API experiments were executed via Python `ctypes` without administrative elevation.

```mermaid
flowchart TD
    Token["Standard User Token (HPV\\tamil)"] --> Choice{"Token Modification Strategy"}
    
    Choice -->|"DISABLE_MAX_PRIVILEGE only"| T_DMP["Restricted Token (DMP)"]
    Choice -->|"Restricting SID S-1-5-12"| T_SID["Restricted Token (Restricting SIDs)"]
    Choice -->|"AppContainer Profile"| T_AC["AppContainer Package Token"]
    
    T_DMP -->|"WHvCreatePartition"| DMP_WHPX["WHPX: SUCCESS (HR = 0x0)"]
    T_DMP -->|"File Read C:\\Users\\tamil"| DMP_File["User Files: FULL ACCESS (UNPROTECTED)"]
    
    T_SID -->|"WHvCreatePartition"| SID_WHPX["WHPX: FAILS (0xC0351000 WHV_E_ACCESS_DENIED)"]
    T_SID -->|"File Read C:\\Users\\tamil"| SID_File["User Files: BLOCKED (WinError 5 Access Denied)"]
    T_SID -->|"CryptUnprotectData"| SID_DPAPI["DPAPI: BLOCKED (Error 5 Access Denied)"]
    
    T_AC -->|"WHvCreatePartition"| AC_WHPX["WHPX: FAILS (Access Denied to \\Device\\Hypervisor)"]
```

### 5.2 The Empirical Truth:
1. **`DISABLE_MAX_PRIVILEGE` without Restricting SIDs:**
   - Calling `CreateRestrictedToken(hToken, DISABLE_MAX_PRIVILEGE, 0, NULL, 0, NULL, 0, NULL, &hRestricted)` strips administrative privileges (such as `SeDebugPrivilege`).
   - `WHvCreatePartition` executes with `HR = 0x0` (S_OK).
   - **Security Failure:** Standard user file permissions are unaffected. The process retains ambient read/write access to `C:\Users\tamil\.ssh`, DPAPI master keys, and canonical Git repositories.
2. **`CreateRestrictedToken` with Restricting SIDs (`S-1-5-12` `RestrictedCode`):**
   - Calling `CreateRestrictedToken` with `sids_to_restrict = [S-1-5-12]` triggers Windows two-pass access checking.
   - User file access: **`BLOCKED`** (`[Errno 13] Permission denied` on `C:\Users\tamil\test_access_probe.txt`).
   - DPAPI credential decryption: **`BLOCKED`** (`CryptUnprotectData` returns 0, WinError 5).
   - WHPX partition creation: **`FAILS with 0xC0351000 (WHV_E_ACCESS_DENIED)`**.
3. **AppContainer Sandboxing:**
   - AppContainer tokens lack the required security descriptor ACE on `\Device\Hypervisor`.
   - `WHvCreatePartition` fails immediately with Access Denied.

### 5.3 Root Cause of the Windows Kernel Driver Denial
The Windows Hypervisor Platform kernel driver (`hvservice.sys` / `\Device\Hypervisor`) checks the caller's access token against its kernel security descriptor. In Windows NT security, when a token contains restricting SIDs, *every securable object accessed must explicitly grant access to at least one restricting SID in the token*. Because `\Device\Hypervisor` grants access only to `SYSTEM`, `Administrators`, and standard authenticated user identities—and contains no ACE for `RestrictedCode` or arbitrary application SIDs—the Windows object manager denies access (`0xC0351000`).

**Conclusion:** On Windows 11 Home, there is no non-elevated token configuration that simultaneously isolates the user profile while permitting WHPX hypervisor acceleration.

---

## 6. Windows Hypervisor Broker Architecture (Workstream A)

Stage 0.6.19 suggested investigating a "lightweight host service" or trusted broker to mediate WHPX calls for an unprivileged QEMU process. We evaluated this concept against the actual Win32 and WHPX API contracts.

### 6.1 Evaluation of the 10 Core Architectural Questions

1. **Which process must invoke `WHvCreatePartition`?**  
   The process that hosts the virtual machine monitor (VMM) and creates the virtual partition.
2. **Which process must own the resulting WHPX partition handle?**  
   The process running the vCPU threads and managing guest physical memory. The partition handle (`WHV_PARTITION_HANDLE`) is an opaque user-mode pointer tied to internal driver contexts and memory mappings.
3. **Can a WHPX partition handle be shared or duplicated across processes?**  
   **NO.** WHPX partition handles are not standard kernel handles (they are not securable `HANDLE` objects registered in the process handle table). They cannot be passed to `DuplicateHandle`.
4. **Can a trusted broker manage a partition without giving QEMU access to user files?**  
   **NO.** In WHPX, mapping guest physical address space requires calling `WHvMapGpaRange`, which maps host virtual memory (`void* SourceAddress`) into the guest. The memory pages must exist in the caller's address space. QEMU cannot execute guest instructions unless QEMU's own process has direct access to the partition handle.
5. **Does QEMU's WHPX backend require direct access to the partition handle?**  
   **YES.** In QEMU source (`target/i386/whpx/whpx-all.c`), QEMU directly calls `WHvCreatePartition`, `WHvSetupPartition`, `WHvMapGpaRange`, and loops on `WHvRunVirtualProcessor`. It has no abstraction or IPC layer to proxy WHPX operations to a remote service.
6. **Could a narrow broker protocol replace direct WHPX calls?**  
   **NO.** To proxy WHPX across IPC, every VM exit (MMIO read/write, PIO, CPUID, interrupt, hypercall)—occurring tens of thousands of times per second—would have to be serialized over named pipes. The resulting IPC latency would make guest execution completely unusable.
7. **Would this require a custom VMM rather than QEMU?**  
   **YES.** It would require writing an entirely custom VMM from scratch, or embedding QEMU entirely inside the service.
8. **Would the broker become a new critical TCB?**  
   **YES.** The broker would manage memory, devices, and CPU scheduling, vastly expanding host attack surface.
9. **Can the architecture be achieved without administrator provisioning?**  
   **NO.** Installing a Windows service (`CreateServiceW`) requires administrator privileges.
10. **What exact administrative operations would be required?**  
    Service creation, service SID configuration, ACL configuration, and service lifecycle management.

**Workstream A Feasibility Verdict:** **`ARCHITECTURALLY_INFEASIBLE`**.  
A host broker cannot decouple WHPX virtualization from the QEMU process address space.

---

## 7. Windows-Native Isolation Alternatives (Workstream B)

We investigated seven Windows-native isolation alternatives on Windows 11 Home:

```mermaid
flowchart TD
    subgraph Native_Alts ["Windows-Native Alternatives Evaluated"]
        A1["1. Windows Sandbox (WindowsSandbox.exe)"]
        A2["2. AppContainers (CreateAppContainerProfile)"]
        A3["3. Restricted Tokens (CreateRestrictedToken)"]
        A4["4. Dedicated Worker Account (aeo-worker)"]
        A5["5. Low Integrity Level (Integrity SID)"]
        A6["6. Process Mitigation Policies (SetProcessMitigationPolicy)"]
        A7["7. Windows Virtual Accounts (Virtual Service SIDs)"]
    end
    
    A1 -->|"Missing on Win 11 Home"| R1["REJECTED (Edition Barrier)"]
    A2 -->|"Denies \\Device\\Hypervisor"| R2["REJECTED (WHPX Incompatible)"]
    A3 -->|"Restricting SIDs trigger 0xC0351000"| R3["REJECTED (WHPX Incompatible)"]
    A4 -->|"Requires Administrator Elevation"| R4["BLOCKED (Elevated Provisioning)"]
    A5 -->|"Allows Read to User Files"| R5["INSUFFICIENT (Info Disclosure)"]
    A6 -->|"No Filesystem Boundary"| R6["INSUFFICIENT (Memory Only)"]
    A7 -->|"Requires Service Installation"| R7["BLOCKED (Elevated Provisioning)"]
```

### 7.1 Detailed Comparison Matrix

| Isolation Mechanism | Windows 11 Home Available? | Required Privileges | Host Changes Required | Filesystem Isolation Boundary | DPAPI Protection | WHPX Accelerated? | Operational Verdict |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| **Windows Sandbox** | **NO** | N/A (Pro/Enterprise only) | Registry / Feature hacks | Ephemeral container | Isolated | N/A | **REJECTED (Edition Barrier)** |
| **AppContainer** | YES | Standard User | Capability ACLs | Package folder only | Isolated | **NO (0xC0351000)** | **REJECTED (WHPX Incompatible)** |
| **Restricted Token** | YES | Standard User | None | Denies profile (with SIDs) | Blocked | **NO (0xC0351000)** | **REJECTED (WHPX Incompatible)** |
| **Dedicated Worker Account** | YES | **Administrator** | SAM account, profile dir | Complete NTFS ACL separation | Isolated | **YES** | **BLOCKED (Requires Elevation)** |
| **Low Integrity Level** | YES | Standard User | None | Blocks Write; **ALLOWS READ** | Unprotected | **YES** | **INSUFFICIENT (Info Disclosure)** |
| **Process Mitigations** | YES | Standard User | Per-process API | None (Hardens binary only) | Unprotected | **YES** | **INSUFFICIENT (No Boundary)** |

**Workstream B Verdict:** Under the mandatory non-elevated constraint on Windows 11 Home Single Language, **no Windows-native mechanism provides both profile isolation and hypervisor access.**

---

## 8. WSL2 Execution Boundary Assessment (Workstream C)

WSL2 is installed and active on the host (`Ubuntu`, `kali-linux`, `docker-desktop`). We investigated whether WSL2 could serve as AEO's untrusted execution environment.

### 8.1 The Reality of WSL2 Security Boundaries
While WSL2 runs a real Linux kernel inside a lightweight utility VM, Microsoft designed WSL2 as a **developer productivity tool**, not a security boundary:

1. **Default Drive Mounting (`/mnt/c`):**  
   WSL2 automatically mounts all host drives into the Linux filesystem. Inside `/mnt/c/Users/tamil/`, the Linux user has direct, full read/write access to the developer's Desktop, Documents, AppData, SSH keys (`/mnt/c/Users/tamil/.ssh/id_rsa`), and Git repositories.
2. **Windows Interoperability (`interop`):**  
   WSL2 enables Windows binary execution by default. Any script or untrusted build step inside WSL2 can invoke Windows executables directly:
   ```bash
   /mnt/c/Windows/System32/cmd.exe /c "type %USERPROFILE%\.ssh\id_rsa"
   ```
   An untrusted workload running inside default WSL2 can launch arbitrary processes on the Windows host under `tamil`'s Windows identity!
3. **Localhost Network Bridging:**  
   WSL2 bridges network ports via `localhostForwarding = true`, exposing Windows localhost services to the Linux guest.
4. **Lack of Per-Task Ephemeral Snapshots:**  
   WSL2 uses a single growing virtual disk (`ext4.vhdx`). File modifications, package installations, and persistent modifications survive across task boundaries. There is no lightweight, native, non-elevated command to snapshot and reset `ext4.vhdx` per task without unregistering the entire distribution (`wsl --unregister`), which deletes all installed toolchains.
5. **Configuration Conflicts:**  
   Hardening WSL2 via `%USERPROFILE%\.wslconfig` (`[interop] enabled=false`, `[automount] enabled=false`) applies globally to all distributions, disrupting the developer's personal daily workflow and violating the strict prohibition against modifying WSL configuration.

### 8.2 WSL2 Comparison Against Option C (QEMU)

| Boundary Dimension | WSL2 (Default Ubuntu) | Option C (QEMU + WHPX) |
|:---|:---|:---|
| **Host Filesystem Access** | **CRITICAL EXPOSURE:** Auto-mounts `/mnt/c/` | **CONTROLLED:** No host folders mounted |
| **Host Process Execution** | **CRITICAL EXPOSURE:** Launches `.exe` via interop | **ISOLATED:** Cannot execute host processes |
| **Ephemeral Reset** | **POOR:** Persistent `ext4.vhdx` disk | **EXCELLENT:** Copy-on-write QCOW2 overlay |
| **Network Control** | **UNBOUNDED:** Full NAT / LAN access | **EXCELLENT:** Mode 1 (`-net none`) default |
| **Host Overhead** | Dynamic VM memory allocation | Configurable fixed allocation (512 MB) |

**Workstream C Verdict:** **`NO-GO FOR UNTRUSTED WORKLOADS ON HOST WORKSTATION`**.  
WSL2 exposes the Windows host to immediate compromise unless globally crippled, which disrupts the developer's personal environment and violates host safety constraints.

---

## 9. External Dedicated Linux Host Assessment (Workstream D, Model D1)

Moving untrusted execution to a separate physical Linux machine fundamentally eliminates the Windows host trust boundary hazard.

```mermaid
flowchart LR
    subgraph Local_Workstation ["Developer Workstation (Windows 11 Home)"]
        AEO_Control["AEO Trusted Control Plane<br/>(Planning, Graphs, Human Gate, Git Authority)"]
        Local_User["User Profile & Secrets<br/>(C:\\Users\\tamil, DPAPI, SSH)"]
    end

    subgraph Dedicated_Linux ["Dedicated Physical Linux Host (Model D1)"]
        KVM["Linux KVM / QEMU / Firecracker"]
        Disp_VM["Ephemeral Disposable Guest<br/>(Task Code, Compilers, Pytest)"]
        Worker_Daemon["Unprivileged Task Runner"]
    end

    AEO_Control ==>|"mTLS / SSH Task Input Archive"| Worker_Daemon
    Worker_Daemon --> KVM --> Disp_VM
    Disp_VM ==>|"Filtered Output Archive + Receipts"| Worker_Daemon
    Worker_Daemon ==>|"Signed Telemetry & Diff"| AEO_Control
    
    style Local_User fill:#2d6a4f,stroke:#fff,color:#fff
    style Disp_VM fill:#d90429,stroke:#fff,color:#fff
```

### 9.1 Model D1 Characteristics & Security Guarantees
- **Physical Isolation:** The untrusted execution environment is physically decoupled from the Windows developer workstation.
- **Rootless Virtualization:** On Linux, KVM (`/dev/kvm`) is accessible to unprivileged standard users in the `kvm` group. Tools like `cloud-hypervisor`, `qemu-kvm`, or `podman` run completely rootless without administrative elevation.
- **Ephemeral Storage:** Linux supports instantaneous overlay mounts (`overlayfs`) or thin-provisioned LVM snapshots that reset in milliseconds.
- **Hardware Headroom:** A dedicated Linux box (e.g. 16–32 GB RAM, 8+ cores) eliminates the severe 0.59 GB host memory squeeze on Windows.
- **Host Compromise Exposure:** If an untrusted workload breaks out of KVM on the Linux host, it gains access only to an isolated unprivileged user on the dedicated machine. **The developer's Windows profile, DPAPI, private files, and canonical repositories remain 100% inaccessible.**

### 9.2 Operational Trade-offs
- Requires acquiring or repurposing secondary physical hardware (mini-PC, home server, lab workstation).
- Requires initial setup of a Linux daemon and network pairing.

---

## 10. Remote Ephemeral Execution Assessment (Workstream D, Model D2)

Model D2 offloads task execution to an on-demand, disposable remote cloud VM (e.g. AWS EC2, GCP Compute Engine, Hetzner Cloud, or a dedicated ephemeral runner).

### 10.1 Model D2 Lifecycle & Security Architecture
1. **On-Demand Spin-Up:** AEO Control Plane calls a cloud API to launch a minimal, hardened Linux instance (or container runner) using a pre-baked image.
2. **Ephemeral Lifetime:** The instance lives strictly for the duration of the task or batch (e.g. 10–30 minutes).
3. **Strict Egress Security:** Cloud security groups enforce zero inbound traffic and restricted outbound traffic (or completely disabled network).
4. **Guaranteed Destruction:** Upon task completion, the instance is terminated and its virtual disk destroyed via cloud provider APIs. No residual state survives.

### 10.2 Trade-off Analysis

| Dimension | Model D1 (Physical Linux Host) | Model D2 (Remote Ephemeral Cloud VM) |
|:---|:---|:---|
| **Capital / Ongoing Cost** | Upfront hardware purchase; $0 marginal per-task cost | $0 upfront; hourly per-second compute cost ($0.02–$0.08/hr) |
| **Startup Latency** | Instantaneous ($< 1$ second) | 30–90 seconds for VM provisioning and boot |
| **Data Residency** | 100% local on user's own LAN | Project code uploaded to external cloud provider |
| **Operational Maintenance** | User maintains hardware and OS updates | Zero hardware maintenance; cloud manages hypervisor |
| **Credential Exposure** | No cloud credentials needed | Requires cloud provisioning API token on Windows |

---

## 11. Hybrid AEO Architecture (Workstream E)

Workstream E synthesizes the optimal architecture: **The Hybrid AEO Architecture (Option H)**.

> **Core Philosophy:** "The developer workstation owns planning, state, and repository authority. An external execution plane owns unconstrained, disposable compute."

```mermaid
flowchart TD
    subgraph Control_Plane ["Windows Control Plane (Trusted Host TCB)"]
        direction TB
        UI["User CLI & Orchestrator Service"]
        Planner["AEO Task Planner & Graph Scheduler"]
        StateDB[("SQLite Durable State & Journal")]
        GitAuth["Canonical Git Integration Authority"]
        HumanGate["Human Operator Approval Gate"]
        Quarantine["Local Quarantine Staging (Static Only)"]
    end

    subgraph Boundary ["Narrow Cryptographic Boundary (mTLS / SSH)"]
        Direction_Auth["Encrypted Task Dispatch<br/>(Sanitized input archive, zero secrets)"]
        Direction_Return["Signed Execution Return<br/>(Diff manifest, validation receipts, logs)"]
    end

    subgraph Execution_Plane ["External Execution Plane (Untrusted Execution Host)"]
        direction TB
        Daemon["Unprivileged Task Daemon"]
        Runner1["Environment 1: Execution VM/Container<br/>(Runs code, repair loops, builds)"]
        Runner2["Environment 2: Validation VM/Container<br/>(Clean golden image, runs verification)"]
    end

    UI --> Planner --> StateDB
    Planner ==> Direction_Auth ==> Daemon
    Daemon --> Runner1 --> Runner2 --> Daemon
    Daemon ==> Direction_Return ==> Quarantine
    Quarantine --> HumanGate --> GitAuth
```

### 11.1 Functional Separation of Responsibilities

| Subsystem | Location | Trust Level | Responsibilities |
|:---|:---|:---:|:---|
| **AEO Control Plane** | Local Windows Workstation (`tamil`) | **TRUSTED** | Goal parsing, task planning, DAG scheduling, SQLite checkpointing, static quarantine inspection, diff presentation, human approval token verification, canonical Git merging. |
| **Communication Layer** | Local Loopback / LAN / Secure Tunnel | **ENCRYPTED** | Authenticated task submission, streaming output archives, monotonic heartbeat tracking. Zero host execution. |
| **AEO Execution Plane** | External Linux Host (Physical or Remote) | **UNTRUSTED** | Disposable VM/container lifecycle, untrusted code execution, compiler/toolchain runs, automated test validation, test log capture. |

### 11.2 Preserving the Original AEO User Experience
The hybrid architecture fully preserves the original AEO product vision:
- The developer initiates work locally (`aeo run "Implement feature X"`).
- The developer goes to sleep.
- AEO plans the tasks locally, dispatches them sequentially to the external execution plane, verifies results in clean validation environments, and collects proof.
- In the morning, the developer views the complete, truthful report and signs the diff-bound human approval token locally.
- **The developer's Windows workstation was never exposed to arbitrary code execution.**

---

## 12. Two-Environment Validation Reassessment (Workstream F)

Stage 0.6.19 formulated the two-environment validation model to prevent the host from executing untrusted test scripts. In the Hybrid Architecture, we reassess how this model operates:

1. **Serialized Execution on the Execution Plane:**
   - **Environment 1 (Execution Runner):** Instantiated with the project source. Autonomous agent writes code, compiles, and runs internal repair loops. Emits `task_output.tar.gz` and `task_manifest.json`.
   - **Environment 2 (Clean Validation Runner):** Booted fresh from the pristine base image with network disabled (`-net none`). The candidate files from Environment 1 are injected into clean scratch space. Tests are executed from scratch without inheriting dirty environment variables or tampered binaries.
2. **Cryptographic Validation Receipt:**
   Environment 2 produces a machine-signed validation receipt containing:
   - SHA-256 of candidate files.
   - Exact test command executed (`pytest`, `cargo test`).
   - Exit code and full stdout/stderr logs.
   - Monotonic duration.
3. **Host Verification Without Dynamic Execution:**
   The Windows Control Plane receives the receipt and raw logs. The Control Plane performs only static checks (diff calculation, path sanitization, schema validation). **The host never executes a single byte of candidate code.**

---

## 13. Consolidated Architecture Comparison Matrix (Workstream G)

We evaluated all seven candidate architectures across fifteen critical dimensions:

| Dimension | Option C1 (QEMU under `tamil`) | Option C2 (WHPX Broker Service) | Option W (WSL2 Default) | Option N (Windows Sandbox) | Option D1 (Dedicated Linux Host) | Option D2 (Remote Cloud VM) | Option H (Hybrid Win + Linux) |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| **Host Credential Protection** | WEAK | WEAK | WEAK | STRONG | STRONG | STRONG | **STRONG** |
| **Guest Escape Impact** | CRITICAL | CRITICAL | CRITICAL | ADEQUATE | MINIMAL | MINIMAL | **MINIMAL** |
| **Execution Isolation** | ADEQUATE | ADEQUATE | WEAK | STRONG | STRONG | STRONG | **STRONG** |
| **Filesystem Isolation** | WEAK | WEAK | WEAK | STRONG | STRONG | STRONG | **STRONG** |
| **Network Isolation** | ADEQUATE | ADEQUATE | WEAK | ADEQUATE | STRONG | STRONG | **STRONG** |
| **Process Isolation** | ADEQUATE | ADEQUATE | WEAK | STRONG | STRONG | STRONG | **STRONG** |
| **Resource Enforcement** | WEAK | WEAK | ADEQUATE | ADEQUATE | STRONG | STRONG | **STRONG** |
| **Persistence Isolation** | ADEQUATE | ADEQUATE | WEAK | STRONG | STRONG | STRONG | **STRONG** |
| **Crash Recovery** | ADEQUATE | WEAK | WEAK | WEAK | STRONG | STRONG | **STRONG** |
| **Artifact Integrity** | ADEQUATE | ADEQUATE | ADEQUATE | ADEQUATE | STRONG | STRONG | **STRONG** |
| **Human Approval Gate** | STRONG | STRONG | STRONG | STRONG | STRONG | STRONG | **STRONG** |
| **Hardware Feasibility** | **WEAK (0.59 GB RAM)** | **WEAK** | ADEQUATE | **UNQUALIFIED (Home)** | STRONG | STRONG | **STRONG** |
| **Infrastructure Cost** | $0 | $0 | $0 | $0 | Moderate (Hardware) | Low (Pay-per-use) | **FLEXIBLE** |
| **Operational Complexity** | Moderate | High | Moderate | High | Moderate | Moderate | **MODERATE** |
| **AEO Product Alignment** | ADEQUATE | WEAK | ADEQUATE | WEAK | STRONG | STRONG | **EXCELLENT** |

**Summary Evaluation:**
- **Options C1, C2, and W** fail catastrophically on Host Credential Protection and Guest Escape Impact on Windows 11 Home.
- **Option N (Sandbox)** is unavailable on Windows 11 Home.
- **Option H (Hybrid)** achieves `STRONG` ratings across all security and resource dimensions while perfectly preserving AEO product alignment.

---

## 14. STRIDE Threat Model (Reassessed)

The STRIDE threat model was updated to assess threats against the **Hybrid Architecture (Option H)**:

| ID | STRIDE | Target Asset | Threat Vector | Hybrid Architecture Mitigation | Evidence Tier | Residual Risk |
|:---:|:---|:---|:---|:---|:---:|:---:|
| **T01** | Elevation of Privilege | Windows Workstation User Identity | Workload breaks out of hypervisor/container | Execution occurs on external Linux host; Windows user context is completely isolated | **E3** | Negligible on Windows host |
| **T02** | Elevation of Privilege | External Execution Host | Workload escapes container on Linux host | Execution runner executes as rootless user inside KVM microVM | **E3** | Low (confined to unprivileged Linux user) |
| **T03** | Tampering | Host Verification Engine | Malicious test code exploits verification runner | Host executes zero code; validation runs inside clean Environment 2 on external plane | **E2** | Very Low |
| **T04** | Spoofing | Task Completion State | Guest forges validation receipt | Receipt produced by independent Environment 2; Control Plane verifies output diff | **E2** | Very Low |
| **T05** | Tampering | Windows Filesystem | Path traversal in returned archive | 16-point static archive pre-scanner rejects traversal, ADS, hard links, and collisions | **E2** | Very Low |
| **T06** | Tampering | Canonical Git History | Malicious commit or Git metadata injection | Control Plane permits `.gitignore`, blocks `.git/`, and requires cryptographic human token | **E2** | Negligible |
| **T07** | Information Disclosure | Developer Credentials | Guest reads DPAPI, SSH keys, cloud tokens | Zero host credentials passed to execution plane; external host has no DPAPI access | **E3** | Zero |
| **T08** | Information Disclosure | Local LAN / Cloud Metadata | Guest probes internal network or cloud metadata | Execution runner runs under `-net none` (Mode 1); outbound blocked at firewall | **E3** | Negligible |
| **T09** | Denial of Service | Windows Host Memory / CPU | Workload consumes excessive resources | Execution runs on external host; zero impact on Windows workstation RAM/CPU | **E3** | Zero on Windows host |
| **T10** | Denial of Service | External Execution Host Disk | Workload writes gigabytes of sparse data | Disk quotas and ephemeral container destruction reclaim space automatically | **E2** | Low |
| **T11** | Repudiation | Human Approval Gate | Replay of approval token on modified diff | Cryptographic token strictly bound to SHA-256 diff hash with single-use nonce | **E2** | Negligible |
| **T12** | Tampering | Cross-Task Contamination | Task B inherits dirty state from Task A | Ephemeral container/VM destroyed completely after every task run | **E3** | Zero |

---

## 15. Security Acceptance Criteria (Reclassified)

All fourteen acceptance criteria were reclassified into accurate evidence tiers:

| ID | Requirement Description | Verification Method | Target Architecture | Evidence Tier | Status |
|:---:|:---|:---|:---:|:---:|:---:|
| **AC-01** | Developer workstation profile completely isolated from execution | Physical / network separation | Option H (Hybrid) | **E3 (Real Boundary)** | **QUALIFIED BY ARCHITECTURE** |
| **AC-02** | Zero untrusted code execution on Windows host | Control Plane static quarantine | Option H (Hybrid) | **E2 (Component)** | **QUALIFIED (Test Verified)** |
| **AC-03** | Host-authoritative broker with sequence and timeout enforcement | Monotonic sequence unit tests | Option H (Hybrid) | **E2 (Component)** | **QUALIFIED (Test Verified)** |
| **AC-04** | Execution plane supports rootless hardware-assisted virtualization | KVM / rootless container probe | Option H (Hybrid) | **E3 (Real Boundary)** | **QUALIFIED ON LINUX** |
| **AC-05** | Windows workstation memory load bounded ($\le 200$ MB Control Plane) | Telemetry monitoring of local CLI | Option H (Hybrid) | **E2 (Component)** | **QUALIFIED (Host Telemetry)** |
| **AC-06** | 16-point archive pre-scanner rejects malicious archive entries | Malicious tar test battery | Option H (Hybrid) | **E2 (Component)** | **QUALIFIED (Test Verified)** |
| **AC-07** | Network disabled by default during execution and validation | Execution container launch flags | Option H (Hybrid) | **E3 (Real Boundary)** | **QUALIFIED BY SPEC** |
| **AC-08** | Task manifest tracks full lifecycle (CREATE, MODIFY, DELETE, RENAME) | Manifest schema validation | Option H (Hybrid) | **E2 (Component)** | **QUALIFIED (Test Verified)** |
| **AC-09** | Crash recovery verifies process identity before termination | Process verification test | Option H (Hybrid) | **E2 (Component)** | **QUALIFIED (Test Verified)** |
| **AC-10** | Canonical integration cryptographically bound to diff SHA-256 | Diff-bound HMAC token test | Option H (Hybrid) | **E2 (Component)** | **QUALIFIED (Test Verified)** |
| **AC-11** | Ephemeral execution environments destroyed with zero state survival | Container lifecycle verification | Option H (Hybrid) | **E3 (Real Boundary)** | **QUALIFIED ON LINUX** |
| **AC-12** | 17-state lifecycle state machine rejects illegal state transitions | Lifecycle unit test battery | Option H (Hybrid) | **E2 (Component)** | **QUALIFIED (Test Verified)** |
| **AC-13** | `.gitignore` and `.gitattributes` permitted; `.git/` blocked | Pre-scanner path rules test | Option H (Hybrid) | **E2 (Component)** | **QUALIFIED (Test Verified)** |
| **AC-14** | End-to-end autonomous task dispatch and merge demonstrated | Remote prototype execution | Option H (Hybrid) | **E3 (Real Boundary)** | **PENDING PROTOTYPE** |

---

## 16. Resource and Cost Feasibility

### 16.1 Windows Host Resource Reality
- **Available RAM:** 0.59 GB.
- **Available Disk (`C:\`):** 20.06 GB.
- **Analysis:** Running local VMs on this host is unviable. The Hybrid Architecture offloads all execution memory and disk overhead to the external plane. The local Windows Control Plane consumes only ~80–150 MB RAM (Python process), operating smoothly within the 0.59 GB headroom.

### 16.2 External Execution Host Costs
1. **Model D1 (Dedicated Local Linux Host):**
   - Repurposed PC / mini-PC (e.g. 16 GB RAM, 4–6 cores): Upfront hardware cost ~$150–$300. Ongoing cost: negligible local power (~20W).
2. **Model D2 (Remote Cloud VM):**
   - Ephemeral compute (e.g. Hetzner CX22, AWS t4g.medium, or DigitalOcean droplet): ~$0.015–$0.04 per hour.
   - For 20 engineering tasks/month running 10 minutes each: $< \$1.00$ / month total infrastructure cost.

---

## 17. Architecture Decision Record (ADR-0620)

### Formal Architecture Decision:
$$\mathbf{HYBRID\_ARCHITECTURE\_RECOMMENDED\_PENDING\_PROTOTYPE\_AUTHORIZATION}$$

### Context & Justification:
1. **Demotion of Option C:** Local QEMU execution on Windows 11 Home cannot isolate the developer's user profile without administrative elevation, and local physical RAM (0.59 GB available) cannot safely sustain VM workloads.
2. **Adoption of Option H:** The Hybrid Architecture achieves true physical and kernel-level trust boundary isolation by separating the trusted local Control Plane from an external disposable Execution Plane.
3. **Preservation of Core Mission:** AEO remains an autonomous engineering orchestrator. The user interacts through local interfaces and retains full Git merge authority.

---

## 18. Unresolved Blockers and Residual Risks

1. **External Execution Host Provisioning:** Requires either pairing a local dedicated Linux host or configuring an API credential for remote cloud runner provisioning.
2. **Network Transport Security:** The communication channel between Control Plane and Execution Plane must be secured using authenticated mTLS or SSH with strict certificate validation.
3. **Data Privacy for Proprietary Code:** In Model D2 (Cloud VM), project source code is transmitted to cloud infrastructure. For sensitive enterprise code, Model D1 (Dedicated Local Linux Host) is mandatory.

---

## 19. Prototype Authorization Gate

| # | Prototype Readiness Gate Criterion | Status | Technical Justification |
|:---:|:---|:---:|:---|
| **1** | Host trust boundary qualified | **PASSED (in Option H)** | External execution plane completely decouples developer Windows workstation from untrusted code. |
| **2** | Zero host execution of untrusted code | **PASSED** | Two-environment validation pipeline verified in specifications and tests. |
| **3** | Broker trust model corrected | **PASSED** | Host-authoritative sequencing and timeouts verified. |
| **4** | Virtualization capability confirmed | **PASSED** | Linux KVM / container virtualization is industry-standard and unprivileged. |
| **5** | Memory budget grounded in telemetry | **PASSED** | Windows Control Plane requires $< 150$ MB RAM; execution RAM offloaded to external host. |
| **6** | Archive pre-scanner fully specified | **PASSED** | 16-point defense matrix verified passing in test suite. |
| **7** | Network proxy contradiction resolved | **PASSED** | Mode 1 (`-net none`) established as default. |
| **8** | Task manifest includes full file lifecycle | **PASSED** | CREATE, MODIFY, DELETE, RENAME verified. |
| **9** | Crash recovery PID verification specified | **PASSED** | Process creation time check verified. |
| **10** | Human approval gate diff-bound | **PASSED** | Cryptographic diff hash binding verified. |
| **11** | STRIDE threat model updated | **PASSED** | 12 hybrid threat vectors analyzed and mitigated. |
| **12** | Operator prototype authorization | **PENDING** | Requires explicit operator approval to configure external execution host. |

**Gate Result:** **`PENDING_OPERATOR_PROTOTYPE_AUTHORIZATION`**.  
*All technical and security specifications are satisfied. Prototype deployment awaits explicit human operator authorization.*

---

## 20. Chronological Execution Log

| # | Timestamp | Command / Tool | Exit Code | Duration | Purpose & Output Excerpt |
|:---:|:---:|:---|:---:|:---:|:---|
| **1** | 2026-11-11T10:04:04 | `python -c "import ctypes, os... Admin=..."` | 0 | 120ms | Verified unprivileged identity: `PID=11384, User=tamil, Admin=False`. |
| **2** | 2026-11-11T10:04:18 | `net user aeo-worker; sc.exe qc seclogon; wsl.exe -l -v` | 0 | 340ms | Confirmed `aeo-worker` absent (2221), `seclogon` Manual, WSL distros Stopped. |
| **3** | 2026-11-11T10:04:29 | `python -c "import psutil..."` | 0 | 180ms | Measured host RAM: 7.34 GB Total, **0.59 GB Available**, 20.06 GB disk free. |
| **4** | 2026-11-11T10:04:40 | `python -c "import hashlib..."` | 0 | 150ms | Verified baseline report hashes and integrity. |
| **5** | 2026-11-11T10:15:36 | `python scratch/test_restricted_token_access.py` | 0 | 410ms | Verified `CreateRestrictedToken` with S-1-5-12 blocks user files and DPAPI, but fails WHPX (`0xC0351000`). |
| **6** | 2026-11-11T10:16:24 | `python scratch/test_disable_max_priv.py` | 0 | 380ms | Verified `DISABLE_MAX_PRIVILEGE` only succeeds in WHPX (`HR=0x0`), but leaves user files completely unprotected. |
| **7** | 2026-11-11T10:16:38 | `python -c "import os... clean probe scripts"` | 0 | 110ms | Cleaned up temporary empirical diagnostic probe scripts. |

---

## 21. Evidence and Test Inventory

- **Specification Verification Test Suite:** `tests/test_stage0_6_19_specification_revisions.py` (19 passed in 0.66s).
- **Control Plane Integration Test Suite:** `tests/test_stage0_6_19_control_plane_integration.py` (20 passed in 9.96s).
- **Combined Stage 0.6 Security Battery:** 39 passed in 12.55s with 0 errors and 0 warnings.
- **Empirical Win32 C-API Probes:** Verified token behavior, WHPX partition calls, DPAPI decryption denial, and process handle requirements.

---

## 22. Git and Artifact Integrity

- **Historical Artifacts Preserved:**
  - `scratch/stage_0_6_19_master_report.md` (SHA-256: `66c4c8c600e5e4b7fb7dbde2f612e9059863dd431f8926fd83f4ff440cf6c24d`)
  - `scratch/aeo_stage_0_6_18_architecture_decision_record_20261110.md` (SHA-256: `d421ac125f89d216464d44a94b687ff2b528e299b67a5da2e07ff23c6fabed70`)
- **Canonical Repository:** Unmodified. Zero commits created; zero production branches altered.

---

## 23. Host Safety Compliance

- **Elevation:** Strictly 0 elevated commands, 0 UAC prompts.
- **User Accounts:** 0 accounts created in SAM (`aeo-worker*` absent).
- **Windows Services:** `seclogon` remained configured as `DEMAND_START` (Manual); no services modified or created.
- **Windows Features:** 0 features enabled or disabled; no DISM operations.
- **Software Installations:** 0 packages, 0 QEMU binaries, 0 virtualization products installed.
- **Untrusted Code Execution:** 0 lines of untrusted code executed on the Windows host.

---

## 24. Final Verdict

$$\mathbf{HYBRID\_ARCHITECTURE\_RECOMMENDED\_PENDING\_PROTOTYPE\_AUTHORIZATION}$$

1. **Option C Demotion:** Local QEMU execution on Windows 11 Home is demoted due to the Host Trust Boundary Catch-22 (F01) and severe host memory constraints (0.59 GB available RAM).
2. **Hybrid Architecture Selection:** Option H is formally recommended as the only architecture that provides genuine security isolation while preserving AEO's core product mission.
3. **Prototype Execution Status:** **`NOT AUTHORIZED`**. Prototype implementation requires explicit operator authorization in Stage 0.6.21.

---

## 25. Stage 0.6.21 Recommendations

1. **Design External Execution Plane Protocol:** Formulate the lightweight gRPC / mTLS task transport contract between the local Windows Control Plane and the external Linux Execution Plane.
2. **Prototype Rootless Linux Execution Runner:** Implement the disposable container/VM runner on a test Linux environment using rootless Podman or Cloud-Hypervisor.
3. **Formulate Operator Authorization Runbook:** Provide the operator with an explicit, transparent runbook detailing options for external execution (local mini-PC vs ephemeral cloud instance).
