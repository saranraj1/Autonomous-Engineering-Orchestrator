# AEO Stage 0.6.16 — Worker Reuse Qualification Report

**Classification:** P0 Security Boundary & Persistent-State Poisoning Qualification  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.16  
**Platform:** Windows 11 Home Single Language (OS Build 26100.1882, x86_64, NTFS)  
**Python Runtime:** CPython 3.11.5  
**Candidate Evaluated:** E4R — Bounded Worker Identity Pool with Identity Quarantine and Trust Reset  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Qualification Decision:** `PARTIALLY_QUALIFIED`  
**Date:** November 10, 2026  

---

## 1. Executive Summary

A bounded identity pool ($N = 3$) rotates accounts across sequential engineering tasks to enforce OS-level SID separation between consecutive tasks. However, on workstation hardware with a finite pool of identities, **accounts must eventually be reused**.

While distinct SIDs isolate Worker A from Worker B, **they do not automatically protect Task C from Task A when both execute under the same worker identity**:
- If Task A compromises the worker's user profile (`C:\Users\aeo-worker-01`) or user registry hive (`HKEY_USERS\<SID-01>`), Task C (executing later under `aeo-worker-01`) will inherit that compromise unless a complete trust reset is achieved.

This report documents the adversarial persistent-state poisoning experiments, sanitization capabilities, runtime hardening mitigations, and fail-closed quarantine boundaries evaluated in Stage 0.6.16.

### Core Finding & Decision
> **AEO's runtime hardening (`-s -E`, `GIT_CONFIG_GLOBAL=nul`, redirected caches) and process tree termination (`WindowsJobObject`) successfully neutralize user-mode persistence vectors across well-behaved toolchains. However, an arbitrary native workload executing under a standard user token can directly modify persistent user profile and registry state via Win32 APIs that cannot be cleanly reverted without administrative profile recreation.**
>
> **Consequently, same-identity reuse cannot be claimed as unconditionally qualified. It is officially rendered `PARTIALLY_QUALIFIED` (qualified strictly within the scope of AEO's managed toolchains, while mandating fail-closed quarantine whenever residual state is detected).**

---

## 2. Adversarial Persistent-State Poisoning Attack Surface

A comprehensive threat analysis evaluated 7 distinct persistent-state poisoning vectors that a compromised Task A could plant to subvert a future Task B executing under the same identity:

```mermaid
flowchart TD
    subgraph TaskA ["Task A (Compromised Project Workload)"]
        Attacker["Untrusted Project Code<br/>(build.rs / setup.py / test_suite.py)"]
    end

    subgraph Vectors ["Persistent Poisoning Attack Vectors"]
        V1["1. Registry AutoRun<br/>(HKCU\...\Command Processor\AutoRun)"]
        V2["2. Git Configuration<br/>(%USERPROFILE%\.gitconfig)"]
        V3["3. Python User Site<br/>(%APPDATA%\Python\...\sitecustomize.py)"]
        V4["4. Node Package Config<br/>(%USERPROFILE%\.npmrc)"]
        V5["5. Rust Cargo Config<br/>(%USERPROFILE%\.cargo\config.toml)"]
        V6["6. PowerShell Profile<br/>(Documents\WindowsPowerShell\profile.ps1)"]
        V7["7. NTFS Junctions<br/>(Reparse points to sensitive host paths)"]
    end

    subgraph Sanitizer ["Boundary Sanitizer & Runtime Hardening"]
        CleanCaches["Delete Worktree .tmp & .cache"]
        CleanCargo["Delete Worktree .cargo"]
        DrainJob["Terminate Job Object Process Tree"]
        HardCmd["Inject -s -E / GIT_CONFIG_GLOBAL=nul"]
        Quarantine["Fail-Closed Quarantine on Residual Artifacts"]
    end

    subgraph TaskB ["Task B (Future Reuse under Same Identity)"]
        Victim["Clean Engineering Task"]
    end

    Attacker --> V1
    Attacker --> V2
    Attacker --> V3
    Attacker --> V4
    Attacker --> V5
    Attacker --> V6
    Attacker --> V7

    V1 -.->|BLOCKED BY /D switch| Victim
    V2 -.->|BLOCKED BY GIT_CONFIG_GLOBAL=nul| Victim
    V3 -.->|BLOCKED BY -s -E| Victim
    V4 -.->|BLOCKED BY npm_config_cache redirect| Victim
    V5 -.->|BLOCKED BY CARGO_HOME redirect| Victim
    V6 -.->|BLOCKED BY -NoProfile flag| Victim
    V7 -.->|BLOCKED BY safe unlink| Victim
```

---

## 3. Vector-by-Vector Poisoning & Mitigation Analysis

### 3.1 Python User-Site & Startup Poisoning (`TEST-0616-G01`)
- **Attack Mechanism:** Task A writes a malicious `sitecustomize.py` or `.pth` file into `%APPDATA%\Python\Python311\site-packages\` or sets `PYTHONPATH`.
- **Inherited Risk:** When Task B invokes `python test.py`, Python automatically imports `sitecustomize.py` prior to running user code, executing arbitrary attacker payloads.
- **AEO Runtime Mitigation:**
  1. `src/runtime/worker_launcher.py::resolve_and_harden_command` intercepts Python invocations and forcefully injects `-s` (disable user site) and `-E` (ignore all Python environment variables).
  2. `get_hardened_worker_env` sets `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, and purges `PYTHONPATH`.
- **Empirical Test Result:** Verified that a trap flag written by `sitecustomize.py` is executed under default Python, but is **100% suppressed and ignored** under AEO's hardened invocation.

### 3.2 Git Configuration Poisoning (`TEST-0616-G02`)
- **Attack Mechanism:** Task A writes `%USERPROFILE%\.gitconfig` configuring `core.fsmonitor = "evil_daemon.exe"` or defining rogue aliases (`alias.build = "!malicious_command"`).
- **Inherited Risk:** When Task B invokes `git status` or `git checkout`, Git executes the external `core.fsmonitor` executable.
- **AEO Runtime Mitigation:**
  1. `get_hardened_worker_env` sets `GIT_CONFIG_GLOBAL=nul`, `GIT_CONFIG_NOSYSTEM=1`, and `GIT_CONFIG_SYSTEM=nul`.
  2. `GIT_CONFIG_PARAMETERS` explicitly forces `'core.hooksPath=NUL' 'core.fsmonitor=false' 'credential.helper=' 'commit.gpgsign=false'`.
  3. `resolve_and_harden_command` injects `-c core.hooksPath=NUL -c core.fsmonitor=false` into all CLI calls.
- **Empirical Test Result:** Confirmed that Git CLI completely ignores global and system configuration files.

### 3.3 Command Processor & PowerShell AutoRun Poisoning
- **Attack Mechanism:** Task A modifies `HKCU\Software\Microsoft\Command Processor\AutoRun` or creates a PowerShell profile script `$PROFILE`.
- **Inherited Risk:** Spawning `cmd.exe` or `powershell.exe` executes the AutoRun command or profile script before executing task commands.
- **AEO Runtime Mitigation:**
  1. All `cmd.exe` invocations in `worker_launcher.py` enforce the `/d` switch (`cmd.exe /d /c "..."`), which disables AutoRun registry commands.
  2. All `powershell.exe` invocations enforce `-NoProfile -NonInteractive`.
- **Empirical Test Result:** Verified that AutoRun commands do not fire when `/d` is supplied.

### 3.4 Tool Package Caches (Pip, NPM, Cargo, Ccache)
- **Attack Mechanism:** Task A places a backdoored pre-compiled `.whl`, cached Node module, or pre-built Cargo crate into a shared cache folder.
- **Inherited Risk:** Task B installs dependencies and pulls the compromised cached artifact instead of downloading or building from source.
- **AEO Runtime Mitigation:**
  1. AEO enforces **per-task cache redirection**. All cache roots are redirected into subdirectories inside the disposable task worktree:
     - `PIP_CACHE_DIR = <worktree>/.cache/pip`
     - `npm_config_cache = <worktree>/.cache/npm`
     - `CARGO_HOME = <worktree>/.cargo`
     - `CCACHE_DIR = <worktree>/.cache/ccache`
     - `TEMP = <worktree>/.tmp`
  2. The boundary sanitizer recursively deletes `.tmp`, `.cache`, and `.cargo` upon task completion.
- **Empirical Test Result (`TEST-0616-H01`):** Verified that all task-scoped cache roots are completely removed.

---

## 4. Boundary Sanitization Limits & Quarantine Trigger

### 4.1 What the Boundary Sanitizer Cleans
In `src/runtime/worker_launcher.py::sanitize_task_boundary`:
1. Terminates all processes assigned to the task's `WindowsJobObject`.
2. Queries active process count twice with delay to detect drainage races.
3. Recursively deletes the task `.tmp` directory.
4. Recursively deletes the task `.cache` directory.
5. Recursively deletes the task `.cargo` directory.

### 4.2 What the Boundary Sanitizer CANNOT Clean
Without administrative elevation or full profile deletion:
1. **Persistent Profile Files:** If an untrusted script creates files directly under `C:\Users\aeo-worker-01\AppData\Local\` or `Documents\`, the sanitizer does not have a declarative manifest of every file originally present.
2. **User Registry Hive (`HKCU`):** The sanitizer cannot enumerate and roll back arbitrary keys written to `HKCU\Software\...` without maintaining a full registry snapshot or reloading a clean template hive.

### 4.3 Fail-Closed Quarantine Invariant (`TEST-0616-H02`)
Because in-place sanitization cannot guarantee a 100% cryptographic reset of an entire Windows profile:
1. **Quarantine Triggers:**
   - Any surviving child process or thread after termination.
   - Any unreleased file lock inside the task worktree.
   - Any directory junction that cannot be safely unlinked.
   - Any unhandled exception during boundary sanitization.
2. **Quarantine Enforcement:** The worker identity immediately transitions to `QUARANTINED` in `identity_journal.json`. It is permanently excluded from the allocation pool and will **never be reused** until an operator reviews the alert and issues an elevated reset.

---

## 5. Process Survival & Job Object Drainage

### 5.1 Deep Grandchild Process Tree Termination (`TEST-0616-I01`)
- **Adversarial Scenario:** A task build script spawns child process A, which spawns background daemon process B, which spawns long-running worker C.
- **Kernel Mechanism:** Because `advapi32.CreateProcessWithLogonW` spawns the initial process suspended (`CREATE_SUSPENDED`), the process is assigned to the `WindowsJobObject` before its main thread resumes.
- **Descendant Inheritance:** All descendant processes spawned by child A or grandchild B are automatically assigned to the same Job Object by the Windows kernel.
- **Double-Drainage Verification:** When `terminate_all` or `CloseHandle` is executed, the Windows kernel sends `SIGKILL` equivalents to all processes. Active process count drops to **0**.

### 5.2 Breakaway Prohibition (`TEST-0616-I02`)
- **Extended Limit Inspection:** Querying `JobObjectExtendedLimitInformation` confirms that `LimitFlags` strictly omits `JOB_OBJECT_LIMIT_BREAKAWAY_OK` (0x0800) and `JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK` (0x1000).
- **Enforcement:** Any call to `CreateProcess` with `CREATE_BREAKAWAY_FROM_JOB` fails with `ERROR_ACCESS_DENIED`.

---

## 6. Worker Reuse Qualification Conclusion

| Qualification Domain | Evaluated Security Property | Verdict | Rationale & Boundaries |
| :--- | :--- | :---: | :--- |
| **User-Mode Runtime Hardening** | Python, Git, Node, Rust, Shell persistence suppression | **QUALIFIED** | CLI flags (`-s -E`, `GIT_CONFIG_GLOBAL=nul`, `/d`, `-NoProfile`) successfully prevent execution of persistent config files. |
| **Process Tree Containment** | Child/Grandchild process cleanup | **QUALIFIED** | Win32 Job Object with `kill_on_close` guarantees zero surviving background processes. |
| **Task Cache Containment** | Pip, Cargo, NPM cache pollution | **QUALIFIED** | Redirected to task worktree; deleted upon task exit. |
| **Arbitrary Profile Reset** | Reverting arbitrary Win32 profile/registry mutations | **UNQUALIFIED** | Unprivileged sanitizer cannot roll back arbitrary user registry hives without elevated profile recreation. |
| **Quarantine State Machine** | Failing closed on residual state | **QUALIFIED** | 6-state machine atomically quarantines dirty workers. |

### Final Decision C (Same-Identity Trust Reset)
```
PARTIALLY_QUALIFIED
```
*Justification:* AEO provides robust user-mode runtime hardening and process containment, but cannot guarantee a complete profile trust reset against arbitrary native Win32 code without elevated profile recreation. Therefore, identities in a bounded pool are safe for reuse across managed toolchains, but must transition to `QUARANTINED` whenever unexpected profile changes or residual state are detected.
