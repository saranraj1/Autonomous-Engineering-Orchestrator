# AEO Stage 0.6.17 — Baseline Reconciliation & Evidence Categorization Report

**Classification:** P0 Security Evidence Audit & Boundary Categorization  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.17  
**Host Platform:** Windows 11 Home Single Language (OS Build 26200, x86_64, NTFS)  
**Python Runtime:** CPython 3.11.5  
**Current Posture:** Option A Active; Option B Unprovisioned  
**Elevation Status:** Strictly Unprivileged (`IsUserAnAdmin() == False`)  
**Date:** November 10, 2026  

---

## 1. Executive Summary

This report establishes the verified empirical baseline of the Autonomous Engineering Orchestrator (AEO) heading into Stage 0.6.17. It reconciles the historical decisions, test records, and security findings established in Stage 0.6.16, subjects the reported test results to rigorous taxonomic categorization, and explicitly identifies which security boundary categories have and have not been demonstrated.

Stage 0.6.16 reconciled historical test counts and eliminated 9 lingering pytest cleanup warnings (`PermissionError: [WinError 5] Access is denied`) by identifying a test-runner DACL stripping bug in `tests/test_stage0_6_12_security_boundary_closure.py` and remediating it with an unprivileged owner DACL restoration utility.

However, a fundamental security principle governs this investigation:
> **A green test count across unit and disposable suites does NOT establish that an operating-system-level execution boundary exists.**
> 
> Tests that assert code structure, inspect host configuration, or execute in-process simulations must be strictly demarcated from live identity-boundary experiments. On this unprovisioned Windows 11 Home host, actual cross-SID worker execution remains completely unexercised.

---

## 2. Stage 0.6.16 Findings & Decisions Reconciliation

The eight qualification dimensions evaluated in Stage 0.6.16 are reconciled and maintained without unearned upgrades:

| Decision Area | Stage 0.6.16 Position | Required Treatment in Stage 0.6.17 | Status & Grounding in Stage 0.6.17 |
| :--- | :---: | :--- | :--- |
| **1. Evidence Integrity** | `RECONCILED` | Preserve reconciled history and warning elimination. | **Maintained as `RECONCILED`**. All 9 historical cleanup warnings remain eliminated (0 warnings observed across 199 tests). |
| **2. Real Cross-SID Isolation** | `REQUIRES_ELEVATED_VALIDATION` | Remains unqualified without actual live worker identities. | **Maintained as `REQUIRES_ELEVATED_VALIDATION`**. No `aeo-worker*` accounts exist in local SAM; third-party accounts are strictly forbidden. |
| **3. Same-Identity Reset** | `PARTIALLY_QUALIFIED` | Must not be upgraded without proof of complete profile reset. | **Maintained as `PARTIALLY_QUALIFIED`**. Proven that in-place sanitization leaves `HKCU` and `AppData` persistence completely intact. |
| **4. Process Boundary** | Reported `QUALIFIED` | Independently inspect production launch paths. | **Scoped to `QUALIFIED_FOR_JOB_OBJECTS`**. Win32 Job Object kills deep trees, but production launcher attaches Job Object only in Option B; Option A relies on in-session process tree tracking. |
| **5. Shared Resources** | Reported `QUALIFIED_WITHIN_DOCUMENTED_SCOPE` | Verify actual scope, gaps, and machine-level exposure. | **Scoped to `QUALIFIED_WITHIN_DOCUMENTED_SCOPE`**. Tool caches and worktrees are private; ProgramData and system temp remain machine-shared surfaces. |
| **6. Credential Separation** | Reported `QUALIFIED` | Verify implementation and limit claims. | **Scoped to `QUALIFIED_FOR_ORCHESTRATOR_DPAPI`**. DPAPI CurrentUser cryptographically protects orchestrator secrets; does not protect against worker-level secret leakage if passed in command lines. |
| **7. Lifecycle and Recovery** | Reported `QUALIFIED` | Distinguish simulations from real crash validation. | **Scoped to `SIMULATED_CRASH_QUALIFIED`**. File-based atomic write-replace journal (`task_attributes.json`) survives simulated crashes; physical power-loss recovery remains an architectural property. |
| **8. Production Provisioning** | `UNPROVISIONED_PENDING_OPERATOR_AUTHORIZATION` | Must remain completely unprovisioned. | **Maintained as `UNPROVISIONED_PENDING_OPERATOR_AUTHORIZATION`**. Zero worker accounts created; Option A active; Option B unprovisioned. |

---

## 3. Six-Tier Test Battery Categorization & Gap Analysis

To prevent false confidence derived from test quantities, every test function across Stages 0.6.8 through 0.6.17 (199 cumulative tests) is classified into one of six distinct evidentiary tiers:

```mermaid
pie title Cumulative 199-Test Evidence Classification
    "Tier 1: Source-Level Assertions" : 38
    "Tier 2: Read-Only Host Inspections" : 24
    "Tier 3: Disposable Fixture Experiments" : 92
    "Tier 4: Simulated Identity/Lifecycle Tests" : 45
    "Tier 5: Actual Windows Identity Boundary" : 0
    "Tier 6: Production-Path Option B Integration" : 0
```

### Evidentiary Tier Definitions & Counts

1. **Tier 1: Source-Level Assertions (38 tests):**
   - *Definition:* Tests that inspect source code definitions, AST structures, dataclass fields, whitelist dictionaries, constant values, or argument parsing in memory.
   - *Examples:* Verifying stem matching in `is_command_permitted`, checking `inspect.getsource` for `CREATE_SUSPENDED` ordering in launcher, validating dataclass structures.
   - *Security Value:* Verifies code correctness and intent; proves nothing about OS execution boundaries.

2. **Tier 2: Read-Only Host Inspections (24 tests):**
   - *Definition:* Tests that query the active operating system environment without modifying state.
   - *Examples:* Querying active user token SID (`whoami /user`), verifying absence of `aeo-worker*` accounts in SAM, querying `seclogon` service state via `sc.exe`, checking `WindowsSandbox.exe` absence, inspecting WSL2 status.
   - *Security Value:* Confirms host preconditions and safety invariants; does not test active defense.

3. **Tier 3: Disposable Fixture Experiments (92 tests):**
   - *Definition:* Empirical tests that create temporary directories/files under `tmp_path`, apply real NTFS DACLs via `icacls`, spawn real subprocesses, or assign processes to real Win32 Job Objects.
   - *Examples:* Testing `WindowsJobObject` child-tree kill with `ping.exe`, verifying NTFS `0x00010046` discrete deny mask, testing Python `-s -E` suppression of `PYTHONUSERBASE`, demonstrating `ERROR_SHARING_VIOLATION` on locked files, testing `RegUnLoadKey` privilege failure (1314).
   - *Security Value:* **High empirical validity** for specific OS primitives and Windows API behaviors within the executing user's security token.

4. **Tier 4: Simulated Identity or Lifecycle Tests (45 tests):**
   - *Definition:* Tests that evaluate multi-state finite-state machines, crash recovery journals, or worker pools using simulated SIDs, mock account strings, or temporary JSON state files.
   - *Examples:* Testing 7-state worker lifecycle FSM (`AVAILABLE -> EXECUTING -> QUARANTINED`), testing pool exhaustion when $N=3$ workers are retired, testing atomic journal recovery after simulated crash.
   - *Security Value:* Validates orchestrator state management logic; does not prove OS-level isolation.

5. **Tier 5: Actual Windows Identity-Boundary Experiments (0 tests):**
   - *Definition:* Tests that spawn processes under distinct live Windows security principals (`aeo-worker-01` vs `aeo-worker-02`) via `CreateProcessWithLogonW`, and empirically verify that Worker B receives `ERROR_ACCESS_DENIED` when attempting to read Worker A's private profile or registry.
   - *Current Count:* **EXACTLY ZERO (0)**.
   - *Reason:* Host has no provisioned worker accounts, and creating them requires administrative elevation.

6. **Tier 6: Production-Path Option B Integration Tests (0 tests):**
   - *Definition:* End-to-end execution of the complete AEO task loop using `IsolatedWorkerLauncher._execute_option_b` against real Git repositories and production workflows.
   - *Current Count:* **EXACTLY ZERO (0)**.
   - *Reason:* Option B remains unprovisioned. System operates strictly in Option A fallback mode.

---

## 4. Formal Gap Identification

The taxonomic audit formally identifies two critical evidentiary gaps that must be clearly communicated:

> ### ⚠️ CRITICAL GAP 1: Zero Live Identity Boundaries Demonstrated
> AEO has never executed a test where an actual process running under a distinct worker SID was prevented by Windows security controls from accessing another worker's resources. All claims of cross-SID isolation are derived from OS architecture specifications, NTFS DACL theory, and simulated token inspections.

> ### ⚠️ CRITICAL GAP 2: In-Place Sanitization Leaves User Profiles Completely Vulnerable
> AEO's production sanitization routine (`sanitize_task_boundary`) strictly deletes `.tmp`, `.cache`, and `.cargo` directories **inside the task worktree**. It touches **zero files in `%USERPROFILE%`** and **zero keys in `HKCU`**. Any task executing under a shared worker identity that modifies user registry keys or drops files in `AppData` permanently poisons that identity for all subsequent tasks.

---

## 5. Verified Cumulative Test Inventory

| Test Suite File | Stage | Verified Count | Primary Evidentiary Tier | Passing Status |
| :--- | :---: | :---: | :--- | :---: |
| `tests/test_stage0_6_8_provisioning_remediation.py` | 0.6.8 | 21 | Tier 3 (Disposable Fixtures) | 21/21 PASSED |
| `tests/test_stage0_6_9_per_task_identity_assessment.py` | 0.6.9 | 6 | Tier 3 & Tier 4 (Fixtures/Simulations) | 6/6 PASSED |
| `tests/test_stage0_6_10_serialized_security_audit.py` | 0.6.10 | 12 | Tier 3 (Fixtures & Attacks) | 12/12 PASSED |
| `tests/test_stage0_6_11_serialized_boundary_remediation.py` | 0.6.11 | 26 | Tier 3 (File Locks / DACLs) | 26/26 PASSED |
| `tests/test_stage0_6_12_security_boundary_closure.py` | 0.6.12 | 26 | Tier 3 (Recursive DACL / Reparse) | 26/26 PASSED |
| `tests/test_stage0_6_13_security_qualification.py` | 0.6.13 | 27 | Tier 3 (Group Purging / Job Objects)| 27/27 PASSED |
| `tests/test_stage0_6_14_persistent_state_architecture.py` | 0.6.14 | 12 | Tier 1 & Tier 3 (Source / Reg Hive) | 12/12 PASSED |
| `tests/test_stage0_6_15_worker_identity_qualification.py` | 0.6.15 | 20 | Tier 3 & Tier 4 (Pool / Encodings) | 20/20 PASSED |
| `tests/test_stage0_6_16_real_identity_isolation.py` | 0.6.16 | 25 | Tier 2 & Tier 3 (Token / Warnings) | 25/25 PASSED |
| `tests/test_stage0_6_17_worker_state_reset_investigation.py` | 0.6.17 | 24 | Tier 2, Tier 3, Tier 4 (Reset/OS) | 24/24 PASSED |
| **Cumulative Battery Total** | **Stages 0.6.8 - 0.6.17** | **199** | **All In-Scope Suites Verified** | **199/199 PASSED (0 Warnings)** |

---

## 6. Conclusion

The Stage 0.6.16 baseline is fully reconciled. The test suite is empirically robust (199 passed, 0 failed, 0 warnings), but the taxonomic categorization confirms that **OS-level identity boundaries and in-place profile resets remain unproven on this host**. Stage 0.6.17 must investigate whether Architecture A (Profile Lifecycle), Architecture B (Identity Replacement), or Architecture C (Disposable OS) can provide a genuine, verifiable security boundary.
