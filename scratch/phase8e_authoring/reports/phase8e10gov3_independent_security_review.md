# Phase 8E.10-GOV.3 — Independent Security Review & Certification Audit

**Audit Protocol**: `Phase-8.2-Hardened`  
**Preregistered Protocol Version**: `1.2.0-PREREGISTERED-LOCKED`  
**Historical Governance Status**: `AUTHORIZATION_INVALIDATED`  
**Current Gate Status**: `GATE_SECURITY_REVIEW_IMPLEMENTED_PENDING_INDEPENDENT_REVIEW`  
**Batch 8 Candidate Authoring**: `STRICTLY BLOCKED`  
**Auditor Role**: Independent Principal Application-Security Engineer, Python Runtime-Security Specialist, Filesystem-Security Researcher, and Experimental-Governance Auditor  
**Date**: 2026-10-11  

---

## 1. Executive Summary

This independent application-security review conducted a comprehensive, skeptical audit of the claims, source code, and test suites produced during Phase 8E.10-GOV.2. Treating all previous remediation claims as unverified hypotheses, source files were inspected line-by-line, execution paths were traced, and isolated adversarial fixtures were run to evaluate actual runtime security.

### 1.1 Principal Verification Verdict
1. **Asymmetric Cryptographic Authenticity**:
   The transition in `authorization_gate.py` from symmetric HMAC to **Ed25519 digital signatures** (`cryptography.hazmat.primitives.asymmetric.ed25519`) was verified as genuine and functional. Verification verifies against `TRUSTED_PUBLIC_KEYS_REGISTRY`. Private keys are not stored in the repository.
2. **Execution Boundary Realities**:
   While `StagedAuthoringLauncher` successfully enforces fail-closed checks for callers that invoke it, **the historical candidate builders (`build_candidates.py`, `build_batch2` through `batch7`) still possess un-gated CLI entrypoints (`if __name__ == '__main__': main()`)**. In an environment where an untrusted agent or process shares the same OS user identity and write permissions, an adversary can invoke these builders directly or execute direct file writes, completely bypassing the launcher.
3. **Commit Atomicity & Transactionality Limitations**:
   `StagedAuthoringLauncher` commits candidate packages sequentially via a loop of `os.replace` calls. If a failure occurs midway through a multi-candidate batch, already-committed candidates remain in the target repository. Multi-candidate authoring is therefore **not a single atomic transaction**.
4. **Revocation-Ledger Rollback Vulnerability**:
   `RevocationLedger` implements a SHA-256 hash chain that detects internal modification, deletion, or permutation of entries. However, **because the ledger head is not anchored in an independent, external trust root, an attacker can replace the entire ledger file with an older valid snapshot** without triggering a hash chain error.
5. **Baseline Artifact & Inventory Invariants**:
   - `scratch/PHASE_8E_EXPERIMENT_DESIGN.md` -> `a92ee70bfaeffc43bddf607f4cfe24a0fe66bcd2558364bbe1c60935a4b86b91` (Verified byte-identical)
   - `scratch/phase8d_attempt8_raw.json` -> `f0660e981253fa06cb93d772b85ed85816fc4ce9d2d0860aae64e2112632b665` (Verified byte-identical)
   - `scratch/phase8d_attempt8_analysis.json` -> `6d1d576b531ba28c03b852968658fe520c237799164e789825c1bf5329a783d0` (Verified byte-identical)
   - Cumulative candidate inventory: Exactly 42 candidates exist. Candidate 43 does **not** exist.

---

## 2. Findings Register

| Finding ID | Severity | Component | Summary & Impact | Exploit Preconditions | Status |
|---|---|---|---|---|---|
| **GOV3-F01** | **CRITICAL** | `build_*.py` Entrypoints | **Standalone Builder Direct Execution Bypass**: Historical builders have standalone CLI entrypoints (`if __name__ == '__main__': main()`) that write directly to `candidates/` without calling `StagedAuthoringLauncher`. | Attacker executes `python build_batch7_candidates.py` directly from shell. | **OPEN (ARCHITECTURAL LIMITATION)** |
| **GOV3-F02** | **HIGH** | `RevocationLedger` | **Whole-Ledger Snapshot Rollback**: A self-contained hash chain detects internal tampering but cannot detect restoration of an earlier valid ledger snapshot without external head anchoring. | Attacker overwrites `revocation_ledger.json` with an older valid copy. | **OPEN (ARCHITECTURAL LIMITATION)** |
| **GOV3-F03** | **MEDIUM** | `StagedAuthoringLauncher` | **Multi-Candidate Commit Non-Atomicity**: Phase 4 commits candidate folders sequentially in a loop (`os.replace`). Failure during candidate $N$ leaves candidates $1 \dots N-1$ in destination. | Filesystem IO failure or permission lock occurs midway through commit loop. | **DOCUMENTED LIMITATION** |
| **GOV3-F04** | **MEDIUM** | `StagedAuthoringLauncher` | **Lack of Inter-Process File Locking**: Launcher does not acquire OS-level file locks (`flock` / `msvcrt.locking`), permitting concurrent launcher processes to race. | Concurrent execution of two launchers targeting the same output. | **DOCUMENTED LIMITATION** |
| **GOV3-F05** | **CRITICAL** | `authorization_gate.py` | **HMAC Shared Secret Vulnerability (Historical)**: Previous GOV.1 implementation allowed authoring code to sign approvals. | Resolved in GOV.2 via Ed25519 asymmetric signatures. | **VERIFIED_FIXED** |
| **GOV3-F06** | **HIGH** | `authorization_gate.py` | **TOCTOU Plan Modification Pre-Commit**: Plan modified during build is detected by launcher pre-commit revalidation. | Empirically verified via `TOC-01`. | **VERIFIED_FIXED** |
| **GOV3-F07** | **HIGH** | `authorization_gate.py` | **Mid-Execution Builder Debris**: Builder crash during staging leaves zero partial files in target destination. | Empirically verified via `TOC-04` and `ADV-22`. | **VERIFIED_FIXED** |
| **GOV3-F08** | **MEDIUM** | `authorization_gate.py` | **Chronological Precedence Equality Flaw**: Same-second approval and execution rejected (`CHRONOLOGY_VIOLATION_NOT_PREAUTHORIZATION`). | Empirically verified via `ADV-18`. | **VERIFIED_FIXED** |

---

## 3. Detailed Technical Analysis

### 3.1 Asymmetric Trust Model Verification
In `scratch/phase8e_authoring/authorization_gate.py`:
- Signatures are verified using `cryptography.hazmat.primitives.asymmetric.ed25519.Ed25519PublicKey.verify()`.
- Public keys are stored in `TRUSTED_PUBLIC_KEYS_REGISTRY`.
- Verification covers a canonical JSON UTF-8 payload binding plan hash, protocol, version, candidate IDs, count, tier distribution, scope, approval ID, approver ID, key ID, timestamp, and expiration.
- No private keys exist in the repository.
- **Limitation**: In an un-isolated workspace, an authoring script can monkey-patch `TRUSTED_PUBLIC_KEYS_REGISTRY` or pass a custom `trusted_keyring` to `AuthorizationGate`. True isolation requires running the gate in a separate process/container.

### 3.2 Candidate Authoring Execution Boundary
Static source inspection revealed:
```python
# In scratch/phase8e_authoring/build_batch7_candidates.py:
def main():
    base_dir = "scratch/phase8e_authoring/candidates"
    cands = get_all_batch7_candidates()
    for c in cands:
        save_candidate_to_disk(c, base_dir)
...
if __name__ == "__main__":
    main()
```
`build_batch7_candidates.py` does **not** import `StagedAuthoringLauncher` or `AuthorizationGate`. Direct command-line execution (`python build_batch7_candidates.py`) bypasses all gate checks. The security boundary is only enforced if callers voluntarily invoke `StagedAuthoringLauncher`.

### 3.3 TOCTOU and Staged Commit Behavior
`StagedAuthoringLauncher` implements a 4-phase lifecycle:
1. Boundary Check (verifies `decision_record.decision_state == AUTHORIZED`, binds plan ID and plan hash).
2. Hermetic Staging (creates ephemeral directory, passes only staging directory to builder).
3. Pre-Commit Revalidation (re-checks revocation ledger, re-reads plan hash, checks destination directory, validates candidate ID whitelist).
4. Atomic Commit (iteratively renames candidate directories into destination).

Empirical test `TOC-05` demonstrated that while single-candidate commits are atomic, a failure midway through committing multiple candidate directories leaves the destination in a partially committed state.

### 3.4 Revocation Ledger Rollback Resistance
The `RevocationLedger` implements:
$$\text{entry\_hash}_i = \text{SHA-256}(\text{index} \mathbin{\Vert} \text{identifier} \mathbin{\Vert} \text{prev\_hash}_{i-1} \mathbin{\Vert} \text{timestamp} \mathbin{\Vert} \text{reason})$$
Empirical tests `REV-01`, `REV-02`, `REV-04`, and `REV-05` confirmed that any internal alteration, middle deletion, or reordering breaks the chain.
However, empirical test `REV-06` proved that **replacing `revocation_ledger.json` with an older valid copy is accepted without error**, silently un-revoking previously revoked approvals. Without an external, independently protected height/head checkpoint, rollback protection is **insufficient**.

---

## 4. Separation of Facts, Risks, and Hypotheses

### Verified Facts
1. The 3 frozen baseline files match their exact preregistered SHA-256 hashes.
2. Candidate count in `scratch/phase8e_authoring/candidates` is exactly 42. Candidate 43 does not exist.
3. Ed25519 digital signature verification is functional and rejects forged/untrusted signatures.
4. Historical candidate builders have standalone un-gated CLI entrypoints.
5. `StagedAuthoringLauncher` cleans up the staging area on builder exceptions (zero partial files).
6. Multi-candidate commits in `StagedAuthoringLauncher` are performed sequentially, not as a single atomic batch transaction.
7. `RevocationLedger` does not detect whole-file snapshot rollback.

### Inferred Risks
1. A developer or script running in this workspace can execute `python build_batch*.py` directly to create candidates without governance approval.
2. An attacker can rollback `revocation_ledger.json` to replay an older approval.

### Untested Hypotheses
1. Behavior under concurrent network filesystems (SMB/NFS) was not evaluated.

---

## 5. Certification Audit Conclusion

While the Phase 8E.10-GOV.2 implementation made major cryptographic improvements by adopting Ed25519 and staging isolation, this independent review identified two significant open architectural limitations:
1. **Un-gated historical builder entrypoints (GOV3-F01)**.
2. **Whole-ledger snapshot rollback vulnerability (GOV3-F02)**.

In accordance with Section 10 disposition rules:
- Final Gate Status: **`GATE_SECURITY_REVIEW_IMPLEMENTED_PENDING_INDEPENDENT_REVIEW`**
- Batch 8 Authoring: **`STRICTLY BLOCKED`**
