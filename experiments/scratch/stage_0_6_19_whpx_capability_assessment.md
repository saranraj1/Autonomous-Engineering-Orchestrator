# AEO Stage 0.6.19 — Windows Hypervisor Platform (WHPX) Capability Assessment

**Date:** November 11, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.19 — Execution Boundary Corrections & Prototype Readiness Gate  
**Priority:** P0 Hypervisor Capability Verification (Finding F04)  
**Host Platform:** Windows 11 Home Single Language (OS Build 26200, AMD64)  
**Inspection Mode:** Direct Read-Only Win32 C-API & Registry Probing (Zero Elevation)  

---

## 1. Executive Summary & Defect Remediation (Finding F04)

Stage 0.6.18 inferred that the Windows Hypervisor Platform (WHPX) was fully operational solely because WSL2 was running Ubuntu on the host. Stage 0.6.19 identifies this inference as logically invalid:

> **The WSL2 Inference Fallacy:** WSL2 operates via the Microsoft Virtual Machine Platform (`vmcompute.exe` / `wslservice.exe`) utilizing internal Hyper-V virtualization APIs. It does **not** prove that the user-mode Windows Hypervisor Platform API (`WinHvPlatform.dll`, `WinHvEmulation.dll`), which third-party user-mode hypervisors like QEMU require, is installed, enabled, or accessible to unprivileged standard users.

In Stage 0.6.19 Phase 2, direct programmatic C-level inspection of the WHPX subsystem was conducted without elevation, replacing inference with empirical evidence across five distinct verification tiers.

---

## 2. Five-Tier WHPX Evidence Hierarchy

```mermaid
flowchart TD
    subgraph T1 ["Level 1: Feature & Library Installed"]
        L1["WinHvPlatform.dll in System32: VERIFIED (True)"]
    end
    
    subgraph T2 ["Level 2: Hypervisor Active in Kernel"]
        L2["WHvGetCapability(HypervisorPresent): VERIFIED (True, HR: 0x0)"]
    end
    
    subgraph T3 ["Level 3: WHPX User-Mode Backend Available"]
        L3["WHvGetCapability(Features): VERIFIED (Mask 767, HR: 0x0)"]
        L4["WHvGetCapability(ExtendedVmExits): VERIFIED (Mask 32767, HR: 0x0)"]
    end
    
    subgraph T4 ["Level 4: Unprivileged Partition Creation"]
        L5["WHvCreatePartition(standard user tamil): VERIFIED (HR: 0x0, Handle returned)"]
        L6["WHvCreatePartition(restricted token): FAILS (HR: 0xC0351000 ACCESS_DENIED)"]
    end
    
    subgraph T5 ["Level 5: QEMU Guest Operating under WHPX"]
        L7["qemu-system-x86_64.exe -accel whpx: UNVALIDATED (QEMU absent on host)"]
    end

    T1 --> T2 --> T3 --> T4 --> T5
```

### 2.1 Empirical Verification Matrix Across Tiers

| Evidence Level | Verification Target | Test Method & API Call | Observed Return Code & Output | Qualification Status |
| :--- | :--- | :--- | :--- | :--- |
| **Level 1: Library Installed** | Presence of WHPX user-mode DLL | Filesystem check: `C:\Windows\System32\WinHvPlatform.dll` | File exists: `True` (Exporting all core WHv APIs) | **VERIFIED ON HOST** |
| **Level 2: Hypervisor Active** | Kernel hypervisor extension active | `WHvGetCapability(WHvCapabilityCodeHypervisorPresent)` | `HR = 0x0 (S_OK)`, `written = 4`, `val = 1` | **VERIFIED ON HOST** |
| **Level 3: WHPX Features Available** | Hypervisor capability enumeration | `WHvGetCapability(WHvCapabilityCodeFeatures)` and `(WHvCapabilityCodeExtendedVmExits)` | `Features = 767`, `ExtendedVmExits = 32767`, `HR = 0x0` | **VERIFIED ON HOST** |
| **Level 4: Partition Creation** | Standard user unprivileged partition allocation | `WHvCreatePartition(byref(h_partition))` | `HR = 0x0`, returned valid handle `2460147707632`, deleted with `WHvDeletePartition` cleanly | **VERIFIED ON HOST (Standard User)** |
| **Level 4b: Restricted Token Isolation** | Partition allocation under restricted token | `WHvCreatePartition` under token with `sids_to_restrict` | `HR = 0xC0351000` (`WHV_E_ACCESS_DENIED`) | **DISQUALIFIED UNDER RESTRICTED TOKEN** |
| **Level 5: QEMU WHPX Execution** | Portable QEMU boots guest OS using `-accel whpx` | Execution of `qemu-system-x86_64.exe -accel whpx` | QEMU binary is absent on host (`which == None`) | **UNVALIDATED (Binary Absent)** |

---

## 3. Detailed Empirical Findings

1. **WHPX is Functionally Present in Windows 11 Home:** Contrary to initial concerns that Windows 11 Home might require optional feature installation via DISM, the Windows Hypervisor Platform user-mode API is already installed, active, and functioning.
2. **Standard User Privilege Sufficiency:** An unprivileged standard user token (`tamil`) can allocate and deallocate WHPX partitions via `WinHvPlatform.dll` without triggering UAC elevation or requiring administrator group membership.
3. **Hardware Capability Support:**
   - AMD Ryzen 5 processor provides nested paging (RVI/SLAT).
   - Capable of extended VM exits (mask 32767), including MMIO, MSR access, and interrupt interception.
4. **The Critical Token Restriction Limitation:** While a normal standard user token succeeds, attempting to strip privileges or restrict SIDs via `CreateRestrictedToken` breaks the WHPX partition creation interface (`0xC0351000`).

---

## 4. Workstream G Disposition

| Property | Status | Evidence Level | Notes |
| :--- | :--- | :--- | :--- |
| **WHPX Feature Presence** | **QUALIFIED** | Level 1, 2, 3 (Direct C-API) | `WinHvPlatform.dll` loaded and capabilities enumerated. |
| **WHPX Partition Capability** | **QUALIFIED (Standard User)** | Level 4 (Direct C-API) | Live partition handle successfully created and deleted. |
| **WHPX Partition Capability** | **REJECTED (Restricted Token)** | Level 4b (Direct C-API) | Restricted token returns `0xC0351000`. |
| **QEMU Acceleration Stability** | **UNVALIDATED** | Level 5 (Pending Binary) | Requires physical prototype authorization. |

**Final Disposition:** WHPX capability on this host is **`QUALIFIED_AT_API_LEVEL_PENDING_QEMU_VALIDATION`**.
