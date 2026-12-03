# Phase 8E.10-GOV.3 — Residual Risks, Threat Model & Architectural Deficiencies

**Audit Protocol**: `Phase-8.2-Hardened`  
**Preregistered Protocol Version**: `1.2.0-PREREGISTERED-LOCKED`  
**Historical Governance Status**: `AUTHORIZATION_INVALIDATED`  
**Current Gate Status**: `GATE_SECURITY_REVIEW_IMPLEMENTED_PENDING_INDEPENDENT_REVIEW`  
**Batch 8 Candidate Authoring**: `STRICTLY BLOCKED`  
**Auditor Role**: Independent Principal Application-Security Engineer, Python Runtime-Security Specialist, Filesystem-Security Researcher, and Experimental-Governance Auditor  
**Date**: 2026-10-11  

---

## 1. Executive Summary & Objective

This document provides the definitive, source-backed residual risk assessment and threat boundary analysis conducted under Phase 8E.10-GOV.3. 

While the GOV.2 remediation successfully upgraded the gate from symmetric HMAC secrets to asymmetric Ed25519 digital signatures and introduced staged hermetic execution, our independent verification identified **two fundamental architectural limitations** and **two operational concurrency gaps** that cannot be resolved solely within an in-process, shared-identity Python runtime.

This analysis details the exact exploit preconditions, impact, residual vulnerabilities, and concrete infrastructure countermeasures required before production candidate authoring could ever be safely conducted.

---

## 2. Threat Model & In-Process Boundary Analysis

### 2.1 The Shared-Identity Execution Reality
In the current repository environment:
1. The developer, test suites, authoring scripts, and authorization gate execute under the exact same operating system user identity (`tamil` on Windows 11 / NTFS).
2. All Python scripts have full read and write access to `scratch/phase8e_authoring/candidates/`, `scratch/phase8e_authoring/revocation_ledger.json`, and all surrounding source code.
3. Python provides no kernel-enforced sandboxing or Mandatory Access Control (MAC). Any in-process security assertion can be bypassed by an adversary executing arbitrary Python code or shell commands within the same security context.

```
+-------------------------------------------------------------------------+
|                  HOST OPERATING SYSTEM / USER CONTEXT                   |
|                                                                         |
|  +---------------------------+       +-------------------------------+  |
|  | Untrusted Authoring Script|       |   StagedAuthoringLauncher     |  |
|  | (e.g. build_batch7.py)    |       |   (authorization_gate.py)     |  |
|  +-------------+-------------+       +---------------+---------------+  |
|                |                                     |                  |
|                | DIRECT WRITE                        | CONTROLLED       |
|                | (GOV3-F01 BYPASS)                   | STAGED WRITE     |
|                v                                     v                  |
|  +-------------------------------------------------------------------+  |
|  |          SHARED WRITE PERMISSION ON CANDIDATES DIRECTORY          |  |
|  |                 scratch/phase8e_authoring/candidates/             |  |
|  +-------------------------------------------------------------------+  |
+-------------------------------------------------------------------------+
```

---

## 3. Detailed Architectural Vulnerabilities

### 3.1 GOV3-F01: Standalone Builder Execution Bypass
- **Vulnerability Classification**: Architectural Boundary Failure (Critical).
- **Source Location**:
  - `scratch/phase8e_authoring/build_candidates.py`
  - `scratch/phase8e_authoring/build_batch2_candidates.py` through `build_batch7_candidates.py`
- **Mechanism**:
  Historical builder scripts provide a standalone `main()` function:
  ```python
  def main():
      base_dir = "scratch/phase8e_authoring/candidates"
      cands = get_all_batch7_candidates()
      for c in cands:
          save_candidate_to_disk(c, base_dir)

  if __name__ == "__main__":
      main()
  ```
  These functions do not import or consult `AuthorizationGate` or `StagedAuthoringLauncher`.
- **Exploit Preconditions**:
  An untrusted agent, script, or developer directly executes:
  `python scratch/phase8e_authoring/build_batch7_candidates.py`
- **Impact**:
  Candidates are generated and committed directly into `candidates/` without authorization check, signature verification, plan hash binding, or revocation ledger consultation.
- **Why In-Process Code Cannot Close This**:
  Even if decorators or imports are added to existing builder scripts, a new script or modified script can invoke `save_candidate_to_disk()` directly.
- **Required Countermeasure**:
  Candidate directory write permissions must be removed from the authoring process. The candidate store must reside in a read-only filesystem mount or separate privileged storage bucket accessible exclusively by a dedicated gate signing daemon.

---

### 3.2 GOV3-F02: Whole-Ledger Snapshot Rollback Vulnerability
- **Vulnerability Classification**: Cryptographic State Rollback (High).
- **Source Location**: `scratch/phase8e_authoring/authorization_gate.py` (`RevocationLedger`)
- **Mechanism**:
  `RevocationLedger` implements a local SHA-256 hash chain:
  $$\text{entry\_hash}_i = \text{SHA-256}(\text{index} \mathbin{\Vert} \text{identifier} \mathbin{\Vert} \text{prev\_hash}_{i-1} \mathbin{\Vert} \text{timestamp} \mathbin{\Vert} \text{reason})$$
  When validating the ledger, `validate_chain()` recomputes all hashes from index 0 to $N$.
- **Exploit Preconditions**:
  1. An approval `APPR-REVOKED-01` is issued and subsequently revoked at entry index 5.
  2. The attacker copies `revocation_ledger.json` from a backup or git commit prior to the revocation (index 4).
  3. The attacker overwrites `scratch/phase8e_authoring/revocation_ledger.json` with the older snapshot.
- **Empirical Evidence**:
  Empirically reproduced and confirmed in test `REV-06` (`test_gov3_revocation_rollback.py`). The restored ledger passed chain validation with 0 errors. The revoked approval was treated as active, and authorization succeeded.
- **Impact**:
  Revoked governance keys or invalidated candidate approvals can be replayed by rolling back the local JSON ledger file.
- **Required Countermeasure**:
  1. External Head Anchoring: The latest ledger height and tip hash must be checkpointed to an external, independently protected location (e.g., git tag, transparency log, or WORM storage).
  2. Append-Only Object Storage: Place the revocation ledger in an append-only store (such as AWS S3 Object Lock in Compliance Mode) where overwrites and deletions are prevented by hardware/cloud policy.

---

### 3.3 GOV3-F03: Multi-Candidate Sequential Commit Non-Atomicity
- **Vulnerability Classification**: Filesystem Transactionality Deficiency (Medium).
- **Source Location**: `scratch/phase8e_authoring/authorization_gate.py` (lines 538–563)
- **Mechanism**:
  `StagedAuthoringLauncher._atomic_commit()` commits candidate directories one by one using a standard Python loop:
  ```python
  for cand_dir in staged_candidates:
      cand_name = cand_dir.name
      dest_cand_path = destination_dir / cand_name
      if dest_cand_path.exists():
          shutil.rmtree(dest_cand_path)
      os.replace(str(cand_dir), str(dest_cand_path))
      committed_candidates.append(cand_name)
  ```
- **Exploit / Failure Scenario**:
  If a failure occurs while committing candidate 3 of a 6-candidate batch (e.g., an antivirus lock, filesystem quota exhaustion, or power event), candidates 1 and 2 remain permanently committed in `candidates/`, while candidates 3–6 remain uncommitted.
- **Empirical Evidence**:
  Empirically reproduced in test `TOC-05` (`test_gov3_toctou_and_commit.py`). The resulting destination was left in a half-committed state (`partial commit detected: ['cand-01']`).
- **Impact**:
  A failed batch authoring run leaves an incomplete, non-hermetic set of candidates in the evaluation tree.
- **Required Countermeasure**:
  1. Implement automated rollback: If an exception occurs in `_atomic_commit()`, catch the exception and rollback any directories already moved to the destination.
  2. Batch-Level Staging: Maintain candidates in a single versioned batch folder (e.g. `candidates/batch_8/`) and commit the single parent folder atomically using `os.replace`.

---

### 3.4 GOV3-F04: Lack of Inter-Process Concurrency Locking
- **Vulnerability Classification**: Race Condition / Concurrency Hazard (Medium).
- **Source Location**: `scratch/phase8e_authoring/authorization_gate.py`
- **Mechanism**:
  Neither `AuthorizationGate` nor `StagedAuthoringLauncher` acquires an OS-level file lock on `revocation_ledger.json`, `audit_reports/`, or `candidates/`.
- **Exploit Scenario**:
  Two concurrent launcher processes run simultaneously targeting overlapping candidate sets. Process B can overwrite or remove directories while Process A is midway through staging or pre-commit checks.
- **Required Countermeasure**:
  Acquire an exclusive cross-platform file lock (e.g. `portalocker`, `fcntl.flock`, or Windows `msvcrt.locking`) on an explicit lockfile (`scratch/phase8e_authoring/.gate.lock`) before beginning Phase 1, releasing only after Phase 4 completion.

---

## 4. Environmental & Host Operational Dependencies

### 4.1 Host Clock Integrity & Drift
- **Assumption**:
  The gate compares `approval_timestamp < actual_execution_timestamp` using `datetime.now(timezone.utc)`.
- **Risk**:
  An administrator or compromised process modifying system time can cause expired approvals to be accepted or make post-hoc approvals appear prospective.
- **Mitigation**:
  1. Host instances running governance checks must sync against authenticated, redundant NTP servers with maximum allowable skew $\le 500\text{ ms}$.
  2. Approvals should incorporate cryptographically signed timestamps from an external RFC 3161 Time Stamping Authority (TSA).

### 4.2 Unicode Normalization and Canonical Serialization
- **Verified Property**:
  `AuthorizationGate._canonical_json()` strictly serializes with `sort_keys=True`, `separators=(',', ':')`, and `ensure_ascii=False`.
- **Risk**:
  Strings with different Unicode normal forms (e.g., NFC vs. NFD) could produce differing binary hashes while representing identical characters.
- **Mitigation**:
  Apply explicit Unicode normalization (`unicodedata.normalize('NFC', text)`) to all string fields prior to canonical hashing.

---

## 5. Architectural Recommendations for Enterprise-Grade Candidate Governance

To establish a truly independent, tamper-proof candidate authoring pipeline, the system architecture must evolve beyond a single shared-user workspace:

```
+-----------------------------------------------------------------------------------+
|                           SEPARATED SECURITY ZONES                                |
|                                                                                   |
|  [ ZONE 1: UNTRUSTED AUTHORING WORKER ]                                           |
|  - Generates code / candidate logic                                               |
|  - Mounts staging directory ONLY                                                  |
|  - Zero network access to key vaults                                              |
|  - Read-only access to baseline specifications                                    |
|                                                                                   |
|                                | Output files via IPC                             |
|                                v                                                  |
|  [ ZONE 2: PRIVILEGED GATEWAY & COMMIT SERVICE ]                                  |
|  - Runs as dedicated service account                                              |
|  - Holds public key registry & connects to WORM revocation log                    |
|  - Performs hermetic signature verification & pre-commit validation               |
|  - Sole process with WRITE permission to Candidates Store                         |
|                                                                                   |
|                                | Atomic Write via Dedicated Channel               |
|                                v                                                  |
|  [ ZONE 3: IMMUTABLE ARTIFACT REPOSITORY ]                                        |
|  - Write-once, read-many (WORM) storage                                           |
|  - Direct write blocked for all human / developer accounts                        |
+-----------------------------------------------------------------------------------+
```

---

## 6. Conclusion

The application-level controls in `authorization_gate.py` represent high-quality cryptographic and procedural enforcement when used as intended. However, until the authoring process is physically isolated from the candidate storage directory, and until the revocation ledger is anchored to an immutable root, **the governance gate cannot be certified as an impenetrable security boundary**.

**Current Gate Status**: `GATE_SECURITY_REVIEW_IMPLEMENTED_PENDING_INDEPENDENT_REVIEW`  
**Batch 8 Candidate Authoring**: `STRICTLY BLOCKED`
