# Phase 8E.10-GOV.2 — Residual Risks & Threat Boundary Analysis

**Audit Protocol**: `Phase-8.2-Hardened`  
**Preregistered Protocol Version**: `1.2.0-PREREGISTERED-LOCKED`  
**Historical Governance Status**: `AUTHORIZATION_INVALIDATED`  
**Current Gate Status**: `GATE_SECURITY_REVIEW_IMPLEMENTED_PENDING_INDEPENDENT_REVIEW`  
**Batch 8 Candidate Authoring**: `STRICTLY BLOCKED`  
**Auditor Role**: Principal Application-Security Engineer, Python Runtime-Security Specialist, and Experimental-Governance Auditor  
**Date**: 2026-10-11  

---

## 1. Scope & Purpose

This document provides a rigorous application-security analysis of the residual risks, trust assumptions, and operational boundaries of the Phase 8E authorization gate (v3.0.0-ED25519) and authoring pipeline.

In accordance with principal application-security standards, we explicitly document where application-level Python controls end and where operating-system or physical controls are required.

---

## 2. Core Trust Assumptions & Operational Boundaries

### 2.1 The In-Process vs OS Boundary Assumption
- **Application Boundary Reality**:
  `AuthorizationGate`, `AuthoringBoundaryGuard`, and `StagedAuthoringLauncher` operate within the Python runtime. They enforce fail-closed security for all callers and processes that integrate with them.
- **Residual Risk**:
  No Python script can prevent an operator or malicious process that possesses native filesystem write permissions from directly modifying files using native OS tools (such as PowerShell, Windows Explorer, bash, or direct Python scripts that bypass the launcher entirely).
- **Required External Control**:
  In a high-security enterprise environment, the production candidate repository (`candidates/`) must be protected by OS-level access control lists (ACLs), Mandatory Access Control (MAC), container isolation, or mounted read-only to all processes except a dedicated, privileged service account running `StagedAuthoringLauncher`.

### 2.2 Host Clock Trust Model
- **Application Boundary Reality**:
  The gate compares `approval_timestamp < actual_execution_timestamp` using `datetime.now(timezone.utc)`.
- **Residual Risk**:
  If the host system clock is tampered with (e.g. manually set backward by an administrator or an unauthenticated NTP spoofing attack), the monotonic chronology check can be deceived.
- **Required External Control**:
  Host machines should enforce authenticated NTP with drift monitoring. For maximum assurance, approval timestamps should be coupled with a cryptographically signed time ticket from an RFC 3161 compliant Time Stamping Authority (TSA).

### 2.3 Filesystem Concurrency & Atomic Rename Guarantees
- **Application Boundary Reality**:
  `StagedAuthoringLauncher` uses `tempfile.mkdtemp()` to create an isolated staging area and commits finished candidate folders using Python's `os.replace()`.
- **Filesystem Semantics**:
  On POSIX filesystems, `rename()` over directories is atomic if the destination is empty or handled correctly. On Windows (NTFS), `os.replace()` requires handling destination directory existence, which the launcher handles by cleaning the target before replacement.
- **Residual Risk**:
  If a catastrophic hardware failure (power loss) occurs precisely during directory replacement, partial writes could occur at the filesystem metadata level unless journaled transactional filesystems are employed.

### 2.4 Revocation Ledger Immutability & Rollback
- **Application Boundary Reality**:
  `RevocationLedger` implements a SHA-256 hash chain:
  $$\text{entry\_hash}_i = \text{SHA-256}(\text{prev\_hash}_{i-1} \mathbin{\Vert} \text{entry\_data}_i)$$
  If an attacker modifies, reorders, or deletes any entry from `revocation_ledger.json`, the gate immediately detects the broken chain and fails closed (`REVOCATION_LEDGER_CORRUPT`).
- **Residual Risk**:
  If an attacker completely deletes `revocation_ledger.json` from disk, a newly initialized `RevocationLedger` would start with an empty set of revocations (genesis state).
- **Required External Control**:
  The revocation ledger file must be placed on append-only WORM storage or replicated to an immutable append-only object store (e.g., AWS S3 Object Lock in Compliance Mode).

---

## 3. Methodological Separation of Facts, Risks, and Hypotheses

### 3.1 Verified Facts (Empirically Proven)
1. **Asymmetric Verification**: Ed25519 signature verification strictly fails closed on missing, forged, revoked, or untrusted keys.
2. **Key Protection**: Zero private signing keys exist in the repository or workspace.
3. **Plan Binding**: Any modification to `test_plan.json` post-signing invalidates the authorization.
4. **Boundary Interception**: Direct invocation without an `AUTHORIZED` decision record is intercepted before disk writes.
5. **Zero Partial Output**: Builder failures or mid-execution aborts leave exactly 0 files in the target candidate directory.
6. **Strict Chronological Precedence**: Same-second or retroactive approvals are rejected.
7. **Frozen Baselines Intact**: The 3 preregistered baseline files match their exact SHA-256 hashes.
8. **Candidate Limit Enforced**: Exactly 42 candidates exist in the inventory. Candidate 43 does not exist.

### 3.2 Inferred Risks (Logical Vulnerabilities under Specific Threat Conditions)
1. **Host-Level Compromise**: An adversary with root/admin on the developer machine can overwrite files outside Python's control.
2. **Clock Rollback**: An adversary who changes system time could cause expired approvals to appear valid if the time is rolled back within the expiry window.

### 3.3 Untested Hypotheses (Requiring Further Study)
1. **Cross-Platform Distributed Concurrency**: Behavior under concurrent NFS/SMB network shares was not evaluated, as local SSD storage is used.

---

## 4. Governance Prerequisites Before Future Batch 8 Consideration

Before any consideration of future candidate authoring (Batch 8 or Candidate 43+):
1. **Distinct Reviewer Sign-Off**:
   An independent human reviewer who is distinct from the author of this hardening code must inspect the source code, review the adversarial logs, and verify the trust assumptions.
2. **Offline Key Generation**:
   A real Governance Lead Ed25519 keypair must be generated in a secure offline environment (e.g. hardware security key). The public key must be registered in `TRUSTED_PUBLIC_KEYS_REGISTRY`.
3. **Formal Approval Issuance**:
   A real, signed `approval_record.json` must be generated offline and provided as an immutable input.
4. **Current Status**:
   Until all prerequisites are met, the governing status remains **`GATE_SECURITY_REVIEW_IMPLEMENTED_PENDING_INDEPENDENT_REVIEW`** and candidate authoring remains **`STRICTLY BLOCKED`**.
