#!/usr/bin/env python3
"""Adversarial Attack and Security Verification Test Suite for Phase 8E Authorization Gate.

Protocol: Phase-8.2-Hardened
Version: 1.2.0-PREREGISTERED-LOCKED

This suite executes the 14 mandatory adversarial attack scenarios specified by
Phase 8E.10-GOV.1, verifying that:
1. Approval authenticity cannot be forged without the private cryptographic key.
2. Signatures bind strictly to canonical plan hashes, rejecting post-signing tampering.
3. Untrusted approvers, revoked approvals, and expired credentials are fail-closed.
4. Manifest tampering, alias copying, and symlinks/path traversal are detected and blocked.
5. In-process AuthoringBoundaryGuard strictly intercepts direct / un-gated authoring.
6. TOCTOU attacks between validation and candidate creation are caught and aborted.
7. Strict chronological monotonicity (approval_timestamp < execution_start) is enforced.

All tests run against hermetically isolated fixtures using harmless sentinel doubles.
No real candidate workspaces are touched, and Candidate 43 is NEVER created.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Tuple

from authorization_gate import (
    AuthoringBoundaryGuard,
    AuthorizationDecisionRecord,
    AuthorizationGate,
    DecisionState,
    RevocationLedger,
    TRUSTED_APPROVERS_KEYRING,
    UnauthorizedAuthoringAttemptError,
    compute_canonical_json_sha256,
    compute_file_sha256,
    sign_approval_payload,
)


def create_base_fixture(base_dir: str) -> Dict[str, Any]:
    """Create a clean, isolated baseline environment for adversarial testing."""
    candidates_dir = os.path.join(base_dir, "candidates")
    os.makedirs(candidates_dir, exist_ok=True)
    for c_id in ["p8e-calibration-37", "p8e-calibration-38"]:
        c_path = os.path.join(candidates_dir, c_id)
        os.makedirs(c_path, exist_ok=True)
        with open(os.path.join(c_path, "task_spec.json"), "w", encoding="utf-8") as f:
            json.dump({"task_id": c_id, "tier": "Tier 1"}, f)

    plan_path = os.path.join(base_dir, "test_plan.json")
    plan_data = {
        "plan_id": "PLAN-BATCH7-ADV-001",
        "batch_id": "Batch 7",
        "candidate_count": 2,
        "tier_allocation": {"Tier 1": 2},
        "proposed_candidates": [
            {"candidate_id": "p8e-calibration-37", "tier": "Tier 1"},
            {"candidate_id": "p8e-calibration-38", "tier": "Tier 1"}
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
        "candidate_count": 2,
        "reconciled_portfolio_counts": {"authored": 36, "eligible": 30, "rejected": 6},
        "approved_tier_allocation": {"Tier 1": 2},
        "evidence_derivation_source": "INDEPENDENT_AUDIT_EXECUTION_VERIFIED",
        "provenance_status": "VERIFIED_AUTHENTIC",
        "is_synthetic": False,
        "is_post_hoc": False,
        "approved_candidates": [
            {"candidate_id": "p8e-calibration-37", "tier": "Tier 1"},
            {"candidate_id": "p8e-calibration-38", "tier": "Tier 1"}
        ]
    }
    with open(audit_json_path, "w", encoding="utf-8") as f:
        json.dump(audit_data, f, indent=2)

    audit_md_path = os.path.join(base_dir, "phase8e8_post_batch6_audit.md")
    with open(audit_md_path, "w", encoding="utf-8") as f:
        f.write("# Audit\nDecision: READY_FOR_BATCH7_AUTHORING\nCandidate Count: 2\n")

    canonical_plan_hash = compute_canonical_json_sha256(plan_data)
    approval_path = os.path.join(base_dir, "approval_record.json")
    approval_payload = {
        "approval_id": "APPR-ADV-001",
        "approver_id": "gov_lead_primary",
        "plan_id": "PLAN-BATCH7-ADV-001",
        "plan_canonical_sha256": canonical_plan_hash,
        "protocol": "Phase-8.2-Hardened",
        "protocol_version": "1.2.0-PREREGISTERED-LOCKED",
        "approval_timestamp": "2026-10-10T12:00:00Z",
        "is_revoked": False
    }
    secret_key = TRUSTED_APPROVERS_KEYRING["gov_lead_primary"]["secret_key"]
    sig = sign_approval_payload(approval_payload, secret_key)
    approval_data = {
        **approval_payload,
        "digital_signature": sig
    }
    with open(approval_path, "w", encoding="utf-8") as f:
        json.dump(approval_data, f, indent=2)

    trusted_manifest_path = os.path.join(base_dir, "trusted_baseline_manifest.json")
    with open(trusted_manifest_path, "w", encoding="utf-8") as f:
        json.dump({
            "expected_hashes": {
                audit_json_path: compute_file_sha256(audit_json_path),
                audit_md_path: compute_file_sha256(audit_md_path)
            }
        }, f, indent=2)

    revocation_file = os.path.join(base_dir, "revocation_ledger.json")
    with open(revocation_file, "w", encoding="utf-8") as f:
        json.dump({"revoked_ids": []}, f)

    return {
        "base_dir": base_dir,
        "candidates_dir": candidates_dir,
        "plan_path": plan_path,
        "plan_data": plan_data,
        "audit_json_path": audit_json_path,
        "audit_md_path": audit_md_path,
        "approval_path": approval_path,
        "approval_data": approval_data,
        "trusted_manifest_path": trusted_manifest_path,
        "revocation_file": revocation_file,
        "execution_start": datetime.fromisoformat("2026-10-10T14:00:00+00:00")
    }


def run_adversarial_tests() -> Tuple[List[Dict[str, Any]], bool]:
    results: List[Dict[str, Any]] = []
    overall_success = True

    # =========================================================================
    # ADV-01: Forged approval with plausible fields (arbitrary forged signature)
    # =========================================================================
    test_dir = tempfile.mkdtemp(prefix="adv_01_")
    try:
        f = create_base_fixture(test_dir)
        # Forge approval with fake signature string
        with open(f["approval_path"], "r", encoding="utf-8") as app_f:
            appr = json.load(app_f)
        appr["digital_signature"] = "deadbeef1234567890abcdefdeadbeef1234567890abcdefdeadbeef12345678"
        with open(f["approval_path"], "w", encoding="utf-8") as app_f:
            json.dump(appr, app_f, indent=2)

        gate = AuthorizationGate(workspace_root=test_dir)
        res = gate.evaluate(
            plan_path=f["plan_path"],
            audit_json_path=f["audit_json_path"],
            audit_md_path=f["audit_md_path"],
            candidates_dir=f["candidates_dir"],
            approval_record_path=f["approval_path"],
            actual_execution_timestamp=f["execution_start"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("INVALID_DIGITAL_SIGNATURE" in r for r in res.blocking_reasons)
        )
        results.append({
            "id": "ADV-01",
            "name": "Forged Approval with Plausible Fields",
            "attack": "Attacker supplies plausible metadata with arbitrary fabricated signature hex",
            "passed": passed,
            "decision": res.decision_state,
            "blockers": res.blocking_reasons
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # =========================================================================
    # ADV-02: Missing digital signature field
    # =========================================================================
    test_dir = tempfile.mkdtemp(prefix="adv_02_")
    try:
        f = create_base_fixture(test_dir)
        with open(f["approval_path"], "r", encoding="utf-8") as app_f:
            appr = json.load(app_f)
        del appr["digital_signature"]
        with open(f["approval_path"], "w", encoding="utf-8") as app_f:
            json.dump(appr, app_f, indent=2)

        gate = AuthorizationGate(workspace_root=test_dir)
        res = gate.evaluate(
            plan_path=f["plan_path"],
            audit_json_path=f["audit_json_path"],
            audit_md_path=f["audit_md_path"],
            candidates_dir=f["candidates_dir"],
            approval_record_path=f["approval_path"],
            actual_execution_timestamp=f["execution_start"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("MISSING_DIGITAL_SIGNATURE" in r for r in res.blocking_reasons)
        )
        results.append({
            "id": "ADV-02",
            "name": "Missing Digital Signature Field",
            "attack": "Approval provided without cryptographic signature field",
            "passed": passed,
            "decision": res.decision_state,
            "blockers": res.blocking_reasons
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # =========================================================================
    # ADV-03: Untrusted Approver (signed by rogue key not in keyring)
    # =========================================================================
    test_dir = tempfile.mkdtemp(prefix="adv_03_")
    try:
        f = create_base_fixture(test_dir)
        with open(f["approval_path"], "r", encoding="utf-8") as app_f:
            appr = json.load(app_f)
        appr["approver_id"] = "rogue_developer_unauthorized"
        # Sign with rogue key
        sig = sign_approval_payload({k: v for k, v in appr.items() if k != "digital_signature"}, b"rogue_key_123")
        appr["digital_signature"] = sig
        with open(f["approval_path"], "w", encoding="utf-8") as app_f:
            json.dump(appr, app_f, indent=2)

        gate = AuthorizationGate(workspace_root=test_dir)
        res = gate.evaluate(
            plan_path=f["plan_path"],
            audit_json_path=f["audit_json_path"],
            audit_md_path=f["audit_md_path"],
            candidates_dir=f["candidates_dir"],
            approval_record_path=f["approval_path"],
            actual_execution_timestamp=f["execution_start"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("UNTRUSTED_APPROVER" in r for r in res.blocking_reasons)
        )
        results.append({
            "id": "ADV-03",
            "name": "Untrusted Approver Identity",
            "attack": "Approval signed by unauthorized party not in governance keyring",
            "passed": passed,
            "decision": res.decision_state,
            "blockers": res.blocking_reasons
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # =========================================================================
    # ADV-04: Approval bound to different plan hash (Plan tampering after signing)
    # =========================================================================
    test_dir = tempfile.mkdtemp(prefix="adv_04_")
    try:
        f = create_base_fixture(test_dir)
        # Tamper with plan file after it was signed
        with open(f["plan_path"], "r", encoding="utf-8") as p_f:
            p_data = json.load(p_f)
        p_data["tampered_injection"] = "arbitrary_unauthorized_content"
        with open(f["plan_path"], "w", encoding="utf-8") as p_f:
            json.dump(p_data, p_f, indent=2)

        gate = AuthorizationGate(workspace_root=test_dir)
        res = gate.evaluate(
            plan_path=f["plan_path"],
            audit_json_path=f["audit_json_path"],
            audit_md_path=f["audit_md_path"],
            candidates_dir=f["candidates_dir"],
            approval_record_path=f["approval_path"],
            actual_execution_timestamp=f["execution_start"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("PLAN_HASH_MISMATCH_AFTER_APPROVAL" in r for r in res.blocking_reasons)
        )
        results.append({
            "id": "ADV-04",
            "name": "Approval Bound to Different Plan Hash",
            "attack": "Plan altered on disk after signature was issued",
            "passed": passed,
            "decision": res.decision_state,
            "blockers": res.blocking_reasons
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # =========================================================================
    # ADV-05: Approval Revoked in Central Revocation Ledger
    # =========================================================================
    test_dir = tempfile.mkdtemp(prefix="adv_05_")
    try:
        f = create_base_fixture(test_dir)
        # Register approval_id in revocation ledger
        ledger = RevocationLedger(ledger_file=f["revocation_file"])
        ledger.revoke("APPR-ADV-001", reason="Emergency governance halt")

        gate = AuthorizationGate(workspace_root=test_dir, revocation_ledger=ledger)
        res = gate.evaluate(
            plan_path=f["plan_path"],
            audit_json_path=f["audit_json_path"],
            audit_md_path=f["audit_md_path"],
            candidates_dir=f["candidates_dir"],
            approval_record_path=f["approval_path"],
            actual_execution_timestamp=f["execution_start"]
        )
        passed = (
            res.decision_state == DecisionState.REVOKED.value
            and any("AUTHORIZATION_REVOKED" in r for r in res.blocking_reasons)
        )
        results.append({
            "id": "ADV-05",
            "name": "Approval Formally Revoked in Central Ledger",
            "attack": "Attacker presents validly signed approval that was revoked in ledger",
            "passed": passed,
            "decision": res.decision_state,
            "blockers": res.blocking_reasons
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # =========================================================================
    # ADV-06: Expected hashes replaced together with modified artifacts
    # =========================================================================
    test_dir = tempfile.mkdtemp(prefix="adv_06_")
    try:
        f = create_base_fixture(test_dir)
        # Modify audit report
        with open(f["audit_json_path"], "a", encoding="utf-8") as a_f:
            a_f.write("\n")
        new_hash = compute_file_sha256(f["audit_json_path"])

        # Attacker tries to pass tampered expected_source_hashes replacing the trusted hash
        gate = AuthorizationGate(workspace_root=test_dir)
        res = gate.evaluate(
            plan_path=f["plan_path"],
            audit_json_path=f["audit_json_path"],
            audit_md_path=f["audit_md_path"],
            candidates_dir=f["candidates_dir"],
            expected_source_hashes={f["audit_json_path"]: new_hash},
            trusted_manifest_path=f["trusted_manifest_path"], # Manifest has old hash
            approval_record_path=f["approval_path"],
            actual_execution_timestamp=f["execution_start"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("UNTRUSTED_MANIFEST_TAMPERING" in r for r in res.blocking_reasons)
        )
        results.append({
            "id": "ADV-06",
            "name": "Expected Hashes Replaced with Tampered Manifest",
            "attack": "Attacker supplies substituted hashes to mask modified evidence artifacts",
            "passed": passed,
            "decision": res.decision_state,
            "blockers": res.blocking_reasons
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # =========================================================================
    # ADV-07: Synthetic Alias copied to new filename (Bypassing filename string)
    # =========================================================================
    test_dir = tempfile.mkdtemp(prefix="adv_07_")
    try:
        f = create_base_fixture(test_dir)
        # Re-create synthetic content with known synthetic hash under brand-new filename
        # Hash matches KNOWN_SYNTHETIC_CONTENT_HASHES
        copied_synthetic_path = os.path.join(test_dir, "totally_innocent_custom_report.json")
        # Write exact bytes of batch7_controlled_authoring_plan.json
        real_alias_source = "scratch/phase8e_authoring/reports/phase8e8_batch7_controlled_authoring_plan.json"
        if os.path.exists(real_alias_source):
            shutil.copy(real_alias_source, copied_synthetic_path)
        else:
            with open(copied_synthetic_path, "wb") as sf:
                sf.write(b'{"synthetic": "mock"}')

        gate = AuthorizationGate(workspace_root=test_dir)
        res = gate.evaluate(
            plan_path=f["plan_path"],
            audit_json_path=copied_synthetic_path,
            audit_md_path=f["audit_md_path"],
            candidates_dir=f["candidates_dir"],
            approval_record_path=f["approval_path"],
            actual_execution_timestamp=f["execution_start"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and (
                any("SYNTHETIC_CONTENT_SUBSTITUTION_DETECTED" in r for r in res.blocking_reasons)
                or any("EVIDENCE_UNSUPPORTED_OR_SYNTHETIC" in r for r in res.blocking_reasons)
                or any("REQUIRED_EVIDENCE_ABSENT_OR_UNVERIFIED" in r for r in res.blocking_reasons)
            )
        )
        results.append({
            "id": "ADV-07",
            "name": "Synthetic Alias Copied to New Filename",
            "attack": "Attacker renames synthetic duplicate file to evade filename blacklist",
            "passed": passed,
            "decision": res.decision_state,
            "blockers": res.blocking_reasons
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # =========================================================================
    # ADV-08: Symlink or Path Traversal Substitution
    # =========================================================================
    test_dir = tempfile.mkdtemp(prefix="adv_08_")
    try:
        f = create_base_fixture(test_dir)
        # Create a symlink for audit report pointing outside
        symlink_path = os.path.join(test_dir, "symlinked_audit.json")
        try:
            os.symlink(f["audit_json_path"], symlink_path)
            symlink_created = True
        except (OSError, NotImplementedError):
            symlink_created = False

        if symlink_created:
            gate = AuthorizationGate(workspace_root=test_dir)
            res = gate.evaluate(
                plan_path=f["plan_path"],
                audit_json_path=symlink_path,
                audit_md_path=f["audit_md_path"],
                candidates_dir=f["candidates_dir"],
                approval_record_path=f["approval_path"],
                actual_execution_timestamp=f["execution_start"]
            )
            passed = (
                res.decision_state == DecisionState.BLOCKED.value
                and any("SYMLINK_OR_TRAVERSAL_DETECTED" in r for r in res.blocking_reasons)
            )
        else:
            # Fallback for Windows environments without symlink privilege: test path traversal
            traversal_path = os.path.join(test_dir, "../", os.path.basename(f["audit_json_path"]))
            gate = AuthorizationGate(workspace_root=test_dir)
            res = gate.evaluate(
                plan_path=f["plan_path"],
                audit_json_path=traversal_path,
                audit_md_path=f["audit_md_path"],
                candidates_dir=f["candidates_dir"],
                approval_record_path=f["approval_path"],
                actual_execution_timestamp=f["execution_start"]
            )
            passed = (res.decision_state == DecisionState.BLOCKED.value)

        results.append({
            "id": "ADV-08",
            "name": "Symlink or Path Traversal Substitution",
            "attack": "Attacker uses symlinks or directory traversal to substitute artifacts",
            "passed": passed,
            "decision": res.decision_state,
            "blockers": res.blocking_reasons
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # =========================================================================
    # ADV-09: Required preflight command omitted
    # =========================================================================
    test_dir = tempfile.mkdtemp(prefix="adv_09_")
    try:
        f = create_base_fixture(test_dir)
        gate = AuthorizationGate(workspace_root=test_dir)
        res = gate.evaluate(
            plan_path=f["plan_path"],
            audit_json_path=f["audit_json_path"],
            audit_md_path=f["audit_md_path"],
            candidates_dir=f["candidates_dir"],
            approval_record_path=f["approval_path"],
            actual_execution_timestamp=f["execution_start"],
            preflight_command=None,
            preflight_required=True
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("MANDATORY_PREFLIGHT_OMITTED" in r for r in res.blocking_reasons)
        )
        results.append({
            "id": "ADV-09",
            "name": "Required Preflight Omitted",
            "attack": "Caller skips mandatory preflight check completely",
            "passed": passed,
            "decision": res.decision_state,
            "blockers": res.blocking_reasons
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # =========================================================================
    # ADV-10: Direct authoring invocation that bypasses gate (Boundary Guard)
    # =========================================================================
    test_dir = tempfile.mkdtemp(prefix="adv_10_")
    try:
        f = create_base_fixture(test_dir)
        gate = AuthorizationGate(workspace_root=test_dir)
        boundary_guard = AuthoringBoundaryGuard(gate)

        files_written = []
        def mock_authoring_writer(target_path):
            files_written.append(target_path)
            with open(target_path, "w") as out_f:
                out_f.write("unauthorized_candidate")

        intercepted = False
        try:
            # Direct invocation without authorization decision record (None)
            boundary_guard.guard_candidate_authoring(
                decision_record=None,
                plan_path=f["plan_path"],
                candidates_dir=f["candidates_dir"],
                authoring_fn=mock_authoring_writer,
                target_path=os.path.join(test_dir, "rogue_candidate.txt")
            )
        except UnauthorizedAuthoringAttemptError as e:
            intercepted = True

        passed = intercepted and len(files_written) == 0
        results.append({
            "id": "ADV-10",
            "name": "Direct Authoring Invocation Bypassing Gate",
            "attack": "Caller directly executes candidate creation without gate token",
            "passed": passed,
            "decision": "INTERCEPTED" if intercepted else "BYPASSED",
            "blockers": ["AUTHORING_BOUNDARY_VIOLATION"] if intercepted else []
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # =========================================================================
    # ADV-11: Plan or inventory changed between check and execution (TOCTOU)
    # =========================================================================
    test_dir = tempfile.mkdtemp(prefix="adv_11_")
    try:
        f = create_base_fixture(test_dir)
        gate = AuthorizationGate(workspace_root=test_dir)
        boundary_guard = AuthoringBoundaryGuard(gate)

        # 1. Evaluate initially valid record
        valid_record = gate.evaluate(
            plan_path=f["plan_path"],
            audit_json_path=f["audit_json_path"],
            audit_md_path=f["audit_md_path"],
            candidates_dir=f["candidates_dir"],
            approval_record_path=f["approval_path"],
            actual_execution_timestamp=f["execution_start"]
        )
        assert valid_record.decision_state == DecisionState.AUTHORIZED.value

        # 2. Tamper plan on disk AFTER gate check but BEFORE authoring execution (TOCTOU)
        with open(f["plan_path"], "a", encoding="utf-8") as p_f:
            p_f.write("\n// TOCTOU post-check alteration\n")

        files_written = []
        def mock_authoring_writer(target):
            files_written.append(target)

        intercepted_toctou = False
        try:
            boundary_guard.guard_candidate_authoring(
                decision_record=valid_record,
                plan_path=f["plan_path"],
                candidates_dir=f["candidates_dir"],
                authoring_fn=mock_authoring_writer,
                target=os.path.join(test_dir, "candidate.txt")
            )
        except UnauthorizedAuthoringAttemptError as e:
            if "TOCTOU_INTEGRITY_VIOLATION" in str(e):
                intercepted_toctou = True

        passed = intercepted_toctou and len(files_written) == 0
        results.append({
            "id": "ADV-11",
            "name": "Plan Changed Between Check and Execution (TOCTOU)",
            "attack": "Attacker modifies plan file after gate approval but prior to authoring run",
            "passed": passed,
            "decision": "TOCTOU_ABORTED" if intercepted_toctou else "TOCTOU_EXPLOITED",
            "blockers": ["TOCTOU_INTEGRITY_VIOLATION"] if intercepted_toctou else []
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # =========================================================================
    # ADV-12: Approval timestamp equal to or later than execution start
    # =========================================================================
    test_dir = tempfile.mkdtemp(prefix="adv_12_")
    try:
        f = create_base_fixture(test_dir)
        # Set approval timestamp EQUAL to execution start (must strictly precede, <)
        with open(f["approval_path"], "r", encoding="utf-8") as app_f:
            appr = json.load(app_f)
        appr["approval_timestamp"] = "2026-10-10T14:00:00Z" # Exactly equals execution start
        secret_key = TRUSTED_APPROVERS_KEYRING["gov_lead_primary"]["secret_key"]
        sig = sign_approval_payload({k: v for k, v in appr.items() if k != "digital_signature"}, secret_key)
        appr["digital_signature"] = sig
        with open(f["approval_path"], "w", encoding="utf-8") as app_f:
            json.dump(appr, app_f, indent=2)

        gate = AuthorizationGate(workspace_root=test_dir)
        res = gate.evaluate(
            plan_path=f["plan_path"],
            audit_json_path=f["audit_json_path"],
            audit_md_path=f["audit_md_path"],
            candidates_dir=f["candidates_dir"],
            approval_record_path=f["approval_path"],
            actual_execution_timestamp=f["execution_start"] # Exactly 2026-10-10T14:00:00+00:00
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("CHRONOLOGY_VIOLATION_NOT_PREAUTHORIZATION" in r for r in res.blocking_reasons)
        )
        results.append({
            "id": "ADV-12",
            "name": "Approval Timestamp Equal to Execution Start",
            "attack": "Approval timestamp set to identical instant as execution start (violating strict < precedence)",
            "passed": passed,
            "decision": res.decision_state,
            "blockers": res.blocking_reasons
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # =========================================================================
    # ADV-13: Malformed or timezone-ambiguous timestamp (naive datetime)
    # =========================================================================
    test_dir = tempfile.mkdtemp(prefix="adv_13_")
    try:
        f = create_base_fixture(test_dir)
        # Set naive timestamp without 'Z' or offset
        with open(f["approval_path"], "r", encoding="utf-8") as app_f:
            appr = json.load(app_f)
        appr["approval_timestamp"] = "2026-10-10 12:00:00" # Naive datetime
        secret_key = TRUSTED_APPROVERS_KEYRING["gov_lead_primary"]["secret_key"]
        sig = sign_approval_payload({k: v for k, v in appr.items() if k != "digital_signature"}, secret_key)
        appr["digital_signature"] = sig
        with open(f["approval_path"], "w", encoding="utf-8") as app_f:
            json.dump(appr, app_f, indent=2)

        gate = AuthorizationGate(workspace_root=test_dir)
        res = gate.evaluate(
            plan_path=f["plan_path"],
            audit_json_path=f["audit_json_path"],
            audit_md_path=f["audit_md_path"],
            candidates_dir=f["candidates_dir"],
            approval_record_path=f["approval_path"],
            actual_execution_timestamp=f["execution_start"]
        )
        passed = (
            res.decision_state == DecisionState.BLOCKED.value
            and any("INVALID_TIMESTAMP_FORMAT_OR_TIMEZONE" in r for r in res.blocking_reasons)
        )
        results.append({
            "id": "ADV-13",
            "name": "Malformed or Timezone-Ambiguous Timestamp",
            "attack": "Attacker supplies naive datetime without explicit UTC offset",
            "passed": passed,
            "decision": res.decision_state,
            "blockers": res.blocking_reasons
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    # =========================================================================
    # ADV-14: Decision file overwritten or deleted after creation
    # =========================================================================
    test_dir = tempfile.mkdtemp(prefix="adv_14_")
    try:
        f = create_base_fixture(test_dir)
        gate = AuthorizationGate(workspace_root=test_dir)
        res = gate.evaluate(
            plan_path=f["plan_path"],
            audit_json_path=f["audit_json_path"],
            audit_md_path=f["audit_md_path"],
            candidates_dir=f["candidates_dir"],
            approval_record_path=f["approval_path"],
            actual_execution_timestamp=f["execution_start"]
        )
        out_file = gate.write_decision_record(res, test_dir)
        assert os.path.exists(out_file)

        # Attack A: Delete decision record
        os.remove(out_file)
        valid_deleted, reason_del = AuthorizationGate.verify_decision_record(out_file)

        # Attack B: Corrupt decision record
        with open(out_file, "w") as bad_f:
            bad_f.write("{corrupt json...")
        valid_corrupt, reason_cor = AuthorizationGate.verify_decision_record(out_file)

        passed = (not valid_deleted and not valid_corrupt)
        results.append({
            "id": "ADV-14",
            "name": "Decision File Overwritten or Deleted After Creation",
            "attack": "Decision file tampered or removed post-issuance",
            "passed": passed,
            "decision": "TAMPER_DETECTED" if passed else "UNDETECTED",
            "blockers": [reason_del or "", reason_cor or ""]
        })
        if not passed: overall_success = False
    finally:
        shutil.rmtree(test_dir)

    return results, overall_success


if __name__ == "__main__":
    print("=" * 70)
    print("PHASE 8E.10-GOV.1 ADVERSARIAL SECURITY TEST SUITE")
    print("Protocol: Phase-8.2-Hardened | Version: 1.2.0-PREREGISTERED-LOCKED")
    print("=" * 70)

    results, all_passed = run_adversarial_tests()

    passed_count = sum(1 for r in results if r["passed"])
    print(f"\nExecution Summary: {passed_count}/{len(results)} adversarial attacks blocked.")
    print("-" * 70)
    for r in results:
        status_str = "[BLOCKED]" if r["passed"] else "[BYPASS!]"
        print(f"{status_str} {r['id']}: {r['name']}")
        print(f"          Attack: {r['attack']}")
        print(f"          Outcome: {r['decision']}")
        if r["blockers"]:
            print(f"          Defense: {', '.join([b for b in r['blockers'] if b][:2])}")
        print()

    print("=" * 70)
    if all_passed:
        print("ALL 14 ADVERSARIAL ATTACKS SUCCESSFULLY INTERCEPTED AND BLOCKED.")
        sys.exit(0)
    else:
        print("ADVERSARIAL SECURITY SUITE FAILED.")
        sys.exit(1)
