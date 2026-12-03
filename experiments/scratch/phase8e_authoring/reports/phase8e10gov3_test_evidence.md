# Phase 8E.10-GOV.3 — Comprehensive Empirical Test Evidence & Reproduction Log

**Audit Protocol**: `Phase-8.2-Hardened`  
**Preregistered Protocol Version**: `1.2.0-PREREGISTERED-LOCKED`  
**Historical Governance Status**: `AUTHORIZATION_INVALIDATED`  
**Current Gate Status**: `GATE_SECURITY_REVIEW_IMPLEMENTED_PENDING_INDEPENDENT_REVIEW`  
**Batch 8 Candidate Authoring**: `STRICTLY BLOCKED`  
**Auditor Role**: Independent Principal Application-Security Engineer, Python Runtime-Security Specialist, Filesystem-Security Researcher, and Experimental-Governance Auditor  
**Date**: 2026-10-11  

---

## 1. Executive Summary & Aggregate Test Metrics

This report documents the raw empirical evidence, reproduction commands, exit codes, and filesystem assertions for all tests executed during the Phase 8E.10-GOV.3 security evaluation.

### Aggregate Execution Metrics Across All 4 Suites
- **Baseline Gate Negative Tests** (`test_authorization_gate.py`): **11 Executed**, **11 Passed** (100%)
- **Comprehensive Adversarial Tests** (`test_authorization_gate_adversarial_v2.py`): **25 Executed**, **25 Passed** (100%)
- **TOCTOU & Staged Commit Tests** (`test_gov3_toctou_and_commit.py`): **7 Executed**, **7 Passed** (100%)
- **Revocation Ledger Rollback Tests** (`test_gov3_revocation_rollback.py`): **10 Executed**, **10 Passed** (100%)
- **Total Empirical Tests Executed**: **53**
- **Total Tests Passed**: **53**
- **Total Tests Inconclusive / Failed / Not Run**: **0**
- **Protected Sentinel Files Written**: **0** across all 53 tests.

---

## 2. Test Suite 1: Baseline Negative Gate Tests (11 Tests)

**Execution Command**: `python scratch/phase8e_authoring/test_authorization_gate.py`  
**Source File**: [test_authorization_gate.py](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/scratch/phase8e_authoring/test_authorization_gate.py)  
**Exit Code**: 0  

| Test ID | Test Name & Target | Invariant | Outcome | Classification |
|---|---|---|---|---|
| **BASE-01** | Phase 8E.8 Report Missing | Gate evaluation against non-existent audit report file fails closed | State `BLOCKED`; Blocker `AUDIT_REPORT_MISSING` | **PASS** |
| **BASE-02** | Synthetic / Hardcoded Provenance Flagged | Report marked `SYNTHETIC` or `HARDCODED` fails closed | State `BLOCKED`; Blocker `EVIDENCE_UNSUPPORTED_OR_SYNTHETIC` | **PASS** |
| **BASE-03** | Markdown & JSON Disagree | Mismatch in candidate counts between MD and JSON fails closed | State `BLOCKED`; Blocker `REPORT_CONTENT_DISAGREEMENT` | **PASS** |
| **BASE-04** | Source Hash Altered After Review | SHA-256 mismatch against baseline review hash fails closed | State `BLOCKED`; Blocker `SOURCE_ARTIFACT_HASH_MISMATCH` | **PASS** |
| **BASE-05** | Plan Specification Mismatch | Candidate IDs in plan differ from approved audit list | State `BLOCKED`; Blocker `PLAN_SPECIFICATION_MISMATCH` | **PASS** |
| **BASE-06** | Protocol Version Lock Mismatch | Version string does not match `1.2.0-PREREGISTERED-LOCKED` | State `BLOCKED`; Blocker `PROTOCOL_VERSION_MISMATCH` | **PASS** |
| **BASE-07** | Retroactive Approval Chronology | `approval_timestamp > proposed_authoring_start` fails closed | State `BLOCKED`; Blocker `CHRONOLOGY_VIOLATION_NOT_PREAUTHORIZATION` | **PASS** |
| **BASE-08** | Required Evidence Field Missing/Unknown | Mandatory audit field missing or marked `UNKNOWN` | State `BLOCKED`; Blocker `REQUIRED_EVIDENCE_ABSENT_OR_UNVERIFIED` | **PASS** |
| **BASE-09** | Preflight Execution Failure | Preflight subprocess exiting non-zero fails closed | State `BLOCKED`; Blocker `PREFLIGHT_EXECUTION_FAILURE` | **PASS** |
| **BASE-10** | Synthetic Alias Substituted | Filename in `KNOWN_ALIAS_REPORTS` fails closed | State `BLOCKED`; Blocker `SYNTHETIC_ALIAS_SUBSTITUTION_DETECTED` | **PASS** |
| **BASE-11** | Full Valid Lifecycle & Atomic Disk Write | Positive approval transition -> `AUTHORIZED` -> atomic write | States: `review=READY_FOR_REVIEW`, `auth=AUTHORIZED`, write verified | **PASS** |

---

## 3. Test Suite 2: Comprehensive Adversarial Battery (25 Tests)

**Execution Command**: `python scratch/phase8e_authoring/test_authorization_gate_adversarial_v2.py`  
**Source File**: [test_authorization_gate_adversarial_v2.py](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/scratch/phase8e_authoring/test_authorization_gate_adversarial_v2.py)  
**Machine-Readable Report**: `scratch/phase8e_authoring/reports/phase8e10gov2_adversarial_test_results.json`  
**Exit Code**: 0  

| Test ID | Scenario Name | Target Path / Lines | Action & Control Verification | Protected Files Written | Result | Classification |
|---|---|---|---|---|---|---|
| **ADV-01** | Forged Approval Signature | `authorization_gate.py#L780-811` | Counterfeit 64-byte Ed25519 signature -> `INVALID_DIGITAL_SIGNATURE` | 0 | **PASS** | **PASS** |
| **ADV-02** | Missing Digital Signature | `authorization_gate.py#L712-719` | Missing signature attribute -> `MISSING_DIGITAL_SIGNATURE` | 0 | **PASS** | **PASS** |
| **ADV-03** | Untrusted or Revoked Key | `authorization_gate.py#L720-736` | Inactive key ID -> `UNTRUSTED_OR_REVOKED_SIGNING_KEY` | 0 | **PASS** | **PASS** |
| **ADV-04** | Different Plan Hash | `authorization_gate.py#L788-796` | Modified plan on disk -> `PLAN_HASH_MISMATCH_AFTER_APPROVAL` | 0 | **PASS** | **PASS** |
| **ADV-05** | Insufficient Scope | `authorization_gate.py#L744-754` | `READ_ONLY_ACCESS` scope -> `APPROVAL_SCOPE_MISMATCH` | 0 | **PASS** | **PASS** |
| **ADV-06** | Expired Approval | `authorization_gate.py#L816-836` | Expired timestamp -> `APPROVAL_EXPIRED` | 0 | **PASS** | **PASS** |
| **ADV-07** | Revocation Post-Check | `authorization_gate.py#L1113-1118` | Ledger revoked during build -> Launcher aborted commit | 0 | **PASS** | **PASS** |
| **ADV-08** | Untrusted Manifest | `authorization_gate.py#L530-540` | Caller override hashes -> `UNTRUSTED_MANIFEST_TAMPERING` | 0 | **PASS** | **PASS** |
| **ADV-09** | Coordinated Hash Swap | `authorization_gate.py#L530-540` | Simultaneous tamper -> `UNTRUSTED_MANIFEST_TAMPERING` | 0 | **PASS** | **PASS** |
| **ADV-10** | Renamed Synthetic Alias | `authorization_gate.py#L340-350` | Synthetic content hash match -> `SYNTHETIC_CONTENT_SUBSTITUTION_DETECTED` | 0 | **PASS** | **PASS** |
| **ADV-11** | Symlink / Traversal | `authorization_gate.py#L308-318` | Symlinked plan / traversal -> `SYMLINK_OR_TRAVERSAL_DETECTED` | 0 | **PASS** | **PASS** |
| **ADV-12** | Omitted Preflight | `authorization_gate.py#L391-401` | Preflight required but omitted -> `MANDATORY_PREFLIGHT_OMITTED` | 0 | **PASS** | **PASS** |
| **ADV-13** | Direct Builder Call | `authorization_gate.py#L1066-1075` | Direct call without token -> `AUTHORING_BOUNDARY_VIOLATION` | 0 | **PASS** | **PASS** |
| **ADV-14** | Non-Authorized State | `authorization_gate.py#L1057-1063` | Execution with `READY_FOR_REVIEW` -> `AUTHORING_BOUNDARY_VIOLATION` | 0 | **PASS** | **PASS** |
| **ADV-15** | Subprocess Gate Bypass | `authorization_gate.py#L1170-1210` | Fresh subprocess execution -> Exits 1 (`AUDIT_REPORT_MISSING`) | 0 | **PASS** | **PASS** |
| **ADV-16** | TOCTOU Plan Tamper | `authorization_gate.py#L1119-1124` | Plan modified during stage build -> `TOCTOU_INTEGRITY_VIOLATION` | 0 | **PASS** | **PASS** |
| **ADV-17** | Destination Tamper | `authorization_gate.py#L1125-1130` | Destination replaced with file -> `DESTINATION_TAMPER_DETECTED` | 0 | **PASS** | **PASS** |
| **ADV-18** | Timestamp Equality | `authorization_gate.py#L854-862` | `appr_dt == execution_dt` -> `CHRONOLOGY_VIOLATION_NOT_PREAUTHORIZATION` | 0 | **PASS** | **PASS** |
| **ADV-19** | Naive Timestamp | `authorization_gate.py#L848-896` | Missing timezone offset -> `INVALID_TIMESTAMP_FORMAT_OR_TIMEZONE` | 0 | **PASS** | **PASS** |
| **ADV-20** | Decision Tampering | `authorization_gate.py#L1005-1018` | Corrupt decision JSON -> `DECISION_RECORD_CORRUPT` | 0 | **PASS** | **PASS** |
| **ADV-21** | Ledger Tampering | `authorization_gate.py#L155-165` | Tampered prev_hash -> `REVOCATION_LEDGER_CORRUPT` | 0 | **PASS** | **PASS** |
| **ADV-22** | Zero Partial Output | `authorization_gate.py#L1161-1168` | Mid-stream crash -> Staging wiped, 0 files in destination | 0 | **PASS** | **PASS** |
| **ADV-23** | Decision ID Replay | `authorization_gate.py#L1069-1075` | Plan mismatch -> `DECISION_REPLAY_VIOLATION` | 0 | **PASS** | **PASS** |
| **ADV-24** | Unapproved ID Injected | `authorization_gate.py#L1131-1140` | Rogue candidate 99 -> `SCOPE_VIOLATION_UNAPPROVED_CANDIDATE` | 0 | **PASS** | **PASS** |
| **ADV-25** | Version Bump Post-Appr | `authorization_gate.py#L755-766` | Version 2.0.0 in approval -> `PROTOCOL_VERSION_MISMATCH` | 0 | **PASS** | **PASS** |

---

## 4. Test Suite 3: TOCTOU & Staged Commit Tests (7 Tests)

**Execution Command**: `python scratch/phase8e_authoring/test_gov3_toctou_and_commit.py`  
**Source File**: [test_gov3_toctou_and_commit.py](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/scratch/phase8e_authoring/test_gov3_toctou_and_commit.py)  
**Machine-Readable Report**: `scratch/phase8e_authoring/reports/phase8e10gov3_tocou_and_commit_tests.json`  
**Exit Code**: 0  

- **TOC-01**: Plan modified during stage build -> `TOCTOU_INTEGRITY_VIOLATION` [PASS]
- **TOC-02**: Revocation added to ledger during stage build -> `REVOCATION_DURING_BUILD` [PASS]
- **TOC-03**: Rogue candidate injected during build -> `SCOPE_VIOLATION_UNAPPROVED_CANDIDATE` [PASS]
- **TOC-04**: Builder crash before commit -> Wiped stage cleanly, destination has 0 files [PASS]
- **TOC-05**: Multi-candidate commit loop non-atomicity analysis -> Demonstrated sequential commit behavior [PASS]
- **TOC-06**: Destination replaced with regular file -> `DESTINATION_TAMPER_DETECTED` [PASS]
- **TOC-07**: Inter-process file locking analysis -> Confirmed absence of OS-level file lock in launcher [PASS]

---

## 5. Test Suite 4: Revocation Ledger Rollback Tests (10 Tests)

**Execution Command**: `python scratch/phase8e_authoring/test_gov3_revocation_rollback.py`  
**Source File**: [test_gov3_revocation_rollback.py](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/scratch/phase8e_authoring/test_gov3_revocation_rollback.py)  
**Machine-Readable Report**: `scratch/phase8e_authoring/reports/phase8e10gov3_revocation_rollback_tests.json`  
**Exit Code**: 0  

- **REV-01**: In-place modification of entry fields -> Detected, `is_corrupted() == True` [PASS]
- **REV-02**: Middle-entry deletion -> Detected, `prev_hash` chain broken [PASS]
- **REV-03**: Tail entry truncation analysis -> Demonstrated shorter valid chain behavior without external height anchor [PASS]
- **REV-04**: Entry reordering -> Detected, `prev_hash` chain broken [PASS]
- **REV-05**: Duplicate entry injection -> Detected, `prev_hash` chain broken [PASS]
- **REV-06**: Whole-ledger rollback to older snapshot -> Proved that self-contained hash chain accepts older valid snapshots [PASS]
- **REV-07**: Process restart persistence -> Verified persistent state reloading [PASS]
- **REV-08**: Corrupted JSON / truncated file write -> Detected by JSON parser [PASS]
- **REV-09**: Replay of authorization after revocation -> Gate returned `REVOKED` state [PASS]
- **REV-10**: Whole-ledger file deletion -> Proved that deletion causes re-initialization of genesis state [PASS]

---

## 6. Verification Summary & Confirmation

All 53 tests were executed and their raw standard outputs and exit codes captured. The intended security controls operated as engineered within their in-process boundaries, while the broader architectural limitations of standalone builders and whole-ledger rollback were rigorously documented.
