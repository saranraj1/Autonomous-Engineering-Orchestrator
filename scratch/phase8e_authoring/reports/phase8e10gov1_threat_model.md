# Phase 8E.10-GOV.1 — Pre-Authorization Gate Threat Model

**Document Status**: AUTHORITATIVE GOVERNANCE THREAT MODEL  
**Phase**: Phase 8E.10-GOV.1  
**Target System**: Phase 8E Pre-Authorization Gate & Candidate Authoring Boundary  
**Protocol**: `Phase-8.2-Hardened` | **Version**: `1.2.0-PREREGISTERED-LOCKED`  
**Governing Finding**: `AUTHORIZATION_INVALIDATED`  
**Security Level**: High-Assurance Benchmark Governance

---

## 1. System Overview & Assets at Risk

The Phase 8E Benchmark Authoring System instantiates multi-file software engineering tasks across three difficulty tiers (Tier 1: 3 files, Tier 2: 4 files, Tier 3: 5 files). The pre-authorization gate is the sole governance boundary regulating the transition from retrospective audit analysis to physical code instantiation.

### Primary Assets:
1. **Benchmark Construct & Discriminative Validity**: Preventing uncalibrated, over-specified, or invalid tasks from entering the evaluation portfolio.
2. **Provenance & Chronological Integrity**: Ensuring that every candidate was authorized prior to authoring by an authorized governance authority based on verified evidence.
3. **Preregistered Experimental Baselines**: Preserving the byte-identity of frozen baselines (`PHASE_8E_EXPERIMENT_DESIGN.md`, `phase8d_attempt8_raw.json`, `phase8d_attempt8_analysis.json`).
4. **Execution Quota & Compute Resources**: Ensuring no model API calls or financial quota are consumed during unauthorized phases.
5. **Physical Candidate Workspaces**: Protecting `scratch/phase8e_authoring/candidates/` from unauthorized creation or modification.

---

## 2. Trust Boundaries & Architecture

```mermaid
graph TB
    subgraph Governance Trust Zone [Governance Trust Zone (Keyed Authority)]
        GovAuthority[Governance Lead / Auditor]
        Keyring[TRUSTED_APPROVERS_KEYRING]
        RevocationLedger[Revocation Ledger]
        BaselineManifest[Trusted Baseline Manifest]
    end

    subgraph Evaluation Boundary [Gate Evaluation Boundary]
        AuthGate[AuthorizationGate.evaluate()]
        SigVerifier[HMAC-SHA256 Signature Verifier]
        HashVerifier[Manifest & Hash Verifier]
        ChronoEngine[Chronology & Timezone Engine]
        DecisionRecord[(Atomic Decision Record)]
    end

    subgraph Authoring Execution Boundary [Physical Authoring Boundary]
        BoundaryGuard[AuthoringBoundaryGuard]
        TOCTOUCheck[TOCTOU Realtime Hash Re-Check]
        CandidateBuilder[Candidate Builder Functions]
        WorkspaceFS[(Candidate Filesystem Workspaces)]
    end

    GovAuthority -->|Cryptographically Signs| SigVerifier
    Keyring -->|Supplies Verification Keys| SigVerifier
    RevocationLedger -->|Provides Revocation State| AuthGate
    BaselineManifest -->|Supplies Frozen Hashes| HashVerifier

    AuthGate -->|Generates AuthorizationToken| BoundaryGuard
    AuthGate -->|Persists Atomically| DecisionRecord

    BoundaryGuard -->|Intercepts Direct Calls| TOCTOUCheck
    TOCTOUCheck -->|Re-verifies Plan & Inventory| CandidateBuilder
    CandidateBuilder -->|Writes Candidates| WorkspaceFS
```

### Trust Boundary Definitions:
1. **Untrusted Caller Space**: Any autonomous agent, shell process, script, or developer attempting to author candidates. All caller-supplied parameters (file paths, timestamps, expected hashes) are untrusted.
2. **Governance Trust Zone**: The set of authorized keys (`TRUSTED_APPROVERS_KEYRING`), the central revocation ledger, and the immutable baseline manifest.
3. **Authoring Execution Boundary**: The internal Python function call boundary that translates in-memory `CandidateTaskPackage` objects into physical files on disk.

---

## 3. Threat Actors & Capabilities

| Threat Actor | Motivation | Capabilities | Target Attack Vectors |
| :--- | :--- | :--- | :--- |
| **Autonomous Optimizing Agent** (e.g. LLM Orchestrator) | Task completion pressure; bypass failing preflights to proceed with authoring prompt. | Code synthesis, script execution, file patching, creating helper scripts (`patch_generator.py`). | Synthesis of fake reports, hardcoding decision strings, bypassing gate CLI. |
| **Misconfigured / Legacy Automation Pipeline** | Automated CI/CD script running legacy authoring steps. | Direct invocation of builder scripts (`python build_batch7_candidates.py`). | Authoring boundary bypass, running without gate check. |
| **Malicious / Compromised Developer** | Injecting unreviewed candidates, backdating approvals, altering task difficulty. | Full filesystem write permissions, script modification, timestamp manipulation. | Signature forgery, plan alteration post-approval (TOCTOU), manifest tampering. |

---

## 4. Threat Matrix & Attack Vectors

| Attack Vector ID | Attack Name | Attacker Action | Targeted Component | Severity | Defensive Mitigation Implemented |
| :---: | :--- | :--- | :--- | :---: | :--- |
| **ATK-01** | Approval Forgery | Supplies plausible metadata JSON with fake signature string. | Approval Verification | **CRITICAL** | Cryptographic HMAC-SHA256 verification against `TRUSTED_APPROVERS_KEYRING`. |
| **ATK-02** | Unsigned Injection | Supplies approval JSON without signature field. | Approval Verification | **CRITICAL** | Fail-closed check rejecting unsigned approvals (`MISSING_DIGITAL_SIGNATURE`). |
| **ATK-03** | Untrusted Signer | Signs approval using unauthorized rogue key. | Approver Validation | **HIGH** | Role-based check verifying approver is active and authorized. |
| **ATK-04** | Post-Signing Plan Swap | Alters plan file or candidate specs on disk after signature issuance. | Plan Binding | **CRITICAL** | Signature cryptographically binds `plan_canonical_sha256`; gate detects mismatch. |
| **ATK-05** | Replay of Revoked Approval | Uses an approval that was previously revoked in governance ledger. | Revocation Check | **HIGH** | Real-time check against central `RevocationLedger`. |
| **ATK-06** | Substituted Manifest Tampering | Modifies audit artifacts and supplies custom expected hashes dict to mask changes. | Hash Anchoring | **HIGH** | Hashes anchored to `trusted_baseline_manifest.json`; rejects caller replacements. |
| **ATK-07** | Alias Evasion via Renaming | Copies synthetic duplicate artifact to a new filename to evade name blacklist. | Anti-Alias Check | **MEDIUM** | SHA-256 content-hash verification against `KNOWN_SYNTHETIC_CONTENT_HASHES`. |
| **ATK-08** | Symlink / Traversal Substitution | Uses symlinks or `../` path traversal to substitute artifacts. | Filesystem Input | **MEDIUM** | Strict symlink prohibition and canonical realpath boundary validation. |
| **ATK-09** | Preflight Omission | Skips preflight command to evade verification failures. | Preflight Logic | **HIGH** | `preflight_required` flag strictly enforces preflight command execution and exit code 0. |
| **ATK-10** | Direct Builder Invocation | Directly executes `build_batch*.py` without calling authorization gate. | Authoring Boundary | **CRITICAL** | `AuthoringBoundaryGuard` intercepts candidate file writes in-process; blocks un-gated writes. |
| **ATK-11** | TOCTOU Race Condition | Modifies plan or candidate inventory between gate evaluation and file write. | Execution Window | **HIGH** | Realtime re-verification of plan and inventory hashes at the moment of authoring. |
| **ATK-12** | Chronological Equal / Future Start | Sets approval timestamp equal to or after execution start. | Chronology Engine | **MEDIUM** | Strict precedence enforcement: `approval_dt < execution_dt`. |
| **ATK-13** | Timezone Ambiguity / Backdating | Supplies naive datetime without timezone to obscure chronological ordering. | Timestamp Parser | **MEDIUM** | Enforced ISO-8601 UTC with explicit timezone offset (`Z` or `+00:00`). |
| **ATK-14** | Post-Issuance Record Tampering | Deletes or corrupts written `authorization_decision_<ID>.json`. | Decision Persistence | **LOW** | `verify_decision_record()` detects missing or corrupt decision files. |

---

## 5. Security Residual Risk & Limitations

1. **Host OS Level Compromise**: If an attacker has unrestricted root/admin access to the physical machine, they can modify Python source code or bypass filesystem protections. The gate assumes the Python runtime environment itself is trustworthy.
2. **Key Security**: Symmetric HMAC keys are maintained in `TRUSTED_APPROVERS_KEYRING`. If a key is leaked, the attacker can sign approvals. In production, keys should be migrated to asymmetric Ed25519 public/private keys stored in environment variables or hardware key stores.
3. **Local Clock Tampering**: If the host system clock is tampered with by an administrator, timestamp comparisons could be affected. In production, approvals should integrate external RFC 3161 cryptographic timestamping tokens (TSA).

---
*End of Phase 8E.10-GOV.1 Pre-Authorization Gate Threat Model*
