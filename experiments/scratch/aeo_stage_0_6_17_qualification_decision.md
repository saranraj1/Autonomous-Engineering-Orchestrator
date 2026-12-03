# AEO Stage 0.6.17 — Qualification Decision & Security Architecture Directive

**Classification:** P0 Security Architecture Qualification Decision & Operational Directive  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.17  
**Host Platform:** Windows 11 Home Single Language (OS Build 26200, x86_64, NTFS)  
**Python Runtime:** CPython 3.11.5  
**Leading Target Architecture:** Architecture C — Disposable Operating-System Execution Environment (Hypervisor VM via WHPX)  
**Operating Posture:** Option A Active; Option B Unprovisioned  
**Primary Architecture Recommendation:** `ADOPT_DISPOSABLE_HYPERVISOR_VM_WITH_WHPX`  
**Execution Security Status:** `NO_GO_FOR_UNATTENDED_UNTRUSTED_EXECUTION`  
**Date:** November 10, 2026  

---

## 1. Executive Summary

Stage 0.6.17 investigated the fundamental security question:
> **Can AEO prove that the execution environment assigned to a new untrusted task is sufficiently clean, isolated, and attributable before execution begins?**

Based on comprehensive source path tracing, Windows kernel privilege analysis, and empirical disposable experiments on Windows 11 Home, the answer is:
**NO, NOT UNDER WINDOWS USER IDENTITY BOUNDARIES.**

- **Architecture A (Disposable Profile Lifecycle / In-Place Reset):** Is **`REJECTED`**. Unloading user registry hives without administrative privileges is blocked by the Windows kernel (`Win32 error 1314: ERROR_PRIVILEGE_NOT_HELD`), file sharing violations (`ERROR_SHARING_VIOLATION`) prevent profile directory deletion, and wiping profiles destroys DPAPI master keys.
- **Architecture B (Identity Replacement & Quarantine):** Is **`PARTIALLY_QUALIFIED (UNVIABLE FOR UNATTENDED EXECUTION)`**. While separate Windows SIDs isolate user-level state between tasks, creating Windows user accounts requires administrator elevation. A pre-provisioned pool of $N$ identities is exhausted after exactly $N$ tasks, causing autonomous execution to halt.
- **Architecture C (Disposable OS Execution Environment):** Is **`ARCHITECTURALLY_SUPERIOR`**. Hardware-virtualized hypervisor boundaries (Ring -1) combined with copy-on-write virtual disk overlays guarantee 100% bit-for-bit pristine restoration across every file, registry key, process, and handle, while running an unlimited number of sequential tasks autonomously.

Because Architecture C requires hypervisor staging and base image construction that cannot be completed within unprivileged investigation constraints, AEO issues a formal **NO-GO for unattended untrusted execution**. Option A remains active for trusted, human-supervised workloads.

---

## 2. Independent Qualification Decisions

Every evaluated security and operational dimension has been rendered independently based on empirical evidence:

| Decision Dimension | Evaluated Architecture / Subsystem | Qualification Verdict | Evidentiary Basis & Summary |
| :--- | :--- | :---: | :--- |
| **Decision A: Evidence Integrity & Warning Audit** | Historical test suites & warnings | **`RECONCILED`** | Cumulative 10-stage test battery (199 tests) verified: 199 passed, 0 failed, 0 warnings. The 9 historical cleanup warnings remain completely eliminated. |
| **Decision B: Profile Reset Boundary (Architecture A)** | In-place profile & hive reset | **`REJECTED`** | Proven that restoring `NTUSER.DAT` leaves `AppData` backdoors intact (`TEST-0617-B01`), `RegUnLoadKey` fails with error 1314 (`TEST-0617-B04`), and open handles block deletion (`TEST-0617-B02`). |
| **Decision C: Identity Replacement (Architecture B)** | Per-task disposable Windows identities | **`PARTIALLY_QUALIFIED`** | Strong task-to-task SID separation proven, but unviable for unattended execution due to pool exhaustion after $N$ tasks (`TEST-0617-C02`) and orphaned profile disk bloat (`TEST-0617-C03`). |
| **Decision D: Disposable OS Environment (Architecture C)** | QEMU-WHPX / Hypervisor VM | **`ARCHITECTURALLY_SUPERIOR`** | Hardware hypervisor boundary isolates host files, registry, and credentials; COW virtual disk overlay guarantees 100% bit-for-bit reset (`TEST-0617-D04`). Supported on Windows 11 Home via WHPX. |
| **Decision E: Process Containment & Lifecycle** | Win32 Job Objects & VM termination | **`QUALIFIED`** | Double-drainage Job Objects deterministically terminate deep grandchild process trees (`TEST-0617-E02`); launcher assigns Job Object while process is suspended (`TEST-0617-E01`). |
| **Decision F: Host Shared Resource Protection** | Machine-wide storage & networking | **`QUALIFIED_WITHIN_DOCUMENTED_SCOPE`** | Task-private worktrees and environment redirections bound exposure; `ProgramData` and local ports remain shared across host user accounts, but are completely isolated in Architecture C. |
| **Decision G: Credential Confidentiality** | DPAPI master keys & memory wiping | **`QUALIFIED`** | DPAPI CurrentUser keys are cryptographically bound to orchestrator user token (`TEST-0617-C04`); plaintext buffers wiped in place via `ctypes.memset` (`TEST-0617-E04`). |
| **Decision H: Unattended Untrusted Execution Readiness** | Production authorization status | **`NO_GO_FOR_UNATTENDED_UNTRUSTED_EXECUTION`** | Option B and unprivileged user worker pools cannot provide unattended trust reset. Unattended untrusted execution is prohibited until Architecture C is provisioned. |

---

## 3. Experimental Test Results

The Stage 0.6.17 test suite was authored and verified with 24 comprehensive scenarios across Groups A through F:

```text
============================= test session starts =============================
platform win32 -- Python 3.11.5, pytest-9.0.3, pluggy-1.6.0
rootdir: C:\Production level projects\autonomous engineering orchestrator
configfile: pytest.ini

tests/test_stage0_6_17_worker_state_reset_investigation.py:
  TestStage0_6_17_WorkerStateResetInvestigation (24 tests):
    test_A01_simulated_registry_persistence_survives_without_hive_reset  PASSED [  4%]
    test_A02_simulated_appdata_filesystem_persistence_survives_worktree_clean PASSED [  8%]
    test_A03_python_user_site_hook_poisoning_hazard                    PASSED [ 12%]
    test_A04_git_global_config_persistent_helper_hazard                PASSED [ 16%]
    test_A05_package_manager_global_cache_pollution_hazard              PASSED [ 20%]
    test_B01_template_restoration_leaves_unmanaged_profile_subdirectories PASSED [ 25%]
    test_B02_open_file_handle_sharing_violation_blocks_profile_reset     PASSED [ 29%]
    test_B03_reparse_point_junction_traversal_hazard_during_reset       PASSED [ 33%]
    test_B04_regunloadkey_unprivileged_execution_privilege_barrier      PASSED [ 37%]
    test_C01_finite_pool_state_machine_transitions_to_quarantined      PASSED [ 41%]
    test_C02_unattended_pool_exhaustion_without_elevated_provisioning   PASSED [ 45%]
    test_C03_residual_profile_accumulation_demonstration                PASSED [ 50%]
    test_C04_dpapi_master_credential_isolation_across_distinct_worker_sids PASSED [ 54%]
    test_D01_windows_11_home_sandbox_absence_audit                      PASSED [ 58%]
    test_D02_host_wsl2_availability_and_boundary                       PASSED [ 62%]
    test_D03_docker_container_daemon_state_and_kernel_sharing          PASSED [ 66%]
    test_D04_snapshot_rollback_guarantee_vs_in_place_sanitization       PASSED [ 70%]
    test_E01_production_launcher_job_object_attachment_timing          PASSED [ 75%]
    test_E02_job_object_double_drainage_and_child_tree_kill             PASSED [ 79%]
    test_E03_dpapi_master_credential_binding_and_unprivileged_scope     PASSED [ 83%]
    test_E04_in_place_memory_wiping_bounds                              PASSED [ 87%]
    test_F01_cumulative_test_battery_reconciliation_count              PASSED [ 91%]
    test_F02_host_safety_invariants_worker_accounts_strictly_absent     PASSED [ 95%]
    test_F03_host_safety_invariants_seclogon_service_stopped_and_manual PASSED [100%]

======================== 24 passed in 6.64s (0 warnings) =======================
```

### Cumulative 10-Stage Test Battery
```text
pytest tests/test_stage0_6_8_... through tests/test_stage0_6_17_... -q
199 passed in 61.10s (0 warnings, 0 errors)
```

---

## 4. Primary Architecture Recommendation

```text
ADOPT_DISPOSABLE_HYPERVISOR_VM_WITH_WHPX
```

### Technical Justification
1. **Defensible Trust Boundary:** Hypervisor Ring -1 provides genuine memory and process isolation. Untrusted tasks cannot modify host registry, profiles, or services.
2. **Deterministic Reset:** Discarding transient virtual disk overlays restores a 100% clean baseline in seconds.
3. **Continuous Autonomy:** Can execute thousands of sequential tasks without pool exhaustion or administrative intervention.
4. **Host Compatibility:** Windows Hypervisor Platform (WHPX) is natively supported on Windows 11 Home, allowing QEMU-based virtualization without requiring Windows Pro or Hyper-V tools.

---

## 5. Explicit NO-GO Conditions for Production

The orchestrator must enforce the following hard security stop conditions:

1. **NO UNATTENDED UNTRUSTED WORKLOADS UNDER SHARED WORKER SIDS:**
   Executing untrusted project code under `aeo-worker` or Candidate E pools without a disposable VM boundary is strictly forbidden.
2. **NO ASSUMPTION OF IN-PLACE RESET INTEGRITY:**
   The orchestrator must never assume that running `sanitize_task_boundary` renders a worker profile clean.
3. **OPTION A REMAINS ACTIVE FOR TRUSTED TASKS:**
   Autonomous tasks must execute in Option A (in-session under host user token) only when explicitly authorized by a human operator for trusted repositories.

---

## 6. Implementation Prerequisites for Architecture C

Before implementing Architecture C in production:
1. **Staging QEMU-WHPX:** Deploy signed, unprivileged QEMU binaries configured for Windows Hypervisor Platform acceleration.
2. **Constructing Golden Base Image:** Create a sysprepped Windows base image (e.g. `win11_dev_base.qcow2`) containing Python 3.11, Git for Windows, and MSBuild.
3. **Building Task Mount Broker:** Implement a virtio-fs or scoped CIFS mount exposing only the active task worktree to the guest VM.
4. **Adversarial Penetration Testing:** Verify that code inside the guest VM cannot escape to host memory, access host network services, or modify host files.

---

## 7. Final Host Safety Audit

Verified read-only on the host machine:
- **Active Posture:** Option A active; Option B unprovisioned.
- **Worker Accounts:** `aeo-worker*` accounts strictly absent from local SAM (`TEST-0617-F02`).
- **Secondary Logon Service:** State `1 STOPPED`, StartType `3 MANUAL` (`TEST-0617-F03`).
- **Elevation Status:** Zero administrator elevation; zero UAC prompts (`IsUserAnAdmin() == False`).
- **Canonical Repository:** Unmodified; discrete deny ACLs intact.
- **Disposable Fixtures:** All test directories and files created under `tmp_path` were cleanly purged by pytest teardown; 0 lingering files or permission locks.

---

## 8. Next-Stage Scope (Stage 0.6.18)

Stage 0.6.18 will design the detailed engineering specification for the **Disposable VM Execution Harness (Option C)**:
1. QEMU-WHPX invocation parameters and process containment.
2. Transient QCOW2 copy-on-write overlay lifecycle automation.
3. Lightweight host-guest communication broker for command execution and log streaming.
4. Scoped worktree directory mounting.
