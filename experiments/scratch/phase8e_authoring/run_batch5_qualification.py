"""Execution runner for Phase 8E Batch-5 Non-Inferential Task Qualification Pipeline.

Executes all 11 qualification gates deterministically for the 6 Batch-5 calibration candidates:
- Tier 1: p8e-calibration-25
- Tier 1: p8e-calibration-26
- Tier 1: p8e-calibration-27
- Tier 1: p8e-calibration-28
- Tier 2: p8e-calibration-29
- Tier 2: p8e-calibration-30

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
import shutil
import sys
import time
from typing import Any

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.abspath("."))

from experiments.scratch.phase8e_authoring.build_batch5_candidates import get_all_batch5_candidates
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


async def run_batch5_pipeline():
    start_time = time.time()
    print("=" * 80)
    print("PHASE 8E — BATCH 5 NON-INFERENTIAL TASK QUALIFICATION RUNNER")
    print("Protocol: Phase-8.2-Hardened")
    print("Target: 6 New Calibration Candidates (4 Tier 1, 2 Tier 2, 0 Tier 3)")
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
    packages = get_all_batch5_candidates()
    print(f"[CANDIDATES] Instantiated {len(packages)} Batch-5 candidate packages.")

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
    print(f"BATCH 5 QUALIFICATION COMPLETE in {duration}s")
    print(f"Evaluated: {len(records)} | Eligible: {passed_count} | Rejected: {failed_count}")
    print("=" * 80)

    # Save artifacts
    reports_dir = "scratch/phase8e_authoring/reports"
    hashes_dir = "scratch/phase8e_authoring/hashes"
    os.makedirs(reports_dir, exist_ok=True)
    os.makedirs(hashes_dir, exist_ok=True)

    report_dict = {
        "qualification_run_metadata": {
            "batch": "Batch 5",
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

    report_json_path = os.path.join(reports_dir, "batch5_qualification_report.json")
    with open(report_json_path, "w", encoding="utf-8") as f:
        json.dump(report_dict, f, indent=2)
    print(f"[REPORT] Saved machine-readable report to {report_json_path}")

    hashes_json_path = os.path.join(hashes_dir, "batch5_candidate_hashes.json")
    with open(hashes_json_path, "w", encoding="utf-8") as f:
        json.dump(candidate_hashes, f, indent=2)
    print(f"[HASHES] Saved candidate hashes to {hashes_json_path}")

    # Copy to reports dir as well
    shutil.copyfile(hashes_json_path, os.path.join(reports_dir, "batch5_candidate_hashes.json"))

    # Generate Summary Markdown
    generate_summary_markdown(packages, records, report_dict, os.path.join(reports_dir, "batch5_qualification_summary.md"))

    return records, report_dict


def generate_summary_markdown(packages: list[CandidateTaskPackage], records: dict[str, QualificationRecord], report_dict: dict[str, Any], output_path: str):
    meta = report_dict["qualification_run_metadata"]
    lines = [
        "# Phase 8E — Calibration Batch 5 Qualification Summary Report",
        "",
        "## Executive Summary",
        "",
        f"- **Batch**: `{meta['batch']}`",
        f"- **Protocol**: `{meta['protocol']}`",
        f"- **Version**: `{meta['version']}`",
        f"- **Qualification Stage**: `{meta['qualification_stage']}`",
        f"- **Timestamp**: `{meta['timestamp']}`",
        f"- **Candidates Evaluated**: `{meta['total_candidates']}` (4 Tier 1, 2 Tier 2, 0 Tier 3)",
        f"- **Eligible (Passed all 11 gates)**: `{meta['passed_candidates']}`",
        f"- **Rejected (Failed >=1 gate)**: `{meta['failed_candidates']}`",
        f"- **Total Qualification Duration**: `{meta['total_duration_seconds']}s`",
        f"- **Live Model Inference Calls**: `{meta['live_inference_calls']}` (STRICT ZERO)",
        f"- **Provider Quota Consumed**: `{meta['provider_quota_consumed']}` (STRICT ZERO)",
        f"- **Phase 8D Historical Integrity**: Verified SHA-256 match",
        f"- **Phase 8E Design Integrity**: Verified SHA-256 match (`{meta['design_hash_verified']}`)",
        "",
        "---",
        "",
        "## Candidate Qualification Results Matrix",
        "",
        "| Candidate ID | Tier | Domain Family | Gate 1 (Oracle) | Gate 2 (Defect) | Gate 3 (Req Det) | Gate 4 (Prov Ind) | Gate 5 (Offline) | Gate 6 (No Bypass) | Gate 7 (Interv) | Gate 8 (Tier) | Gate 9 (Ortho) | Gate 10 (Repro) | Gate 11 (Floor) | Status |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]

    gate_names = [
        "GATE_1", "GATE_2", "GATE_3", "GATE_4", "GATE_5",
        "GATE_6", "GATE_7", "GATE_8", "GATE_9", "GATE_10", "GATE_11"
    ]

    for pkg in packages:
        rec = records[pkg.task_id]
        status_md = "**ELIGIBLE**" if rec.experimental_eligible else "*REJECTED*"
        gate_statuses = []
        for gid in gate_names:
            gres = rec.gates.get(gid)
            st = gres["status"] if gres else "N/A"
            gate_statuses.append(st)
        
        row = f"| `{pkg.task_id}` | {pkg.tier} | {pkg.domain_family} | " + " | ".join(gate_statuses) + f" | {status_md} |"
        lines.append(row)

    lines.extend([
        "",
        "---",
        "",
        "## Structural Audit & Non-Locality Analysis",
        "",
    ])

    for pkg in packages:
        rec = records[pkg.task_id]
        dr = pkg.difficulty_record
        g7 = rec.gates.get("GATE_7", {})
        g7_evidence = g7.get("evidence", {})
        
        lines.extend([
            f"### Candidate: `{pkg.task_id}` — {pkg.title}",
            f"- **Tier**: {pkg.tier}",
            f"- **Domain Family**: {pkg.domain_family}",
            f"- **Overall Status**: {'ELIGIBLE (All 11 gates passed)' if rec.experimental_eligible else f'REJECTED: {rec.rejection_reason}'}",
            f"- **Affected Files**: `{sorted(list(pkg.initial_files.keys()))}` ({len(pkg.initial_files)} files)",
            f"- **Relevant Modules**: {dr.relevant_modules_count}",
            f"- **Dependency Edges**: {dr.dependency_graph_characteristics}",
            f"- **State Dependencies**: {dr.state_concurrency_requirements}",
            f"- **Invariant Dependencies**: {dr.cross_boundary_contracts}",
            f"- **Failure Propagation Path**: {dr.expected_non_local_failure_modes}",
            f"- **Why Localized Patching Is Insufficient**: {dr.why_int5_alone_insufficient}",
            f"- **Why Belongs to Tier**: {dr.why_not_merely_more_tokens}",
            "",
            "#### Gate 7 (Intervention Audit) Evidence:",
            f"- *Model*: {g7_evidence.get('intervention_model', 'Predefined single-file isolated modification')}",
            f"- *Non-Locality Confirmed*: `{g7_evidence.get('non_local_confirmed')}`",
        ])

        for inv in g7_evidence.get("interventions", []):
            passed_str = "PASS (BYPASS!)" if inv.get("passed") else "FAIL (NON-LOCAL VALIDATED)"
            lines.append(f"  - Target `{inv.get('target_file')}`: `{passed_str}` (exit code {inv.get('exit_code')})")
        lines.append("")

    lines.extend([
        "---",
        "",
        "## Calibration Governance Note",
        "",
        "These six candidates constitute Calibration Batch 5.",
        "Per the non-negotiable governance:",
        "1. They are NOT yet certified or declared part of the locked N=60 experimental benchmark.",
        "2. Zero model inference was executed.",
        "3. Zero provider quota was consumed.",
        "4. No model outcome or speculative difficulty was used to accept or reject candidates.",
        "5. The authoring pipeline and qualification gates operate completely deterministically.",
        "",
    ])

    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"[SUMMARY] Saved qualification summary markdown to {output_path}")


if __name__ == "__main__":
    asyncio.run(run_batch5_pipeline())
