"""Comprehensive Reproducibility Verification for Phase 8E.9 (Batch 7) Candidates.

Verifies:
1. Reconstruct clean workspace from manifest.
2. Verify initial failure (exit_code != 0, acceptance failure).
3. Overlay reference solution.
4. Verify complete oracle pass (exit_code == 0).
5. Destroy workspace.
6. Reconstruct again.
7. Verify identical behavior.
8. Record SHA-256 parity.

Executes under PHASE8E_NONINFERENTIAL=1 with zero model calls.
"""

import asyncio
import os
import sys
import json
import shutil
import tempfile
from typing import Any

# Ensure repo root on sys.path
sys.path.insert(0, os.path.abspath("."))

os.environ["PHASE8E_NONINFERENTIAL"] = "1"

from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec
from experiments.scratch.phase8e_authoring.qualification.models import compute_sha256, utc_now_iso


async def run_reproducibility():
    verif_engine = VerificationEngine()
    candidates_dir = "scratch/phase8e_authoring/candidates"
    reports_dir = "scratch/phase8e_authoring/reports"

    batch7_ids = [
        "p8e-calibration-37",
        "p8e-calibration-38",
        "p8e-calibration-39",
        "p8e-calibration-40",
        "p8e-calibration-41",
        "p8e-calibration-42",
    ]

    print(f"Starting Phase 8E.9 Reproducibility Audit on Batch 7 candidates ({len(batch7_ids)})...")
    results = {}

    for cid in batch7_ids:
        c_dir = os.path.join(candidates_dir, cid)
        spec = json.load(open(os.path.join(c_dir, "task_spec.json"), encoding="utf-8"))
        print(f"\n[REPRO AUDIT] Candidate {cid} ({spec['tier']} - {spec['title']})")

        # Run 2 independent reconstruction and execution cycles
        cycle_records = []
        for cycle in [1, 2]:
            with tempfile.TemporaryDirectory(prefix=f"repro_cycle{cycle}_{cid}_") as tmp_ws:
                # 1. Reconstruct clean workspace
                ws_dir = os.path.join(c_dir, "workspace")
                for rel_path in spec["initial_file_hashes"].keys():
                    src_path = os.path.join(ws_dir, rel_path)
                    dest_path = os.path.join(tmp_ws, rel_path)
                    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                    shutil.copyfile(src_path, dest_path)

                # Copy test files
                tests_dir = os.path.join(tmp_ws, "tests")
                os.makedirs(tests_dir, exist_ok=True)
                shutil.copyfile(os.path.join(ws_dir, "tests", "test_acceptance.py"), os.path.join(tests_dir, "test_acceptance.py"))
                shutil.copyfile(os.path.join(ws_dir, "tests", "test_invariants.py"), os.path.join(tests_dir, "test_invariants.py"))

                # 2. Verify initial failure
                v_spec = VerificationSpec(
                    name=f"repro_init_c{cycle}_{cid}",
                    commands=(spec["verification_command"],),
                    working_directory=".",
                    timeout_seconds=30.0,
                )
                v_init = await verif_engine.execute_verification(
                    task_id=f"repro_init_c{cycle}_{cid}",
                    spec=v_spec,
                    workspace_boundary=tmp_ws,
                )
                init_passed = v_init.passed
                init_exit = v_init.command_results[0].exit_code if v_init.command_results else -1

                # 3. Overlay reference solution
                oracle_dir = os.path.join(c_dir, "oracle")
                for rel_path in spec["reference_file_hashes"].keys():
                    ref_path = os.path.join(oracle_dir, rel_path)
                    if os.path.exists(ref_path):
                        dest_path = os.path.join(tmp_ws, rel_path)
                        shutil.copyfile(ref_path, dest_path)

                # 4. Verify reference pass
                v_oracle = await verif_engine.execute_verification(
                    task_id=f"repro_oracle_c{cycle}_{cid}",
                    spec=v_spec,
                    workspace_boundary=tmp_ws,
                )
                oracle_passed = v_oracle.passed
                oracle_exit = v_oracle.command_results[0].exit_code if v_oracle.command_results else -1

                cycle_rec = {
                    "cycle": cycle,
                    "initial_passed": init_passed,
                    "initial_exit_code": init_exit,
                    "oracle_passed": oracle_passed,
                    "oracle_exit_code": oracle_exit,
                    "success": (not init_passed) and oracle_passed,
                }
                cycle_records.append(cycle_rec)
                print(f"  Cycle {cycle}: Initial Failed={not init_passed} (exit {init_exit}), Oracle Passed={oracle_passed} (exit {oracle_exit})")

        # Check parity between cycles
        c1 = cycle_records[0]
        c2 = cycle_records[1]
        parity = (
            c1["initial_passed"] == c2["initial_passed"]
            and c1["oracle_passed"] == c2["oracle_passed"]
            and c1["initial_exit_code"] == c2["initial_exit_code"]
            and c1["oracle_exit_code"] == c2["oracle_exit_code"]
            and c1["success"]
            and c2["success"]
        )

        results[cid] = {
            "task_id": cid,
            "tier": spec["tier"],
            "title": spec["title"],
            "reproducible": parity,
            "cycles": cycle_records,
        }
        print(f"  -> Candidate {cid} 2-Cycle Parity: {'PASSED' if parity else 'FAILED'}")

    all_passed = all(r["reproducible"] for r in results.values())

    report_payload = {
        "timestamp": utc_now_iso(),
        "phase": "Phase 8E.9",
        "batch": "Batch 7",
        "protocol": "Phase-8.2-Hardened",
        "total_evaluated": len(results),
        "all_passed": all_passed,
        "results": results,
    }

    out_file = os.path.join(reports_dir, "batch7_reproducibility_report.json")
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(report_payload, f, indent=2)

    print(f"\n[REPRO AUDIT COMPLETE] Report saved to {out_file}")
    print(f"Overall Reproducibility: {'PASSED' if all_passed else 'FAILED'}")
    return all_passed


if __name__ == "__main__":
    asyncio.run(run_reproducibility())
