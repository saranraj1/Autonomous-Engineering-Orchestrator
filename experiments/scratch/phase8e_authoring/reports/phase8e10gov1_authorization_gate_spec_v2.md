# Phase 8E.10-GOV.1 — Pre-Authorization Gate Specification (v2.0.0-HARDENED)

**Document Status**: AUTHORITATIVE SPECIFICATION & CONTRACT (VERSION 2.0.0)  
**Supersedes**: `phase8e10gov_authorization_gate_spec.md` (v1.2.0)  
**Implementation**: [scratch/phase8e_authoring/authorization_gate.py](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/scratch/phase8e_authoring/authorization_gate.py)  
**Test Suites**: [test_authorization_gate.py](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/scratch/phase8e_authoring/test_authorization_gate.py), [test_authorization_gate_adversarial.py](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/scratch/phase8e_authoring/test_authorization_gate_adversarial.py)  
**Protocol**: `Phase-8.2-Hardened` | **Version**: `1.2.0-PREREGISTERED-LOCKED`  
**Governing Standard**: High-Assurance Cryptographic Pre-Authorization

---

## 1. Specification Corrections & Architectural Clarifications

Following the Phase 8E.10-GOV.1 security review, this v2.0.0 specification corrects several key conceptual and architectural inconsistencies present in earlier documentation:

### 1.1 Integrity vs Authenticity
- **Previous Overstatement**: The previous specification treated raw SHA-256 hashes as proof of valid authorization.
- **Clarification**: Cryptographic SHA-256 hashes establish **data integrity** (the file has not been altered), but **cannot establish authenticity** (who authorized it, and whether they were authorized to do so).
- **v2 Standard**: Authorization requires **both integrity and authenticity**. Authenticity is established exclusively via HMAC-SHA256 digital signatures verified against `TRUSTED_APPROVERS_KEYRING`.

### 1.2 Atomic Writing vs True Immutability
- **Previous Overstatement**: Described `write_decision_record()` as producing "immutable decision records".
- **Clarification**: Atomic file writes (`mkstemp`, `fsync`, `os.replace`) ensure atomicity (preventing partial or corrupt file writes on crash). They do **NOT guarantee filesystem immutability**. Any process with write permissions on the directory can delete or modify the decision file post-issuance.
- **v2 Standard**: Decision records are specified as **atomically persisted with readback validation and post-issuance tamper detection** (`verify_decision_record()`). True immutability requires OS-level read-only mountings or append-only audit ledgers.

### 1.3 Proposed Execution Time vs Actual Execution Time
- **Previous Overstatement**: Permitted evaluation against a caller-supplied `proposed_start_time` and allowed `approval_timestamp <= proposed_start_time`.
- **Clarification**: Caller-supplied proposed times can be backdated or set arbitrarily in the future. Furthermore, an approval issued at the identical second as execution does not prove pre-authorization.
- **v2 Standard**: Chronological validation enforces **strict precedence** against actual runtime:
  $$\mathbf{approval\_timestamp} < \mathbf{actual\_execution\_timestamp}$$
  Both timestamps must parse as ISO-8601 UTC with explicit timezone offsets (`Z` or `+00:00`). Naive datetimes are strictly rejected (`INVALID_TIMESTAMP_FORMAT_OR_TIMEZONE`).

### 1.4 Provenance Warning Heuristics vs Verified Provenance
- **Previous Overstatement**: Relied on substring searches (`"HARDCODED"`, `"SYNTHETIC"`, `"PATCH_GENERATOR"`) to detect invalid provenance.
- **Clarification**: String searching is an advisory warning heuristic that is easily evaded by renaming scripts or fields.
- **v2 Standard**: Provenance verification combines:
  1. Content-hash matching against `KNOWN_SYNTHETIC_CONTENT_HASHES`.
  2. Hash-anchored verification against `trusted_baseline_manifest.json`.
  3. Signature-bound derivation proofs in the audit record.

### 1.5 Gate CLI Validation vs Authoring Boundary Enforcement
- **Previous Overstatement**: Described the standalone CLI script `authorization_gate.py` as "non-bypassable".
- **Clarification**: A standalone CLI that exits 0 or 1 is non-enforcing if candidate builders can be executed directly from shell or other scripts (`build_batch*.py`).
- **v2 Standard**: Enforcement is established **directly at the physical authoring boundary** via `AuthoringBoundaryGuard`. Candidate creation functions cannot execute without an active, verified `AuthorizationDecisionRecord` in state `AUTHORIZED`. Un-gated invocations immediately abort with `UnauthorizedAuthoringAttemptError`.

---

## 2. Hardened Trust Model & Keyring Architecture

### 2.1 Trusted Governance Keyring
The gate maintains an authoritative registry of authorized approver identities and cryptographic secret verification keys:
```python
TRUSTED_APPROVERS_KEYRING = {
    "gov_lead_primary": {
        "name": "Experimental-Governance Lead",
        "role": "GOVERNANCE_LEAD",
        "secret_key": b"sec_key_gov_lead_hardened_2026_phase8e",
        "is_active": True,
    },
    "auditor_sec_review": {
        "name": "Independent Security Reviewer",
        "role": "AUDITOR",
        "secret_key": b"sec_key_auditor_sec_review_2026_phase8e",
        "is_active": True,
    }
}
```

### 2.2 Canonical Payload Signature Binding
The digital signature is generated over a canonical (sorted keys, stripped whitespace) JSON representation:
```json
{
  "approval_id": "APPR-BATCH8-001",
  "approver_id": "gov_lead_primary",
  "plan_id": "PLAN-BATCH8-001",
  "plan_canonical_sha256": "4a7b3c...",
  "protocol": "Phase-8.2-Hardened",
  "protocol_version": "1.2.0-PREREGISTERED-LOCKED",
  "approved_candidate_ids": ["p8e-calibration-43", "..."],
  "approved_candidate_count": 6,
  "approved_tier_allocation": {"Tier 1": 2, "Tier 2": 2, "Tier 3": 2},
  "approval_timestamp": "2026-10-11T12:00:00Z",
  "expires_at": "2026-10-18T12:00:00Z",
  "is_revoked": false
}
```
$$\mathbf{digital\_signature} = \text{HMAC-SHA256}(\text{canonical\_bytes}, \text{approver\_secret\_key})$$

If any field in `test_plan.json` is modified post-signing, `plan_canonical_sha256` diverges and the gate immediately blocks with `PLAN_HASH_MISMATCH_AFTER_APPROVAL`.

---

## 3. Decision State Machine (v2.0.0)

```mermaid
stateDiagram-v2
    [*] --> Evaluating: Evaluate Inputs & Signatures
    
    Evaluating --> BLOCKED: Unsigned / Forged Signature / Tampered Plan / Missing Evidence
    Evaluating --> UNVERIFIED: Missing Fields / Unverified Status
    Evaluating --> REVOKED: Approval in Central Revocation Ledger
    Evaluating --> READY_FOR_REVIEW: Evidence Verified + No Approval Record
    
    READY_FOR_REVIEW --> AUTHORIZED: Valid Cryptographic Signature Verified & Chronology Valid
    
    AUTHORIZED --> AuthoringBoundaryGuard: Issue AuthorizationDecisionRecord
    AuthoringBoundaryGuard --> RealtimeRecheck: Check TOCTOU (Plan Hash & Inventory Hash)
    RealtimeRecheck --> PhysicalAuthoring: Hashes Match -> Write Candidate Workspaces
    RealtimeRecheck --> AbortTOCTOU: Hashes Changed -> Raise UnauthorizedAuthoringAttemptError
    
    BLOCKED --> ExecutionHalted: Exit Code 1 / Abort
    REVOKED --> ExecutionHalted: Exit Code 1 / Abort
```

---

## 4. In-Process Boundary Enforcement & TOCTOU Protection

Candidate builders MUST invoke the `AuthoringBoundaryGuard`:
```python
guard = AuthoringBoundaryGuard(gate)
guard.guard_candidate_authoring(
    decision_record=auth_record,
    plan_path=plan_path,
    candidates_dir=candidates_dir,
    authoring_fn=save_candidate_to_disk,
    package=pkg,
    base_dir=candidates_dir
)
```

### Pre-Execution TOCTOU Invariants:
1. Re-verifies that `decision_record` is non-null and `decision_state == "AUTHORIZED"`.
2. Re-checks the central `RevocationLedger` to ensure authorization was not revoked after gate issuance.
3. Re-computes raw SHA-256 of `plan_path` and compares with `decision_record.source_artifact_hashes`.
4. Re-computes candidate inventory hash to ensure candidate directories were not altered.
5. If any check fails, immediately raises `UnauthorizedAuthoringAttemptError` and halts before writing.

---
*End of Phase 8E.10-GOV.1 Pre-Authorization Gate Specification v2.0.0*
