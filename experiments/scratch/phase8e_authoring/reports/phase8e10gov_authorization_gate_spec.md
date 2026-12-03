# Phase 8E.10-GOV — Pre-Authorization Gate Specification

**Document Status**: AUTHORITATIVE SPECIFICATION & CONTRACT  
**Module**: `scratch/phase8e_authoring/authorization_gate.py`  
**Test Suite**: `scratch/phase8e_authoring/test_authorization_gate.py`  
**Protocol**: `Phase-8.2-Hardened` | **Version**: `1.2.0-PREREGISTERED-LOCKED`  
**Gate Engine**: `AuthorizationGate` v1.2.0-FAILCLOSED  
**Governing Standard**: Strict Fail-Closed Execution Policy

---

## 1. Specification Overview & Governance Purpose

The **Phase 8E Fail-Closed Authorization Gate** is an independent, non-bypassable pre-execution validator designed to eliminate the provenance defects exposed during Phase 8E.10.

### Core Architectural Mandates:
1. **Fail-Closed by Design**: Under any error, anomaly, hash mismatch, missing artifact, unverified status, or missing approval event, the gate halts execution and produces `BLOCKED` or `UNVERIFIED`. It never fails open.
2. **Separation of Plan vs Decision**: The authoring plan (`plan_id`) identifies *what is proposed to be built*. The authorization decision record (`authorization_id`) is an independent, signed, immutable event that determines *whether that plan is permitted to execute*.
3. **Anti-Synthesis Enforcement**: The gate never synthesizes missing authorizations, defaults, or pass strings. A missing audit report or failed preflight can never be converted into a pass through report generation.
4. **Evidence-Backed Decisioning**: The gate inspects the provenance classification, evidence derivation sources, and candidate disk inventory. It rejects any decision string that originated from hardcoded literals or synthetic scripts.
5. **Strict Chronological Monotonicity**: Approval timestamps must strictly precede candidate authoring timestamps (`approval_timestamp <= proposed_authoring_start`). Retroactive authorizations are mathematically impossible under this contract.
6. **Atomic Persistence & Verification**: Decision records are written to disk using atomic filesystem operations (temp file write, fsync, atomic rename) and validated immediately by cryptographic SHA-256 readback.

---

## 2. Decision State Machine

The authorization gate strictly enforces five mutually exclusive decision states:

```mermaid
stateDiagram-v2
    [*] --> Evaluating: Evaluate Inputs & Evidence
    
    Evaluating --> BLOCKED: Any Rule Violation / Hash Mismatch / Missing File
    Evaluating --> UNVERIFIED: Missing Evidence / Flagged Unknown / Insufficient Data
    Evaluating --> REVOKED: Approval Record Marked Revoked
    Evaluating --> READY_FOR_REVIEW: All Checks Pass + No Approval Event
    
    READY_FOR_REVIEW --> AUTHORIZED: Valid Approval Event Signed & Timestamp Validated
    READY_FOR_REVIEW --> BLOCKED: Evidence Tampered Prior to Execution
    
    AUTHORIZED --> ExecutingAuthoring: Preflight Exit Code 0 (Proceed to Build)
    BLOCKED --> ExecutionHalted: Exit Code 1 (Candidate Build Prohibited)
    REVOKED --> ExecutionHalted: Exit Code 1 (Candidate Build Prohibited)
    UNVERIFIED --> ExecutionHalted: Exit Code 1 (Candidate Build Prohibited)
```

### State Definitions:
1. `READY_FOR_REVIEW`:
   - All evidentiary artifacts exist, cryptographic hashes match, Markdown and JSON reports agree, and candidate inventory is validated.
   - However, no independent governance approval event has been signed or supplied.
   - Authoring execution remains **BLOCKED**; candidates cannot be authored.
2. `AUTHORIZED`:
   - All evidentiary checks have passed.
   - A valid, unrevoked approval event signed by an independent governance lead is present.
   - The approval timestamp strictly precedes the proposed execution time.
   - Authoring is permitted for the exact approved candidate specifications only.
3. `BLOCKED`:
   - One or more mandatory checks failed (missing report, hash mismatch, alias substitution, specification divergence, protocol version mismatch, or preflight exit code $\neq 0$).
   - Authoring is strictly prohibited. The gate exits with code 1.
4. `UNVERIFIED`:
   - Evidence is incomplete, ambiguous, or contains fields designated `UNKNOWN` or `UNVERIFIED`.
   - Authoring is strictly prohibited.
5. `REVOKED`:
   - A previously valid approval event was formally revoked by an authorized governance authority.
   - Authoring is strictly prohibited.

---

## 3. Required Gate Inputs & Verification Rules

| Input Parameter | Validation Requirement | Failure Code if Invalid |
| :--- | :--- | :--- |
| `plan_path` | Must exist on disk, parse as valid JSON, specify `plan_id`, `candidate_count`, `tier_allocation`, and full candidate specifications. | `PLAN_JSON_CORRUPT`, `AUDIT_REPORT_MISSING` |
| `audit_json_path` | Must exist on disk, must NOT be a known alias report. Must contain all required audit fields. | `AUDIT_REPORT_MISSING`, `SYNTHETIC_ALIAS_SUBSTITUTION_DETECTED` |
| `audit_md_path` | Must exist on disk, must agree numerically and decision-wise with `audit_json_path`. | `AUDIT_REPORT_MISSING`, `REPORT_CONTENT_DISAGREEMENT` |
| `candidates_dir` | Must point to valid filesystem inventory. Evaluated for candidate count and task specifications. | `INVENTORY_UNVERIFIED` |
| `expected_source_hashes` | Map of filepath to expected raw SHA-256. If any referenced source file differs from its reviewed hash, gate halts. | `SOURCE_ARTIFACT_HASH_MISMATCH` |
| `protocol` / `version` | Must equal `Phase-8.2-Hardened` and `1.2.0-PREREGISTERED-LOCKED`. Any other version is rejected. | `PROTOCOL_VERSION_MISMATCH` |
| `provenance_status` | Must be `VERIFIED_AUTHENTIC`. If marked `SYNTHETIC`, `POST_HOC`, `INVALIDATED`, or `UNVERIFIED`, gate halts. | `EVIDENCE_UNSUPPORTED_OR_SYNTHETIC` |
| `evidence_derivation_source`| Must indicate verified independent derivation. Any mention of `HARDCODED`, `SYNTHETIC`, or `PATCH_GENERATOR` halts gate. | `EVIDENCE_UNSUPPORTED_OR_SYNTHETIC` |
| `approval_record_path` | If provided, must parse as JSON, must have `approval_timestamp`, `approver`, `is_revoked == False`. | `APPROVAL_RECORD_MISSING`, `AUTHORIZATION_REVOKED` |
| `proposed_start_time` | If provided with approval record, `approval_timestamp` must be $\le$ `proposed_start_time`. | `CHRONOLOGY_VIOLATION_RETROACTIVE_APPROVAL` |
| `preflight_command` | Optional preflight subprocess command. If provided, must run and return exit code 0. | `PREFLIGHT_EXECUTION_FAILURE` |

---

## 4. Anti-Alias & Canonical Naming Enforcement

The gate maintains an immutable registry of known synthetic duplicate and alias reports created during Phase 8E.9:
```python
KNOWN_ALIAS_REPORTS = {
    "phase8e8_batch7_controlled_authoring_plan.json": "phase8e8_batch7_plan.json",
    "phase8e8_batch7_controlled_authoring_plan.md": "phase8e8_batch7_plan.md",
    "phase8e8_portfolio_mechanism_coverage.json": "phase8e8_mechanism_coverage.json",
    "phase8e8_portfolio_mechanism_coverage.md": "phase8e8_mechanism_coverage.md",
    "phase8e8_remaining_capacity_audit.json": "phase8e8_remaining_capacity.json",
    "phase8e8_remaining_capacity_audit.md": "phase8e8_remaining_capacity.md",
    "phase8e8_cumulative_rejection_history.json": "phase8e8_rejection_history.json",
    "phase8e8_cumulative_rejection_history.md": "phase8e8_rejection_history.md",
    "phase8e8_qualification_pipeline_audit.md": "phase8e8_authoring_pipeline_audit.md",
}
```
If an authoring script attempts to provide an alias file as an authoritative input, the gate triggers `SYNTHETIC_ALIAS_SUBSTITUTION_DETECTED` and immediately blocks.

---

## 5. Atomic Persistence Architecture

When the gate evaluates a request, it generates a unique cryptographic identifier:
$$\mathbf{AUTH\_ID} = \text{"AUTH-" } + \text{UUID4()[:12].UPPER()}$$

To guarantee that a decision record cannot be partially written, corrupted, or intercepted during write operations:
1. The record is serialized to JSON bytes.
2. An expected SHA-256 hash is computed in memory.
3. The bytes are written to a temporary file created on the same storage volume via `tempfile.mkstemp()`.
4. `flush()` and `os.fsync()` are invoked on the underlying file descriptor to force physical disk commitment.
5. `os.replace()` performs an atomic rename over the target path (`authorization_decision_<AUTH_ID>.json`).
6. The written file is read back immediately from disk, and its raw SHA-256 hash is compared against the expected in-memory hash. If mismatched, an `IOError` is raised.

---

## 6. Audit Trail & Failure Logging

Every execution of the authorization gate logs:
- Exact evaluation timestamp (UTC ISO-8601).
- Plan ID and Authorization ID.
- Decision state.
- Raw binary SHA-256 of all input files.
- Deterministic candidate inventory hash.
- List of all checks executed with individual `passed` booleans and trace details.
- Comprehensive array of `blocking_reasons`.

If the gate is invoked via CLI (`python authorization_gate.py`), it exits with code 0 **only if** `decision_state == AUTHORIZED`. In all other cases (`BLOCKED`, `READY_FOR_REVIEW`, `REVOKED`, `UNVERIFIED`), it prints all blocking reasons to stderr and terminates with exit code 1.

---
*End of Phase 8E.10-GOV Pre-Authorization Gate Specification*
