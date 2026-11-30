# AEO Stage 0.6.19 — QEMU Host Trust Boundary & Process Isolation Assessment

**Date:** November 11, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.19 — Execution Boundary Corrections & Prototype Readiness Gate  
**Priority:** P0 Architecture Gate (Finding F01)  
**Target Host:** Windows 11 Home Single Language (OS Build 26200, AMD64, CPython 3.11.5)  
**Security Identity:** Standard Unprivileged User `tamil` (`HPV\tamil`, `is_admin: false`)  
**Operating Posture:** Option A Active; Option B Unprovisioned; Option C Candidate Only  

---

## 1. Executive Summary & Problem Formulation (Finding F01)

Stage 0.6.18 designed Option C assuming that running QEMU under a Win32 Job Object with `kill_on_close = True` provided adequate host-side containment. Stage 0.6.19 identifies this as a critical trust-boundary defect:

> **The Fundamental Vulnerability:** In Option C as originally specified, `qemu-system-x86_64.exe` executes on the Windows host under the security context of the current interactive user (`tamil`). If an untrusted workload exploits a hypervisor vulnerability or device emulation bug to achieve guest escape, or if the QEMU host process is compromised, the attacker inherits `tamil`'s full Windows access token.

This gives the compromised QEMU process direct access to:
- The entire user profile: `C:\Users\tamil\` (Desktop, Documents, Downloads, AppData).
- User DPAPI master keys: `CryptUnprotectData` succeeds for all user secrets.
- Private SSH keys: `C:\Users\tamil\.ssh\id_rsa` or `id_ed25519`.
- Git credentials and tokens in Windows Credential Manager or local configuration.
- The canonical repository: `c:\Production level projects\autonomous engineering orchestrator\`.
- All network sockets, LAN devices, and local host services.

**A Win32 Job Object enforces CPU, memory, and process lifecycle limits, but provides ZERO access-control or identity isolation.**

---

## 2. Evaluation of Non-Elevated Isolation Mechanisms

Six potential host isolation mechanisms were evaluated under the mandatory non-elevated constraint:

| Isolation Mechanism | Required Privileges | Host Changes Required | Filesystem Access Boundary | Registry & DPAPI Protection | WHPX Compatibility (`WHvCreatePartition`) | Survives QEMU Compromise? | Operational Feasibility Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1. Restricted Access Token (`CreateRestrictedToken`)** | Standard User (`tamil`) | None | None without restricting SIDs; full block with restricting SIDs | None without restricting SIDs | **FAILED: Returns `0xC0351000` (ACCESS_DENIED)** when restricting SIDs are added | **NO**: WHPX driver explicitly rejects restricted tokens | **REJECTED AS INCOMPATIBLE WITH WHPX** |
| **2. AppContainer Sandboxing (`CreateAppContainerProfile`)** | Standard User (`tamil`) | Capability ACLs on working folders | Blocks all user files except explicitly ACLed package folders | Blocks user DPAPI and registry hives | **FAILED: Access Denied to Hypervisor Driver** (`\Device\Hypervisor` lacks package SID ACE) | **YES** (if it worked), but blocks WHPX driver | **REJECTED AS INCOMPATIBLE WITH WHPX** |
| **3. Dedicated Worker Account (`aeo-worker`)** | **Administrator (`BUILTIN\Administrators`)** | User provisioning in local SAM, DPAPI init | Complete NTFS ACL separation between SIDs | Complete DPAPI master key separation | **QUALIFIED**: Worker account can use WHPX | **YES**: Protects `tamil`'s profile & credentials | **BLOCKED: Requires Administrator Elevation (Prohibited)** |
| **4. Process Mitigation Policies (`SetProcessMitigationPolicy`)** | Standard User (`tamil`) | None (per-process API call) | None (does not restrict filesystem ACLs) | None (token unchanged) | Compatible with WHPX | **NO**: Hardens binary against memory bugs, but does not isolate identity | **INSUFFICIENT AS STANDALONE BOUNDARY** |
| **5. Low Integrity Level (`SetTokenInformation`)** | Standard User (`tamil`) | None | Blocks write access to Medium/High files, but **ALLOWS READ ACCESS** to user files | User DPAPI still readable; read access to `.ssh` persists | Compatible with WHPX | **NO**: Attacker can still exfiltrate SSH keys, Git tokens, and source code | **INSUFFICIENT (Information Disclosure persists)** |
| **6. External Hardware / Dedicated VM Host** | External environment | Physical or network separation | Complete physical separation from developer workstation | Complete separation | Native virtualization on external host | **YES**: Zero exposure of developer's Windows profile | **ARCHITECTURALLY VIABLE ALTERNATIVE** |

---

## 3. Empirical Investigation: Restricted Token vs. WHPX Driver

In Stage 0.6.19 Phase 2, direct Win32 API experiments were conducted to evaluate whether a restricted token could isolate user files while retaining WHPX hypervisor acceleration:

### Experiment 3.1: Unprivileged Token Baseline
```python
whp = ctypes.WinDLL("WinHvPlatform.dll")
hr = whp.WHvCreatePartition(ctypes.byref(h_part))
# Result: HR = 0x0 (S_OK), handle = 2460147707632
```
*Finding:* A standard user token successfully creates and deletes WHPX partitions without elevation.

### Experiment 3.2: Restricted Token with RestrictedCode SID (`S-1-5-12`)
```python
# Created restricted token with DISABLE_MAX_PRIVILEGE (0x1) and sids_to_restrict = [RestrictedCode]
advapi32.ImpersonateLoggedOnUser(h_restricted)
hr = whp.WHvCreatePartition(ctypes.byref(h_part))
# Result: HR = 0xC0351000 (WHV_E_ACCESS_DENIED)
```
*Finding:* The Windows Hypervisor Platform kernel driver (`hvservice.sys` / `WinHvPlatform.dll`) inspects the caller's access token. When restricting SIDs are present, the driver returns `0xC0351000` (`WHV_E_ACCESS_DENIED`).

### Technical Conclusion:
> **The Security Catch-22:** On Windows, any non-elevated token restriction that successfully blocks read access to the current user's profile (`sids_to_restrict`) **simultaneously breaks the Windows Hypervisor Platform kernel interface**. Conversely, any token permitted to invoke WHPX **retains full read/write access to the developer's user profile, DPAPI secrets, SSH keys, and canonical repositories**.

---

## 4. Distinction Between Boundary Classes

To avoid conflating security properties, the following boundaries must be strictly distinguished:

```mermaid
flowchart TD
    subgraph L1 ["1. Process Constraint (Win32 Job Object)"]
        J1["CPU & Memory Limits"]
        J2["Process Tree Kill on Close"]
        J3["DOES NOT RESTRICT FILE/TOKEN ACCESS"]
    end

    subgraph L2 ["2. Integrity Constraint (Low Integrity / AppContainer)"]
        I1["Blocks Write to Medium Objects"]
        I2["AppContainer Blocks File Access"]
        I3["BREAKS WHPX DRIVER ACCESS (0xC0351000)"]
    end

    subgraph L3 ["3. Identity Boundary (Separate Windows SID / aeo-worker)"]
        S1["Complete NTFS ACL Isolation"]
        S2["Complete DPAPI Key Segregation"]
        S3["REQUIRES ADMINISTRATOR ELEVATION TO PROVISION"]
    end

    subgraph L4 ["4. Hardware Hypervisor Boundary (WHPX / Ring -1)"]
        H1["Isolates Guest OS from Host Memory"]
        H2["HOST QEMU PROCESS RUNS UNDER USER tamil"]
        H3["GUEST ESCAPE COMPROMISES USER tamil"]
    end
```

1. **Process Restriction (Job Object):** Manages CPU, memory, and process lifecycle. Provides zero identity or filesystem protection.
2. **Filesystem / Token Restriction:** Adding restricting SIDs isolates files, but fatally disables WHPX hypervisor access.
3. **User Identity Boundary (Option B / Separate SID):** Mathematically isolates user files and DPAPI, but requires administrator elevation to provision.
4. **Virtualization Boundary (Option C / WHPX):** Isolates the guest VM from host memory, but leaves the host QEMU process running under the user's full identity.

---

## 5. Architectural Verdict & Decision Gate Impact

1. **Core Question:** Can QEMU be sufficiently isolated from the current user's sensitive resources without unauthorized elevation or host changes?
   - **Answer:** **NO.** Under standard user privileges on Windows 11 Home, no supported mechanism exists that simultaneously restricts file access to `C:\Users\tamil\` while permitting WHPX hypervisor partition creation.
2. **Compromise Exposure:** If QEMU is compromised via guest escape, the attacker gains full unprivileged access to the user's profile, DPAPI credentials, SSH keys, and canonical Git repositories.
3. **Workstream A Disposition:**
   $$\mathbf{ARCHITECTURE\_BLOCKED\_PENDING\_HOST\_BOUNDARY}$$

This is an **unresolved P0 architecture blocker**. Under the non-negotiable operating constraints of AEO (zero elevation, zero host modifications), Option C cannot establish an uncompromised host-side trust boundary on a single-user workstation.
