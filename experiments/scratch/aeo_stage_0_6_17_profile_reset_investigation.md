# AEO Stage 0.6.17 — Architecture A: Disposable Worker Profile Lifecycle Investigation

**Classification:** P0 Security Architecture Investigation & Failure Analysis  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.17  
**Host Platform:** Windows 11 Home Single Language (OS Build 26200, x86_64, NTFS)  
**Evaluated Architecture:** Architecture A — Reusable Identity with Disposable In-Place Profile Reset  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Qualification Decision:** `REJECTED FOR UNATTENDED UNTRUSTED EXECUTION`  
**Date:** November 10, 2026  

---

## 1. Executive Summary

Architecture A proposes reusing a dedicated Windows worker identity (e.g. `aeo-worker-01`) across sequential untrusted engineering tasks by performing an in-place profile and registry reset between task executions:
1. Allocate worker identity.
2. Execute untrusted task within Job Object.
3. Terminate process tree.
4. Unload the worker's user registry hive (`NTUSER.DAT`).
5. Overwrite or restore the profile from a clean template baseline.
6. Verify profile and registry integrity.
7. Return identity to `AVAILABLE` for the next task.

This investigation conducted extensive source tracing, Windows API analysis, and empirical disposable tests on Windows 11 Home. The investigation established that **Architecture A is fundamentally unviable for unattended execution of untrusted workloads**. 

The operating system imposes insurmountable privilege, locking, and architectural barriers that prevent an unprivileged orchestrator from safely resetting a Windows user profile. Reusing a worker identity without administrative profile recreation inevitably leads to cross-task persistent state contamination.

---

## 2. The Anatomy of a Windows User Profile: What Lives Outside `NTUSER.DAT`

A common misconception in Windows engineering is that restoring `NTUSER.DAT` resets a user's environment. In reality, a Windows user profile is a complex NTFS directory hierarchy containing hundreds of persistent state repositories:

```mermaid
flowchart TD
    ProfileRoot["C:\\Users\\aeo-worker-01 (Profile Root)"]
    
    subgraph Registry ["Registry Hive (Loaded into HKCU)"]
        Hive["NTUSER.DAT<br/>(Mounted at HKEY_USERS\\<SID>)"]
        RunKey["Software\\Microsoft\\Windows\\CurrentVersion\\Run"]
        CmdAutoRun["Software\\Microsoft\\Command Processor\\AutoRun"]
        EnvKey["Environment (User Variables)"]
    end
    
    subgraph AppDataRoaming ["AppData\\Roaming (Persistent User State)"]
        PySite["Python\\Python311\\site-packages\\*.pth"]
        GitCred["Git Credential Helper State (.git-credentials)"]
        NpmCfg[".npmrc / npm cache"]
        CodeExt[".vscode / IDE state"]
        StartMenu["Programs\\Startup (Auto-start binaries)"]
    end
    
    subgraph AppDataLocal ["AppData\\Local (Local Machine Caches)"]
        UserTemp["Temp (%LOCALAPPDATA%\\Temp)"]
        PipCache["pip\\cache"]
        CargoHome[".cargo\\bin, registry, git"]
        CrashDumps["CrashDumps (*.dmp)"]
    end
    
    subgraph ProfileFiles ["Profile Root Configuration Files"]
        GitCfg[".gitconfig"]
        CargoCfg[".cargo\\config.toml"]
        SSHDir[".ssh\\authorized_keys, id_rsa"]
        PsProfile["Documents\\WindowsPowerShell\\profile.ps1"]
    end

    ProfileRoot --> Registry
    ProfileRoot --> AppDataRoaming
    ProfileRoot --> AppDataLocal
    ProfileRoot --> ProfileFiles
```

### Empirical Demonstration of Hive-Only Restoration Failure
As proven by `TEST-0617-B01`, restoring `NTUSER.DAT` from a pristine template hive while leaving the filesystem intact leaves:
- **PowerShell Startup Scripts:** `%USERPROFILE%\Documents\WindowsPowerShell\profile.ps1` executes automatically whenever PowerShell is invoked.
- **Python User-Site Hooks:** `%APPDATA%\Python\Python311\site-packages\backdoor.pth` executes arbitrary Python code during interpreter initialization.
- **Git Global Configurations:** `%USERPROFILE%\.gitconfig` alters credential helpers, hook paths, and commit signers.
- **Startup Folder Binaries:** `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\` persists executable payloads.

Any reset mechanism that does not wipe the entire filesystem hierarchy leaves a persistent attack surface.

---

## 3. Windows Kernel & Privilege Barriers

Even if an orchestrator attempts to wipe both the filesystem and registry hive, Windows enforces strict operating system boundaries that prevent unprivileged reset:

### Barrier 1: `RegUnLoadKey` Requires `SE_RESTORE_NAME`
When `CreateProcessWithLogonW` executes with `LOGON_WITH_PROFILE`, the User Profile Service (`ProfSvc`) mounts `C:\Users\aeo-worker-01\NTUSER.DAT` into `HKEY_USERS\<SID>`. 
- To overwrite or replace `NTUSER.DAT`, the hive must first be unloaded from memory.
- Unloading a registry hive via `advapi32.RegUnLoadKeyW` strictly requires the **`SE_RESTORE_NAME`** (`SeRestorePrivilege`) and **`SE_BACKUP_NAME`** user privileges.
- Standard unprivileged user accounts (such as `tamil`) **do not possess this privilege**.
- **Empirical Proof (`TEST-0617-B04`):** Calling `RegUnLoadKeyW` from an unprivileged process returns Win32 error code **`1314: ERROR_PRIVILEGE_NOT_HELD`**.
- An unprivileged orchestrator cannot force-unload a worker's registry hive.

### Barrier 2: File Sharing Violations (`ERROR_SHARING_VIOLATION`)
Even after a task process exits and its Job Object is closed, Windows background threads and system services frequently retain open handles on profile files:
- Windows Search Indexer (`SearchIndexer.exe`), Windows Defender (`MsMpEng.exe`), and `ProfSvc` background threads routinely scan newly created files in `AppData`.
- If any handle is held without `FILE_SHARE_DELETE`, attempting to delete or overwrite the profile directory raises **`WinError 32: ERROR_SHARING_VIOLATION`** or **`WinError 5: ERROR_ACCESS_DENIED`**.
- **Empirical Proof (`TEST-0617-B02`):** A single lingering read handle prevents directory deletion and causes in-place reset to fail closed.

### Barrier 3: Event 1530 and Delayed Hive Unloading
The Windows User Profile Service incorporates the User Profile Hive Cleanup mechanism. When an application leaks a registry handle, Windows logs **Event 1530**:
> *"Windows detected that your registry file is still in use by other applications or services. The file will be unloaded now. The applications or services that hold your registry file may not function properly afterwards."*

However, this cleanup is asynchronous. The kernel will not release the file lock on `NTUSER.DAT` until `ProfSvc` completes handle reconciliation, which can take several seconds to minutes, creating non-deterministic reset timeouts.

### Barrier 4: Reparse Points and Directory Junction Traversal
Untrusted tasks can execute `mklink /j` to create NTFS directory junctions inside `%USERPROFILE%\AppData\Local\Temp` pointing to host sensitive directories (e.g. `C:\Windows` or canonical repo paths).
- **Empirical Proof (`TEST-0617-B03`):** On Windows, `os.path.islink()` returns `False` for directory junctions. Naive recursive deletion tools that fail to inspect `FILE_ATTRIBUTE_REPARSE_POINT` (0x400) risk traversing the junction or failing with permissions errors.

---

## 4. DPAPI CurrentUser Master Key Invalidation

Windows Data Protection API (DPAPI) master keys are stored inside `%APPDATA%\Microsoft\Protect\<UserSID>\`.
- DPAPI keys are derived from the user's password and LSA secret.
- If the profile directory is wiped or replaced with a template hive, all stored DPAPI master keys are destroyed.
- Any credential encrypted under that worker identity becomes permanently unrecoverable, returning **`NTE_BAD_KEY_STATE`**.
- If a future task relies on pre-cached credentials or continuous DPAPI storage under that identity, those operations will crash.

---

## 5. Crash Recovery & Power Loss Resilience

If a crash, power outage, or orchestrator kill occurs during an in-place profile reset:
- The worker's profile is left in a **corrupted, half-restored state**.
- `NTUSER.DAT` may be missing or partially written.
- On the next system boot, Windows `ProfSvc` fails to load the profile and automatically logs the worker in with a **Temporary Profile** (`TEMP.aeo-worker-01`), altering all environment variables and breaking path assumptions.
- An unprivileged orchestrator cannot detect or repair a temporary profile transition.

---

## 6. Qualification Verdict & Summary

| Dimension | Architectural Evaluation |
| :--- | :--- |
| **User Registry Reset** | **FAILED**: `RegUnLoadKey` blocked by OS privilege barrier (`1314 ERROR_PRIVILEGE_NOT_HELD`). |
| **Filesystem Reset** | **FAILED**: Blocked by file sharing violations (`ERROR_SHARING_VIOLATION`) and handle leaks. |
| **Persistence Isolation** | **FAILED**: Task A modifications survive in `AppData`, user site, and `.gitconfig`. |
| **Elevation Invariant** | **VIOLATED**: True profile recreation requires `DeleteProfileW` in `userenv.dll` (Admin required). |
| **Crash Safety** | **FRAGILE**: Interrupted reset results in Windows Temporary Profile corruption. |

### Formal Verdict
```text
REJECTED FOR UNATTENDED UNTRUSTED EXECUTION
```
**Conclusion:** Reusing a single Windows worker identity with in-place profile reset cannot provide a verifiable execution trust boundary on Windows 11 Home. Architecture A is rejected.
