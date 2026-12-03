#!/usr/bin/env python3
"""Phase 8E.10-GOV.3.1 Batch Commit Consistency & Transactional Rollback Test Suite.

Tests Blocker 3 (GOV3-F03):
Inspects multi-candidate commit consistency under injected failures at every commit boundary.
Verifies that failure at candidate 1, candidate N, or the final candidate results in 100% clean
rollback, leaving zero partial artifacts in destination, and restoring pre-existing folders.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

# Ensure workspace root is in sys.path
sys.path.insert(0, os.path.abspath("."))

from experiments.scratch.phase8e_authoring.authorization_gate import (
    AuthorizationDecisionRecord,
    AuthorizationGate,
    BatchCommitFailedAndRolledBackError,
    DecisionState,
    StagedAuthoringLauncher,
)


def create_test_decision_record(tmp_dir: str, candidate_ids: List[str]) -> Tuple[AuthorizationDecisionRecord, str]:
    plan_path = os.path.join(tmp_dir, "plan.json")
    plan_data = {
        "plan_id": "PLAN-BATCH-COMMIT-TEST",
        "candidates": candidate_ids,
    }
    with open(plan_path, "w", encoding="utf-8") as f:
        json.dump(plan_data, f, indent=2)

    plan_hash = AuthorizationGate.compute_file_sha256(plan_path)

    rec = AuthorizationDecisionRecord(
        authorization_id="AUTH-COMMIT-TEST-01",
        plan_id="PLAN-BATCH-COMMIT-TEST",
        decision_state=DecisionState.AUTHORIZED.value,
        evaluation_timestamp=datetime.now(timezone.utc).isoformat(),
        protocol="Phase-8.2-Hardened",
        protocol_version="1.2.0-PREREGISTERED-LOCKED",
        source_artifact_hashes={plan_path: plan_hash},
        candidate_inventory_hash="DUMMY",
        approved_candidate_count=len(candidate_ids),
        approved_tier_allocation={},
        approved_candidate_ids=candidate_ids,
    )
    return rec, plan_path


def dummy_builder(staged_dir: str, candidate_ids: List[str], payload: str = "fresh_content"):
    for cid in candidate_ids:
        cand_folder = os.path.join(staged_dir, cid)
        os.makedirs(cand_folder, exist_ok=True)
        with open(os.path.join(cand_folder, "data.txt"), "w", encoding="utf-8") as f:
            f.write(f"{payload}:{cid}")


def run_batch_commit_tests() -> Dict[str, Any]:
    test_results: List[Dict[str, Any]] = []

    # -------------------------------------------------------------------------
    # COM-01: Baseline Clean Multi-Candidate Batch Commit
    # -------------------------------------------------------------------------
    tmp_dir = tempfile.mkdtemp(prefix="gov31_com_test_01_")
    try:
        dest_dir = os.path.join(tmp_dir, "candidates")
        gate = AuthorizationGate(workspace_root=tmp_dir)
        launcher = StagedAuthoringLauncher(gate)
        cids = ["p8e-test-01", "p8e-test-02", "p8e-test-03"]
        rec, plan_path = create_test_decision_record(tmp_dir, cids)

        state_before = sorted(os.listdir(dest_dir)) if os.path.exists(dest_dir) else []
        res = launcher.execute_authoring(
            decision_record=rec,
            plan_path=plan_path,
            destination_candidates_dir=dest_dir,
            builder_fn=lambda staged: dummy_builder(staged, cids),
        )
        state_after = sorted(os.listdir(dest_dir))
        passed = (res["status"] == "COMMITTED") and (state_after == cids)
        test_results.append({
            "test_id": "COM-01",
            "scenario": "Clean Multi-Candidate Batch Commit",
            "boundary": "All candidates succeed without failure",
            "state_before": state_before,
            "state_after": state_after,
            "expected_outcome": "ALL_COMMITTED",
            "actual_outcome": "ALL_COMMITTED" if passed else "MISMATCH",
            "passed": passed,
            "classification": "PASS",
        })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # COM-02: Injected Failure on Candidate 1 (First Boundary)
    # -------------------------------------------------------------------------
    tmp_dir = tempfile.mkdtemp(prefix="gov31_com_test_02_")
    try:
        dest_dir = os.path.join(tmp_dir, "candidates")
        gate = AuthorizationGate(workspace_root=tmp_dir)
        launcher = StagedAuthoringLauncher(gate)
        cids = ["p8e-test-01", "p8e-test-02", "p8e-test-03"]
        rec, plan_path = create_test_decision_record(tmp_dir, cids)

        def fail_at_cand1(cid: str, committed: List[str]):
            if cid == "p8e-test-01":
                raise IOError("Injected disk IO failure at candidate 1")

        state_before = sorted(os.listdir(dest_dir)) if os.path.exists(dest_dir) else []
        caught_error = False
        try:
            launcher.execute_authoring(
                decision_record=rec,
                plan_path=plan_path,
                destination_candidates_dir=dest_dir,
                builder_fn=lambda staged: dummy_builder(staged, cids),
                injected_commit_hook=fail_at_cand1,
            )
        except BatchCommitFailedAndRolledBackError as e:
            caught_error = True

        state_after = sorted(os.listdir(dest_dir)) if os.path.exists(dest_dir) else []
        passed = caught_error and (len(state_after) == 0)
        test_results.append({
            "test_id": "COM-02",
            "scenario": "Injected Failure on First Candidate",
            "boundary": "Candidate 1 (first entry in loop)",
            "state_before": state_before,
            "state_after": state_after,
            "expected_outcome": "ROLLED_BACK_ZERO_ARTIFACTS",
            "actual_outcome": "ROLLED_BACK_ZERO_ARTIFACTS" if passed else "FAILED",
            "passed": passed,
            "classification": "PASS",
        })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # COM-03: Injected Failure on Candidate 2 (Midway Boundary)
    # -------------------------------------------------------------------------
    tmp_dir = tempfile.mkdtemp(prefix="gov31_com_test_03_")
    try:
        dest_dir = os.path.join(tmp_dir, "candidates")
        gate = AuthorizationGate(workspace_root=tmp_dir)
        launcher = StagedAuthoringLauncher(gate)
        cids = ["p8e-test-01", "p8e-test-02", "p8e-test-03"]
        rec, plan_path = create_test_decision_record(tmp_dir, cids)

        def fail_at_cand2(cid: str, committed: List[str]):
            if cid == "p8e-test-02":
                # Candidate 1 was already moved to destination!
                assert "p8e-test-01" in committed
                raise PermissionError("Injected permission error midway at candidate 2")

        state_before = sorted(os.listdir(dest_dir)) if os.path.exists(dest_dir) else []
        caught_error = False
        try:
            launcher.execute_authoring(
                decision_record=rec,
                plan_path=plan_path,
                destination_candidates_dir=dest_dir,
                builder_fn=lambda staged: dummy_builder(staged, cids),
                injected_commit_hook=fail_at_cand2,
            )
        except BatchCommitFailedAndRolledBackError:
            caught_error = True

        state_after = sorted(os.listdir(dest_dir)) if os.path.exists(dest_dir) else []
        # Crucial check: Candidate 1 MUST be cleaned up by rollback, leaving 0 files
        passed = caught_error and (len(state_after) == 0)
        test_results.append({
            "test_id": "COM-03",
            "scenario": "Injected Failure Midway at Candidate 2",
            "boundary": "Candidate 2 (candidate 1 already moved)",
            "state_before": state_before,
            "state_after": state_after,
            "expected_outcome": "ROLLED_BACK_ZERO_ARTIFACTS",
            "actual_outcome": "ROLLED_BACK_ZERO_ARTIFACTS" if passed else "ORPHANED_PARTIAL_COMMITS",
            "passed": passed,
            "classification": "PASS",
        })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # COM-04: Injected Failure on Final Candidate (Last Boundary)
    # -------------------------------------------------------------------------
    tmp_dir = tempfile.mkdtemp(prefix="gov31_com_test_04_")
    try:
        dest_dir = os.path.join(tmp_dir, "candidates")
        gate = AuthorizationGate(workspace_root=tmp_dir)
        launcher = StagedAuthoringLauncher(gate)
        cids = ["p8e-test-01", "p8e-test-02", "p8e-test-03"]
        rec, plan_path = create_test_decision_record(tmp_dir, cids)

        def fail_at_cand3(cid: str, committed: List[str]):
            if cid == "p8e-test-03":
                assert "p8e-test-01" in committed
                assert "p8e-test-02" in committed
                raise OSError("Injected quota exhaustion on candidate 3")

        state_before = sorted(os.listdir(dest_dir)) if os.path.exists(dest_dir) else []
        caught_error = False
        try:
            launcher.execute_authoring(
                decision_record=rec,
                plan_path=plan_path,
                destination_candidates_dir=dest_dir,
                builder_fn=lambda staged: dummy_builder(staged, cids),
                injected_commit_hook=fail_at_cand3,
            )
        except BatchCommitFailedAndRolledBackError:
            caught_error = True

        state_after = sorted(os.listdir(dest_dir)) if os.path.exists(dest_dir) else []
        # Candidates 1 and 2 must both be cleaned up
        passed = caught_error and (len(state_after) == 0)
        test_results.append({
            "test_id": "COM-04",
            "scenario": "Injected Failure on Final Candidate 3",
            "boundary": "Candidate 3 (candidates 1 & 2 already moved)",
            "state_before": state_before,
            "state_after": state_after,
            "expected_outcome": "ROLLED_BACK_ZERO_ARTIFACTS",
            "actual_outcome": "ROLLED_BACK_ZERO_ARTIFACTS" if passed else "ORPHANED_PARTIAL_COMMITS",
            "passed": passed,
            "classification": "PASS",
        })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # COM-05: Pre-Existing Directory Collision & Verified Rollback Restoration
    # -------------------------------------------------------------------------
    tmp_dir = tempfile.mkdtemp(prefix="gov31_com_test_05_")
    try:
        dest_dir = os.path.join(tmp_dir, "candidates")
        os.makedirs(dest_dir, exist_ok=True)

        # Create pre-existing candidate folder in destination with original contents
        preexisting_cand = os.path.join(dest_dir, "p8e-test-01")
        os.makedirs(preexisting_cand, exist_ok=True)
        with open(os.path.join(preexisting_cand, "data.txt"), "w", encoding="utf-8") as f:
            f.write("ORIGINAL_PREEXISTING_PAYLOAD")

        state_before = sorted(os.listdir(dest_dir))

        gate = AuthorizationGate(workspace_root=tmp_dir)
        launcher = StagedAuthoringLauncher(gate)
        cids = ["p8e-test-01", "p8e-test-02"]
        rec, plan_path = create_test_decision_record(tmp_dir, cids)

        def fail_at_cand2(cid: str, committed: List[str]):
            if cid == "p8e-test-02":
                raise IOError("Failure on candidate 2 after candidate 1 overwritten")

        caught_error = False
        try:
            launcher.execute_authoring(
                decision_record=rec,
                plan_path=plan_path,
                destination_candidates_dir=dest_dir,
                builder_fn=lambda staged: dummy_builder(staged, cids, payload="NEW_PAYLOAD"),
                injected_commit_hook=fail_at_cand2,
            )
        except BatchCommitFailedAndRolledBackError:
            caught_error = True

        state_after = sorted(os.listdir(dest_dir))
        # Verify pre-existing candidate 1 was restored with its exact ORIGINAL content
        restored_content = open(os.path.join(dest_dir, "p8e-test-01", "data.txt"), "r").read()
        restored_original = (restored_content == "ORIGINAL_PREEXISTING_PAYLOAD")

        passed = caught_error and (state_after == ["p8e-test-01"]) and restored_original
        test_results.append({
            "test_id": "COM-05",
            "scenario": "Pre-Existing Collision & Verified Rollback Restoration",
            "boundary": "Failure midway restores pre-existing candidate bit-for-bit",
            "state_before": state_before,
            "state_after": state_after,
            "restored_content": restored_content,
            "expected_outcome": "PREEXISTING_RESTORED_EXACT",
            "actual_outcome": "PREEXISTING_RESTORED_EXACT" if passed else "CONTENT_LOST_OR_CORRUPT",
            "passed": passed,
            "classification": "PASS",
        })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    report = {
        "suite_name": "Phase 8E.10-GOV.3.1 Batch Commit Consistency & Transactional Rollback Tests",
        "protocol": "Phase-8.2-Hardened",
        "protocol_version": "1.2.0-PREREGISTERED-LOCKED",
        "tests_executed": len(test_results),
        "tests_passed": sum(1 for t in test_results if t["passed"]),
        "tests_failed": sum(1 for t in test_results if not t["passed"]),
        "results": test_results,
    }

    out_path = Path("scratch/phase8e_authoring/reports/phase8e10gov31_batch_commit_tests.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print(f"Executed {len(test_results)} batch commit tests: {report['tests_passed']} passed, {report['tests_failed']} failed.")
    print(f"Results saved to {out_path}")
    return report


if __name__ == "__main__":
    run_batch_commit_tests()
