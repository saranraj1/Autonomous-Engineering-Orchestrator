# Phase 8E.10-GOV.3 — Candidate Authoring Call-Path Verification & Boundary Audit

**Audit Protocol**: `Phase-8.2-Hardened`  
**Preregistered Protocol Version**: `1.2.0-PREREGISTERED-LOCKED`  
**Historical Governance Status**: `AUTHORIZATION_INVALIDATED`  
**Current Gate Status**: `GATE_SECURITY_REVIEW_IMPLEMENTED_PENDING_INDEPENDENT_REVIEW`  
**Batch 8 Candidate Authoring**: `STRICTLY BLOCKED`  
**Auditor Role**: Independent Principal Application-Security Engineer, Python Runtime-Security Specialist, Filesystem-Security Researcher, and Experimental-Governance Auditor  
**Date**: 2026-10-11  

---

## 1. Scope & Execution Tracing Methodology

This report provides a complete, source-verified inventory of all execution routes capable of creating, modifying, or committing candidate packages in the repository.

Static source inspection was conducted across all files in `scratch/phase8e_authoring/` to map:
1. Entrypoints (CLI `__main__`, module import, function invocation).
2. Internal call hierarchies.
3. Physical write operations (`open(..., 'w')`, `json.dump()`, `os.replace()`, `shutil.copy()`).
4. Whether authorization enforcement is mandatory, advisory, or completely absent.

---

## 2. Complete Inventory of Candidate Authoring Routes

### 2.1 Table of Authoring Scripts & Entrypoints

| File Path | Direct Entrypoint | Writing Function | Target Output Path | Gate Enforcement Status |
|---|---|---|---|---|
| `scratch/phase8e_authoring/build_candidates.py` | `if __name__ == '__main__': write_candidate_packages_to_disk()` | `write_candidate_packages_to_disk()` | `scratch/phase8e_authoring/candidates/<task_id>/` | **NONE (UN-GATED DIRECT WRITE)** |
| `scratch/phase8e_authoring/build_batch2_candidates.py` | `if __name__ == '__main__': write_batch2_candidates_to_disk()` | `write_batch2_candidates_to_disk()` | `scratch/phase8e_authoring/candidates/<task_id>/` | **NONE (UN-GATED DIRECT WRITE)** |
| `scratch/phase8e_authoring/build_batch3_candidates.py` | `if __name__ == '__main__': main()` | `save_candidate_to_disk()` | `scratch/phase8e_authoring/candidates/<task_id>/` | **NONE (UN-GATED DIRECT WRITE)** |
| `scratch/phase8e_authoring/build_batch4_candidates.py` | `if __name__ == '__main__': main()` | `save_candidate_to_disk()` | `scratch/phase8e_authoring/candidates/<task_id>/` | **NONE (UN-GATED DIRECT WRITE)** |
| `scratch/phase8e_authoring/build_batch5_candidates.py` | `if __name__ == '__main__': main()` | `save_candidate_to_disk()` | `scratch/phase8e_authoring/candidates/<task_id>/` | **NONE (UN-GATED DIRECT WRITE)** |
| `scratch/phase8e_authoring/build_batch6_candidates.py` | `if __name__ == '__main__': main()` | `save_candidate_to_disk()` | `scratch/phase8e_authoring/candidates/<task_id>/` | **NONE (UN-GATED DIRECT WRITE)** |
| `scratch/phase8e_authoring/build_batch7_candidates.py` | `if __name__ == '__main__': main()` | `save_candidate_to_disk()` | `scratch/phase8e_authoring/candidates/<task_id>/` | **NONE (UN-GATED DIRECT WRITE)** |
| `scratch/phase8e_authoring/authorization_gate.py` | `StagedAuthoringLauncher.execute_authoring()` | `os.replace(staged, dst)` | `destination_candidates_dir/<task_id>/` | **ENFORCED (FAIL-CLOSED GATE)** |

---

## 3. Visual Call-Path Map

```mermaid
flowchart TD
    subgraph Route A: Un-Gated Historical Builders (VULN GOV3-F01)
        A1["Shell / Subprocess / Operator"] --> A2["python build_batch7_candidates.py"]
        A2 --> A3["main()"]
        A3 --> A4["get_all_batch7_candidates()"]
        A4 --> A5["save_candidate_to_disk()"]
        A5 --> A6["Direct Writes: task_spec.json, difficulty_record.json, workspace/"]
        A6 --> UnprotectedStore["scratch/phase8e_authoring/candidates/"]
    end

    subgraph Route B: Hardened Staged Launcher
        B1["Governed Pipeline Workflow"] --> B2["StagedAuthoringLauncher.execute_authoring()"]
        B2 --> B3["Phase 1: Pre-Execution Boundary Check\n- decision_state == 'AUTHORIZED'\n- plan_hash matches\n- not revoked\n- dest not symlink"]
        B3 -- Pass --> B4["Phase 2: Hermetic Staging Execution\n- Isolated tempfile directory\n- Zero access to real store"]
        B4 --> B5["Phase 3: Pre-Commit Revalidation\n- recheck revocation\n- recheck plan hash\n- candidate ID whitelist check"]
        B5 -- Pass --> B6["Phase 4: Atomic Directory Commit\n- os.replace per candidate directory"]
        B6 --> ProtectedStore["Authorized Candidate Store"]
        B3 -- Fail --> B7["Abort with UnauthorizedAuthoringAttemptError"]
        B5 -- Fail --> B8["Wipe Staging Directory & Abort"]
    end
```

---

## 4. Verification Findings & Boundary Analysis

### 4.1 The Standalone Builder Bypass (GOV3-F01)
- **Static Verification**:
  In `build_batch7_candidates.py` lines 2836-2838:
  ```python
  if __name__ == "__main__":
      main()
  ```
  Neither `AuthorizationGate` nor `StagedAuthoringLauncher` is imported in `build_batch7_candidates.py`.
- **Runtime Implication**:
  Any developer, automation script, or subagent can run `python build_batch7_candidates.py` directly. Because the file system permissions allow writing to `scratch/phase8e_authoring/candidates`, the candidate files will be written immediately without any gate check.
- **Evaluation of Previous Claims**:
  Phase 8E.10-GOV.1 and GOV.2 described the authorization gate as "non-bypassable". This claim was inaccurate. The gate is non-bypassable **only for code that passes through `StagedAuthoringLauncher`**. It does not protect against direct execution of existing scripts.

### 4.2 In-Process Wrapper Limitations
In Python, an in-process guard (`AuthoringBoundaryGuard`) only intercepts functions that explicitly wrap themselves with the guard. It cannot prevent:
1. Standalone scripts that do not import the guard.
2. Direct filesystem calls (`open()`, `shutil.copy()`).
3. Subprocess calls executing separate Python scripts.
4. Callers that monkey-patch the guard or pass mock tokens.

---

## 5. Architectural Recommendations for True Boundary Isolation

To achieve genuine non-bypassability in production, the authorization boundary must move **outside the shared execution environment**:

1. **Separation of Privileges (OS Level)**:
   The candidate repository (`candidates/`) must be owned by a dedicated service account (`svc_candidate_committer`). The authoring script / developer user must have **read-only** permissions on `candidates/`.
2. **Dedicated Launcher Daemon / Worker**:
   Only `StagedAuthoringLauncher` running under the privileged service account should possess write permissions to `candidates/`.
3. **Removal of Standalone Entrypoints**:
   All standalone `if __name__ == '__main__': main()` blocks in `build_*.py` that write to disk should be removed or modified to accept only staging output directories provided by `StagedAuthoringLauncher`.
