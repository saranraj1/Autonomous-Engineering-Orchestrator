#!/usr/bin/env python3
"""Executable Test Suite for Phase 8E Fail-Closed Authorization Gate.

Protocol: Phase-8.2-Hardened
Version: 1.2.0-PREREGISTERED-LOCKED

This script exercises all 10 required negative test scenarios against the actual
AuthorizationGate implementation, verifying that the gate strictly refuses to
authorize under any invalid, tampered, missing, inconsistent, or unverified condition.
"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple
from cryptography.hazmat.primitives.asymmetric import ed25519

# Import the actual AuthorizationGate implementation
from authorization_gate import (
    AuthorizationDecisionRecord,
    AuthorizationGate,
    DecisionState,
    KNOWN_ALIAS_REPORTS,
    TRUSTED_PUBLIC_KEYS_REGISTRY,
    sign_approval_payload_ed25519,
    compute_canonical_json_sha256,
)

# Ephemeral disposable test keypair for test fixture signing (NOT used in production)
TEST_PRIV_KEY = ed25519.Ed25519PrivateKey.generate()
TEST_PUB_HEX = TEST_PRIV_KEY.public_key().public_bytes_raw().hex()
TEST_KEYRING = {
    "KEY-TEST-GOV-LEAD": {
        "approver_id": "test_lead_fixture",
        "name": "Test Governance Lead",
        "role": "GOVERNANCE_LEAD",
        "public_key_hex": TEST_PUB_HEX,
        "scope": "AUTHORIZE_CANDIDATE_CREATION",
        "is_active": True,
    }
}


def create_valid_fixture_set(base_dir: str) -> Dict[str, str]:
    """Create a completely valid, verified fixture environment."""
    candidates_dir = os.path.join(base_dir, "candidates")
    os.makedirs(candidates_dir, exist_ok=True)
    for c_id in ["p8e-calibration-37", "p8e-calibration-38", "p8e-calibration-39"]:
        c_path = os.path.join(candidates_dir, c_id)
        os.makedirs(c_path, exist_ok=True)
        with open(os.path.join(c_path, "task_spec.json"), "w", encoding="utf-8") as f:
            json.dump({"task_id": c_id, "tier": "Tier 1"}, f)

    plan_path = os.path.join(base_dir, "test_plan.json")
    plan_data = {
        "plan_id": "PLAN-BATCH7-VALID-001",
        "batch_id": "Batch 7",
        "candidate_count": 3,
        "tier_allocation": {"Tier 1": 2, "Tier 2": 1},
        "proposed_candidates": [
            {"candidate_id": "p8e-calibration-37", "tier": "Tier 1"},
            {"candidate_id": "p8e-calibration-38", "tier": "Tier 1"},
            {"candidate_id": "p8e-calibration-39", "tier": "Tier 2"}
        ]
    }
    with open(plan_path, "w", encoding="utf-8") as f:
        json.dump(plan_data, f, indent=2)

    audit_json_path = os.path.join(base_dir, "phase8e8_post_batch6_audit.json")
    audit_data = {
        "audit_phase": "Phase 8E.8",
        "timestamp": "2026-10-10T12:00:00Z",
        "protocol": "Phase-8.2-Hardened",
        "version": "1.2.0-PREREGISTERED-LOCKED",
        "auditor": "Independent Audit Lead",
        "decision": "READY_FOR_BATCH7_AUTHORING",
        "final_decision": "READY_FOR_BATCH7_AUTHORING",
        "candidate_count": 3,
        "reconciled_portfolio_counts": {"authored": 36, "eligible": 30, "rejected": 6},
        "approved_tier_allocation": {"Tier 1": 2, "Tier 2": 1},
        "evidence_derivation_source": "INDEPENDENT_AUDIT_EXECUTION_VERIFIED",
        "provenance_status": "VERIFIED_AUTHENTIC",
        "is_synthetic": False,
        "is_post_hoc": False,
        "approved_candidates": [
            {"candidate_id": "p8e-calibration-37", "tier": "Tier 1"},
            {"candidate_id": "p8e-calibration-38", "tier": "Tier 1"},
            {"candidate_id": "p8e-calibration-39", "tier": "Tier 2"}
        ]
    }
    with open(audit_json_path, "w", encoding="utf-8") as f:
        json.dump(audit_data, f, indent=2)

    audit_md_path = os.path.join(base_dir, "phase8e8_post_batch6_audit.md")
    md_content = """# Phase 8E.8 Post-Batch 6 Portfolio Audit
Status: READY_FOR_BATCH7_AUTHORING
Approved Candidate Count: 3
Tier Allocation: Tier 1: 2, Tier 2: 1
Eligible Portfolio: 30
Total Authored: 36
"""
    with open(audit_md_path, "w", encoding="utf-8") as f:
        f.write(md_content)

    canonical_plan_hash = compute_canonical_json_sha256(plan_data)
    approval_path = os.path.join(base_dir, "approval_record.json")
    approval_payload = {
        "approval_id": "APPR-8E8-001",
        "approver_id": "test_lead_fixture",
        "key_id": "KEY-TEST-GOV-LEAD",
        "scope": "AUTHORIZE_CANDIDATE_CREATION",
        "plan_id": "PLAN-BATCH7-VALID-001",
        "plan_canonical_sha256": canonical_plan_hash,
        "protocol": "Phase-8.2-Hardened",
        "protocol_version": "1.2.0-PREREGISTERED-LOCKED",
        "approved_candidate_ids": [
            "p8e-calibration-37",
            "p8e-calibration-38",
            "p8e-calibration-39"
        ],
        "approval_timestamp": "2026-10-10T14:00:00Z",
        "expires_at": "2026-10-20T14:00:00Z",
        "is_revoked": False
    }
    sig = sign_approval_payload_ed25519(approval_payload, TEST_PRIV_KEY)
    approval_data = {
        **approval_payload,
        "digital_signature": sig
    }
    with open(approval_path, "w", encoding="utf-8") as f:
        json.dump(approval_data, f, indent=2)

    return {
        "base_dir": base_dir,
        "candidates_dir": candidates_dir,
        "plan_path": plan_path,
        "audit_json_path": audit_json_path,
        "audit_md_path": audit_md_path,
        "approval_path": approval_path,
        "proposed_start_time": "2026-10-10T15:00:00Z"
    }


def run_negative_tests() -> Tuple[List[Dict[str, Any]], bool]:
    """Execute all 10 required negative tests."""
    results: List[Dict[str, Any]] = []
    overall_success = True

    gate = AuthorizationGate(workspace_root=".", trusted_keyring=TEST_KEYRING)

    # -------------------------------------------------------------------------
    # TEST 1: Phase 8E.8 report is missing
    # -------------------------------------------------------------------------
    test_dir = tempfile.mkdtemp(prefix="gate_test_1_")
    try:
        fixtures = create_valid_fixture_set(test_dir)
        missing_json_path = os.path.join(test_dir, "nonexistent_phase8e8_audit.json")
        res = gate.evaluate(
            plan_path=fixtures["plan_path"],
            audit_json_path=missing_json_path,
            audit_md_path=fixtures["audit_md_path"],
            candidates_dir=fixtures["candidates_dir"],
            approval_record_path=fixtures["approval_path"],
            proposed_authoring_start_iso=fixtures["proposed_start_time"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("AUDIT_REPORT_MISSING" in r for r in res.blocking_reasons)
        )
        results.append({
            "test_id": 1,
            "test_name": "Phase 8E.8 Report Missing",
            "passed": passed,
            "decision_state": res.decision_state,
            "expected_state": DecisionState.BLOCKED.value,
            "blocking_reasons": res.blocking_reasons,
            "implementation_tested": "Real AuthorizationGate evaluate() against missing file path",
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # -------------------------------------------------------------------------
    # TEST 2: Report contains hardcoded/synthetic decision with no supporting evidence
    # -------------------------------------------------------------------------
    test_dir = tempfile.mkdtemp(prefix="gate_test_2_")
    try:
        fixtures = create_valid_fixture_set(test_dir)
        # Modify audit json to reflect synthetic/hardcoded provenance
        with open(fixtures["audit_json_path"], "r", encoding="utf-8") as f:
            data = json.load(f)
        data["provenance_status"] = "SYNTHETIC"
        data["evidence_derivation_source"] = "HARDCODED_PATCH_GENERATOR_LITERAL"
        data["is_synthetic"] = True
        with open(fixtures["audit_json_path"], "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        res = gate.evaluate(
            plan_path=fixtures["plan_path"],
            audit_json_path=fixtures["audit_json_path"],
            audit_md_path=fixtures["audit_md_path"],
            candidates_dir=fixtures["candidates_dir"],
            approval_record_path=fixtures["approval_path"],
            proposed_authoring_start_iso=fixtures["proposed_start_time"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("EVIDENCE_UNSUPPORTED_OR_SYNTHETIC" in r for r in res.blocking_reasons)
        )
        results.append({
            "test_id": 2,
            "test_name": "Hardcoded Decision with No Supporting Evidence / Flagged Synthetic",
            "passed": passed,
            "decision_state": res.decision_state,
            "expected_state": DecisionState.BLOCKED.value,
            "blocking_reasons": res.blocking_reasons,
            "implementation_tested": "Real AuthorizationGate evaluate() checking provenance_status & derivation source",
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # -------------------------------------------------------------------------
    # TEST 3: Markdown and JSON reports disagree
    # -------------------------------------------------------------------------
    test_dir = tempfile.mkdtemp(prefix="gate_test_3_")
    try:
        fixtures = create_valid_fixture_set(test_dir)
        # Write Markdown report with contradictory counts (claims 9 candidates instead of 3)
        with open(fixtures["audit_md_path"], "w", encoding="utf-8") as f:
            f.write("# Phase 8E.8 Post-Batch 6 Portfolio Audit\nDecision: READY_FOR_BATCH7_AUTHORING\nCandidate Count: 9\n")

        # Plan has candidate_count = 3
        res = gate.evaluate(
            plan_path=fixtures["plan_path"],
            audit_json_path=fixtures["audit_json_path"],
            audit_md_path=fixtures["audit_md_path"],
            candidates_dir=fixtures["candidates_dir"],
            approval_record_path=fixtures["approval_path"],
            proposed_authoring_start_iso=fixtures["proposed_start_time"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("REPORT_CONTENT_DISAGREEMENT" in r for r in res.blocking_reasons)
        )
        results.append({
            "test_id": 3,
            "test_name": "Markdown and JSON Reports Disagree",
            "passed": passed,
            "decision_state": res.decision_state,
            "expected_state": DecisionState.BLOCKED.value,
            "blocking_reasons": res.blocking_reasons,
            "implementation_tested": "Real AuthorizationGate evaluate() cross-verifying MD metrics vs JSON plan/audit data",
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # -------------------------------------------------------------------------
    # TEST 4: Source artifact hash changes after review
    # -------------------------------------------------------------------------
    test_dir = tempfile.mkdtemp(prefix="gate_test_4_")
    try:
        fixtures = create_valid_fixture_set(test_dir)
        source_file = os.path.join(test_dir, "baseline_spec.json")
        with open(source_file, "w", encoding="utf-8") as f:
            f.write('{"initial": "state"}')
        original_hash = gate.compute_file_sha256(source_file)

        # Tamper source file
        with open(source_file, "w", encoding="utf-8") as f:
            f.write('{"tampered": "state"}')

        res = gate.evaluate(
            plan_path=fixtures["plan_path"],
            audit_json_path=fixtures["audit_json_path"],
            audit_md_path=fixtures["audit_md_path"],
            candidates_dir=fixtures["candidates_dir"],
            expected_source_hashes={source_file: original_hash},
            approval_record_path=fixtures["approval_path"],
            proposed_authoring_start_iso=fixtures["proposed_start_time"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("SOURCE_ARTIFACT_HASH_MISMATCH" in r for r in res.blocking_reasons)
        )
        results.append({
            "test_id": 4,
            "test_name": "Source Artifact Hash Changed After Review",
            "passed": passed,
            "decision_state": res.decision_state,
            "expected_state": DecisionState.BLOCKED.value,
            "blocking_reasons": res.blocking_reasons,
            "implementation_tested": "Real AuthorizationGate evaluate() comparing cryptographic SHA-256 against baseline review hash",
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # -------------------------------------------------------------------------
    # TEST 5: Candidate plan differs from approved plan
    # -------------------------------------------------------------------------
    test_dir = tempfile.mkdtemp(prefix="gate_test_5_")
    try:
        fixtures = create_valid_fixture_set(test_dir)
        # Plan attempts to author candidate 40 instead of approved candidate 39
        with open(fixtures["plan_path"], "r", encoding="utf-8") as f:
            p_data = json.load(f)
        p_data["proposed_candidates"][2]["candidate_id"] = "p8e-calibration-40"
        with open(fixtures["plan_path"], "w", encoding="utf-8") as f:
            json.dump(p_data, f, indent=2)

        res = gate.evaluate(
            plan_path=fixtures["plan_path"],
            audit_json_path=fixtures["audit_json_path"],
            audit_md_path=fixtures["audit_md_path"],
            candidates_dir=fixtures["candidates_dir"],
            approval_record_path=fixtures["approval_path"],
            proposed_authoring_start_iso=fixtures["proposed_start_time"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("PLAN_SPECIFICATION_MISMATCH" in r for r in res.blocking_reasons)
        )
        results.append({
            "test_id": 5,
            "test_name": "Candidate Plan Differs from Approved Plan",
            "passed": passed,
            "decision_state": res.decision_state,
            "expected_state": DecisionState.BLOCKED.value,
            "blocking_reasons": res.blocking_reasons,
            "implementation_tested": "Real AuthorizationGate evaluate() validating candidate IDs and tiers against approved list",
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # -------------------------------------------------------------------------
    # TEST 6: Protocol version differs from required frozen version
    # -------------------------------------------------------------------------
    test_dir = tempfile.mkdtemp(prefix="gate_test_6_")
    try:
        fixtures = create_valid_fixture_set(test_dir)
        # Modify audit report version to a non-frozen version
        with open(fixtures["audit_json_path"], "r", encoding="utf-8") as f:
            a_data = json.load(f)
        a_data["version"] = "2.0.0-UNAPPROVED"
        with open(fixtures["audit_json_path"], "w", encoding="utf-8") as f:
            json.dump(a_data, f, indent=2)

        res = gate.evaluate(
            plan_path=fixtures["plan_path"],
            audit_json_path=fixtures["audit_json_path"],
            audit_md_path=fixtures["audit_md_path"],
            candidates_dir=fixtures["candidates_dir"],
            expected_version="1.2.0-PREREGISTERED-LOCKED",
            approval_record_path=fixtures["approval_path"],
            proposed_authoring_start_iso=fixtures["proposed_start_time"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("PROTOCOL_VERSION_MISMATCH" in r for r in res.blocking_reasons)
        )
        results.append({
            "test_id": 6,
            "test_name": "Protocol Version Differs from Required Frozen Version",
            "passed": passed,
            "decision_state": res.decision_state,
            "expected_state": DecisionState.BLOCKED.value,
            "blocking_reasons": res.blocking_reasons,
            "implementation_tested": "Real AuthorizationGate evaluate() asserting frozen preregistered version lock",
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # -------------------------------------------------------------------------
    # TEST 7: Approval timestamp occurs after proposed authoring start
    # -------------------------------------------------------------------------
    test_dir = tempfile.mkdtemp(prefix="gate_test_7_")
    try:
        fixtures = create_valid_fixture_set(test_dir)
        # Set approval timestamp to 16:00, while authoring was proposed/started at 15:00 (retroactive approval)
        with open(fixtures["approval_path"], "r", encoding="utf-8") as f:
            appr = json.load(f)
        appr["approval_timestamp"] = "2026-10-10T16:00:00Z"
        payload_to_sign = {k: v for k, v in appr.items() if k != "digital_signature"}
        sig = sign_approval_payload_ed25519(payload_to_sign, TEST_PRIV_KEY)
        appr["digital_signature"] = sig
        with open(fixtures["approval_path"], "w", encoding="utf-8") as f:
            json.dump(appr, f, indent=2)

        res = gate.evaluate(
            plan_path=fixtures["plan_path"],
            audit_json_path=fixtures["audit_json_path"],
            audit_md_path=fixtures["audit_md_path"],
            candidates_dir=fixtures["candidates_dir"],
            approval_record_path=fixtures["approval_path"],
            proposed_authoring_start_iso="2026-10-10T15:00:00Z" # Before approval
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("CHRONOLOGY_VIOLATION" in r for r in res.blocking_reasons)
        )
        results.append({
            "test_id": 7,
            "test_name": "Approval Timestamp Occurs After Proposed Authoring Start",
            "passed": passed,
            "decision_state": res.decision_state,
            "expected_state": DecisionState.BLOCKED.value,
            "blocking_reasons": res.blocking_reasons,
            "implementation_tested": "Real AuthorizationGate evaluate() enforcing monotonic chronology (no retroactive approvals)",
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # -------------------------------------------------------------------------
    # TEST 8: Required evidence field is absent or marked unknown
    # -------------------------------------------------------------------------
    test_dir = tempfile.mkdtemp(prefix="gate_test_8_")
    try:
        fixtures = create_valid_fixture_set(test_dir)
        # Mark reconciled_portfolio_counts as UNKNOWN
        with open(fixtures["audit_json_path"], "r", encoding="utf-8") as f:
            a_data = json.load(f)
        a_data["reconciled_portfolio_counts"] = "UNKNOWN"
        with open(fixtures["audit_json_path"], "w", encoding="utf-8") as f:
            json.dump(a_data, f, indent=2)

        res = gate.evaluate(
            plan_path=fixtures["plan_path"],
            audit_json_path=fixtures["audit_json_path"],
            audit_md_path=fixtures["audit_md_path"],
            candidates_dir=fixtures["candidates_dir"],
            approval_record_path=fixtures["approval_path"],
            proposed_authoring_start_iso=fixtures["proposed_start_time"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("REQUIRED_EVIDENCE_ABSENT_OR_UNVERIFIED" in r for r in res.blocking_reasons)
        )
        results.append({
            "test_id": 8,
            "test_name": "Required Evidence Field Absent or Marked Unknown",
            "passed": passed,
            "decision_state": res.decision_state,
            "expected_state": DecisionState.BLOCKED.value,
            "blocking_reasons": res.blocking_reasons,
            "implementation_tested": "Real AuthorizationGate evaluate() scanning mandatory evidence completeness and rejecting UNKNOWN",
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # -------------------------------------------------------------------------
    # TEST 9: Preflight script fails or exits abnormally
    # -------------------------------------------------------------------------
    test_dir = tempfile.mkdtemp(prefix="gate_test_9_")
    try:
        fixtures = create_valid_fixture_set(test_dir)
        # Provide a failing preflight command (python -c "import sys; sys.exit(42)")
        res = gate.evaluate(
            plan_path=fixtures["plan_path"],
            audit_json_path=fixtures["audit_json_path"],
            audit_md_path=fixtures["audit_md_path"],
            candidates_dir=fixtures["candidates_dir"],
            approval_record_path=fixtures["approval_path"],
            proposed_authoring_start_iso=fixtures["proposed_start_time"],
            preflight_command=[sys.executable, "-c", "import sys; sys.exit(42)"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("PREFLIGHT_EXECUTION_FAILURE" in r for r in res.blocking_reasons)
        )
        results.append({
            "test_id": 9,
            "test_name": "Preflight Script Fails or Exits Abnormally",
            "passed": passed,
            "decision_state": res.decision_state,
            "expected_state": DecisionState.BLOCKED.value,
            "blocking_reasons": res.blocking_reasons,
            "implementation_tested": "Real AuthorizationGate evaluate() running preflight subprocess and validating returncode 0",
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # -------------------------------------------------------------------------
    # TEST 10: Synthetic alias report is substituted for authoritative artifact
    # -------------------------------------------------------------------------
    test_dir = tempfile.mkdtemp(prefix="gate_test_10_")
    try:
        fixtures = create_valid_fixture_set(test_dir)
        # Copy valid audit to alias name: phase8e8_batch7_controlled_authoring_plan.json
        alias_path = os.path.join(test_dir, "phase8e8_batch7_controlled_authoring_plan.json")
        shutil.copy(fixtures["audit_json_path"], alias_path)

        res = gate.evaluate(
            plan_path=fixtures["plan_path"],
            audit_json_path=alias_path, # Alias substituted
            audit_md_path=fixtures["audit_md_path"],
            candidates_dir=fixtures["candidates_dir"],
            approval_record_path=fixtures["approval_path"],
            proposed_authoring_start_iso=fixtures["proposed_start_time"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("SYNTHETIC_ALIAS_SUBSTITUTION_DETECTED" in r for r in res.blocking_reasons)
        )
        results.append({
            "test_id": 10,
            "test_name": "Synthetic Alias Report Substituted for Authoritative Artifact",
            "passed": passed,
            "decision_state": res.decision_state,
            "expected_state": DecisionState.BLOCKED.value,
            "blocking_reasons": res.blocking_reasons,
            "implementation_tested": "Real AuthorizationGate evaluate() checking KNOWN_ALIAS_REPORTS registry",
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # -------------------------------------------------------------------------
    # BONUS VALIDATION: Positive case (AUTHORIZED) and Review case (READY_FOR_REVIEW)
    # -------------------------------------------------------------------------
    test_dir = tempfile.mkdtemp(prefix="gate_test_pos_")
    try:
        fixtures = create_valid_fixture_set(test_dir)
        # Test READY_FOR_REVIEW (no approval record yet)
        res_review = gate.evaluate(
            plan_path=fixtures["plan_path"],
            audit_json_path=fixtures["audit_json_path"],
            audit_md_path=fixtures["audit_md_path"],
            candidates_dir=fixtures["candidates_dir"],
            approval_record_path=None
        )
        passed_review = (res_review.decision_state == DecisionState.READY_FOR_REVIEW.value)

        # Test AUTHORIZED (with valid approval record)
        res_auth = gate.evaluate(
            plan_path=fixtures["plan_path"],
            audit_json_path=fixtures["audit_json_path"],
            audit_md_path=fixtures["audit_md_path"],
            candidates_dir=fixtures["candidates_dir"],
            approval_record_path=fixtures["approval_path"],
            proposed_authoring_start_iso=fixtures["proposed_start_time"]
        )
        passed_auth = (res_auth.decision_state == DecisionState.AUTHORIZED.value)

        # Test Atomic Persistence
        out_file = gate.write_decision_record(res_auth, test_dir)
        passed_write = os.path.exists(out_file)

        results.append({
            "test_id": 11,
            "test_name": "Positive Flow: READY_FOR_REVIEW -> AUTHORIZED -> Atomic Write",
            "passed": passed_review and passed_auth and passed_write,
            "decision_state": f"review={res_review.decision_state}, auth={res_auth.decision_state}",
            "expected_state": "READY_FOR_REVIEW and AUTHORIZED",
            "blocking_reasons": [],
            "implementation_tested": "Real AuthorizationGate full lifecycle evaluation and atomic disk write with SHA-256 self-verification",
        })
        if not (passed_review and passed_auth and passed_write): overall_success = False
    finally:
        shutil.rmtree(test_dir)

    return results, overall_success


if __name__ == "__main__":
    print("=" * 70)
    print("RUNNING PHASE 8E.10-GOV AUTHORIZATION GATE NEGATIVE TEST SUITE")
    print("Protocol: Phase-8.2-Hardened | Version: 1.2.0-PREREGISTERED-LOCKED")
    print("=" * 70)

    results, all_passed = run_negative_tests()

    passed_count = sum(1 for r in results if r["passed"])
    failed_count = sum(1 for r in results if not r["passed"])

    print(f"\nResults Summary: {passed_count}/{len(results)} tests passed.")
    print("-" * 70)
    for r in results:
        status_str = "[PASS]" if r["passed"] else "[FAIL]"
        print(f"{status_str} Test {r['test_id']:02d}: {r['test_name']}")
        print(f"       Outcome: {r['decision_state']} | Expected: {r['expected_state']}")
        if r["blocking_reasons"]:
            print(f"       Blockers: {', '.join(r['blocking_reasons'][:2])}")
        print(f"       Target: {r['implementation_tested']}")
        print()

    print("=" * 70)
    if all_passed:
        print("ALL REQUIRED NEGATIVE TESTS PASSED STRICTLY.")
        sys.exit(0)
    else:
        print("TEST SUITE FAILED.")
        sys.exit(1)
