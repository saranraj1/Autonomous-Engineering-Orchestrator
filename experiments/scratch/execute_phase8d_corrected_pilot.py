"""Phase 8D Corrected Pilot Execution Script.

Pre-registered Experiment Identifier: phase8d-corrected-pilot-01
Protocol: Phase-8.1-Hardened
Sample: N=15 matched task specifications across Conditions A, B, C (45 total executions).
Concurrency: 1
"""

import json
import os
import sys
import time

os.environ["TEMPORARILY_DISABLE_PROTOBUF_VERSION_CHECK"] = "true"
from pathlib import Path
from typing import Any

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from experiments.scratch.execute_phase8d_pilot import create_task_specs, AntigravityLiveBridge
from src.benchmarking.multi_agent.controller import ExperimentController
from src.benchmarking.multi_agent.models import (
    Condition,
    ExperimentState,
    ProviderInfrastructureError,
)
from src.verification.engine import VerificationEngine


def run_corrected_pilot():
    print("================================================================================")
    print("EXECUTING PHASE 8D CORRECTED PILOT (phase8d-corrected-pilot-01)")
    print("Protocol: Phase-8.1-Hardened | N=15 matched tasks x 3 conditions = 45 runs")
    print("================================================================================")

    # 1. Pre-flight verification
    tasks = create_task_specs()
    assert len(tasks) == 15, f"Expected 15 tasks, got {len(tasks)}"
    print(f"Verified 15 task specifications loaded.")

    # Check that all four prior forensic datasets exist, match exact hashes, and are untouched
    import hashlib
    forensic_manifest = {
        "scratch/phase8d_pilot_raw.json": ("decc14ddfe51f6205b6c036b2d6b00b993ef7fa0f1f109c268d6820070c373c0", 45),
        "scratch/phase8d_partial_21_forensic_raw.json": ("0c565781cc4d346d464b2fe27766dbfc1b4784767a17be5ab52d6ec3cd017fc2", 21),
        "scratch/phase8d_partial_17_forensic_raw.json": ("58fac15d53112ccb8203d124160816adb4e4862792094cb3b5ed1979f21dedf4", 17),
        "scratch/phase8d_attempt4_forensic_raw.json": ("dfba8f52c167212bd9c4c6dd841e15f7d282ab440d13cf96d0379279ed9c1f57", 45),
    }
    for f_path_str, (exp_hash, exp_count) in forensic_manifest.items():
        f_p = Path(f_path_str)
        assert f_p.exists(), f"Forensic artifact {f_path_str} must exist!"
        f_bytes = f_p.read_bytes()
        act_hash = hashlib.sha256(f_bytes).hexdigest()
        assert act_hash == exp_hash, f"Forensic artifact {f_path_str} hash altered! act={act_hash}"
        act_count = len(json.loads(f_bytes.decode("utf-8")))
        assert act_count == exp_count, f"Forensic artifact {f_path_str} count altered! act={act_count}"
    print("Verified all 4 historical/forensic datasets are intact and quarantined.")

    # 2. Initialize live bridge and controller
    live_bridge = AntigravityLiveBridge(timeout_seconds=180.0)
    verif_engine = VerificationEngine()
    controller = ExperimentController(
        verification_engine=verif_engine,
        model_callable=live_bridge,
        provider="google.antigravity",
        model="primary-sdk",
    )

    print("\nExecuting Mandatory Provider Pre-Flight Health Probe...")
    try:
        health_ok = controller.verify_provider_health()
        if not health_ok:
            print("[PRE-FLIGHT FAILURE]: Provider health check returned unhealthy status.")
            print("\n================================================================================")
            print("PHASE_8D_CORRECTED_PILOT = INVALID — PROVIDER FAILURE")
            print("================================================================================")
            return
        print("[PRE-FLIGHT PASS]: Provider is healthy, available, and responsive.")
    except ProviderInfrastructureError as e:
        print(f"[PRE-FLIGHT ABORT]: Upstream provider unavailable: {e}")
        print("\n================================================================================")
        print("PHASE_8D_CORRECTED_PILOT = INVALID — PROVIDER FAILURE")
        print("================================================================================")
        return
    except Exception as e:
        print(f"[PRE-FLIGHT ABORT]: Unexpected provider error during probe: {e}")
        print("\n================================================================================")
        print("PHASE_8D_CORRECTED_PILOT = INVALID — PROVIDER FAILURE")
        print("================================================================================")
        return

    experiment_id = "phase8d-corrected-pilot-01"
    raw_results: list[dict[str, Any]] = []

    out_raw_path = Path("scratch/phase8d_corrected_raw.json")
    out_raw_path.write_text(json.dumps([], indent=2), encoding="utf-8")
    print(f"Initialized fresh empty dataset at {out_raw_path}.")

    total_runs = 15 * 3
    run_idx = 0
    t_suite_start = time.perf_counter()

    conditions = [
        Condition.CONDITION_A,
        Condition.CONDITION_B,
        Condition.CONDITION_C,
    ]

    pilot_aborted = False
    abort_reason = ""

    for spec in tasks:
        if pilot_aborted:
            break

        print(f"\n================================================================================")
        print(f"TASK: [{spec.id}] {spec.title} ({spec.task_class})")
        print(f"================================================================================")

        for cond in conditions:
            run_idx += 1
            print(f"\n[{run_idx}/{total_runs}] Executing {cond.value} for {spec.id}...")
            t_run_start = time.perf_counter()

            try:
                result = controller.run_task(
                    task_spec=spec,
                    condition=cond,
                    experiment_id=experiment_id,
                )
            except ProviderInfrastructureError as e:
                pilot_aborted = True
                abort_reason = f"Provider infrastructure failure on {spec.id} ({cond.value}): {e}"
                print(f"\n[RUNTIME FAIL-FAST TRIGGERED]: {abort_reason}")
                break
            except Exception as e:
                pilot_aborted = True
                abort_reason = f"Unexpected runtime error on {spec.id} ({cond.value}): {e}"
                print(f"\n[UNEXPECTED ERROR TRIGGERED]: {abort_reason}")
                break

            run_dur = time.perf_counter() - t_run_start
            tel = result.telemetry

            status_str = "PASS" if tel.final_success else "FAIL"
            first_pass_str = "PASS" if tel.first_pass_success else "FAIL"
            repair_str = "N/A" if not tel.repair_attempted else ("SUCCESS" if tel.repair_success else "FAILED")

            print(f"  -> Outcome: {status_str} (First-pass: {first_pass_str}, Repair: {repair_str})")
            print(f"  -> Tokens: In={tel.total_input_tokens}, Out={tel.total_output_tokens} | Cost: ${tel.estimated_cost:.5f} | Latency: {run_dur:.2f}s")
            if tel.failure_class:
                print(f"  -> Failure Class: {tel.failure_class}")

            raw_results.append(result.to_dict())
            out_raw_path.write_text(json.dumps(raw_results, indent=2), encoding="utf-8")

            # Check stopping rules: Security
            if tel.security_violation:
                pilot_aborted = True
                abort_reason = f"Security violation in {spec.id} under {cond.value}"
                print(f"\n[CRITICAL STOPPING RULE TRIGGERED]: {abort_reason}!")
                break
            if tel.budget_exhausted:
                print(f"\n[WARNING]: Budget exhausted in {spec.id} under {cond.value}")

    total_suite_dur = time.perf_counter() - t_suite_start
    print("\n================================================================================")
    print(f"PILOT EXECUTION HALTED/FINISHED in {total_suite_dur:.2f}s")
    print(f"Total raw observations collected: {len(raw_results)}")
    print("================================================================================")

    # 3. Save raw telemetry
    out_raw_path = Path("scratch/phase8d_corrected_raw.json")
    out_raw_path.write_text(json.dumps(raw_results, indent=2), encoding="utf-8")
    print(f"Raw telemetry saved to {out_raw_path}")

    if pilot_aborted:
        print("\n================================================================================")
        print("PHASE_8D_CORRECTED_PILOT = INVALID — PROVIDER FAILURE")
        print(f"Reason: {abort_reason}")
        print("================================================================================")
    elif len(raw_results) == 45:
        print("\n================================================================================")
        print("PHASE_8D_CORRECTED_PILOT = VALID — OPERATOR REVIEW REQUIRED")
        print("================================================================================")
    else:
        print("\n================================================================================")
        print("PHASE_8D_CORRECTED_PILOT = INVALID — INCOMPLETE SAMPLE")
        print("================================================================================")


if __name__ == "__main__":
    run_corrected_pilot()
