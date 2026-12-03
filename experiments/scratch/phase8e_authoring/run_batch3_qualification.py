"""Execution runner for Phase 8E Batch-3 Non-Inferential Task Qualification Pipeline.

Executes all 11 qualification gates deterministically for the 3 Batch-3 calibration candidates:
- Tier 1: p8e-calibration-16
- Tier 2: p8e-calibration-17
- Tier 3: p8e-calibration-18

GUARANTEES:
- Zero live model calls
- Zero provider quota consumed
- Zero A/B/C experimental runs
- Zero INT-5 experimental repairs
- Deterministic, hermetic local verification
- Strict preservation of previous batches and historical datasets
"""

import asyncio
import hashlib
import json
import os
import sys
import time
from typing import Any

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.abspath("."))

from experiments.scratch.phase8e_authoring.build_batch3_candidates import (
    build_candidate_16,
    build_candidate_17,
    build_candidate_18,
)
from experiments.scratch.phase8e_authoring.qualification.engine import QualificationEngine
from experiments.scratch.phase8e_authoring.qualification.models import (
    CandidateTaskPackage,
    GateStatus,
    QualificationRecord,
    compute_sha256,
    utc_now_iso,
)


def compute_file_sha256(filepath: str) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(8192):
            h.update(chunk)
    return h.hexdigest()


async def run_batch3_pipeline():
    start_time = time.time()
    print("=" * 80)
    print("PHASE 8E — BATCH 3 NON-INFERENTIAL TASK QUALIFICATION RUNNER")
    print("Protocol: Phase-8.2-Hardened")
    print("Target: 3 New Calibration Candidates (1 Tier 1, 1 Tier 2, 1 Tier 3)")
    print("=" * 80)

    # 1. Pre-flight verification of frozen baselines
    p8d_raw = "scratch/phase8d_attempt8_raw.json"
    p8d_analysis = "scratch/phase8d_attempt8_analysis.json"
    p8e_design = "scratch/PHASE_8E_EXPERIMENT_DESIGN.md"

    expected_p8d_raw = "f0660e981253fa06cb93d772b85ed85816fc4ce9d2d0860aae64e2112632b665"
    expected_p8d_analysis = "6d1d576b531ba28c03b852968658fe520c237799164e789825c1bf5329a783d0"
    expected_p8e_design = "a92ee70bfaeffc43bddf607f4cfe24a0fe66bcd2558364bbe1c60935a4b86b91"

    assert compute_file_sha256(p8d_raw) == expected_p8d_raw, "Pre-flight: Phase 8D raw hash mismatch"
    assert compute_file_sha256(p8d_analysis) == expected_p8d_analysis, "Pre-flight: Phase 8D analysis hash mismatch"
    assert compute_file_sha256(p8e_design) == expected_p8e_design, "Pre-flight: Phase 8E design hash mismatch"
    print("[PRE-FLIGHT] All frozen artifacts verified byte-identical.")

    # 2. Instantiate candidates
    packages = [
        build_candidate_16(),
        build_candidate_17(),
        build_candidate_18(),
    ]
    print(f"[CANDIDATES] Instantiated {len(packages)} Batch-3 candidate packages.")

    # 3. Qualify each candidate through all 11 gates
    engine = QualificationEngine()
    records: dict[str, QualificationRecord] = {}
    candidate_hashes: dict[str, Any] = {}

    for pkg in packages:
        print(f"\n--- Qualifying Candidate: {pkg.task_id} ({pkg.tier} - {pkg.domain_family}) ---")
        rec = await engine.qualify_candidate(pkg, timeout_seconds=45.0)
        records[pkg.task_id] = rec

        status_str = "ELIGIBLE" if rec.experimental_eligible else "REJECTED"
        print(f"[{status_str}] {pkg.task_id} -> Eligible: {rec.experimental_eligible}")
        if not rec.experimental_eligible:
            print(f"  Rejection Reason: {rec.rejection_reason}")

        candidate_hashes[pkg.task_id] = {
            "tier": pkg.tier,
            "domain_family": pkg.domain_family,
            "workspace_hash": rec.workspace_hash,
            "manifest_hash": rec.manifest_hash,
            "test_hashes": rec.test_hashes,
            "initial_file_hashes": {k: compute_sha256(v) for k, v in pkg.initial_files.items()},
            "reference_file_hashes": {k: compute_sha256(v) for k, v in pkg.reference_solution.items()},
        }

    duration = round(time.time() - start_time, 2)
    passed_count = sum(1 for r in records.values() if r.experimental_eligible)
    failed_count = sum(1 for r in records.values() if not r.experimental_eligible)

    print("\n" + "=" * 80)
    print(f"BATCH 3 QUALIFICATION COMPLETE in {duration}s")
    print(f"Evaluated: {len(records)} | Eligible: {passed_count} | Rejected: {failed_count}")
    print("=" * 80)

    # Save artifacts
    reports_dir = "scratch/phase8e_authoring/reports"
    hashes_dir = "scratch/phase8e_authoring/hashes"
    os.makedirs(reports_dir, exist_ok=True)
    os.makedirs(hashes_dir, exist_ok=True)

    report_dict = {
        "qualification_run_metadata": {
            "batch": "Batch 3",
            "protocol": "Phase-8.2-Hardened",
            "version": "1.2.0-PREREGISTERED-LOCKED",
            "qualification_stage": "non-inferential",
            "timestamp": utc_now_iso(),
            "total_candidates": len(packages),
            "passed_candidates": passed_count,
            "failed_candidates": failed_count,
            "total_duration_seconds": duration,
            "live_inference_calls": 0,
            "provider_quota_consumed": "$0.00",
            "design_hash_verified": expected_p8e_design,
        },
        "candidates": {k: v.to_dict() for k, v in records.items()},
    }

    report_json_path = os.path.join(reports_dir, "batch3_qualification_report.json")
    with open(report_json_path, "w", encoding="utf-8") as f:
        json.dump(report_dict, f, indent=2)
    print(f"[REPORT] Saved machine-readable report to {report_json_path}")

    hashes_json_path = os.path.join(hashes_dir, "batch3_candidate_hashes.json")
    with open(hashes_json_path, "w", encoding="utf-8") as f:
        json.dump(candidate_hashes, f, indent=2)
    print(f"[HASHES] Saved candidate hashes to {hashes_json_path}")

    return records, report_dict


if __name__ == "__main__":
    asyncio.run(run_batch3_pipeline())
