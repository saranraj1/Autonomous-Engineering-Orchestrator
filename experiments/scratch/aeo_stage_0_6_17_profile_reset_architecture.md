# AEO Stage 0.6.17 — Automated Profile Reset Architecture

**Classification:** P0 Security Architecture Specification & Trust Hardening  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.17  
**Platform:** Windows 11 Home Single Language (OS Build 26100.1882, x86_64, NTFS)  
**Python Runtime:** CPython 3.11.5  
**Candidate Architecture:** E4R — Bounded Worker Identity Pool with Automated Profile Reset and Trust Hardening  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Primary Qualification Verdict:** `QUALIFIED_WITH_PROFILE_RESET_ARCHITECTURE`  
**Date:** November 10, 2026  

---

## 1. Executive Summary

In Stage 0.6.16, empirical and adversarial qualification of Candidate E4R established a critical dilemma:
> **Different Windows security principals (distinct SIDs) isolate user-level registry hives (`HKCU`) and `%USERPROFILE%` directories, but when a worker identity must eventually be reused across sequential tasks in a bounded pool ($N = 3$), standard worktree and cache cleanup alone does not scrub user registry hives (`HKCU`) or local AppData against malicious code using native Win32 APIs.**
>
> **Without an automated profile reset mechanism, any detected modification forces the worker into `QUARANTINED`, rapidly exhausting the identity pool.**

Stage 0.6.17 resolves this dilemma by formulating and qualifying the **Automated Profile Reset Architecture**:
1. **Three-Tier Reset Model:**
   - **Tier 1 (In-Flight Discard & Redirection):** Mandatory profiles (`NTUSER.MAN`) or read-only hive modes paired with per-task cache redirection (`PIP_CACHE_DIR`, `npm_config_cache`, `CARGO_HOME` -> `worktree/.tmp`, `worktree/.cache`).
   - **Tier 2 (Post-Task Integrity Verification):** Deterministic audit of `%USERPROFILE%` for unapproved files and registry canaries. If pristine, worker returns immediately to `AVAILABLE`.
   - **Tier 3 (Automated Offline Template Hive Restore):** If profile mutations or unknown files are detected, worker transitions to `RESETTING`, triggering an automated restoration of the baseline `NTUSER.DAT.clean` hive and purging unapproved local AppData entries.
2. **Fail-Closed Quarantine Boundary:**
   If a surviving process holds an exclusive lock on `NTUSER.DAT`, if the template hive SHA-256 hash does not match the baseline manifest, or if an elevated reset helper fails/times out, the worker transitions immediately to `QUARANTINED`.
3. **Decoupled Privileged Helper Contract:**
   Defines an atomic file-based or scheduled-task IPC contract (`profile_reset_request.json` -> `profile_reset_receipt.json`) allowing an unprivileged orchestrator process to securely request and verify profile recreation without running elevated itself.

---

## 2. Comparison of Profile Reset Mechanisms on Windows 11 Home

Three architectural reset patterns were evaluated:

| Architectural Mechanism | Windows NT Primitive | Reset Speed | Filesystem Coverage | Registry Coverage | Elevation Required for Reset? | Verdict & Role in AEO |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **Candidate R1: Mandatory User Profile** | `NTUSER.MAN` rename | **Instant** (at logoff) | ❌ None (Files in AppData remain) | ✅ Full (`HKCU` discarded at session exit) | No (Configured once at provisioning) | **Adopted as Tier 1 Runtime Defense** |
| **Candidate R2: Offline Template Hive Restore** | `Copy-Item NTUSER.DAT.clean NTUSER.DAT` | **< 100ms** | ⚠️ Partial (Requires AppData temp purge) | ✅ Full (Exact byte-for-byte baseline match) | Yes (Helper required if ACL restricted) | **Adopted as Tier 3 Automated Reset** |
| **Candidate R3: Full Profile Tree Recreation** | `userenv.dll!DeleteProfileW` / `CreateProfile` | **1.5s – 3.0s** | ✅ Full (Deletes and recreates entire directory) | ✅ Full (Fresh hive created from Default user) | Yes (Requires local admin / SYSTEM) | **Reserved for Operator Disaster Recovery** |

---

## 3. Threat Model & Poisoning Containment

```mermaid
flowchart TD
    subgraph TaskExecution ["Task Execution Boundary"]
        Workload["Project Workload<br/>(build.rs / test_suite.py)"]
        Workload -->|Attempts Persistence| HKCU["Registry Mutation (HKCU)"]
        Workload -->|Attempts File Drop| AppData["AppData / Profile Files"]
        Workload -->|Attempts Daemon| BackgroundProc["Background Process"]
    end

    subgraph PostTaskBoundary ["Post-Task Sanitization & Verification"]
        JobDrain["WindowsJobObject<br/>(Double Drainage & Kill on Close)"]
        CachePurge["Purge Worktree .tmp & .cache"]
        ProfileAudit["Profile Cleanliness Audit<br/>(Inspect root entries, SHA256, canary)"]
    end

    subgraph DecisionState ["7-State Lifecycle Decision"]
        CleanPath{"Is Profile Clean?"}
        AvailableState["State: AVAILABLE<br/>(Immediate reuse)"]
        ResetState["State: RESETTING<br/>(Trigger Offline Restore)"]
        QuarantineState["State: QUARANTINED<br/>(Fail-Closed Exclusion)"]
    end

    JobDrain --> CleanPath
    CachePurge --> CleanPath
    ProfileAudit --> CleanPath

    CleanPath -->|"Yes (Clean)"| AvailableState
    CleanPath -->|"No (Dirty)"| ResetState

    ResetState -->|"Template Restore OK & SHA256 Verified"| AvailableState
    ResetState -->|"Locked Hive / Hash Mismatch / Timeout"| QuarantineState
```

---

## 4. Architectural Guarantees & Constraints

1. **Deterministic Baseline Cryptography:** Every baseline profile is sealed with a SHA-256 digest in `ProfileBaselineMetadata`. Tampered or altered template hives are rejected prior to copy.
2. **Zero In-Use Mutation:** Hive restoration strictly checks for file locks. If an active process holds `NTUSER.DAT` open, Windows returns `ERROR_SHARING_VIOLATION` (WinError 32), which immediately trips the fail-closed quarantine wire.
3. **Preservation of Unprivileged Orchestrator:** The orchestrator runs as standard user `tamil`. It does not require continuous elevated privileges to orchestrate resets.
