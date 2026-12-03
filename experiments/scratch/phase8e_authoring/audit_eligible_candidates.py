"""Audit and extract complete metadata for all 13 eligible Phase 8E candidates."""

import os
import json
import hashlib
from typing import Any


def load_json(p: str) -> dict[str, Any]:
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def sha256_file(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def audit_portfolio():
    q1 = load_json("scratch/phase8e_authoring/reports/qualification_report.json")["candidates"]
    q2 = load_json("scratch/phase8e_authoring/reports/batch2_qualification_report.json")["candidates"]
    q3_path = "scratch/phase8e_authoring/reports/batch3_qualification_report.json"
    q3 = load_json(q3_path)["candidates"] if os.path.exists(q3_path) else {}
    all_q = {**q1, **q2, **q3}

    eligible_ids = sorted([cid for cid, cdata in all_q.items() if cdata.get("experimental_eligible")])
    rejected_ids = sorted([cid for cid, cdata in all_q.items() if not cdata.get("experimental_eligible")])

    print(f"Total candidates evaluated: {len(all_q)}")
    print(f"Eligible count: {len(eligible_ids)} -> {eligible_ids}")
    print(f"Rejected count: {len(rejected_ids)} -> {rejected_ids}")

    portfolio_data = {
        "audit_version": "1.0.0-Phase8E.3",
        "total_evaluated": len(all_q),
        "total_eligible": len(eligible_ids),
        "total_rejected": len(rejected_ids),
        "eligible_candidates": [],
        "rejected_candidates": [],
    }

    for cid in eligible_ids:
        cdata = all_q[cid]
        c_dir = os.path.join("scratch/phase8e_authoring/candidates", cid)
        spec = load_json(os.path.join(c_dir, "task_spec.json"))
        diff = load_json(os.path.join(c_dir, "difficulty_record.json"))

        target_files = spec.get("expected_files", [])
        
        # Test structure
        test_acc_path = os.path.join(c_dir, "workspace", "tests", "test_acceptance.py")
        test_inv_path = os.path.join(c_dir, "workspace", "tests", "test_invariants.py")
        has_acc = os.path.exists(test_acc_path)
        has_inv = os.path.exists(test_inv_path)
        
        # Gates summary
        gates_summary = {}
        for gid, ginfo in cdata.get("gates", {}).items():
            gates_summary[gid] = {
                "name": ginfo.get("gate_name"),
                "status": ginfo.get("status"),
            }

        # Reproducibility status from Gate 10
        g10_info = cdata.get("gates", {}).get("GATE_10", {})
        repro_status = g10_info.get("status") == "PASS"

        # Oracle status from Gate 1
        g1_info = cdata.get("gates", {}).get("GATE_1", {})
        oracle_status = "PASS_100_PERCENT" if g1_info.get("status") == "PASS" else "FAIL"

        manifest_hash = cdata.get("manifest_hash")
        workspace_hash = cdata.get("workspace_hash")

        candidate_entry = {
            "candidate_id": cid,
            "title": spec.get("title"),
            "tier": diff.get("tier"),
            "domain_family": diff.get("domain_family"),
            "affected_files_count": diff.get("affected_files_count"),
            "relevant_modules_count": diff.get("relevant_modules_count"),
            "dependency_graph_characteristics": diff.get("dependency_graph_characteristics"),
            "cross_boundary_contracts": diff.get("cross_boundary_contracts"),
            "state_concurrency_requirements": diff.get("state_concurrency_requirements"),
            "expected_reasoning_horizon": diff.get("expected_reasoning_horizon"),
            "expected_non_local_failure_modes": diff.get("expected_non_local_failure_modes"),
            "why_int5_alone_insufficient": diff.get("why_int5_alone_insufficient"),
            "why_not_merely_more_tokens": diff.get("why_not_merely_more_tokens"),
            "target_files": target_files,
            "invariant_and_test_structure": {
                "has_test_acceptance": has_acc,
                "has_test_invariants": has_inv,
                "acceptance_criteria_count": len(spec.get("acceptance_criteria", [])),
                "invariant_criteria_count": len(spec.get("invariant_criteria", [])),
                "acceptance_criteria": spec.get("acceptance_criteria", []),
                "invariant_criteria": spec.get("invariant_criteria", []),
            },
            "oracle_status": oracle_status,
            "gate_results": gates_summary,
            "reproducibility_verified": repro_status,
            "workspace_hash": workspace_hash,
            "manifest_hash": manifest_hash,
        }
        portfolio_data["eligible_candidates"].append(candidate_entry)

    for cid in rejected_ids:
        cdata = all_q[cid]
        c_dir = os.path.join("scratch/phase8e_authoring/candidates", cid)
        spec = load_json(os.path.join(c_dir, "task_spec.json"))
        diff = load_json(os.path.join(c_dir, "difficulty_record.json"))
        portfolio_data["rejected_candidates"].append({
            "candidate_id": cid,
            "tier": diff.get("tier"),
            "domain_family": diff.get("domain_family"),
            "rejection_reason": cdata.get("rejection_reason"),
            "manifest_hash": cdata.get("manifest_hash"),
            "workspace_hash": cdata.get("workspace_hash"),
        })

    out_json = "scratch/phase8e_authoring/reports/phase8e3_portfolio_audit.json"
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(portfolio_data, f, indent=2)
    print(f"Saved machine-readable portfolio audit to {out_json}")


if __name__ == "__main__":
    audit_portfolio()
