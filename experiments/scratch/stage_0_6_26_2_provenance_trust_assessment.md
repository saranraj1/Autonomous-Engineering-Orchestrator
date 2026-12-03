# AEO Stage 0.6.26.2 — Provenance Anchor Trust Boundary Assessment

## 1. Executive Summary & Explicit Trust Boundary Classification

This document provides a formal, repository-grounded assessment of the provenance integrity and anchor mechanism in AEO (Autonomous Engineering Orchestrator) Scope A.

**Formal Classification:**
- Provenance Data Structure: `LOCAL_HASH_CHAIN`
- Provenance Anchor Mechanism: `LOCAL_ANCHOR`
- Root of Trust: **Host Process Local Filesystem** (No external hardware attestation or cloud ledger)

The implementation in `src/verification/provenance.py` utilizes canonical JSON serialization and SHA-256 hash chaining over sequential SQLite records (`provenance_events`), paired with a tip digest anchor (`ProvenanceAnchor`).

---

## 2. What the Local Anchor Guarantees (Scope A Assurances)

Under the Scope A threat model (unprivileged Windows execution, single OS user `HPV\tamil`), the `ProvenanceAnchor` and `ProvenanceChainStore` provide verified, fail-closed detection against the following attack and failure modes:

1. **Intermediate Event Modification (Tamper Detection):**
   Modifying any historical event payload or metadata invalidates its canonical SHA-256 digest (`EVENT_DIGEST_MISMATCH`) and breaks the `prev_digest` link of all downstream events (`BROKEN_PREV_DIGEST`).
2. **Intermediate Event Deletion:**
   Deleting a row from within the chain creates a sequence gap (`SEQUENCE_GAP_OR_REORDER`) and an immediate `prev_digest` mismatch on the successor row.
3. **Chain Truncation / Final Event Deletion:**
   Deleting the latest event(s) leaves an internally valid sub-chain, but verification against the previously recorded `ProvenanceAnchor` fails immediately with `ANCHOR_TIP_MISMATCH`.
4. **Event Reordering & Swapping:**
   Transposing events breaks monotonic sequence numbers and hash linkages (`BROKEN_PREV_DIGEST` / `MISSING_PREDECESSOR`).
5. **Partial Hash Recomputation:**
   An adversary modifying a historical row and recomputing only that row's digest fails because all downstream rows retain the old hash as `prev_digest`.
6. **Stale State Rollbacks (Database Snapshot Rollback):**
   Restoring an older SQLite database backup while retaining the latest anchor fails with `ANCHOR_TIP_MISMATCH`.
7. **Stale Anchor Rollbacks:**
   Presenting an older anchor against a newer database fails with `ANCHOR_TIP_MISMATCH`.
8. **Cross-Chain / Cross-Database Substitution:**
   Presenting an anchor derived from an unrelated valid database fails verification against the local database (`ANCHOR_TIP_MISMATCH`).

All 8 detection guarantees were empirically demonstrated on disposable SQLite databases in `tests/test_stage0_6_26_2_provenance_anchor.py` (12/12 tests passed).

---

## 3. What the Local Anchor CANNOT Guarantee (Inherent Scope A Limitations)

The local anchor operates within the standard unprivileged Windows user boundary (`HPV\tamil`). It is essential to state plainly what it **cannot** guarantee:

1. **Same-User Malicious SQLite & Anchor Rewrite (Scenarios 7 & 9):**
   Because both the SQLite database file (`aeo_control_plane.db`) and the local anchor file reside on the local NTFS filesystem under the same user privileges, a malicious process running as `HPV\tamil` with full file write access can rewrite the entire SQLite chain from genesis to tip, recompute all hash digests, and generate a matching `LOCAL_ANCHOR`.
2. **Absence of Hardware Root of Trust:**
   Scope A does NOT implement hardware attestation. There are no TPM 2.0 platform quotes, no Secure Boot measurements, no hardware security module (HSM) private key signatures, and no CPU enclave (e.g. Intel SGX / AMD SEV) isolation.
3. **Absence of Remote / External Cryptographic Notarization:**
   Scope A operates strictly within offline loopback boundaries (`127.0.0.1`). There is no RFC 3161 timestamping authority (TSA), no Transparency Log (e.g. Sigstore Rekor / Certificate Transparency), and no distributed ledger anchoring.
4. **Non-Repudiation Against Local Host Compromise:**
   A local anchor proves *internal structural consistency* and detects unauthorized modifications by non-colluding processes, but cannot provide non-repudiation against an attacker who controls the host storage.

---

## 4. Empirical Attack Matrix (12 Scenarios)

The table below summarizes the 12 controlled attack scenarios evaluated in `tests/test_stage0_6_26_2_provenance_anchor.py`:

| # | Attack Scenario | Mechanism Under Test | Expected Outcome | Empirical Result | Test Name |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | Event payload modification | Canonical JSON + SHA-256 | FAIL closed (`EVENT_DIGEST_MISMATCH`) | PASSED | `test_01_event_payload_modification_detected` |
| 2 | Intermediate event deletion | Monotonic sequence & `prev_digest` | FAIL closed (`SEQUENCE_GAP_OR_REORDER`) | PASSED | `test_02_intermediate_event_deletion_detected` |
| 3 | Final event deletion | Tip digest verification | FAIL closed (`ANCHOR_TIP_MISMATCH`) | PASSED | `test_03_final_event_deletion_detected` |
| 4 | Event reordering | Sequential linkage | FAIL closed (`BROKEN_PREV_DIGEST`) | PASSED | `test_04_event_reordering_detected` |
| 5 | Hash recomputation attack | Downstream parent linkage | FAIL closed (`BROKEN_PREV_DIGEST`) | PASSED | `test_05_hash_recomputation_attack_detected` |
| 6 | Full downstream rewrite | Original tip anchor | FAIL closed (`ANCHOR_TIP_MISMATCH`) | PASSED | `test_06_full_chain_rewrite_detected_by_original_anchor` |
| 7 | Local anchor replacement | New anchor generation | Verifies against forged anchor; Fails against true anchor | PASSED | `test_07_local_anchor_replacement_trust_limitation` |
| 8 | Tip file tampering | Anchor file integrity | FAIL closed (`ANCHOR_TIP_MISMATCH`) | PASSED | `test_08_local_tip_file_tampering_detected` |
| 9 | Combined chain + anchor rewrite | Dual storage rewrite | Demonstrates local storage limit without external root of trust | PASSED | `test_09_combined_rewrite_boundary_documentation` |
| 10 | DB snapshot rollback | Historical tip vs current anchor | FAIL closed (`ANCHOR_TIP_MISMATCH`) | PASSED | `test_10_rollback_to_older_database_snapshot_detected` |
| 11 | Anchor rollback | Current tip vs historical anchor | FAIL closed (`ANCHOR_TIP_MISMATCH`) | PASSED | `test_11_rollback_to_older_anchor_detected` |
| 12 | Cross-chain substitution | Unrelated DB anchor | FAIL closed (`ANCHOR_TIP_MISMATCH`) | PASSED | `test_12_cross_chain_substitution_detected` |

---

## 5. Architectural Recommendation for Scope B (Future)

To advance from `LOCAL_ANCHOR` to an immutable, non-repudiable audit ledger in future stages (Scope B):
1. **Asymmetric Detached Signing:** The Control Plane should sign tip anchors using an isolated, password-protected or OS credential-backed private key.
2. **External Append-Only Notarization:** Periodically commit tip anchors to an external Git commit object in canonical upstream or publish to an RFC 3161 compliant timestamp server.
3. **Hardware Attestation:** In Scope B Linux execution plane, bind dispatch identities to TPM PCR values or confidential compute measurements.
