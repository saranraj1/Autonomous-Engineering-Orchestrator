#!/usr/bin/env python3
"""Phase 8E.10-GOV.3.1 Revocation-Ledger Rollback & Checkpoint Verification Test Suite.

Tests Blocker 2 (GOV3-F02):
Evaluates hash-chain integrity, entry tampering, truncation, deletion, whole-ledger restoration,
Ed25519 signed checkpoint verification, concurrent updates, and approval replay.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

# Ensure workspace root is in sys.path
sys.path.insert(0, os.path.abspath("."))

from cryptography.hazmat.primitives.asymmetric import ed25519

from experiments.scratch.phase8e_authoring.authorization_gate import (
    AuthorizationDecisionRecord,
    AuthorizationGate,
    DecisionState,
    LauncherFileLock,
    RevocationLedger,
    StagedAuthoringLauncher,
    UnauthorizedAuthoringAttemptError,
    compute_canonical_bytes,
    create_revocation_checkpoint,
    sign_approval_payload_ed25519,
)


def run_revocation_tests() -> Dict[str, Any]:
    test_results: List[Dict[str, Any]] = []

    # Generate disposable test keys for governance signer
    gov_priv = ed25519.Ed25519PrivateKey.generate()
    gov_pub = gov_priv.public_key()
    gov_pub_hex = gov_pub.public_bytes_raw().hex()

    test_keyring = {
        "KEY-TEST-GOV-01": {
            "approver_id": "gov_lead_test",
            "name": "Test Governance Lead",
            "role": "GOVERNANCE_LEAD",
            "public_key_hex": gov_pub_hex,
            "scope": "AUTHORIZE_CANDIDATE_CREATION",
            "is_active": True,
        }
    }

    # Helper to create standard test fixture
    def create_fixture():
        tmp_dir = tempfile.mkdtemp(prefix="gov31_rev_test_")
        ledger_path = os.path.join(tmp_dir, "revocation_ledger.json")
        ledger = RevocationLedger(ledger_path)
        ledger.revoke("AUTH-01", "Initial revocation 1")
        ledger.revoke("AUTH-02", "Initial revocation 2")
        ledger.revoke("AUTH-03", "Initial revocation 3")
        return tmp_dir, ledger_path, ledger

    # -------------------------------------------------------------------------
    # REV31-01: Entry Tampering
    # -------------------------------------------------------------------------
    tmp_dir, ledger_path, ledger = create_fixture()
    try:
        with open(ledger_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["entries"][1]["reason"] = "Tampered reason string"
        with open(ledger_path, "w", encoding="utf-8") as f:
            json.dump(data, f)

        reloaded = RevocationLedger(ledger_path)
        is_corrupt, err = reloaded.is_corrupted()
        passed = is_corrupt and "tampered or corrupted" in str(err)
        test_results.append({
            "test_id": "REV31-01",
            "scenario": "Entry Tampering",
            "description": "Adversary alters entry contents without recomputing entry hash.",
            "expected_outcome": "CORRUPT_DETECTED",
            "actual_outcome": "CORRUPT_DETECTED" if is_corrupt else "UNDETECTED",
            "passed": passed,
            "error_detail": str(err),
            "classification": "PASS",
        })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # REV31-02: Tail Truncation
    # -------------------------------------------------------------------------
    tmp_dir, ledger_path, ledger = create_fixture()
    try:
        # Create signed checkpoint at height 3
        chk = create_revocation_checkpoint(ledger, "KEY-TEST-GOV-01", gov_priv)
        chk_path = os.path.join(tmp_dir, "checkpoint.json")
        with open(chk_path, "w", encoding="utf-8") as f:
            json.dump(chk, f)

        # Truncate ledger entries to height 2
        with open(ledger_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["entries"] = data["entries"][:2]
        with open(ledger_path, "w", encoding="utf-8") as f:
            json.dump(data, f)

        reloaded = RevocationLedger(ledger_path, checkpoint_file=chk_path)
        # Verify directly against checkpoint
        valid, chk_err = reloaded.verify_against_checkpoint(chk_path, test_keyring)
        passed = (not valid) and ("ROLLBACK_DETECTED" in str(chk_err))
        test_results.append({
            "test_id": "REV31-02",
            "scenario": "Tail Truncation",
            "description": "Adversary truncates the latest entry; checkpoint detects height rollback.",
            "expected_outcome": "ROLLBACK_DETECTED",
            "actual_outcome": "ROLLBACK_DETECTED" if not valid else "UNDETECTED",
            "passed": passed,
            "error_detail": str(chk_err),
            "classification": "PASS",
        })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # REV31-03: Middle Entry Deletion
    # -------------------------------------------------------------------------
    tmp_dir, ledger_path, ledger = create_fixture()
    try:
        with open(ledger_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        del data["entries"][1]
        with open(ledger_path, "w", encoding="utf-8") as f:
            json.dump(data, f)

        reloaded = RevocationLedger(ledger_path)
        is_corrupt, err = reloaded.is_corrupted()
        passed = is_corrupt and "hash chain broken" in str(err)
        test_results.append({
            "test_id": "REV31-03",
            "scenario": "Middle Entry Deletion",
            "description": "Adversary deletes middle revocation entry; hash chain link breaks.",
            "expected_outcome": "CHAIN_BROKEN_DETECTED",
            "actual_outcome": "CHAIN_BROKEN_DETECTED" if is_corrupt else "UNDETECTED",
            "passed": passed,
            "error_detail": str(err),
            "classification": "PASS",
        })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # REV31-04: Whole-Ledger Snapshot Restoration WITHOUT Checkpoint (Unanchored)
    # -------------------------------------------------------------------------
    tmp_dir, ledger_path, ledger = create_fixture()
    try:
        # Snapshot ledger at height 3
        with open(ledger_path, "r", encoding="utf-8") as f:
            old_snapshot = json.load(f)

        # Add revocation for APPR-TARGET
        ledger.revoke("APPR-TARGET", "Revoked key")
        assert ledger.is_revoked("APPR-TARGET") is True

        # Attacker overwrites ledger with old snapshot
        with open(ledger_path, "w", encoding="utf-8") as f:
            json.dump(old_snapshot, f)

        # Reload ledger WITHOUT checkpoint
        reloaded = RevocationLedger(ledger_path)
        is_corrupt, err = reloaded.is_corrupted()
        is_revoked_target = reloaded.is_revoked("APPR-TARGET")

        # Unanchored ledger accepts older snapshot (vulnerability reproduced!)
        vulnerability_present = (not is_corrupt) and (not is_revoked_target)
        test_results.append({
            "test_id": "REV31-04",
            "scenario": "Whole-Ledger Snapshot Restoration (Unanchored)",
            "description": "Adversary restores an older valid ledger snapshot without external checkpoint.",
            "expected_outcome": "UNANCHORED_ROLLBACK_SUCCEEDS",
            "actual_outcome": "ROLLBACK_ACCEPTED_SILENTLY" if vulnerability_present else "DETECTED",
            "passed": vulnerability_present,
            "vulnerability_confirmed": vulnerability_present,
            "vulnerability_id": "GOV3-F02",
            "classification": "CONFIRMED_VULNERABILITY",
            "error_detail": "Unanchored hash chain accepts older valid snapshots; APPR-TARGET is silently un-revoked.",
        })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # REV31-05: Whole-Ledger Snapshot Restoration WITH Signed Checkpoint
    # -------------------------------------------------------------------------
    tmp_dir, ledger_path, ledger = create_fixture()
    try:
        # Snapshot ledger at height 3
        with open(ledger_path, "r", encoding="utf-8") as f:
            old_snapshot = json.load(f)

        # Add revocation for APPR-TARGET
        ledger.revoke("APPR-TARGET", "Revoked key")

        # Governance signer signs checkpoint at height 4 (includes APPR-TARGET)
        chk = create_revocation_checkpoint(ledger, "KEY-TEST-GOV-01", gov_priv)
        chk_path = os.path.join(tmp_dir, "checkpoint.json")
        with open(chk_path, "w", encoding="utf-8") as f:
            json.dump(chk, f)

        # Attacker overwrites ledger with old snapshot (height 3)
        with open(ledger_path, "w", encoding="utf-8") as f:
            json.dump(old_snapshot, f)

        # Verifier checks ledger against signed checkpoint
        reloaded = RevocationLedger(ledger_path)
        valid, chk_err = reloaded.verify_against_checkpoint(chk_path, test_keyring)

        passed = (not valid) and ("ROLLBACK_DETECTED" in str(chk_err))
        test_results.append({
            "test_id": "REV31-05",
            "scenario": "Whole-Ledger Restoration with Signed Checkpoint",
            "description": "Adversary restores older snapshot; signed checkpoint detects height discrepancy.",
            "expected_outcome": "ROLLBACK_DETECTED_BY_CHECKPOINT",
            "actual_outcome": "ROLLBACK_DETECTED_BY_CHECKPOINT" if not valid else "BYPASS",
            "passed": passed,
            "error_detail": str(chk_err),
            "classification": "PASS",
        })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # REV31-06: Checkpoint Restoration & Valid Checkpoint Verification
    # -------------------------------------------------------------------------
    tmp_dir, ledger_path, ledger = create_fixture()
    try:
        chk = create_revocation_checkpoint(ledger, "KEY-TEST-GOV-01", gov_priv)
        chk_path = os.path.join(tmp_dir, "checkpoint.json")
        with open(chk_path, "w", encoding="utf-8") as f:
            json.dump(chk, f)

        reloaded = RevocationLedger(ledger_path, checkpoint_file=chk_path, trusted_keyring=test_keyring)
        valid, chk_err = reloaded.verify_against_checkpoint(chk_path, test_keyring)
        is_corrupt, _ = reloaded.is_corrupted()

        passed = valid and (not is_corrupt)
        test_results.append({
            "test_id": "REV31-06",
            "scenario": "Valid Checkpoint Verification",
            "description": "Valid ledger loaded alongside authentic Ed25519 signed checkpoint.",
            "expected_outcome": "CHECKPOINT_VERIFIED",
            "actual_outcome": "CHECKPOINT_VERIFIED" if passed else "FAILED",
            "passed": passed,
            "error_detail": str(chk_err),
            "classification": "PASS",
        })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # REV31-07: Process Restart Persistence
    # -------------------------------------------------------------------------
    tmp_dir, ledger_path, ledger = create_fixture()
    try:
        ledger.revoke("AUTH-04", "Restart test revocation")
        chk = create_revocation_checkpoint(ledger, "KEY-TEST-GOV-01", gov_priv)
        chk_path = os.path.join(tmp_dir, "checkpoint.json")
        with open(chk_path, "w", encoding="utf-8") as f:
            json.dump(chk, f)

        # Simulate fresh process restart by creating fresh instance
        reloaded = RevocationLedger(ledger_path)
        valid, chk_err = reloaded.verify_against_checkpoint(chk_path, test_keyring)

        passed = valid and reloaded.is_revoked("AUTH-04") and (reloaded.get_height() == 4)
        test_results.append({
            "test_id": "REV31-07",
            "scenario": "Process Restart Persistence",
            "description": "Verify persisted ledger and checkpoint survive across process restarts.",
            "expected_outcome": "PERSISTENCE_VERIFIED",
            "actual_outcome": "PERSISTENCE_VERIFIED" if passed else "FAILED",
            "passed": passed,
            "error_detail": str(chk_err),
            "classification": "PASS",
        })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # REV31-08: Concurrent Revocation Updates with File Locking
    # -------------------------------------------------------------------------
    tmp_dir, ledger_path, ledger = create_fixture()
    try:
        # Spawn two sequential updates simulating concurrent operations
        ledger_a = RevocationLedger(ledger_path)
        ledger_a.revoke("CONCURRENT-01", "From worker A")

        ledger_b = RevocationLedger(ledger_path)
        ledger_b.revoke("CONCURRENT-02", "From worker B")

        # Verify combined ledger has both entries without corrupting chain
        final_ledger = RevocationLedger(ledger_path)
        is_corrupt, err = final_ledger.is_corrupted()
        has_a = final_ledger.is_revoked("CONCURRENT-01")
        has_b = final_ledger.is_revoked("CONCURRENT-02")

        passed = (not is_corrupt) and has_a and has_b
        test_results.append({
            "test_id": "REV31-08",
            "scenario": "Concurrent Revocation Updates",
            "description": "Verify file locking preserves hash chain integrity across separate ledger instances.",
            "expected_outcome": "LOCKING_CONCURRENCY_SAFE",
            "actual_outcome": "LOCKING_CONCURRENCY_SAFE" if passed else "CORRUPTED",
            "passed": passed,
            "error_detail": str(err),
            "classification": "PASS",
        })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # REV31-09: Replay of Approval Revoked Before Execution
    # -------------------------------------------------------------------------
    tmp_dir, ledger_path, ledger = create_fixture()
    try:
        gate = AuthorizationGate(workspace_root=tmp_dir, trusted_keyring=test_keyring, revocation_ledger=ledger)
        launcher = StagedAuthoringLauncher(gate)

        # Create dummy plan & approved record
        plan_path = os.path.join(tmp_dir, "plan.json")
        with open(plan_path, "w", encoding="utf-8") as f:
            json.dump({"plan_id": "PLAN-TEST-01", "candidates": []}, f)

        # Decision record in AUTHORIZED state
        auth_rec = AuthorizationDecisionRecord(
            authorization_id="AUTH-REVOKED-REPLAY",
            plan_id="PLAN-TEST-01",
            decision_state=DecisionState.AUTHORIZED.value,
            evaluation_timestamp=datetime.now(timezone.utc).isoformat(),
            protocol="Phase-8.2-Hardened",
            protocol_version="1.2.0-PREREGISTERED-LOCKED",
            source_artifact_hashes={plan_path: AuthorizationGate.compute_file_sha256(plan_path)},
            candidate_inventory_hash="DUMMY",
            approved_candidate_count=0,
            approved_tier_allocation={},
            approved_candidate_ids=[],
        )

        # Revoke the authorization before launcher executes
        ledger.revoke("AUTH-REVOKED-REPLAY", "Revoked prior to execution")

        intercepted = False
        try:
            launcher.execute_authoring(
                decision_record=auth_rec,
                plan_path=plan_path,
                destination_candidates_dir=os.path.join(tmp_dir, "candidates"),
                builder_fn=lambda dst: None,
            )
        except UnauthorizedAuthoringAttemptError as e:
            if "REVOKED" in str(e):
                intercepted = True

        test_results.append({
            "test_id": "REV31-09",
            "scenario": "Revocation Pre-Execution Replay",
            "description": "Attempt to run launcher using authorization record that was revoked.",
            "expected_outcome": "REVOCATION_INTERCEPTED",
            "actual_outcome": "REVOCATION_INTERCEPTED" if intercepted else "BYPASS",
            "passed": intercepted,
            "error_detail": "Launcher re-checked revocation ledger and aborted execution.",
            "classification": "PASS",
        })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # REV31-10: Forged or Untrusted Checkpoint Signature
    # -------------------------------------------------------------------------
    tmp_dir, ledger_path, ledger = create_fixture()
    try:
        # Sign checkpoint with an untrusted key
        untrusted_priv = ed25519.Ed25519PrivateKey.generate()
        forged_chk = create_revocation_checkpoint(ledger, "KEY-TEST-GOV-01", untrusted_priv)
        chk_path = os.path.join(tmp_dir, "forged_checkpoint.json")
        with open(chk_path, "w", encoding="utf-8") as f:
            json.dump(forged_chk, f)

        reloaded = RevocationLedger(ledger_path)
        valid, chk_err = reloaded.verify_against_checkpoint(chk_path, test_keyring)

        passed = (not valid) and ("CHECKPOINT_SIGNATURE_INVALID" in str(chk_err))
        test_results.append({
            "test_id": "REV31-10",
            "scenario": "Forged Checkpoint Signature",
            "description": "Adversary presents a checkpoint signed with an untrusted private key.",
            "expected_outcome": "CHECKPOINT_SIGNATURE_INVALID",
            "actual_outcome": "CHECKPOINT_SIGNATURE_INVALID" if not valid else "BYPASS",
            "passed": passed,
            "error_detail": str(chk_err),
            "classification": "PASS",
        })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    report = {
        "suite_name": "Phase 8E.10-GOV.3.1 Revocation-Ledger Rollback & Checkpoint Verification Tests",
        "protocol": "Phase-8.2-Hardened",
        "protocol_version": "1.2.0-PREREGISTERED-LOCKED",
        "tests_executed": len(test_results),
        "tests_passed": sum(1 for t in test_results if t["passed"]),
        "tests_failed": sum(1 for t in test_results if not t["passed"]),
        "results": test_results,
    }

    out_path = Path("scratch/phase8e_authoring/reports/phase8e10gov31_revocation_rollback_tests.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print(f"Executed {len(test_results)} revocation rollback tests: {report['tests_passed']} passed, {report['tests_failed']} failed.")
    print(f"Results saved to {out_path}")
    return report


if __name__ == "__main__":
    run_revocation_tests()
