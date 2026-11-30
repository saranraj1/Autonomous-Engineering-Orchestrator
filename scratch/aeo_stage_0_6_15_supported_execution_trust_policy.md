# AEO Stage 0.6.15 — Supported Execution Trust Policy

**Classification:** Security Architecture Policy & Tool Matrix  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.15  
**Target Platform:** Windows 11 Home Single Language (OS Build 26100.1882, x86_64, NTFS)  
**Architecture:** Candidate E4R — Bounded Worker Identity Pool with Identity Quarantine and Trust Reset  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Date:** November 10, 2026  

---

## 1. Executive Summary & Policy Purpose

AEO is an autonomous system that plans, writes, compiles, tests, and packages software engineering projects. Engineering workflows inevitably require executing external compilers, interpreters, build automation systems, and test harnesses. 

A primary security flaw in automated execution systems is **Launcher Trust Bias**: treating an execution as trustworthy simply because it is launched through a reputable compiler or runtime binary (e.g., `python.exe`, `cargo.exe`, `npm.cmd`, `cmake.exe`).

This document establishes the **AEO Supported Execution Trust Policy**. It defines:
1. The **Three-Tier Trust Classification** for engineering workloads.
2. The **18-Tool Execution Policy Matrix** governing allowed tools, required launch boundaries, containment parameters, and quarantine triggers.
3. Explicit **Prohibited Workloads & Disqualifications**.
4. Operator governance and policy update procedures.

---

## 2. Workload Trust Classification Framework

Every executable and script in AEO is categorized into one of three distinct trust tiers:

```mermaid
graph TD
    subgraph Tier1 ["TIER 1: TRUSTED ORCHESTRATION"]
        T1Desc["Orchestrator Core Logic<br/>• Git Quarantine Import<br/>• NTFS ACL Enforcement<br/>• Job Object Lifecycle<br/>• DPAPI Secret Management<br/>Token: Host Orchestrator Token"]
    end

    subgraph Tier2 ["TIER 2: TRUSTED LAUNCHER / HARNESS"]
        T2Desc["Verified Native Binaries<br/>• CPython (python.exe)<br/>• Rust (cargo.exe, rustc.exe)<br/>• Node.js (node.exe)<br/>• MSVC / Clang Toolchains<br/>Token: Worker Identity (aeo-worker-XX)"]
    end

    subgraph Tier3 ["TIER 3: UNTRUSTED PROJECT CODE"]
        T3Desc["Arbitrary User / Repo Code<br/>• Project Unit Tests (pytest, jest)<br/>• Build Scripts (build.rs, setup.py)<br/>• Package Hooks (preinstall, postinstall)<br/>• Compiled Binaries & Test Artifacts<br/>Token: Worker Token Contained in Job Object"]
    end

    Tier1 -->|Spawns via Logon| Tier2
    Tier2 -->|Executes Dynamically| Tier3
```

### 2.1 Trust Tier Definitions
- **Tier 1 (Trusted Orchestrator):** Signed, verified AEO core processes running under the host user identity. Responsible for state validation, ACL provisioning, and quarantine decisions.
- **Tier 2 (Trusted Launcher / Compiler):** Legitimate development toolchain binaries installed in system-protected directories (`Program Files`). While the launcher binary is trusted, it is executed strictly under a worker identity token.
- **Tier 3 (Untrusted Project-Controlled Code):** Code originating from or defined within the repository being engineered. **All Tier 3 execution is treated as potentially adversarial.** It possesses full user token privileges and must be constrained by OS-level SID separation and Win32 Job Objects.

---

## 3. The 18-Tool Execution Policy Matrix

The following table defines the binding security and containment policy for all 18 supported engineering tools:

| Tool / Ecosystem | Launch Mechanism | Trust Tier | Isolation Boundary | Persistence Risk | Enforced Containment | Reset / Quarantine Trigger |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1. CPython Interpreter (`python.exe`)** | `CreateProcessWithLogonW` | Tier 2 Launcher / Tier 3 Scripts | Dedicated Worker SID + Job Object | High (`winreg`, file writes, DLL loading) | `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, Temp Redirection | Residual process, unhandled script crash, dirty hive |
| **2. Pip Package Manager (`pip.exe`)** | `CreateProcessWithLogonW` | Tier 2 Launcher / Tier 3 Wheels | Dedicated Worker SID + Job Object | High (`setup.py` code execution on install) | Redirect `PIP_CACHE_DIR` to task worktree, `--isolated` flag | Cache escape, write to global site-packages |
| **3. Pytest Harness (`pytest.exe`)** | `CreateProcessWithLogonW` | Tier 2 Launcher / Tier 3 Test Cases | Dedicated Worker SID + Job Object | High (Arbitrary project test execution) | Win32 Job Object containment, task-scoped temp | Lingering daemon thread, file lock on teardown |
| **4. Node.js Runtime (`node.exe`)** | `CreateProcessWithLogonW` | Tier 2 Launcher / Tier 3 Scripts | Dedicated Worker SID + Job Object | High (Native addons, Win32 bindings) | Win32 Job Object, isolated working directory | Worker process lingering, port binding after exit |
| **5. NPM Package Manager (`npm.cmd`)** | `CreateProcessWithLogonW` | Tier 2 Launcher / Tier 3 Install Scripts | Dedicated Worker SID + Job Object | High (`preinstall` / `postinstall` shell hooks) | Redirect `npm_config_cache` to worktree, `--ignore-scripts` where possible | Script execution outside worktree, cache lock |
| **6. NPX Runner (`npx.cmd`)** | `CreateProcessWithLogonW` | Tier 2 Launcher / Tier 3 Packages | Dedicated Worker SID + Job Object | High (Downloads and executes remote code) | Restricted to local `node_modules/.bin` only | Network package download attempt in offline tasks |
| **7. Rust Cargo Manager (`cargo.exe`)** | `CreateProcessWithLogonW` | Tier 2 Launcher / Tier 3 Build Scripts | Dedicated Worker SID + Job Object | High (`build.rs` compiles & executes host code) | Redirect `CARGO_HOME` to worktree path | Process breakaway, lingering build daemon |
| **8. Cargo Test Runner (`cargo test`)** | `CreateProcessWithLogonW` | Tier 2 Launcher / Tier 3 Binaries | Dedicated Worker SID + Job Object | High (Executes arbitrary compiled test binaries) | Job Object limit, memory cap (4 GB) | Uncontained background process, timeout |
| **9. Rust Compiler (`rustc.exe`)** | `CreateProcessWithLogonW` | Tier 2 Compiler | Dedicated Worker SID + Job Object | Medium (Proc macros execute arbitrary code) | Job Object, redirected target output directory | Compiler hang, internal compiler error loop |
| **10. CMake Build Configurator (`cmake.exe`)** | `CreateProcessWithLogonW` | Tier 2 Launcher / Tier 3 CMakeLists | Dedicated Worker SID + Job Object | High (`execute_process` runs arbitrary commands) | Strict output directory inside worktree | File write outside worktree, unapproved tool spawn |
| **11. CTest Runner (`ctest.exe`)** | `CreateProcessWithLogonW` | Tier 2 Launcher / Tier 3 Binaries | Dedicated Worker SID + Job Object | High (Executes compiled C/C++ test binaries) | Win32 Job Object containment | Child process lingering after test run |
| **12. MSVC Compiler & Linker (`cl.exe`, `link.exe`)** | `CreateProcessWithLogonW` | Tier 2 Toolchain | Dedicated Worker SID + Job Object | Medium (Toolchain execution) | Job Object, isolated include/lib environment | Lingering `mspdbsrv.exe` symbol server daemon |
| **13. LLVM / Clang Toolchain (`clang.exe`, `clang++`)** | `CreateProcessWithLogonW` | Tier 2 Toolchain | Dedicated Worker SID + Job Object | Medium (Plugin loading, proc macros) | Job Object containment | Unreleased file lock on object files |
| **14. Git CLI (Worker Context: `git.exe`)** | `CreateProcessWithLogonW` | Tier 2 Tool | Dedicated Worker SID + Job Object | High (`.git/hooks`, `core.fsmonitor`) | Strict flags: `-c core.hooksPath="" -c core.fsmonitor=false` | Attempted write to canonical repo, hook execution |
| **15. Git CLI (Orchestrator Context)** | Native Subprocess | Tier 1 Orchestrator | Host Orchestrator Token | Medium (Malicious commit objects) | Read-only quarantine checkout, verified ref imports | Unverified ref merge attempt |
| **16. PowerShell Runner (`powershell.exe`)** | `CreateProcessWithLogonW` | Tier 2 Shell / Tier 3 Scripts | Dedicated Worker SID + Job Object | Critical (Full .NET API and COM access) | Restricted execution flags: `-NoProfile -NonInteractive` | Profile execution attempt, background job creation |
| **17. Windows Command Shell (`cmd.exe`)** | `CreateProcessWithLogonW` | Tier 2 Shell / Tier 3 Batch | Dedicated Worker SID + Job Object | Medium-High (Batch file script execution) | Job Object containment, `/Q /D` flags (ignore AutoRun) | Registry AutoRun detection, unclosed subprocess |
| **18. Ninja / Make Build Tools (`ninja.exe`, `make.exe`)** | `CreateProcessWithLogonW` | Tier 2 Build Tool | Dedicated Worker SID + Job Object | High (Parallel process spawning) | Job Object process limit, bounded active jobs | Orphaned compiler processes, lingering build server |

---

## 4. Prohibited Workloads & Hard Disqualifications

The following workloads, tools, and actions are strictly prohibited within AEO task executions and will trigger immediate task abortion and identity quarantine:

1. **UAC / Privilege Escalation:** Any attempt to invoke `runas`, elevate to Administrator, or manipulate Windows services.
2. **Interactive UI Prompts:** Any execution that displays an interactive GUI dialog or console prompt that blocks automated execution.
3. **Global Package Installation:** Commands that attempt global writes (`npm install -g`, `pip install --system`, `cargo install`).
4. **Kernel Driver Compilation / Loading:** Tasks attempting to compile, sign, or load Windows kernel drivers (`.sys`).
5. **Raw Disk & Partition Access:** Direct disk writes (`\\.\PhysicalDrive0`, volume mounting, formatting).
6. **Network Sniffing & Raw Sockets:** Capturing network traffic, promiscuous mode, or ARP manipulation.
7. **Bypassing Job Objects:** Use of `CREATE_BREAKAWAY_FROM_JOB` or tampering with Job Object handles.

---

## 5. Operator Governance & Policy Update Procedures

- **Policy Immutability at Runtime:** The execution trust policy cannot be modified by project code, configuration files within repositories, or unprivileged runtime requests.
- **Operator Policy Modification:** Any addition of a new tool or modification of containment rules requires:
  1. An explicit human operator update to `src/policies/execution_policy.py`.
  2. Authoring of corresponding adversarial qualification tests in `tests/`.
  3. Verification of 100% test passage before deployment.
- **Quarantine Review:** Operators must periodically review `logs/security_alerts.log` and verify the integrity of quarantined worker identities before issuing reset commands.
