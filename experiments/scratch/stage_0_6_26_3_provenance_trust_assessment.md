# AEO Stage 0.6.26.3 — Provenance Anchor Trust Boundary Assessment

## 1. Executive Summary & Formal Classification

This document provides the authoritative trust boundary assessment of the provenance integrity and anchor mechanism in AEO (Autonomous Engineering Orchestrator) Scope A.

**Formal Security Classification:**
- **Data Structure:** `LOCAL_HASH_CHAIN`
- **Anchor Mechanism:** `LOCAL_ANCHOR`
- **Root of Trust:** **Host Process Local Filesystem** (No external hardware attestation, PKI certificates, or remote notary)

### Authoritative Security Claim
> "The local provenance mechanism provides tamper-evident verification against modifications that do not also replace the trusted local anchor. It does not provide independent non-repudiation against an attacker with equivalent write access to both the database and anchor."

The implementation in `src/verification/provenance.py` relies on SHA-256 hash-chaining over SQLite records (`provenance_events`) paired with an external tip digest anchor (`ProvenanceAnchor`).

---

## 2. Tested Attack Matrix (P01 through P12)

All 12 adversarial scenarios defined in the Stage 0.6.26.3 specification were executed on disposable SQLite databases:

| ID | Attack Scenario | Description | Expected Result | Actual Result | Security Interpretation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **P01** | Modify an event payload | Altered `payload_json` at `seq_no=2` | Detect tampering | `EVENT_DIGEST_MISMATCH` | Tamper detected; stored digest does not match SHA-256 of canonical fields. |
| **P02** | Delete an intermediate event | Deleted row `seq_no=3` | Detect sequence/hash inconsistency | `SEQUENCE_GAP_OR_REORDER` | Linkage broken; monotonic sequence gap and missing `prev_digest`. |
| **P03** | Delete the final event | Deleted latest row `seq_no=7` | Detect anchor-tip mismatch | `ANCHOR_TIP_MISMATCH` | Chain truncation detected; DB tip `seq_no=6` != anchor tip `seq_no=7`. |
| **P04** | Reorder events | Swapped adjacent rows 2 and 3 | Detect chain inconsistency | `PREV_DIGEST_MISMATCH` | Sequence broken; directional hash chaining fails. |
| **P05** | Recompute part of chain | Modified row 2 and recomputed its digest only | Detect inconsistency | `BROKEN_PREV_DIGEST` | Partial recomputation caught at successor event `seq_no=3`. |
| **P06** | Replace anchor independently | Forged anchor tip digest provided | Reject mismatched anchor | `ANCHOR_TIP_MISMATCH` | Forged anchor rejected because DB tip digest does not match. |
| **P07** | Roll back database only | Restored DB to snapshot T1 (`seq_no=3`) | Detect stale database | `ANCHOR_TIP_MISMATCH` | Stale database detected because DB tip (`seq_no=3`) != anchor (`seq_no=7`). |
| **P08** | Substitute anchor from another chain | Verified Chain A against valid Anchor B | Detect chain mismatch | `ANCHOR_TIP_MISMATCH` | Cross-chain anchor rejected; tip hashes are distinct. |
| **P09** | Rewrite entire chain with original anchor | Rewrote downstream events 2-7, kept old anchor | Detect mismatch | `ANCHOR_TIP_MISMATCH` | Full rewrite caught by original anchor tip digest. |
| **P10** | Rewrite entire chain + matching anchor | Rewrote events 2-7 AND generated matching anchor | Document verification succeeds locally | Verification succeeds locally (`valid=True`); fails against original anchor | **TRUST LIMITATION:** Attacker with local write access to both DB and anchor file can rewrite both in lockstep. |
| **P11** | Roll back DB + anchor together | Rolled back both DB and anchor file to snapshot T1 | Document verification succeeds locally | Verification succeeds locally (`valid=True`, count=3) | **TRUST LIMITATION:** Simultaneous rollback to historical snapshot cannot be detected without external monotonic witness. |
| **P12** | Substitute DB + anchor pair from another chain | Replaced DB A and Anchor A with valid DB B and Anchor B | Document acceptance without context check | Pair is internally valid (`valid=True`); context check flags wrong `task_id` | **TRUST LIMITATION:** A valid pair from another task passes generic chain check; verifier must bind chain to expected execution context. |

---

## 3. Guarantees vs Limitations Summary

### What Scope A Local Provenance Guarantees
1. **Tamper-Evidence Against Modifications Retaining the Anchor:** Any tampering with payloads, sequence, order, or intermediate linkages is fail-closed detected.
2. **Detection of Independent Database Rollbacks:** If the anchor is preserved, restoring a stale database snapshot fails closed.
3. **Detection of Independent Anchor Tampering:** Modifying the anchor file or substituting an anchor from another execution fails closed.
4. **Internal Structural Integrity:** Proves that the event sequence forms an unbroken, strictly ordered SHA-256 Merkle chain from genesis to tip.

### What Scope A Local Provenance CANNOT Guarantee (Inherent Limitations)
1. **No Protection Against Same-User Dual Rewrite (P10):** Within the Windows user boundary (`HPV\tamil`), an attacker with write access to both the SQLite file and the companion anchor JSON file can rewrite both in lockstep.
2. **No Monotonic Rollback Defense Without External Reference (P11):** Simultaneous rollback of both the database and anchor file to a past consistent state is undetectable purely by inspecting the local files.
3. **No Non-Repudiation Against Local Host Compromise:** Without an isolated signing key or hardware enclave, the host filesystem cannot sign its own records non-repudiably.
4. **No Hardware Attestation:** There are no TPM 2.0 quotes, Secure Boot measurements, or CPU enclave seals.
5. **No Remote Notarization:** There is no external RFC 3161 timestamping authority or transparency log (Sigstore Rekor).

---

## 4. Architectural Path to Scope B Non-Repudiation (Future)

To achieve true non-repudiation in future stages under Scope B:
1. **Asymmetric Detached Signing:** The Control Plane should sign tip anchors using an isolated, password-protected or OS credential-vaulted private key.
2. **External Append-Only Notarization:** Periodically commit tip anchors to an external Git commit object in canonical upstream or publish to an RFC 3161 compliant timestamp server.
3. **Hardware Attestation:** In Scope B Linux execution plane, bind dispatch identities to TPM PCR values or confidential compute measurements.
