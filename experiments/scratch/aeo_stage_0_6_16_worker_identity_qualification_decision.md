# AEO Stage 0.6.16 — Worker Identity Qualification Decision

**Classification:** P0 Security Architecture Decision & Qualification Ledger  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.16  
**Platform:** Windows 11 Home Single Language (OS Build 26100.1882, x86_64, NTFS)  
**Python Runtime:** CPython 3.11.5  
**Candidate Evaluated:** E4R — Bounded Worker Identity Pool with Identity Quarantine and Trust Reset  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Primary Architecture Recommendation:** `BOUNDED_POOL_REQUIRES_STRONGER_PROFILE_RESET`  
**Date:** November 10, 2026  

---

## 1. Primary Architecture Recommendation

```
BOUNDED_POOL_REQUIRES_STRONGER_PROFILE_RESET
```

### Technical Justification & Engineering Proof
Stage 0.6.15 recommended `ADOPT_BOUNDED_POOL_WITH_QUARANTINE_AND_RESET`. Stage 0.6.16 conducted empirical and adversarial testing of the two critical unresolved security questions:
1. *Can two real Windows worker identities isolate user-level state?*
   - Yes in theory and DACL structure, but on the unprovisioned host, distinct accounts do not exist. Live validation of `CreateProcessWithLogonW` between distinct accounts cannot be performed without administrator elevation.
2. *Can a worker identity that has executed arbitrary project-controlled code be safely reused after cleanup and trust reset?*
   - **No, not with basic cache and temp directory deletion alone.** AEO's boundary sanitizer deletes task worktree `.tmp`, `.cache`, and `.cargo`, while runtime command hardening (`-s -E`, `GIT_CONFIG_GLOBAL=nul`, `/d`) suppresses standard tool config loading.
   - However, arbitrary project code (via native Win32 APIs like `RegOpenKeyExW` or `CreateFileW` directly targeting `%USERPROFILE%`) can mutate the worker's user registry hive (`HKCU`) or local AppData. Unprivileged boundary sanitization cannot roll back arbitrary user registry hives without either:
     - (a) Restoring a clean template `NTUSER.DAT` hive file;
     - (b) Recreating the worker user profile directory; or
     - (c) Discarding and replacing the worker account identity entirely.
   - If AEO relies solely on in-place sanitization, any detected mutation triggers `QUARANTINED`, quickly exhausting the bounded pool of $N = 3$ accounts.
   - Therefore, the bounded pool architecture is structurally necessary, but **requires a stronger, automated profile reset mechanism** before unattended same-identity reuse can be declared safe for production workloads.

---

## 2. Eight Independent Qualification Decisions

In accordance with strict qualification standards, the eight dimensions are evaluated independently:

| Decision Dimension | Target Subsystem / Property | Qualification Verdict | Grounding, Evidence & Technical Rationale |
| :--- | :--- | :---: | :--- |
| **Decision A** | **Previous Evidence Integrity** | **`RECONCILED`** | All historical test runs, failure causes (test_A02 unicode escaping, test_C01 unmapped user), and count discrepancies (148 vs 150 vs 20) reconciled. The 9 pytest cleanup warnings were proven to be a test harness artifact in `test_stage0_6_12`, resolved via owner DACL restoration and self-cleaning teardown. Cumulative battery verified 175 passed with 0 warnings. |
| **Decision B** | **Real Cross-SID Isolation** | **`REQUIRES_ELEVATED_VALIDATION`** | Local SAM audit confirmed `aeo-worker*` accounts are absent on the host. Third-party accounts cannot be used. Live execution of `CreateProcessWithLogonW` between distinct worker accounts requires one-time elevated account provisioning, which is explicitly unauthorized in this stage. |
| **Decision C** | **Same-Identity Trust Reset** | **`PARTIALLY_QUALIFIED`** | Runtime hardening suppresses standard persistence vectors (`sitecustomize.py`, `.gitconfig`, AutoRun) and Job Objects drain process trees. However, unprivileged sanitizers cannot revert arbitrary Win32 profile or registry mutations without a stronger profile reset mechanism. |
| **Decision D** | **Process Boundary Containment** | **`QUALIFIED`** | Win32 Job Object with `kill_on_close=True` and double drainage confirmed to terminate deep grandchild process trees. Extended limits confirmed to disallow `JOB_OBJECT_LIMIT_BREAKAWAY_OK` and silent breakaway. |
| **Decision E** | **Shared Resource Isolation** | **`QUALIFIED_WITHIN_DOCUMENTED_SCOPE`** | All in-scope shared host resources (ProgramData, Temp, Caches, PATH, Git repos) have verified mitigations. Out-of-scope hardware risks (kernel zero-days, CPU side-channels) are explicitly documented as non-claims. |
| **Decision F** | **Credential Separation** | **`QUALIFIED`** | DPAPI master passwords are cryptographically bound to the orchestrator user token; worker tokens receive `NTE_BAD_KEY_STATE`. Memory wiping zeroes mutable buffers in place; CPython string immutability limits are documented and bypassed via direct wchar ctypes conversion. |
| **Decision G** | **Lifecycle & Crash Recovery** | **`QUALIFIED`** | The 6-state finite-state machine is verified with atomic write-and-replace journal updates (`identity_journal.json`), kernel byte-range workspace locks, and fail-closed crash reconciliation on startup. |
| **Decision H** | **Production Provisioning Readiness**| **`UNPROVISIONED_PENDING_OPERATOR_AUTHORIZATION`** | Option A remains active; Option B unprovisioned. Host safety invariants intact (`aeo-worker` absent, `seclogon` stopped/manual). Provisioning authorization is held pending operator review of the required profile reset mechanism. |

---

## 3. Seven Architectural Dimensions: Evidence Summary

1. **What was experimentally proven:**
   - Authentic process token SIDs retrieved via `whoami /user` and Win32 APIs (`TEST-0616-B01`).
   - Win32 Job Object process tree termination and breakaway denial (`TEST-0616-I01`, `I02`).
   - Python user-site poisoning suppressed via `-s -E` and `PYTHONNOUSERSITE` (`TEST-0616-G01`).
   - Git global config poisoning suppressed via `GIT_CONFIG_GLOBAL=nul` (`TEST-0616-G02`).
   - Task worktree cache deletion (`.tmp`, `.cache`, `.cargo`) verified (`TEST-0616-H01`).
   - Fail-closed quarantine on residual state proven in 6-state lifecycle manager (`TEST-0616-H02`).
   - DPAPI user-scoped encryption binding and in-place memory wiping verified (`TEST-0616-J01`, `J02`).
   - Elimination of all 9 pytest cleanup warnings via owner DACL restoration and hardened teardown (`TEST-0616-A01`, `A02`).
2. **What was source-inspected:**
   - Production launch paths in `src/runtime/worker_launcher.py` and `src/runtime/local_action_runtime.py`.
   - Process workspace locking in `src/worktree/lock.py`.
   - Worktree lifecycle in `src/worktree/manager.py`.
   - DPAPI secret encryption in `src/policies/credentials.py`.
3. **What was simulated:**
   - Multi-worker identity pool reservation and state transitions in `IdentityPoolManager` unit tests.
4. **What requires elevated validation:**
   - Live `CreateProcessWithLogonW` across multiple pre-provisioned Windows worker accounts.
   - Validating that `seclogon` successfully spawns distinct logon sessions under non-elevated orchestrator execution on this specific Windows 11 Home build.
5. **What remains unknown:**
   - Long-term disk fragmentation or profile bloat if worker profiles are repeatedly rewritten.
   - Performance overhead of automated profile template hive swapping on Windows 11 Home.
6. **Which security properties are not guaranteed:**
   - Protection against local Windows kernel zero-day privilege escalation exploits.
   - Side-channel timing attacks across shared hardware CPU cores.
   - Protection of persistent worker user profile files against arbitrary native Win32 writes without an elevated profile reset mechanism.
7. **What must happen before production provisioning:**
   - Human operator review and authorization of the elevated provisioning script.
   - Implementation of an automated profile reset mechanism (e.g., elevated scheduled task or template hive restore) for quarantined workers.
   - Live qualification of `CreateProcessWithLogonW` on the provisioned host.

---

## 4. Final Strategic Roadmap for Operator

```mermaid
flowchart TD
    Current["Current Posture: Option A Active<br/>(In-Session Execution, Hardened Environment, Job Object)"]
    Review["Operator Architecture Review<br/>(Stage 0.6.16 Decisions & Threat Matrix)"]
    Decision{"Operator Decision"}

    Current --> Review
    Review --> Decision

    Decision -->|"Path 1: Retain Option A"| OptionA["Maintain Option A for Unprivileged Workflows<br/>• Strict environment whitelisting<br/>• -s -E Python hardening<br/>• Job Object tree containment<br/>• Zero administrative footprint"]
    Decision -->|"Path 2: Authorize Option B Provisioning"| OptionB["Authorize Elevated Setup (provision_aeo_worker_pool.ps1)<br/>• Pre-provision aeo-worker-01..03<br/>• Implement Stronger Profile Reset<br/>• Live Cross-SID Qualification"]
```
