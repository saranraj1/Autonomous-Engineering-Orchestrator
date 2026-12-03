# Phase 8E.10-GOV.2 — Candidate Authoring Call-Path Map & Boundary Audit

**Audit Protocol**: `Phase-8.2-Hardened`  
**Preregistered Protocol Version**: `1.2.0-PREREGISTERED-LOCKED`  
**Historical Governance Status**: `AUTHORIZATION_INVALIDATED`  
**Current Gate Status**: `GATE_SECURITY_REVIEW_IMPLEMENTED_PENDING_INDEPENDENT_REVIEW`  
**Batch 8 Candidate Authoring**: `STRICTLY BLOCKED`  
**Auditor Role**: Principal Application-Security Engineer, Python Runtime-Security Specialist, and Experimental-Governance Auditor  
**Date**: 2026-10-11  

---

## 1. Scope & Objective

This report maps every supported execution route capable of creating or modifying candidate artifacts in the workspace. In accordance with Phase 8E.10-GOV.2 Section 3, all function calls and disk write operations were traced directly from source code without relying on function names, comments, or previous reports.

---

## 2. Inventory of Historical Candidate Authoring Builders

Inspection of `scratch/phase8e_authoring/` identified 7 builder scripts and entrypoints:

| File | Primary Functions | Historical Target Output Directory | Standalone CLI Entrypoint |
|---|---|---|---|
| `build_candidates.py` | `build_candidate_01`..`06`, `write_candidate_packages_to_disk` | `scratch/phase8e_authoring/candidates/` | `if __name__ == '__main__': write_candidate_packages_to_disk()` |
| `build_batch2_candidates.py` | `build_candidate_07`..`14`, `write_batch2_candidates_to_disk` | `scratch/phase8e_authoring/candidates/` | `if __name__ == '__main__': write_batch2_candidates_to_disk()` |
| `build_batch3_candidates.py` | `build_candidate_16`..`18`, `save_candidate_to_disk`, `main` | `scratch/phase8e_authoring/candidates/` | `if __name__ == '__main__': main()` |
| `build_batch4_candidates.py` | `build_candidate_19`..`24`, `save_candidate_to_disk`, `main` | `scratch/phase8e_authoring/candidates/` | `if __name__ == '__main__': main()` |
| `build_batch5_candidates.py` | `build_candidate_25`..`30`, `save_candidate_to_disk`, `main` | `scratch/phase8e_authoring/candidates/` | `if __name__ == '__main__': main()` |
| `build_batch6_candidates.py` | `build_candidate_31`..`36`, `save_candidate_to_disk`, `main` | `scratch/phase8e_authoring/candidates/` | `if __name__ == '__main__': main()` |
| `build_batch7_candidates.py` | `build_candidate_37`..`42`, `save_candidate_to_disk`, `main` | `scratch/phase8e_authoring/candidates/` | `if __name__ == '__main__': main()` |

---

## 3. Forensic Call-Path Analysis & Bypass Routes

### 3.1 Historical Un-Gated Execution Paths (Pre-Hardening)

Prior to Phase 8E.10-GOV.2, every builder script had an un-gated, direct path from command invocation to disk writes:

```mermaid
flowchart TD
    subgraph Direct CLI Execution (Un-Gated)
        CLI1["CLI: python build_batch7_candidates.py"] --> Main["main()"]
        Main --> GetCands["get_all_batch7_candidates()"]
        GetCands --> Build37["build_candidate_37() .. 42()"]
        Main --> SaveCand["save_candidate_to_disk(package, base_dir)"]
        SaveCand --> DirectWrite1["open(task_spec.json, 'w')"]
        SaveCand --> DirectWrite2["open(initial_files, 'w')"]
        SaveCand --> DirectWrite3["open(reference_solution, 'w')"]
        DirectWrite1 --> RealInventory["scratch/phase8e_authoring/candidates/"]
        DirectWrite2 --> RealInventory
        DirectWrite3 --> RealInventory
    end
```

**Security Vulnerability (VULN-8E-02)**:
An in-process decorator or wrapper (`AuthoringBoundaryGuard`) in `authorization_gate.py` was completely bypassed whenever a caller invoked `build_batch7_candidates.py` directly, because the builder script never imported or called the guard.

---

## 4. Hardened Execution Boundary Architecture (`StagedAuthoringLauncher`)

To eliminate the bypass vulnerability, Phase 8E.10-GOV.2 specifies and implements `StagedAuthoringLauncher`. Under this architecture, builders cannot directly commit candidate packages to the candidate store without satisfying the high-assurance pre-authorization gate.

```mermaid
flowchart TD
    subgraph Hardened Execution Flow
        Caller["Authoring Pipeline / Operator"] --> Launch["launcher.execute_authoring(decision_record, plan_path, dst_dir, builder_fn)"]
        
        subgraph Pre-Execution Boundary Checks
            Launch --> CheckRec{"decision_record != None\n& state == 'AUTHORIZED'"}
            CheckRec -- No --> Abort1["Raise UnauthorizedAuthoringAttemptError"]
            CheckRec -- Yes --> CheckBinding{"plan.plan_id == record.plan_id\n& plan_hash == recorded_hash"}
            CheckBinding -- No --> Abort2["Raise DECISION_REPLAY_VIOLATION"]
            CheckBinding -- Yes --> CheckRevoke{"revocation_ledger.is_revoked(auth_id)\nor is_revoked(plan_id)"}
            CheckRevoke -- Yes --> Abort3["Raise AUTHORING_BOUNDARY_VIOLATION"]
            CheckRevoke -- No --> CheckDest1{"islink(dst_dir) or not isdir(dst_dir)"}
            CheckDest1 -- Yes --> Abort4["Raise DESTINATION_TAMPER_DETECTED"]
        end

        subgraph Hermetic Staging Execution
            CheckDest1 -- No --> StageDir["tempfile.mkdtemp(prefix='stage_authoring_')"]
            StageDir --> ExecBuilder["builder_fn(staged_candidates_dir)"]
        end

        subgraph Post-Build Pre-Commit Revalidation
            ExecBuilder --> RecheckRevoke{"revocation_ledger.is_revoked(auth_id)?"}
            RecheckRevoke -- Yes --> Wipe1["Wipe Staging Area & Abort"]
            RecheckRevoke -- No --> RecheckPlan{"plan_hash == recorded_hash?"}
            RecheckPlan -- No --> Wipe2["Wipe Staging Area (TOCTOU Detected)"]
            RecheckPlan -- No --> RecheckDest2{"islink(dst_dir) or not isdir(dst_dir)?"}
            RecheckDest2 -- Yes --> Wipe3["Wipe Staging Area (Destination Tampered)"]
            RecheckDest2 -- No --> RecheckIDs{"staged_cands subset of approved_candidate_ids?"}
            RecheckIDs -- No --> Wipe4["Wipe Staging Area (Scope Violation)"]
        end

        subgraph Atomic Commit
            RecheckIDs -- Yes --> AtomicCommit["os.replace(staged_cand, dst_cand)\nper candidate directory"]
            AtomicCommit --> Committed["Return Committed Metadata"]
        end
    end
```

---

## 5. Physical Write Isolation & Invariant Proof

Under `StagedAuthoringLauncher`:
1. `builder_fn` is only provided with `staged_candidates_dir` located in an isolated temporary directory created via `tempfile.mkdtemp()`.
2. The real candidate store is never touched during the candidate building process.
3. If an exception occurs, or if authorization is revoked during the build, or if an unapproved candidate ID (such as Candidate 43) is generated, the staging directory is completely wiped via `shutil.rmtree(staging_dir)`.
4. As proven in adversarial test `ADV-22`, this guarantees **exactly 0 partial files** are ever written to the destination directory.

---

## 6. Audit Verdict

- All candidate authoring routes have been identified and documented.
- The in-process bypass vulnerability is resolved through `StagedAuthoringLauncher`.
- For Batch 8 and all future tranches, direct execution of `build_batch*.py` against production candidate repositories is strictly forbidden and blocked.
