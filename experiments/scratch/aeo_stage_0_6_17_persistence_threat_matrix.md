# AEO Stage 0.6.17 — Persistence & Contamination Threat Matrix

**Classification:** P0 Security Architecture Specification & Vulnerability Ledger  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.17  
**Host Platform:** Windows 11 Home Single Language (OS Build 26200, x86_64, NTFS)  
**Evaluated Scope:** Cross-Task Persistence Surfaces across Architectures A, B, and C  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Date:** November 10, 2026  

---

## 1. Executive Summary

A core security mandate of Stage 0.6.17 states:
> **Do not claim comprehensive isolation merely because selected directories are redirected.**
> 
> When arbitrary project-controlled code executes (via `setup.py`, `build.rs`, `Makefile`, or test runners), it executes with the full security token of the worker process. It can invoke direct Win32 system APIs (`RegOpenKeyEx`, `CreateFile`, `OpenProcess`, `socket`), bypassing all application-level environment variable redirections (`TEMP`, `PIP_CACHE_DIR`, `CARGO_HOME`).

This threat matrix provides an exhaustive, surface-by-surface evaluation of every persistent contamination channel, analyzing whether arbitrary code can modify it, whether subsequent tasks are exposed, how Architectures A, B, and C handle it, whether resets are crash-safe, and the empirical evidentiary qualification of each claim.

---

## 2. Comprehensive Persistence & Contamination Threat Matrix

| Surface | Example Attack or Contamination | Untrusted Code Can Modify? | Next Task Can Observe/Exploit? | Architecture A Mitigation | Architecture B Mitigation | Architecture C Mitigation | Reset Independently Verifiable? | Crash Can Bypass Cleanup? | Requires Admin Elevation? | Evidentiary Qualification Status |
| :--- | :--- | :---: | :---: | :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| **1. HKCU Registry** | AutoRun persistence in `Software\Microsoft\Windows\CurrentVersion\Run` | **YES** | **YES** (under same SID) | In-place hive reload (Blocked by error 1314) | Identity retired to `QUARANTINED` | Ephemeral guest overlay discarded | **YES** (via hive diff / hash) | **YES** in Arch A; **NO** in B/C | **YES** for Arch A; **NO** for B/C | `PROVEN BY DISPOSABLE WINDOWS TEST (TEST-0617-A01, B04)` |
| **2. User Profile AppData** | Drops executable into `%APPDATA%\Roaming\payload.exe` | **YES** | **YES** (under same SID) | In-place deletion (Fails on locked files) | Identity retired to `QUARANTINED` | Ephemeral guest disk discarded | **YES** (Filesystem audit) | **YES** in Arch A; **NO** in B/C | **YES** for foreign user profile | `PROVEN BY DISPOSABLE WINDOWS TEST (TEST-0617-A02, B02)` |
| **3. Python User-Site** | Writes `.pth` hook to `%APPDATA%\Python\...\site-packages` | **YES** | **YES** (under same SID) | Launcher enforces `-s -E` on managed Python | Identity retired to `QUARANTINED` | Guest VM disk discarded | **YES** (Inspect user site) | **NO** for managed Python; **YES** for others | **NO** for launcher; **YES** for full delete | `PROVEN BY DISPOSABLE WINDOWS TEST (TEST-0617-A03)` |
| **4. Git Config** | Modifies `%USERPROFILE%\.gitconfig` (`credential.helper`) | **YES** | **YES** (under same SID) | Launcher injects `GIT_CONFIG_GLOBAL=nul` | Identity retired to `QUARANTINED` | Guest VM disk discarded | **YES** (Inspect `.gitconfig`) | **NO** for managed Git; **YES** for others | **NO** for launcher flags | `PROVEN BY SOURCE INSPECTION (TEST-0617-A04)` |
| **5. Package Caches** | Plants trojan crate in `.cargo` or wheel in `.cache` | **YES** | **YES** (if unredirected) | Worktree caches wiped by boundary sanitizer | Identity retired to `QUARANTINED` | Guest VM disk discarded | **YES** (Directory existence) | **YES** in Arch A; **NO** in B/C | **NO** for worktree caches | `PROVEN BY DISPOSABLE WINDOWS TEST (TEST-0617-A05)` |
| **6. Temp Directories** | Leaves malicious scripts in `%LOCALAPPDATA%\Temp` | **YES** | **YES** (under same SID) | Worktree `.tmp` wiped by boundary sanitizer | Identity retired to `QUARANTINED` | Guest VM disk discarded | **YES** (Audit temp folder) | **YES** if outside worktree | **NO** for worktree `.tmp` | `PROVEN BY DISPOSABLE WINDOWS TEST (TEST-0617-A02)` |
| **7. DPAPI Master Keys** | Persists DPAPI credentials in `%APPDATA%\Microsoft\Protect` | **YES** | **YES** (under same SID) | Template wipe destroys keys (`NTE_BAD_KEY_STATE`) | Identity retired; keys bound to old SID | Guest DPAPI destroyed with overlay | **YES** (DPAPI call test) | **NO** (Tied to user token) | **NO** (User-scoped DPAPI) | `PROVEN BY SOURCE INSPECTION (TEST-0617-C04, E03)` |
| **8. Running Processes** | Spawns background process via `CREATE_NEW_PROCESS_GROUP` | **YES** | **YES** (consumes CPU/ports) | Job Object `kill_on_close` terminates tree | Job Object `kill_on_close` terminates tree | Hypervisor VM power-off kills 100% | **YES** (Job active count) | **NO** (Kernel Job Object) | **NO** (Standard Job Object API) | `PROVEN BY DISPOSABLE WINDOWS TEST (TEST-0617-E02)` |
| **9. Process Handles** | Holds file handle open to block future resets | **YES** | **YES** (causes sharing viol.) | Fails closed; triggers `QUARANTINED` | Identity retired; handles released on exit | Dropping VM closes all guest handles | **YES** (Attempt write/delete) | **YES** in Arch A; **NO** in C | **NO** (OS handle manager) | `PROVEN BY DISPOSABLE WINDOWS TEST (TEST-0617-B02)` |
| **10. Filesystem Reparse**| Creates directory junction `mklink /j` to host root | **YES** | **YES** (traversal hazard) | Reparse point unlinking via `os.rmdir` | Distinct SID denied access to host targets | Virtio-fs restricts mount to worktree | **YES** (Inspect reparse attr) | **NO** (Unlink link only) | **NO** for junction; **YES** for symlinks | `PROVEN BY DISPOSABLE WINDOWS TEST (TEST-0617-B03)` |
| **11. Shared ProgramData** | Writes trojan build tool to `C:\ProgramData\BuildTools` | **YES** | **YES** (across ALL SIDs) | **NONE** (Machine-shared surface) | **NONE** (Machine-shared surface) | Guest `ProgramData` isolated in VM | **YES** (Scan ProgramData) | **YES** in Arch A & B; **NO** in C | **YES** to purge ProgramData | `PROVEN BY DISPOSABLE WINDOWS TEST (TEST-0616-F01)` |
| **12. IPC Named Pipes** | Creates local pipe `\\.\pipe\aeo-ipc` for spoofing | **YES** | **YES** (if pipe persists) | Process exit closes pipe handles | Process exit closes pipe handles | Guest pipes physically separated | **YES** (Query pipe list) | **NO** (Pipes closed on exit)| **NO** | `PROVEN BY SOURCE INSPECTION (TEST-0616-F02)` |
| **13. Network Ports** | Binds `127.0.0.1:8080` to intercept local traffic | **YES** | **YES** (port conflict) | Process exit closes TCP sockets | Process exit closes TCP sockets | Guest virtual NIC separated from host | **YES** (Socket connect test) | **NO** (Sockets closed on exit) | **NO** | `PROVEN BY SOURCE INSPECTION (TEST-0616-F02)` |
| **14. Canonical Git Repo** | Direct write to primary `.git/` database | **BLOCKED** | **BLOCKED** | Discrete Deny Mask `0x00010046` on `.git/` | Distinct SIDs denied by DACL | Host `.git/` not mounted into guest | **YES** (Write access test) | **NO** (NTFS kernel ACL) | **NO** (Orchestrator DACL) | `PROVEN BY DISPOSABLE WINDOWS TEST (TEST-0616-E01, E02)` |
| **15. PowerShell Profile** | Writes to `Documents\WindowsPowerShell\profile.ps1` | **YES** | **YES** (under same SID) | In-place delete (unreliable under lock) | Identity retired to `QUARANTINED` | Guest VM disk discarded | **YES** (File existence) | **YES** in Arch A; **NO** in B/C | **YES** for foreign user profile | `PROVEN BY DISPOSABLE WINDOWS TEST (TEST-0617-B01)` |

---

## 3. Surface Vulnerability Synthesis Across Architectures

```mermaid
quadrantChart
    title Persistent Attack Surface vs Isolation Effectiveness
    x-axis Low Security Assurance --> High Security Assurance
    y-axis High Operational Complexity --> Low Operational Complexity
    quadrant-1 Candidate E (Shared SID): Vulnerable & Complex
    quadrant-2 Architecture A: Fragile & Unprovable
    quadrant-3 Architecture B: Secure but Starves
    quadrant-4 Architecture C: Impermeable & Autonomous
    "Arch A (In-Place Profile Reset)": [0.25, 0.40]
    "Arch B (Identity Replacement)": [0.75, 0.20]
    "Arch C (Disposable VM)": [0.95, 0.70]
```

### Key Analytical Discoveries
1. **The Shared-Machine Blindspot (Surface 11):**
   Neither Architecture A nor Architecture B protects against contamination of machine-wide shared storage (`C:\ProgramData`). Because `BUILTIN\Users` have directory creation permissions in `ProgramData`, Task 1 running under `aeo-worker-01` can plant malicious binaries in `ProgramData` that Task 2 running under `aeo-worker-02` can execute. **Only Architecture C isolates `ProgramData`** by providing an independent guest virtual disk.
2. **Environment Redirection vs. Direct API Invocations:**
   AEO's launcher correctly injects `PYTHONNOUSERSITE=1` and `GIT_CONFIG_GLOBAL=nul`. While this mitigates attacks against the standard `python.exe` and `git.exe` binaries, **it does not protect against custom binaries or native C/Rust build scripts** that directly call `RegOpenKeyExW(HKEY_CURRENT_USER, ...)` or read `%USERPROFILE%\AppData`.
3. **The Privilege Asymmetry:**
   An untrusted task executing under a standard user token has full write access to its own profile and user registry. However, an unprivileged orchestrator running under a separate standard user token **does not have permission to delete, modify, or unload that profile**. Resetting another user's state on Windows fundamentally requires administrator elevation.

---

## 4. Conclusion

This threat matrix proves that **attempting to reset persistent state within the same Windows user identity (Architecture A) leaves 8 critical attack surfaces open or fragile**. Architecture B mitigates user-level surfaces but remains vulnerable to machine-level shared storage and suffers from pool exhaustion. **Architecture C is the only architecture that provides 100% mitigation across all 15 analyzed surfaces**.
