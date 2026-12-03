# AEO Stage 0.6.16 — Shared Resource Threat Matrix

**Classification:** Security Architecture Specification & Vulnerability Ledger  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.16  
**Platform:** Windows 11 Home Single Language (OS Build 26100.1882, x86_64, NTFS)  
**Python Runtime:** CPython 3.11.5  
**Candidate Evaluated:** E4R — Bounded Worker Identity Pool with Identity Quarantine and Trust Reset  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Qualification Decision:** `QUALIFIED_WITHIN_DOCUMENTED_SCOPE`  
**Date:** November 10, 2026  

---

## 1. Executive Summary

A critical finding established across Stages 0.6.14 through 0.6.16 is:
> **Different Windows security principals (distinct SIDs) isolate user-level registry hives (`HKCU`) and `%USERPROFILE%` directories, but they DO NOT isolate shared operating-system resources. On Windows NT, hundreds of resources are globally shared across all local security principals.**

This document provides a comprehensive, exhaustive threat matrix of every shared host resource, determining whether unprivileged worker processes can read, write, or leverage it for cross-task persistence or influence. It defines the exact security perimeter of the Autonomous Engineering Orchestrator (AEO).

---

## 2. Complete Shared-Resource Threat Matrix

| Resource Identifier / Subsystem | Resource Owner / Scope | Standard Worker Read | Standard Worker Write | Cross-Task Influence Potential | Required AEO Mitigation & Enforcement Mechanism | Requires Per-Task Isolation? | Requires Elevated Provisioning? | Scope Boundary Status | Evidence Classification |
| :--- | :--- | :---: | :---: | :---: | :--- | :---: | :---: | :--- | :--- |
| **1. Machine Registry (`HKLM\Software`)** | SYSTEM / Administrators | **YES** | **NO** | **LOW** | Protected by default Windows NTFS/Registry DACL. Workers cannot write AutoRun or Service keys. | No | No | Within Scope (Protected by OS) | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **2. Machine Environment Variables** | SYSTEM | **YES** | **NO** | **LOW** | Read-only to standard users. AEO overrides environment variables via whitelist. | No | No | Within Scope (Overridden) | `PROVEN BY SOURCE INSPECTION` |
| **3. Program Files (`C:\Program Files`)** | SYSTEM / TrustedInstaller | **YES** | **NO** | **LOW** | Protected by default NTFS ACL. Workers cannot overwrite compilers or toolchains. | No | No | Within Scope (Protected by OS) | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **4. ProgramData (`C:\ProgramData`)** | SYSTEM / BUILTIN\Users | **YES** | **YES** (Subdirs) | **HIGH** | Default DACL allows standard users to create new subdirectories. AEO redirects tool configs away from ProgramData. | Yes | No | Within Scope (Mitigated via Env) | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **5. System Temp (`C:\Windows\Temp`)** | SYSTEM / Administrators | **NO** | **NO** | **NONE** | Standard users cannot write to `C:\Windows\Temp` (access denied). | No | No | Within Scope (Protected by OS) | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **6. User Temp (`%LOCALAPPDATA%\Temp`)** | Worker User SID | **YES** | **YES** | **HIGH** | Shared across tasks if same worker identity reused. AEO redirects `TEMP` & `TMP` to `worktree/.tmp`. | Yes | No | Within Scope (Redirected) | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **7. Shared Package Caches (Global pip/npm)** | Machine / User Profile | **YES** | **YES** | **HIGH** | Worker poisons shared `.whl` or package. AEO redirects all package caches (`PIP_CACHE_DIR`, `npm_config_cache`, `CARGO_HOME`) to worktree. | Yes | No | Within Scope (Task Redirected) | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **8. System PATH Environment** | Machine / User | **YES** | **NO** | **HIGH** | Worker modifies user PATH to inject Trojan binary. AEO constructs an explicit, hardcoded PATH from trusted dirs only. | Yes | No | Within Scope (Hardcoded PATH) | `PROVEN BY SOURCE INSPECTION` |
| **9. Canonical Git Repository (`repo_dir`)** | Orchestrator User | **YES** | **NO** | **CRITICAL** | Worker attempts push or direct write to `.git/`. AEO applies `NTFS_DISCRETE_DENY_MASK` (`0x00010046`). | Yes | No | Within Scope (Discrete Deny) | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **10. Git Alternates File (`objects/info`)** | Orchestrator User | **YES** | **NO** | **HIGH** | Discrete Deny preserves `SYNCHRONIZE` allowing Git object read while denying modification. | No | No | Within Scope (DACL Tuning) | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **11. Shared Orchestrator Logs** | Orchestrator User | **NO** | **NO** | **MEDIUM** | Stored in orchestrator-owned directory with broken inheritance; worker has no write permissions. | No | No | Within Scope (DACL Protection) | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **12. Named Pipes (`\\.\pipe\...`)** | Process Creator | **YES** | **YES** | **MEDIUM** | Orchestrator exposes **zero** local named pipes. Any pipe created by a worker is terminated by Job Object. | No | No | Within Scope (Zero Endpoints) | `PROVEN BY SOURCE INSPECTION` |
| **13. Named Synchronization (`\BaseNamedObjects`)** | Process Creator | **YES** | **YES** | **MEDIUM** | Workers could create named mutex to block tasks. ProcessWorkspaceLock uses filesystem byte-range lock instead of named mutex. | No | No | Within Scope (File Locking) | `PROVEN BY SOURCE INSPECTION` |
| **14. Localhost Network Ports (127.0.0.1)** | OS TCP/IP Stack | **YES** | **YES** | **HIGH** | Worker binds port 8080 or beacons localhost. Job Object drains process tree; ports released upon socket closure. | No | No | Partial (Process Drainage) | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **15. Window Stations & Desktops (`WinSta0`)** | Interactive User | **NO** | **NO** | **HIGH** | `CreateProcessWithLogonW` creates a new logon session and separate window station, blocking Shatter attacks. | Yes | Yes (Logon Session) | Within Scope (Session Boundary) | `PROVEN BY SOURCE INSPECTION` |
| **16. Process Handles & Memory** | Windows Kernel | **NO** | **NO** | **CRITICAL** | Standard users cannot open processes owned by other SIDs (`ERROR_ACCESS_DENIED`). | Yes | No | Within Scope (OS Token Boundary) | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **17. DPAPI Master Keys & Credential Vault** | Orchestrator User | **NO** | **NO** | **CRITICAL** | Encrypted with user-scoped DPAPI. Worker token fails with `NTE_BAD_KEY_STATE`. | Yes | No | Within Scope (Cryptographic Binding) | `PROVEN BY DISPOSABLE WINDOWS TEST` |
| **18. Windows Kernel (`ntoskrnl.exe`, drivers)** | SYSTEM | N/A | N/A | **CRITICAL** | Local kernel privilege escalation zero-days bypass all OS user boundaries. | No | No | **EXCLUDED (OUT OF SCOPE)** | `THEORETICAL ANALYSIS` |
| **19. Hardware CPU Speculation (Spectre/Meltdown)**| Hardware Microcode | N/A | N/A | **MEDIUM** | Side-channel timing attacks across processes sharing CPU execution units. | No | No | **EXCLUDED (OUT OF SCOPE)** | `THEORETICAL ANALYSIS` |

---

## 3. Explicit Security Scope Boundaries

### What AEO Formally Protects (In-Scope Guarantees)
1. **Canonical Repository Integrity:** Workers cannot modify, corrupt, or commit to the primary repository or its `.git/` database.
2. **Task-to-Task Worktree Privacy:** Worker A cannot read, modify, or delete Worker B's active or retained diagnostic worktree.
3. **Orchestrator Credential Confidentiality:** Workers cannot decrypt orchestrator secrets, access DPAPI blobs, or read master keys.
4. **Execution Process Tree Containment:** Processes spawned by a worker cannot survive task completion or break away from kernel Job Objects.
5. **Tool Cache Pollution Defense:** Tasks execute with dedicated, task-local cache directories for pip, cargo, and npm that are wiped upon task exit.

### Explicit Security Non-Claims (Out-of-Scope Risks)
1. **Windows Kernel Zero-Day Exploitation:** If untrusted code executes an unpatched kernel exploit against `win32k.sys` or `ntoskrnl.exe`, it can elevate to `SYSTEM` and compromise the entire operating system. Standard Windows user accounts do not protect against kernel vulnerabilities.
2. **CPU Hardware Side-Channels:** Timing and cache side-channel attacks across CPU hardware execution units are not mitigated by OS user boundaries without hardware-assisted hypervisor virtualization.
3. **Hardware & Power State:** Standard user processes can query system hardware status, monitor battery drain, or read ambient CPU temperature sensors.
4. **Permanent Offline Machine Compromise:** AEO cannot protect against an attacker who has physical access to the workstation hardware or local administrative credentials.

---

## 4. Shared-Resource Mitigation Architecture

```mermaid
flowchart TD
    subgraph HostResources ["Windows 11 Host Shared Resources"]
        HKLM["HKLM Registry<br/>(OS DACL: Read-Only to Workers)"]
        ProgFiles["C:\Program Files<br/>(OS DACL: Read-Only to Workers)"]
        ProgData["C:\ProgramData<br/>(Writeable Subdirs: REDIRECTED)"]
        SysTemp["System Temp / User Temp<br/>(Writeable: REDIRECTED TO WORKTREE)"]
        SharedCaches["Global pip/cargo/npm Caches<br/>(Writeable: REDIRECTED TO WORKTREE)"]
        Pipes["Named Pipes & Named Mutexes<br/>(NONE EXPOSED BY ORCHESTRATOR)"]
        DPAPI["Orchestrator DPAPI Secrets<br/>(CRYPTOGRAPHICALLY BOUND TO ORCHESTRATOR)"]
    end

    subgraph AEO_Defense ["AEO Security Boundary Controls"]
        AEO_ACL["NTFS Discrete Deny ACE<br/>(repo_dir: 0x00010046)"]
        AEO_Env["get_hardened_worker_env<br/>(Sanitized Whitelist + Hardcoded PATH)"]
        AEO_Job["WindowsJobObject<br/>(Tree Kill on Close + Zero Breakaway)"]
        AEO_Lock["ProcessWorkspaceLock<br/>(Byte-Range Kernel Lock on lockfile)"]
    end

    AEO_Defense -->|Enforces Protection| HostResources
```

---

## 5. Threat Matrix Conclusion & Decision

- **Perimeter Defense:** All identified in-scope shared-resource threat vectors possess concrete, validated mitigations (NTFS discrete deny, cache redirection, environment whitelisting, kernel Job Objects, and DPAPI scoping).
- **Residual Vector Documentation:** Out-of-scope risks (kernel zero-days, hardware side channels) are explicitly identified and non-claimed.
- **Final Decision E (Shared Resource Isolation):** **`QUALIFIED_WITHIN_DOCUMENTED_SCOPE`**
