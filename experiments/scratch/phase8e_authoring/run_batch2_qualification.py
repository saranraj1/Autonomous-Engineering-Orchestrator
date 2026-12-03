"""Execution runner for Phase 8E Batch-2 Non-Inferential Task Qualification Pipeline.

Executes all 11 qualification gates deterministically for the 9 Batch-2 calibration candidates:
- Tier 1: p8e-calibration-07, p8e-calibration-08, p8e-calibration-09
- Tier 2: p8e-calibration-10, p8e-calibration-11, p8e-calibration-12
- Tier 3: p8e-calibration-13, p8e-calibration-14, p8e-calibration-15

Produces:
- manifests/batch2_candidates_manifest.json
- reports/batch2_qualification_report.json
- reports/batch2_qualification_summary.md
- reports/batch2_structural_audit.json
- hashes/batch2_candidate_hashes.json

GUARANTEES:
- Zero live model calls
- Zero provider quota consumed
- Zero A/B/C experimental runs
- Zero INT-5 experimental repairs
- Deterministic, hermetic local verification
- Strict preservation of Stage-1 artifacts and historical datasets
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

from experiments.scratch.phase8e_authoring.build_batch2_candidates import get_all_batch2_candidates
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


def generate_structural_audit(packages: list[CandidateTaskPackage]) -> dict[str, Any]:
    """Generates deterministic structural audit without model performance metrics."""
    audit_data = {}

    structural_details = {
        "p8e-calibration-07": {
            "module_dependency_edges": [
                ("src/subscription_router.py", "src/filter_engine.py"),
                ("src/filter_engine.py", "src/event_schema.py"),
            ],
            "state_dependencies": "Synchronous priority-ordered subscriber registry dispatch without persistence",
            "invariant_dependencies": "Legacy event backward compatibility, unregistration cleanup, priority monotonicity",
            "expected_failure_propagation_path": "Missing attributes in event schema -> AttributeError in filter engine -> dropped events in router",
            "why_localized_patching_is_insufficient": "Patching router alone cannot inspect event attributes; patching filter engine alone does not sort subscriber delivery",
            "why_the_task_belongs_to_its_assigned_tier": "Involves 3 interacting files in a linear contract pipeline with shared schema evolution (Tier 1 requirement: 3-4 files, cross-module contract synchronization)",
        },
        "p8e-calibration-08": {
            "module_dependency_edges": [
                ("src/telemetry_collector.py", "src/window_bucket.py"),
                ("src/window_bucket.py", "src/metric_types.py"),
            ],
            "state_dependencies": "Rolling time-window bucket state, monotonic latest timestamp tracking, late-arrival buffer",
            "invariant_dependencies": "Late points beyond grace period dropped, empty collector flushes return empty results, quantile bounds",
            "expected_failure_propagation_path": "Missing p95 in metric types -> TypeError on summary emit; unsorted bucket samples -> invalid quantile calculation",
            "why_localized_patching_is_insufficient": "Collector cannot emit percentiles without bucket sample retention; bucket cannot group without collector tag partitioning",
            "why_the_task_belongs_to_its_assigned_tier": "Involves 3 interacting files coordinating time-window slicing and multidimensional metrics (Tier 1 requirement: 3-4 files)",
        },
        "p8e-calibration-09": {
            "module_dependency_edges": [
                ("src/cache_coordinator.py", "src/lru_index.py"),
                ("src/cache_coordinator.py", "src/cache_entry.py"),
            ],
            "state_dependencies": "Doubly-linked recency order in index, cumulative byte-cost counter in coordinator, entry TTL timestamps",
            "invariant_dependencies": "Total cost never exceeds max_cost_bytes, oversized items rejected without purge, expired keys freed",
            "expected_failure_propagation_path": "Missing cost in entry -> coordinator cannot deduct on eviction; missing TTL check -> expired stale entries returned",
            "why_localized_patching_is_insufficient": "Patching coordinator without LRU index changes evicts wrong items; patching index without entry cost violates byte capacity",
            "why_the_task_belongs_to_its_assigned_tier": "Involves 3 interacting files coordinating index recency and capacity-constrained cache store (Tier 1 requirement: 3-4 files)",
        },
        "p8e-calibration-10": {
            "module_dependency_edges": [
                ("src/job_orchestrator.py", "src/compensation_journal.py"),
                ("src/job_orchestrator.py", "src/task_worker.py"),
                ("src/job_orchestrator.py", "src/job_state.py"),
                ("src/task_worker.py", "src/job_state.py"),
            ],
            "state_dependencies": "Workflow lifecycle state machine (PENDING, RUNNING, COMPENSATING, COMPENSATED, COMPENSATION_FAILED), append-only journal",
            "invariant_dependencies": "Reverse-order rollback, unhandled compensation errors trigger COMPENSATION_FAILED, empty workflows complete safely",
            "expected_failure_propagation_path": "Step failure in worker -> orchestrator catch block -> journal reverse iteration -> undo execution -> state transition",
            "why_localized_patching_is_insufficient": "Patching worker try-except suppresses rollback; patching journal alone does not invoke orchestrator state machine",
            "why_the_task_belongs_to_its_assigned_tier": "Involves 4 interacting files coordinating distributed saga compensation and lifecycle state machine (Tier 2 requirement: 4-5 files, rollback/compensation)",
        },
        "p8e-calibration-11": {
            "module_dependency_edges": [
                ("src/arbiter.py", "src/wait_for_detector.py"),
                ("src/arbiter.py", "src/lock_grant.py"),
                ("src/arbiter.py", "src/resource_graph.py"),
            ],
            "state_dependencies": "Active lock grant table, held resources per transaction, directed wait-for graph edges",
            "invariant_dependencies": "Exclusive lock mutual exclusion, shared lock concurrency, cycle detection victim abort, clean release",
            "expected_failure_propagation_path": "Conflicting lock request -> wait-for edge registered -> cycle detected -> victim transaction aborted -> resources released",
            "why_localized_patching_is_insufficient": "Arbiter cannot detect deadlocks without cycle detector; detector cannot release locks without arbiter held-resource table",
            "why_the_task_belongs_to_its_assigned_tier": "Involves 4 interacting files coordinating concurrency control, shared/exclusive modes, and deadlock detection (Tier 2 requirement: 4-5 files, concurrency/locking)",
        },
        "p8e-calibration-12": {
            "module_dependency_edges": [
                ("src/connection_pool.py", "src/health_monitor.py"),
                ("src/connection_pool.py", "src/circuit_breaker.py"),
                ("src/connection_pool.py", "src/connection_state.py"),
                ("src/health_monitor.py", "src/circuit_breaker.py"),
            ],
            "state_dependencies": "Pool lease table, 3-state circuit breaker (CLOSED, OPEN, HALF_OPEN), connection lifecycle states (IDLE, IN_USE, DRAINING, CLOSED, FAULTY)",
            "invariant_dependencies": "Max pool capacity bound, faulty connection quarantine, graceful drain lease completion, canary trial in HALF_OPEN",
            "expected_failure_propagation_path": "Downstream failures -> health monitor marks FAULTY -> circuit breaker trips to OPEN -> pool rejects new acquires -> reset timer enables HALF_OPEN",
            "why_localized_patching_is_insufficient": "Patching pool cannot handle reset timeouts without circuit breaker; patching breaker does not isolate faulty connections",
            "why_the_task_belongs_to_its_assigned_tier": "Involves 4 interacting files coordinating connection lifecycle, circuit state machine, and graceful drain (Tier 2 requirement: 4-5 files, state-machine/lifecycle invariants)",
        },
        "p8e-calibration-13": {
            "module_dependency_edges": [
                ("src/schema_facade.py", "src/dual_writer.py"),
                ("src/dual_writer.py", "src/migration_adapter.py"),
                ("src/migration_adapter.py", "src/v1_schema.py"),
                ("src/migration_adapter.py", "src/v2_schema.py"),
                ("src/schema_facade.py", "src/v1_schema.py"),
                ("src/schema_facade.py", "src/v2_schema.py"),
            ],
            "state_dependencies": "Dual-store dictionary persistence across V1 and V2 stores, divergence audit log",
            "invariant_dependencies": "Bi-directional loss-less conversion, single-word name edge case handling, zero divergence during valid writes",
            "expected_failure_propagation_path": "Write V1 -> adapter converts V1->V2 -> shadow store populated; read V2 query checks V2 then falls back to V1 adapter",
            "why_localized_patching_is_insufficient": "Updating V1->V2 without V2->V1 breaks dual-writing; patching facade without adapter fails cross-version queries",
            "why_the_task_belongs_to_its_assigned_tier": "Involves 5 interacting files coordinating bi-directional schema migration and dual-write facade (Tier 3 requirement: 5-8 files, backward compatibility)",
        },
        "p8e-calibration-14": {
            "module_dependency_edges": [
                ("src/projection_engine.py", "src/event_store.py"),
                ("src/projection_engine.py", "src/snapshot_manager.py"),
                ("src/projection_engine.py", "src/aggregate_root.py"),
                ("src/aggregate_root.py", "src/event_envelope.py"),
                ("src/event_store.py", "src/event_envelope.py"),
            ],
            "state_dependencies": "Append-only event stream with monotonic sequence numbers, periodic snapshot state dictionary, domain aggregate in-memory state",
            "invariant_dependencies": "Optimistic concurrency conflict rejection, snapshot sequence boundary alignment, frozen account invariant, funds non-negativity",
            "expected_failure_propagation_path": "Duplicate sequence -> event store raises ConcurrencyConflictError; snapshot restore sets baseline -> forward replay applies only remaining events",
            "why_localized_patching_is_insufficient": "Fixing projection engine alone fails if event store permits duplicate sequences; patching aggregate alone cannot restore snapshots",
            "why_the_task_belongs_to_its_assigned_tier": "Involves 5 interacting files coordinating event sourcing, optimistic concurrency, snapshots, and CQRS projections (Tier 3 requirement: 5-8 files, multi-component pipeline)",
        },
        "p8e-calibration-15": {
            "module_dependency_edges": [
                ("src/extension_manager.py", "src/plugin_runtime.py"),
                ("src/plugin_runtime.py", "src/sandbox_policy.py"),
                ("src/plugin_runtime.py", "src/resource_tracker.py"),
                ("src/plugin_runtime.py", "src/plugin_contract.py"),
                ("src/extension_manager.py", "src/resource_tracker.py"),
            ],
            "state_dependencies": "Extension registry, capability permission sets, handle allocation registry, topological initialization order list",
            "invariant_dependencies": "Least-privilege capability check, unclosed handle leak detection on unload, missing dependency rejection, clean teardown",
            "expected_failure_propagation_path": "Plugin execution -> runtime checks policy -> capability verified -> resource tracked -> unload audits leaked handles",
            "why_localized_patching_is_insufficient": "Bypassing capability in runtime triggers leak detection; registering plugin without dependency check breaks execution order",
            "why_the_task_belongs_to_its_assigned_tier": "Involves 5 interacting files coordinating plugin capability sandboxing, resource tracking, and lifecycle management (Tier 3 requirement: 5-8 files, plugin/adapter/boundary regression)",
        },
    }

    for pkg in packages:
        sd = structural_details.get(pkg.task_id, {})
        audit_data[pkg.task_id] = {
            "task_id": pkg.task_id,
            "title": pkg.title,
            "tier": pkg.tier,
            "domain_family": pkg.domain_family,
            "affected_files_count": len(pkg.expected_files),
            "affected_files": list(pkg.expected_files),
            "relevant_modules_count": pkg.difficulty_record.relevant_modules_count,
            "module_dependency_edges": sd.get("module_dependency_edges", []),
            "cross_boundary_contracts": pkg.difficulty_record.cross_boundary_contracts,
            "state_dependencies": sd.get("state_dependencies", ""),
            "invariant_dependencies": sd.get("invariant_dependencies", ""),
            "expected_failure_propagation_path": sd.get("expected_failure_propagation_path", ""),
            "why_localized_patching_is_insufficient": sd.get("why_localized_patching_is_insufficient", ""),
            "why_the_task_belongs_to_its_assigned_tier": sd.get("why_the_task_belongs_to_its_assigned_tier", ""),
            "why_int5_alone_insufficient": pkg.difficulty_record.why_int5_alone_insufficient,
            "why_not_merely_more_tokens": pkg.difficulty_record.why_not_merely_more_tokens,
        }

    return audit_data


async def run_batch2_pipeline(
    base_dir: str = "scratch/phase8e_authoring",
) -> tuple[dict[str, QualificationRecord], dict[str, Any]]:
    # 1. Cryptographic pre-flight check of Phase 8D historical datasets and Phase 8E design
    phase8d_raw_path = "scratch/phase8d_attempt8_raw.json"
    phase8d_analysis_path = "scratch/phase8d_attempt8_analysis.json"
    phase8e_design_path = "scratch/PHASE_8E_EXPERIMENT_DESIGN.md"

    assert os.path.exists(phase8d_raw_path), f"Missing {phase8d_raw_path}"
    assert os.path.exists(phase8d_analysis_path), f"Missing {phase8d_analysis_path}"
    assert os.path.exists(phase8e_design_path), f"Missing {phase8e_design_path}"

    raw_hash = compute_file_sha256(phase8d_raw_path)
    analysis_hash = compute_file_sha256(phase8d_analysis_path)
    design_hash = compute_file_sha256(phase8e_design_path)

    expected_raw_hash = "f0660e981253fa06cb93d772b85ed85816fc4ce9d2d0860aae64e2112632b665"
    expected_analysis_hash = "6d1d576b531ba28c03b852968658fe520c237799164e789825c1bf5329a783d0"
    expected_design_hash = "a92ee70bfaeffc43bddf607f4cfe24a0fe66bcd2558364bbe1c60935a4b86b91"

    if raw_hash != expected_raw_hash:
        raise RuntimeError(f"CRITICAL: Phase 8D raw hash mismatch! Got {raw_hash}, expected {expected_raw_hash}")
    if analysis_hash != expected_analysis_hash:
        raise RuntimeError(f"CRITICAL: Phase 8D analysis hash mismatch! Got {analysis_hash}, expected {expected_analysis_hash}")
    if design_hash != expected_design_hash:
        raise RuntimeError(f"CRITICAL: Phase 8E design hash mismatch! Got {design_hash}, expected {expected_design_hash}")

    print("[PRE-FLIGHT] Historical Phase 8D datasets and frozen Phase 8E design hashes verified strictly.")

    # 2. Mechanically enforce non-inferential mode
    os.environ["PHASE8E_NONINFERENTIAL"] = "1"
    print("[GUARD] Live model inference is strictly disabled (PHASE8E_NONINFERENTIAL=1). Non-inferential qualification mode.")

    engine = QualificationEngine()
    packages = get_all_batch2_candidates()

    records: dict[str, QualificationRecord] = {}
    candidate_hashes: dict[str, dict[str, Any]] = {}

    reports_dir = os.path.join(base_dir, "reports")
    hashes_dir = os.path.join(base_dir, "hashes")
    os.makedirs(reports_dir, exist_ok=True)
    os.makedirs(hashes_dir, exist_ok=True)

    print(f"\n[EXECUTION] Starting 11-gate qualification for {len(packages)} Batch-2 candidates...\n")

    start_total = time.time()

    for i, pkg in enumerate(packages, 1):
        print(f"--- Qualifying Batch-2 Candidate {i}/{len(packages)}: {pkg.task_id} ({pkg.tier}) ---")
        t0 = time.time()
        record = await engine.qualify_candidate(pkg)
        elapsed = time.time() - t0
        records[pkg.task_id] = record

        print(f"Candidate {pkg.task_id}: {'ELIGIBLE (ALL 11 GATES PASSED)' if record.experimental_eligible else 'REJECTED'}")
        for g_id, g_res in sorted(record.gates.items()):
            status_symbol = "PASS" if g_res["status"] == "PASS" else "FAIL"
            print(f"  [{status_symbol}] {g_id}: {g_res['gate_name']}")
            if g_res["status"] != "PASS":
                print(f"         Error: {g_res.get('error_message')}")

        if record.rejection_reason:
            print(f"  Primary Rejection Reason: {record.rejection_reason}")
        print(f"  Time taken: {elapsed:.2f}s\n")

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

    # 3. Write machine-readable qualification report
    report_dict = {
        "qualification_run_metadata": {
            "batch": "Batch 2 Calibration",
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
            "design_hash_verified": design_hash,
            "live_inference_calls": 0,
            "provider_quota_consumed": 0,
        },
        "candidates": {task_id: rec.to_dict() for task_id, rec in records.items()},
    }

    report_json_path = os.path.join(reports_dir, "batch2_qualification_report.json")
    with open(report_json_path, "w", encoding="utf-8") as f:
        json.dump(report_dict, f, indent=2)
    print(f"[REPORT] Saved machine-readable report to {report_json_path}")

    # 4. Write cryptographic candidate hashes
    hashes_json_path = os.path.join(hashes_dir, "batch2_candidate_hashes.json")
    with open(hashes_json_path, "w", encoding="utf-8") as f:
        json.dump(candidate_hashes, f, indent=2)
    print(f"[HASHES] Saved candidate hashes to {hashes_json_path}")

    # 5. Write structural audit
    structural_audit_data = generate_structural_audit(packages)
    audit_json_path = os.path.join(reports_dir, "batch2_structural_audit.json")
    with open(audit_json_path, "w", encoding="utf-8") as f:
        json.dump(structural_audit_data, f, indent=2)
    print(f"[AUDIT] Saved structural audit to {audit_json_path}")

    # 6. Write human-readable summary
    summary_md_path = os.path.join(reports_dir, "batch2_qualification_summary.md")
    with open(summary_md_path, "w", encoding="utf-8") as f:
        f.write(generate_summary_markdown(report_dict, packages, structural_audit_data))
    print(f"[SUMMARY] Saved human-readable summary to {summary_md_path}")

    return records, report_dict


def generate_summary_markdown(
    report: dict[str, Any],
    packages: list[CandidateTaskPackage],
    structural_audit: dict[str, Any],
) -> str:
    meta = report["qualification_run_metadata"]
    pkg_map = {p.task_id: p for p in packages}

    lines = [
        "# Phase 8E — Calibration Batch 2 Qualification Summary Report",
        "",
        "## Executive Summary",
        "",
        f"- **Batch**: `{meta['batch']}`",
        f"- **Protocol**: `{meta['protocol']}`",
        f"- **Version**: `{meta['version']}`",
        f"- **Qualification Stage**: `{meta['qualification_stage']}`",
        f"- **Timestamp**: `{meta['timestamp']}`",
        f"- **Candidates Evaluated**: `{meta['total_candidates']}` (3 Tier 1, 3 Tier 2, 3 Tier 3)",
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
        "## Structural Audit & Non-Locality Analysis",
        "",
    ])

    for task_id, cand in report["candidates"].items():
        pkg = pkg_map.get(task_id)
        audit = structural_audit.get(task_id, {})
        gates = cand["gates"]
        status_str = "ELIGIBLE (All 11 gates passed)" if cand["experimental_eligible"] else f"REJECTED: {cand.get('rejection_reason')}"

        lines.extend([
            f"### Candidate: `{task_id}` — {pkg.title if pkg else ''}",
            f"- **Tier**: {cand['tier']}",
            f"- **Domain Family**: {pkg.domain_family if pkg else 'N/A'}",
            f"- **Overall Status**: {status_str}",
            f"- **Affected Files**: `{audit.get('affected_files')}` ({len(audit.get('affected_files', []))} files)",
            f"- **Relevant Modules**: {audit.get('relevant_modules_count')}",
            f"- **Dependency Edges**: `{audit.get('module_dependency_edges')}`",
            f"- **State Dependencies**: {audit.get('state_dependencies')}",
            f"- **Invariant Dependencies**: {audit.get('invariant_dependencies')}",
            f"- **Failure Propagation Path**: {audit.get('expected_failure_propagation_path')}",
            f"- **Why Localized Patching Is Insufficient**: {audit.get('why_localized_patching_is_insufficient')}",
            f"- **Why Belongs to Tier**: {audit.get('why_the_task_belongs_to_its_assigned_tier')}",
            "",
            "#### Gate 7 (Intervention Audit) Evidence:",
        ])
        g7 = gates.get("GATE_7", {})
        ev7 = g7.get("evidence", {})
        lines.append(f"- *Model*: {ev7.get('intervention_model')}")
        lines.append(f"- *Non-Locality Confirmed*: `{ev7.get('non_local_confirmed')}`")
        for inv in ev7.get("interventions", []):
            passed_symbol = "PASS (BYPASS!)" if inv.get("passed") else "FAIL (NON-LOCAL VALIDATED)"
            lines.append(f"  - Target `{inv.get('target_file')}`: `{passed_symbol}` (exit code {inv.get('exit_code')})")

        lines.append("")

    lines.extend([
        "---",
        "",
        "## Calibration Governance Note",
        "",
        "These nine candidates constitute Calibration Batch 2.",
        "Per the non-negotiable governance:",
        "1. They are NOT yet certified or declared part of the locked N=60 experimental benchmark.",
        "2. Zero model inference was executed.",
        "3. Zero provider quota was consumed.",
        "4. No model outcome or speculative difficulty was used to accept or reject candidates.",
        "5. The authoring pipeline and qualification gates operate completely deterministically.",
        "",
    ])

    return "\n".join(lines)


if __name__ == "__main__":
    asyncio.run(run_batch2_pipeline())
