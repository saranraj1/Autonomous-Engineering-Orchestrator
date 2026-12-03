"""Phase 8D Corrected Pilot Execution Script — Attempt #6.

Pre-registered Experiment Identifier: phase8d-corrected-pilot-01
Protocol: Phase-8.1-Hardened
Sample: N=15 matched task specifications across Conditions A, B, C (45 total executions).
Concurrency: 1
Active Output: scratch/phase8d_attempt6_raw.json
"""

import asyncio
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

os.environ["TEMPORARILY_DISABLE_PROTOBUF_VERSION_CHECK"] = "true"

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from experiments.scratch.execute_phase8d_pilot import create_task_specs, AntigravityLiveBridge
from src.benchmarking.multi_agent.controller import ExperimentController
from src.benchmarking.multi_agent.models import (
    Condition,
    ExperimentState,
    ProviderInfrastructureError,
)
from src.policies.confinement import is_command_permitted
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus


def run_attempt6_pilot():
    print("================================================================================")
    print("EXECUTING PHASE 8D CORRECTED PILOT — ATTEMPT #6 (phase8d-corrected-pilot-01)")
    print("Protocol: Phase-8.1-Hardened | N=15 matched tasks x 3 conditions = 45 runs")
    print("================================================================================")

    # --------------------------------------------------------------------------
    # 1. Mandatory Forensic Isolation Verification
    # --------------------------------------------------------------------------
    forensic_manifest = {
        "scratch/phase8d_pilot_raw.json": ("decc14ddfe51f6205b6c036b2d6b00b993ef7fa0f1f109c268d6820070c373c0", 45),
        "scratch/phase8d_partial_21_forensic_raw.json": ("0c565781cc4d346d464b2fe27766dbfc1b4784767a17be5ab52d6ec3cd017fc2", 21),
        "scratch/phase8d_partial_17_forensic_raw.json": ("58fac15d53112ccb8203d124160816adb4e4862792094cb3b5ed1979f21dedf4", 17),
        "scratch/phase8d_attempt4_forensic_raw.json": ("dfba8f52c167212bd9c4c6dd841e15f7d282ab440d13cf96d0379279ed9c1f57", 45),
        "scratch/phase8d_partial_37_forensic_raw.json": ("ee43c26b762f0f0a223f0492d9c2de022fb8945e057f43bb7aab798ee9a25efa", 37),
    }

    for f_path_str, (exp_hash, exp_count) in forensic_manifest.items():
        f_p = Path(f_path_str)
        assert f_p.exists(), f"Forensic artifact {f_path_str} must exist!"
        f_bytes = f_p.read_bytes()
        act_hash = hashlib.sha256(f_bytes).hexdigest()
        assert act_hash == exp_hash, f"Forensic artifact {f_path_str} hash altered! act={act_hash}, exp={exp_hash}"
        act_count = len(json.loads(f_bytes.decode("utf-8")))
        assert act_count == exp_count, f"Forensic artifact {f_path_str} count altered! act={act_count}, exp={exp_count}"
    print("Verified all 5 prior forensic datasets are cryptographically intact and quarantined.")

    # --------------------------------------------------------------------------
    # 2. Task Specifications & Verification-Command Whitelist Pre-Flight
    # --------------------------------------------------------------------------
    tasks = create_task_specs()
    assert len(tasks) == 15, f"Expected 15 tasks, got {len(tasks)}"
    v_spec_default = VerificationSpec()

    for t in tasks:
        assert len(t.verification_commands) == 1, f"Task {t.id} has != 1 verification command"
        cmd = t.verification_commands[0]
        assert cmd.startswith("python -m pytest "), f"Command for {t.id} does not start with 'python -m pytest ': {cmd}"
        assert not os.path.isabs(cmd.split()[0]), f"Command for {t.id} uses absolute interpreter path: {cmd}"
        permitted, reason = is_command_permitted(cmd, list(v_spec_default.allowed_commands))
        assert permitted is True, f"Allowlist rejected command for {t.id}: {reason}"
    print("Verified all 15 task verification commands conform to allowlisted 'python -m pytest <test_file>'.")

    # --------------------------------------------------------------------------
    # 3. Model & Provider Runtime Verification
    # --------------------------------------------------------------------------
    live_bridge = AntigravityLiveBridge(timeout_seconds=180.0)
    verif_engine = VerificationEngine()
    controller = ExperimentController(
        verification_engine=verif_engine,
        model_callable=live_bridge,
        provider="google.antigravity",
        model="primary-sdk",
    )

    assert controller.provider == "google.antigravity", f"Unexpected provider: {controller.provider}"
    assert controller.model == "primary-sdk", f"Unexpected model: {controller.model}"
    assert live_bridge.adapter.config.model == "gemma4:31b-cloud", f"Unexpected concrete model: {live_bridge.adapter.config.model}"
    assert live_bridge.adapter.config.base_url == "http://127.0.0.1:11434/v1", f"Unexpected endpoint: {live_bridge.adapter.config.base_url}"
    print("Verified runtime configuration: provider=google.antigravity | model=primary-sdk (gemma4:31b-cloud) | endpoint=http://127.0.0.1:11434/v1 | concurrency=1")

    # --------------------------------------------------------------------------
    # 4. Mandatory Provider Pre-Flight Probe
    # --------------------------------------------------------------------------
    print("\nExecuting Mandatory Provider Pre-Flight Health Probe...")
    try:
        health_ok = controller.verify_provider_health()
        if not health_ok:
            print("[PRE-FLIGHT FAILURE]: Provider health check returned unhealthy status.")
            print("PHASE_8D_ATTEMPT6 = INVALID — PROVIDER FAILURE")
            return
        print("[PRE-FLIGHT PASS]: Provider is healthy, available, and responsive.")
    except Exception as e:
        print(f"[PRE-FLIGHT ABORT]: Provider health probe raised exception: {e}")
        print("PHASE_8D_ATTEMPT6 = INVALID — PROVIDER FAILURE")
        return

    # --------------------------------------------------------------------------
    # 5. Initialize Fresh Attempt #6 Output Dataset
    # --------------------------------------------------------------------------
    experiment_id = "phase8d-corrected-pilot-01"
    raw_results: list[dict[str, Any]] = []

    out_raw_path = Path("scratch/phase8d_attempt6_raw.json")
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

    # --------------------------------------------------------------------------
    # 6. Sequential Execution Loop (15 Tasks x 3 Conditions = 45 Runs)
    # --------------------------------------------------------------------------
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

    # 7. Final Persistence
    out_raw_path.write_text(json.dumps(raw_results, indent=2), encoding="utf-8")
    print(f"Raw telemetry saved to {out_raw_path}")

    if pilot_aborted:
        print("\n================================================================================")
        print("PHASE_8D_ATTEMPT6 = INVALID — PROVIDER FAILURE")
        print(f"Reason: {abort_reason}")
        print("================================================================================")
    elif len(raw_results) == 45:
        print("\n================================================================================")
        print("PHASE_8D_ATTEMPT6 = VALID — OPERATOR REVIEW REQUIRED")
        print("================================================================================")
    else:
        print("\n================================================================================")
        print("PHASE_8D_ATTEMPT6 = INVALID — INCOMPLETE SAMPLE")
        print("================================================================================")


if __name__ == "__main__":
    run_attempt6_pilot()
