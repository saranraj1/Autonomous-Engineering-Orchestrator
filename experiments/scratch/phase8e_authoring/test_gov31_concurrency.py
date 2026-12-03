#!/usr/bin/env python3
"""
Phase 8E.10-GOV.3.1 - Concurrency and Inter-Process Lock Security Verification

Tests inter-process locking, mutual exclusion, stale-lock crash recovery,
dead-PID detection, and concurrent authoring/revocation serialization.

Deliverable: scratch/phase8e_authoring/reports/phase8e10gov31_concurrency_tests.json
Protocol: Phase-8.2-Hardened
Version: 1.2.0-PREREGISTERED-LOCKED
"""

import os
import sys
import json
import time
import shutil
import tempfile
import subprocess
from datetime import datetime, timezone
from typing import Dict, Any, List

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from authorization_gate import (
    LauncherFileLock,
    ConcurrentAuthoringLockConflictError,
    StagedAuthoringLauncher,
    AuthorizationDecisionRecord,
    DecisionState,
    RevocationLedger,
    is_pid_alive,
)

REPORTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports")
OUTPUT_JSON = os.path.join(REPORTS_DIR, "phase8e10gov31_concurrency_tests.json")


def run_tests():
    os.makedirs(REPORTS_DIR, exist_ok=True)
    results = []

    # -------------------------------------------------------------
    # CONC-01: Single-process acquire & release of LauncherFileLock
    # -------------------------------------------------------------
    temp_dir = tempfile.mkdtemp(prefix="test_conc_01_")
    try:
        lock_file = os.path.join(temp_dir, "test.lock")
        lock = LauncherFileLock(lock_file, timeout_seconds=1.0)
        acquired = lock.acquire(authorization_id="AUTH-CONC-01")

        assert acquired is True
        assert os.path.exists(lock_file)
        with open(lock_file, "r", encoding="utf-8") as f:
            lock_data = json.load(f)
        assert lock_data["pid"] == os.getpid()
        assert lock_data["authorization_id"] == "AUTH-CONC-01"
        assert "timestamp" in lock_data
        assert "time_epoch" in lock_data

        lock.release()
        assert not os.path.exists(lock_file)

        results.append({
            "test_id": "CONC-01",
            "scenario": "Single-Process Acquire & Release",
            "lockfile": lock_file,
            "expected_outcome": "ACQUIRED_AND_UNLINKED",
            "actual_outcome": "ACQUIRED_AND_UNLINKED",
            "passed": True,
            "classification": "PASS"
        })
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    # -------------------------------------------------------------
    # CONC-02: Mutual exclusion conflict raises exception
    # -------------------------------------------------------------
    temp_dir = tempfile.mkdtemp(prefix="test_conc_02_")
    try:
        lock_file = os.path.join(temp_dir, "test.lock")
        lock1 = LauncherFileLock(lock_file, timeout_seconds=1.0)
        lock1.acquire(authorization_id="AUTH-HOLDER-01")

        lock2 = LauncherFileLock(lock_file, timeout_seconds=0.1)
        conflict_detected = False
        try:
            lock2.acquire(authorization_id="AUTH-ATTEMPT-02")
        except ConcurrentAuthoringLockConflictError as e:
            conflict_detected = True
            err_msg = str(e)
            assert "CONCURRENT_AUTHORING_LOCK_CONFLICT" in err_msg
            assert str(os.getpid()) in err_msg
            assert "AUTH-HOLDER-01" in err_msg

        lock1.release()
        assert conflict_detected is True

        results.append({
            "test_id": "CONC-02",
            "scenario": "Mutual Exclusion Conflict Detection",
            "lockfile": lock_file,
            "expected_outcome": "CONCURRENT_AUTHORING_LOCK_CONFLICT_RAISED",
            "actual_outcome": "CONCURRENT_AUTHORING_LOCK_CONFLICT_RAISED" if conflict_detected else "FAILED_TO_RAISE",
            "passed": conflict_detected,
            "classification": "PASS" if conflict_detected else "FAIL"
        })
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    # -------------------------------------------------------------
    # CONC-03: Sequential handoff succeeds
    # -------------------------------------------------------------
    temp_dir = tempfile.mkdtemp(prefix="test_conc_03_")
    try:
        lock_file = os.path.join(temp_dir, "test.lock")
        lock1 = LauncherFileLock(lock_file, timeout_seconds=0.5)
        lock1.acquire("AUTH-HOLDER-1")
        lock1.release()

        lock2 = LauncherFileLock(lock_file, timeout_seconds=0.5)
        acquired2 = lock2.acquire("AUTH-HOLDER-2")
        assert acquired2 is True
        lock2.release()

        results.append({
            "test_id": "CONC-03",
            "scenario": "Sequential Lock Handoff",
            "lockfile": lock_file,
            "expected_outcome": "SEQUENTIAL_ACQUISITION_SUCCESS",
            "actual_outcome": "SEQUENTIAL_ACQUISITION_SUCCESS",
            "passed": True,
            "classification": "PASS"
        })
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    # -------------------------------------------------------------
    # CONC-04: Dead PID Crash Recovery
    # -------------------------------------------------------------
    temp_dir = tempfile.mkdtemp(prefix="test_conc_04_")
    try:
        lock_file = os.path.join(temp_dir, "test.lock")
        dead_pid = 99999999
        # Verify that this PID is actually dead
        assert not is_pid_alive(dead_pid)

        # Write synthetic abandoned lock from dead process
        stale_payload = {
            "pid": dead_pid,
            "authorization_id": "AUTH-CRASHED-PROCESS",
            "timestamp": "2026-01-01T00:00:00Z",
            "time_epoch": time.time() - 1000,
            "host": "crashed-host"
        }
        with open(lock_file, "w", encoding="utf-8") as f:
            json.dump(stale_payload, f, indent=2)

        # New lock attempts acquisition; should detect dead PID and recover
        lock = LauncherFileLock(lock_file, timeout_seconds=0.5, stale_threshold_seconds=10000.0)
        acquired = lock.acquire("AUTH-RECOVERED")
        assert acquired is True
        assert os.path.exists(lock_file)
        with open(lock_file, "r", encoding="utf-8") as f:
            cur_payload = json.load(f)
        assert cur_payload["pid"] == os.getpid()
        assert cur_payload["authorization_id"] == "AUTH-RECOVERED"
        lock.release()

        results.append({
            "test_id": "CONC-04",
            "scenario": "Dead PID Crash Recovery",
            "lockfile": lock_file,
            "expected_outcome": "DEAD_PID_DETECTED_LOCK_RECOVERED",
            "actual_outcome": "DEAD_PID_DETECTED_LOCK_RECOVERED",
            "passed": True,
            "classification": "PASS"
        })
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    # -------------------------------------------------------------
    # CONC-05: Stale Lock Timeout Recovery
    # -------------------------------------------------------------
    temp_dir = tempfile.mkdtemp(prefix="test_conc_05_")
    try:
        lock_file = os.path.join(temp_dir, "test.lock")
        # Write abandoned lock with active PID but expired epoch
        stale_payload = {
            "pid": os.getpid(),  # Alive PID
            "authorization_id": "AUTH-STALE-EXPIRED",
            "timestamp": "2026-01-01T00:00:00Z",
            "time_epoch": time.time() - 10.0,  # 10s old
            "host": "localhost"
        }
        with open(lock_file, "w", encoding="utf-8") as f:
            json.dump(stale_payload, f, indent=2)

        # Lock with stale threshold of 0.2s should break lock and acquire
        lock = LauncherFileLock(lock_file, timeout_seconds=0.5, stale_threshold_seconds=0.2)
        acquired = lock.acquire("AUTH-AFTER-STALE")
        assert acquired is True
        with open(lock_file, "r", encoding="utf-8") as f:
            cur_payload = json.load(f)
        assert cur_payload["authorization_id"] == "AUTH-AFTER-STALE"
        lock.release()

        results.append({
            "test_id": "CONC-05",
            "scenario": "Stale Lock Timeout Recovery",
            "lockfile": lock_file,
            "expected_outcome": "STALE_TIMEOUT_BROKEN_AND_ACQUIRED",
            "actual_outcome": "STALE_TIMEOUT_BROKEN_AND_ACQUIRED",
            "passed": True,
            "classification": "PASS"
        })
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    # -------------------------------------------------------------
    # CONC-06: Subprocess Race Condition
    # -------------------------------------------------------------
    temp_dir = tempfile.mkdtemp(prefix="test_conc_06_")
    try:
        lock_file = os.path.join(temp_dir, "test.lock")
        worker_code = """
import sys, time
sys.path.insert(0, sys.argv[1])
from authorization_gate import LauncherFileLock, ConcurrentAuthoringLockConflictError

lock_path = sys.argv[2]
auth_id = sys.argv[3]
hold_time = float(sys.argv[4])
timeout = float(sys.argv[5])

lock = LauncherFileLock(lock_path, timeout_seconds=timeout)
try:
    lock.acquire(auth_id)
    time.sleep(hold_time)
    lock.release()
    sys.exit(0)
except ConcurrentAuthoringLockConflictError:
    sys.exit(42)
except Exception as e:
    sys.exit(1)
"""
        worker_py = os.path.join(temp_dir, "worker.py")
        with open(worker_py, "w", encoding="utf-8") as f:
            f.write(worker_code)

        lib_dir = os.path.dirname(os.path.abspath(__file__))

        # Process 1 holds lock for 0.4s
        p1 = subprocess.Popen([sys.executable, worker_py, lib_dir, lock_file, "AUTH-PROC-1", "0.4", "0.1"])
        time.sleep(0.05)  # Ensure p1 acquires first
        # Process 2 attempts to acquire with 0.05s timeout while p1 holds it
        p2 = subprocess.Popen([sys.executable, worker_py, lib_dir, lock_file, "AUTH-PROC-2", "0.1", "0.05"])

        rc1 = p1.wait()
        rc2 = p2.wait()

        p1_won = (rc1 == 0 and rc2 == 42)
        assert p1_won is True

        results.append({
            "test_id": "CONC-06",
            "scenario": "Multi-Process Concurrent Lock Race",
            "process_1_exit": rc1,
            "process_2_exit": rc2,
            "expected_outcome": "MUTUAL_EXCLUSION_ENFORCED_ONE_WON_ONE_CONFLICT_42",
            "actual_outcome": "MUTUAL_EXCLUSION_ENFORCED" if p1_won else f"RACE_FAILURE_rc1_{rc1}_rc2_{rc2}",
            "passed": p1_won,
            "classification": "PASS" if p1_won else "FAIL"
        })
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    # -------------------------------------------------------------
    # CONC-07: Concurrent Revocation Ledger Serialization
    # -------------------------------------------------------------
    temp_dir = tempfile.mkdtemp(prefix="test_conc_07_")
    try:
        ledger_file = os.path.join(temp_dir, "revocation_ledger.json")
        init_ledger = RevocationLedger(ledger_file)
        init_ledger.revoke("AUTH-INIT", "Genesis record")

        revoke_worker_code = """
import sys
sys.path.insert(0, sys.argv[1])
from authorization_gate import RevocationLedger

ledger_file = sys.argv[2]
rev_id = sys.argv[3]
ledger = RevocationLedger(ledger_file)
ledger.revoke(rev_id, f"Concurrent revoke {rev_id}")
sys.exit(0)
"""
        rev_worker_py = os.path.join(temp_dir, "rev_worker.py")
        with open(rev_worker_py, "w", encoding="utf-8") as f:
            f.write(revoke_worker_code)

        lib_dir = os.path.dirname(os.path.abspath(__file__))

        p_a = subprocess.Popen([sys.executable, rev_worker_py, lib_dir, ledger_file, "AUTH-CONC-A"])
        p_b = subprocess.Popen([sys.executable, rev_worker_py, lib_dir, ledger_file, "AUTH-CONC-B"])

        rc_a = p_a.wait()
        rc_b = p_b.wait()

        assert rc_a == 0
        assert rc_b == 0

        # Now verify ledger chain integrity
        final_ledger = RevocationLedger(ledger_file)
        corrupted, err = final_ledger.is_corrupted()
        assert not corrupted, f"Ledger corrupted: {err}"
        assert final_ledger.get_height() == 3  # AUTH-INIT + AUTH-CONC-A + AUTH-CONC-B
        assert final_ledger.is_revoked("AUTH-INIT")
        assert final_ledger.is_revoked("AUTH-CONC-A")
        assert final_ledger.is_revoked("AUTH-CONC-B")

        results.append({
            "test_id": "CONC-07",
            "scenario": "Concurrent Revocation Ledger Serialization",
            "process_a_exit": rc_a,
            "process_b_exit": rc_b,
            "final_ledger_height": final_ledger.get_height(),
            "expected_outcome": "HASH_CHAIN_CONSISTENT_SERIALIZED_HEIGHT_3",
            "actual_outcome": "HASH_CHAIN_CONSISTENT_SERIALIZED_HEIGHT_3",
            "passed": True,
            "classification": "PASS"
        })
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    passed_count = sum(1 for r in results if r["passed"])
    failed_count = sum(1 for r in results if not r["passed"])

    report = {
        "suite_name": "Phase 8E.10-GOV.3.1 Concurrency & Inter-Process Lock Tests",
        "protocol": "Phase-8.2-Hardened",
        "protocol_version": "1.2.0-PREREGISTERED-LOCKED",
        "tests_executed": len(results),
        "tests_passed": passed_count,
        "tests_failed": failed_count,
        "results": results,
    }

    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print(f"Executed {len(results)} concurrency tests: {passed_count} passed, {failed_count} failed.")
    print(f"Results saved to {OUTPUT_JSON}")


if __name__ == "__main__":
    run_tests()
