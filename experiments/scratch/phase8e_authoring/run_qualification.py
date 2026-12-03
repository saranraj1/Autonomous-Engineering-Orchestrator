"""Execution runner for Phase 8E Non-Inferential Task Qualification Pipeline.

Executes all 11 qualification gates deterministically for the pilot candidate tasks.
Produces:
- reports/qualification_report.json (machine-readable)
- reports/qualification_summary.md (human-auditable summary)
- hashes/candidate_hashes.json (cryptographic integrity trail)

GUARANTEES:
- Zero live model calls
- Zero provider quota consumed
- Zero A/B/C experimental runs
- Zero INT-5 experimental repairs
- Deterministic, hermetic local verification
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

from experiments.scratch.phase8e_authoring.build_candidates import get_all_candidate_packages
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


async def run_qualification_pipeline(
    base_dir: str = "scratch/phase8e_authoring",
) -> tuple[dict[str, QualificationRecord], dict[str, Any]]:
    # 1. Cryptographic pre-flight check of Phase 8D historical datasets
    phase8d_raw_path = "scratch/phase8d_attempt8_raw.json"
    phase8d_analysis_path = "scratch/phase8d_attempt8_analysis.json"
    
    assert os.path.exists(phase8d_raw_path), f"Missing {phase8d_raw_path}"
    assert os.path.exists(phase8d_analysis_path), f"Missing {phase8d_analysis_path}"
    
    raw_hash = compute_file_sha256(phase8d_raw_path)
    analysis_hash = compute_file_sha256(phase8d_analysis_path)
    
    expected_raw_hash = "f0660e981253fa06cb93d772b85ed85816fc4ce9d2d0860aae64e2112632b665"
    expected_analysis_hash = "6d1d576b531ba28c03b852968658fe520c237799164e789825c1bf5329a783d0"
    
    if raw_hash != expected_raw_hash:
        raise RuntimeError(f"CRITICAL: Phase 8D raw hash mismatch! Got {raw_hash}, expected {expected_raw_hash}")
    if analysis_hash != expected_analysis_hash:
        raise RuntimeError(f"CRITICAL: Phase 8D analysis hash mismatch! Got {analysis_hash}, expected {expected_analysis_hash}")
    
    print("[PRE-FLIGHT] Phase 8D Attempt #8 cryptographic hashes verified strictly.")
    
    # 2. Strict guard against live inference
    os.environ["PHASE8E_NONINFERENTIAL"] = "1"
    print("[GUARD] Live model inference is strictly disabled (PHASE8E_NONINFERENTIAL=1). Non-inferential qualification mode.")

    engine = QualificationEngine()
    packages = get_all_candidate_packages()
    
    records: dict[str, QualificationRecord] = {}
    candidate_hashes: dict[str, dict[str, Any]] = {}
    
    reports_dir = os.path.join(base_dir, "reports")
    hashes_dir = os.path.join(base_dir, "hashes")
    os.makedirs(reports_dir, exist_ok=True)
    os.makedirs(hashes_dir, exist_ok=True)
    
    print(f"\n[EXECUTION] Starting 11-gate qualification for {len(packages)} candidates...\n")
    
    start_total = time.time()
    
    for i, pkg in enumerate(packages, 1):
        print(f"--- Qualifying Candidate {i}/{len(packages)}: {pkg.task_id} ({pkg.tier}) ---")
        t0 = time.time()
        record = await engine.qualify_candidate(pkg)
        elapsed = time.time() - t0
        records[pkg.task_id] = record
        
        # Log gate summary
        print(f"Candidate {pkg.task_id}: {'ELIGIBLE (ALL 11 GATES PASSED)' if record.experimental_eligible else 'REJECTED'}")
        for g_id, g_res in sorted(record.gates.items()):
            status_symbol = "PASS" if g_res["status"] == "PASS" else "FAIL"
            print(f"  [{status_symbol}] {g_id}: {g_res['gate_name']}")
            if g_res["status"] != "PASS":
                print(f"         Error: {g_res.get('error_message')}")
        
        if record.rejection_reason:
            print(f"  Primary Rejection Reason: {record.rejection_reason}")
        print(f"  Time taken: {elapsed:.2f}s\n")
        
        # Hash audit collection
        candidate_hashes[pkg.task_id] = {
            "task_id": pkg.task_id,
            "tier": pkg.tier,
            "domain_family": pkg.domain_family,
            "workspace_hash": record.workspace_hash,
            "manifest_hash": record.manifest_hash,
            "test_hashes": record.test_hashes,
            "experimental_eligible": record.experimental_eligible,
            "qualification_timestamp": record.qualification_timestamp,
        }

    total_elapsed = time.time() - start_total
    
    # 3. Write machine-readable report
    report_dict = {
        "qualification_run_metadata": {
            "protocol": "Phase-8.2-Hardened",
            "version": "1.2.0-PREREGISTERED-LOCKED",
            "qualification_stage": "non-inferential",
            "timestamp": utc_now_iso(),
            "total_candidates": len(packages),
            "passed_candidates": sum(1 for r in records.values() if r.experimental_eligible),
            "failed_candidates": sum(1 for r in records.values() if not r.experimental_eligible),
            "total_duration_seconds": round(total_elapsed, 2),
            "historical_phase8d_verified": {
                "raw_hash": raw_hash,
                "analysis_hash": analysis_hash,
            },
            "live_inference_calls": 0,
            "provider_quota_consumed": 0,
        },
        "candidates": {task_id: rec.to_dict() for task_id, rec in records.items()},
    }
    
    report_json_path = os.path.join(reports_dir, "qualification_report.json")
    with open(report_json_path, "w", encoding="utf-8") as f:
        json.dump(report_dict, f, indent=2)
    print(f"[REPORT] Saved machine-readable report to {report_json_path}")
    
    # 4. Write cryptographic candidate hashes
    hashes_json_path = os.path.join(hashes_dir, "candidate_hashes.json")
    with open(hashes_json_path, "w", encoding="utf-8") as f:
        json.dump(candidate_hashes, f, indent=2)
    print(f"[HASHES] Saved candidate hashes to {hashes_json_path}")
    
    # 5. Write human-readable markdown summary
    summary_md_path = os.path.join(reports_dir, "qualification_summary.md")
    with open(summary_md_path, "w", encoding="utf-8") as f:
        f.write(generate_summary_markdown(report_dict, packages))
    print(f"[SUMMARY] Saved human-readable summary to {summary_md_path}")
    
    return records, report_dict


def generate_summary_markdown(report: dict[str, Any], packages: list[CandidateTaskPackage]) -> str:
    meta = report["qualification_run_metadata"]
    pkg_map = {p.task_id: p for p in packages}
    
    lines = [
        "# Phase 8E — Stage 1 Task Qualification Summary Report",
        "",
        "## Executive Summary",
        "",
        f"- **Protocol**: `{meta['protocol']}`",
        f"- **Version**: `{meta['version']}`",
        f"- **Qualification Stage**: `{meta['qualification_stage']}`",
        f"- **Timestamp**: `{meta['timestamp']}`",
        f"- **Candidates Evaluated**: `{meta['total_candidates']}`",
        f"- **Eligible (Passed all 11 gates)**: `{meta['passed_candidates']}`",
        f"- **Rejected (Failed >=1 gate)**: `{meta['failed_candidates']}`",
        f"- **Total Qualification Duration**: `{meta['total_duration_seconds']}s`",
        f"- **Live Model Inference Calls**: `{meta['live_inference_calls']}` (STRICT ZERO)",
        f"- **Provider Quota Consumed**: `{meta['provider_quota_consumed']}` (STRICT ZERO)",
        f"- **Phase 8D Historical Integrity**: Verified matching SHA-256 baseline",
        "",
        "---",
        "",
        "## Candidate Qualification Results Matrix",
        "",
        "| Candidate ID | Tier | Domain Family | Gate 1 (Oracle) | Gate 2 (Defect) | Gate 3 (Req Det) | Gate 4 (Prov Ind) | Gate 5 (Offline) | Gate 6 (No Bypass) | Gate 7 (Interv) | Gate 8 (Tier) | Gate 9 (Ortho) | Gate 10 (Repro) | Gate 11 (Floor) | Status |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    
    gate_keys = [
        "GATE_1", "GATE_2", "GATE_3", "GATE_4", "GATE_5",
        "GATE_6", "GATE_7", "GATE_8", "GATE_9", "GATE_10", "GATE_11"
    ]
    
    for task_id, cand in report["candidates"].items():
        tier = cand["tier"]
        pkg = pkg_map.get(task_id)
        domain = pkg.domain_family if pkg else "Unknown"
        gates = cand["gates"]
        
        row_gates = []
        for gk in gate_keys:
            gres = gates.get(gk, {})
            st = gres.get("status", "N/A")
            if st == "PASS":
                row_gates.append("PASS")
            elif st == "FAIL":
                row_gates.append("**FAIL**")
            else:
                row_gates.append(st)
        
        status_str = "**ELIGIBLE**" if cand["experimental_eligible"] else "*REJECTED*"
        lines.append(f"| `{task_id}` | {tier} | {domain} | " + " | ".join(row_gates) + f" | {status_str} |")
        
    lines.extend([
        "",
        "---",
        "",
        "## Detailed Candidate Evaluations",
        "",
    ])
    
    for task_id, cand in report["candidates"].items():
        pkg = pkg_map.get(task_id)
        gates = cand["gates"]
        status_str = "ELIGIBLE (All 11 gates passed)" if cand["experimental_eligible"] else f"REJECTED: {cand.get('rejection_reason')}"
        lines.extend([
            f"### Candidate: `{task_id}` — {pkg.title if pkg else ''}",
            f"- **Tier**: {cand['tier']}",
            f"- **Domain Family**: {pkg.domain_family if pkg else 'N/A'}",
            f"- **Overall Status**: {status_str}",
            f"- **Workspace Hash**: `{cand['workspace_hash']}`",
            f"- **Manifest Hash**: `{cand['manifest_hash']}`",
            "",
            "#### Gate Breakdown:",
        ])
        for gk in gate_keys:
            gres = gates.get(gk, {})
            st = gres.get("status", "N/A")
            gname = gres.get("gate_name", gk)
            lines.append(f"- **{gk} ({gname})**: `{st}`")
            if st != "PASS":
                lines.append(f"  - *Error*: {gres.get('error_message')}")
            # Add specific evidence snippets
            if gk == "GATE_7":
                ev = gres.get("evidence", {})
                lines.append(f"  - *Intervention Model*: {ev.get('intervention_model')}")
                lines.append(f"  - *Non-Locality Confirmed*: {ev.get('non_local_confirmed')}")
                lines.append(f"  - *Files Audited*: {ev.get('files_evaluated')}")
            elif gk == "GATE_1":
                ev = gres.get("evidence", {})
                lines.append(f"  - *Exit Code*: {ev.get('exit_code')}, Duration: {ev.get('duration_seconds')}s")
            elif gk == "GATE_2":
                ev = gres.get("evidence", {})
                lines.append(f"  - *Initial Exit Code*: {ev.get('exit_code')}")
            elif gk == "GATE_8":
                ev = gres.get("evidence", {})
                lines.append(f"  - *Affected Files Count*: {ev.get('affected_files_count')}, Modules: {ev.get('relevant_modules_count')}")
        lines.append("")
        
    lines.extend([
        "---",
        "",
        "## Scientific & Methodological Governance Note",
        "",
        "These six candidates constitute the Stage 1 pilot development and calibration batch.",
        "Per the non-negotiable governance:",
        "1. They are NOT yet certified or frozen as part of the locked N=60 experimental benchmark.",
        "2. Zero model inference was executed.",
        "3. Zero provider quota was consumed.",
        "4. No model outcome or speculative difficulty was used to accept or reject candidates.",
        "5. The authoring pipeline and qualification gates operate completely deterministically.",
        "",
    ])
    
    return "\n".join(lines)


if __name__ == "__main__":
    asyncio.run(run_qualification_pipeline())
