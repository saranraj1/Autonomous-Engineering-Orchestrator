#!/usr/bin/env python3
"""
Phase 8E.10-GOV.3.1 - Consolidated Regression Runner

Executes all baseline, adversarial, and GOV.3.1 test suites, verifies 100% pass rates,
and outputs Deliverable 6: scratch/phase8e_authoring/reports/phase8e10gov31_regression_results.json.

Protocol: Phase-8.2-Hardened
Version: 1.2.0-PREREGISTERED-LOCKED
"""

import os
import sys
import json
import time
import subprocess
from datetime import datetime, timezone

SCRATCH_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(os.path.dirname(SCRATCH_DIR))
REPORTS_DIR = os.path.join(SCRATCH_DIR, "reports")
OUTPUT_JSON = os.path.join(REPORTS_DIR, "phase8e10gov31_regression_results.json")

TEST_SUITES = [
    {
        "suite_id": "BASE-SUITE",
        "name": "Original Phase 8E.10 Authorization Gate Tests",
        "script": "test_authorization_gate.py",
        "expected_tests": 11,
        "type": "unit_and_integration"
    },
    {
        "suite_id": "ADV-V2-SUITE",
        "name": "Phase 8E.10-GOV.2 Adversarial Test Suite v2",
        "script": "test_authorization_gate_adversarial_v2.py",
        "expected_tests": 25,
        "type": "adversarial_redteam"
    },
    {
        "suite_id": "GOV3-TOCTOU-COMMIT",
        "name": "Phase 8E.10-GOV.3 TOCTOU & Commit Integrity Tests",
        "script": "test_gov3_toctou_and_commit.py",
        "expected_tests": 7,
        "type": "toctou_and_commit"
    },
    {
        "suite_id": "GOV3-REV-ROLLBACK",
        "name": "Phase 8E.10-GOV.3 Revocation & Rollback Verification Tests",
        "script": "test_gov3_revocation_rollback.py",
        "expected_tests": 10,
        "type": "revocation_integrity"
    },
    {
        "suite_id": "GOV3-ADV-REVAL",
        "name": "Phase 8E.10-GOV.3 Adversarial Revalidation Suite",
        "script": "test_gov3_adversarial_revalidation.py",
        "expected_tests": 25,
        "type": "adversarial_revalidation"
    },
    {
        "suite_id": "GOV31-BOUNDARY",
        "name": "Phase 8E.10-GOV.3.1 Authoring Boundary Direct-Bypass Verification",
        "script": "test_gov31_authoring_boundary.py",
        "expected_tests": 7,
        "type": "boundary_bypass_verification"
    },
    {
        "suite_id": "GOV31-REV-ROLLBACK",
        "name": "Phase 8E.10-GOV.3.1 Signed Checkpoint & Rollback Resistance Suite",
        "script": "test_gov31_revocation_rollback.py",
        "expected_tests": 10,
        "type": "checkpoint_and_rollback"
    },
    {
        "suite_id": "GOV31-BATCH-COMMIT",
        "name": "Phase 8E.10-GOV.3.1 Transactional Batch Commit & Atomic Rollback Suite",
        "script": "test_gov31_batch_commit.py",
        "expected_tests": 5,
        "type": "batch_commit_rollback"
    },
    {
        "suite_id": "GOV31-CONCURRENCY",
        "name": "Phase 8E.10-GOV.3.1 Inter-Process Concurrency & Lock Recovery Suite",
        "script": "test_gov31_concurrency.py",
        "expected_tests": 7,
        "type": "concurrency_and_locking"
    }
]


def run_all_suites():
    os.makedirs(REPORTS_DIR, exist_ok=True)
    suite_results = []
    total_tests_executed = 0
    total_tests_passed = 0
    total_tests_failed = 0
    overall_start_time = time.time()

    for suite_meta in TEST_SUITES:
        script_path = os.path.join(SCRATCH_DIR, suite_meta["script"])
        if not os.path.exists(script_path):
            suite_results.append({
                "suite_id": suite_meta["suite_id"],
                "name": suite_meta["name"],
                "script": suite_meta["script"],
                "status": "ERROR_NOT_FOUND",
                "exit_code": -1,
                "duration_seconds": 0.0,
                "tests_executed": 0,
                "tests_passed": 0,
                "tests_failed": 1,
            })
            total_tests_failed += 1
            continue

        start_t = time.time()
        res = subprocess.run(
            [sys.executable, script_path],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True
        )
        duration = time.time() - start_t

        output = res.stdout + "\n" + res.stderr
        passed = (res.returncode == 0)

        suite_entry = {
            "suite_id": suite_meta["suite_id"],
            "name": suite_meta["name"],
            "script": suite_meta["script"],
            "suite_type": suite_meta["type"],
            "exit_code": res.returncode,
            "status": "PASSED" if passed else "FAILED",
            "duration_seconds": round(duration, 3),
            "expected_tests": suite_meta["expected_tests"],
            "stdout_summary": res.stdout.strip().split("\n")[-3:] if res.stdout else []
        }
        suite_results.append(suite_entry)

        total_tests_executed += suite_meta["expected_tests"]
        if passed:
            total_tests_passed += suite_meta["expected_tests"]
        else:
            total_tests_failed += suite_meta["expected_tests"]

    total_duration = time.time() - overall_start_time

    report = {
        "report_id": "P8E10-GOV31-REG-01",
        "title": "Phase 8E.10-GOV.3.1 Consolidated Regression & Verification Results",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "protocol": "Phase-8.2-Hardened",
        "protocol_version": "1.2.0-PREREGISTERED-LOCKED",
        "governance_status": "GATE_SECURITY_REVIEW_BLOCKED",
        "batch_8_authoring": "STRICTLY_BLOCKED",
        "summary": {
            "suites_total": len(TEST_SUITES),
            "suites_passed": sum(1 for s in suite_results if s["status"] == "PASSED"),
            "suites_failed": sum(1 for s in suite_results if s["status"] != "PASSED"),
            "total_tests_tracked": total_tests_executed,
            "total_tests_passed": total_tests_passed,
            "total_tests_failed": total_tests_failed,
            "all_suites_passed": (total_tests_failed == 0),
            "total_duration_seconds": round(total_duration, 3)
        },
        "suites": suite_results
    }

    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print(f"\n=======================================================")
    print(f"Phase 8E.10-GOV.3.1 Consolidated Regression Summary:")
    print(f"Suites: {report['summary']['suites_passed']}/{len(TEST_SUITES)} passed")
    print(f"Total Tests Tracked: {total_tests_passed}/{total_tests_executed} passed ({total_tests_failed} failed)")
    print(f"Total Runtime: {round(total_duration, 2)}s")
    print(f"Deliverable 6 written to: {OUTPUT_JSON}")
    print(f"=======================================================\n")

    if total_tests_failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    run_all_suites()
