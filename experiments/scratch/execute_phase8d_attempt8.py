"""Phase 8D Corrected Pilot Execution Script — Attempt #8.

Pre-registered Experiment Identifier: phase8d-corrected-pilot-01
Protocol: Phase-8.1-Hardened
Sample: N=15 matched task specifications across Conditions A, B, C (45 total executions).
Concurrency: 1
Active Output: scratch/phase8d_attempt8_raw.json
"""

import asyncio
import gc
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

from experiments.scratch.execute_phase8d_pilot import create_task_specs
from src.benchmarking.multi_agent.controller import ExperimentController
from src.benchmarking.multi_agent.models import (
    Condition,
    ExperimentState,
    ProviderInfrastructureError,
)
from src.policies.confinement import is_command_permitted
from src.runtime.adapter import AntigravitySDKAdapter
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus


class RobustAntigravityLiveBridge:
    """Robust synchronous bridge for calling live Google Antigravity Agent.
    
    Ensures:
    1. 180s individual model request timeout per protocol.
    2. Explicit garbage collection and active agent clearing to prevent handle leaks.
    """

    def __init__(self, timeout_seconds: float = 180.0) -> None:
        self.adapter = AntigravitySDKAdapter()
        self.timeout_seconds = timeout_seconds

    def __call__(self, prompt: str, system_prompt: str | None = None, **kwargs) -> str:
        """Executes a single live prompt against Antigravity."""
        full_prompt = prompt
        if system_prompt:
            full_prompt = f"### SYSTEM INSTRUCTIONS\n{system_prompt}\n\n### USER REQUEST\n{prompt}"

        ws = kwargs.get("workspace_path")

        async def _invoke(target_ws: str):
            res = await self.adapter.execute_task(
                prompt=full_prompt,
                workspace_path=target_ws,
                timeout_seconds=self.timeout_seconds,
            )
            if res.error_message:
                return json.dumps({"error": res.error_message})
            return res.text_output

        try:
            if ws and os.path.exists(ws):
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    import concurrent.futures
                    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                        out = pool.submit(lambda: asyncio.run(_invoke(ws))).result()
                else:
                    out = loop.run_until_complete(_invoke(ws))
            else:
                with tempfile.TemporaryDirectory(prefix="aeo_antigravity_call_") as tmp_ws:
                    loop = asyncio.get_event_loop()
                    if loop.is_running():
                        import concurrent.futures
                        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                            out = pool.submit(lambda: asyncio.run(_invoke(tmp_ws))).result()
                    else:
                        out = loop.run_until_complete(_invoke(tmp_ws))
            return out
        except Exception as e:
            return json.dumps({"error": str(e)})
        finally:
            self.adapter._active_agent = None
            gc.collect()


def run_attempt8_pilot():
    print("================================================================================")
    print("EXECUTING PHASE 8D CORRECTED PILOT — ATTEMPT #8 (phase8d-corrected-pilot-01)")
    print("Protocol: Phase-8.1-Hardened | N=15 matched tasks x 3 conditions = 45 runs")
    print("================================================================================")

    # --------------------------------------------------------------------------
    # 1. Mandatory Forensic Isolation Verification (All 7 prior attempts)
    # --------------------------------------------------------------------------
    forensic_manifest = {
        "scratch/phase8d_pilot_raw.json": ("decc14ddfe51f6205b6c036b2d6b00b993ef7fa0f1f109c268d6820070c373c0", 45),
        "scratch/phase8d_partial_21_forensic_raw.json": ("0c565781cc4d346d464b2fe27766dbfc1b4784767a17be5ab52d6ec3cd017fc2", 21),
        "scratch/phase8d_partial_17_forensic_raw.json": ("58fac15d53112ccb8203d124160816adb4e4862792094cb3b5ed1979f21dedf4", 17),
        "scratch/phase8d_attempt4_forensic_raw.json": ("dfba8f52c167212bd9c4c6dd841e15f7d282ab440d13cf96d0379279ed9c1f57", 45),
        "scratch/phase8d_partial_37_forensic_raw.json": ("ee43c26b762f0f0a223f0492d9c2de022fb8945e057f43bb7aab798ee9a25efa", 37),
        "scratch/phase8d_partial_32_forensic_raw.json": ("39dc3de896c64cdcdb97d8742952b322b9dcec778b8cb9304104267a7ba7f9bd", 32),
        "scratch/phase8d_attempt7_raw.json": ("c4ff132628bf05a315fde4b94cfe90c6899799adb54d906d46ece9e36a2dffc2", 45),
    }

    for f_path_str, (exp_hash, exp_count) in forensic_manifest.items():
        f_p = Path(f_path_str)
        assert f_p.exists(), f"Forensic artifact {f_path_str} must exist!"
        f_bytes = f_p.read_bytes()
        act_hash = hashlib.sha256(f_bytes).hexdigest()
        assert act_hash == exp_hash, f"Forensic artifact {f_path_str} hash altered! act={act_hash}, exp={exp_hash}"
        act_count = len(json.loads(f_bytes.decode("utf-8")))
        assert act_count == exp_count, f"Forensic artifact {f_path_str} count altered! act={act_count}, exp={exp_count}"
    print("Verified all 7 prior forensic datasets are cryptographically intact and quarantined.")

    # --------------------------------------------------------------------------
    # 2. Output Pre-Flight Verification (Attempt #8 Must Not Exist Prior to Run)
    # --------------------------------------------------------------------------
    out_raw_path = Path("scratch/phase8d_attempt8_raw.json")
    if out_raw_path.exists():
        existing_data = json.loads(out_raw_path.read_text(encoding="utf-8"))
        assert len(existing_data) == 0, f"Target output {out_raw_path} already contains {len(existing_data)} records!"
    print(f"Verified output target {out_raw_path} is clear.")

    # --------------------------------------------------------------------------
    # 3. Task Specifications & Verification-Command Allowlist Pre-Flight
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
    # 4. Model & Provider Runtime Verification
    # --------------------------------------------------------------------------
    live_bridge = RobustAntigravityLiveBridge(timeout_seconds=180.0)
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
    # 5. Mandatory Provider Pre-Flight Probe
    # --------------------------------------------------------------------------
    print("\nExecuting Mandatory Provider Pre-Flight Health Probe...")
    try:
        health_ok = controller.verify_provider_health()
        if not health_ok:
            print("[PRE-FLIGHT FAILURE]: Provider health check returned unhealthy status.")
            print("PHASE_8D_ATTEMPT8 = INVALID — PROVIDER FAILURE")
            return
        print("[PRE-FLIGHT PASS]: Provider is healthy, available, and responsive.")
    except Exception as e:
        print(f"[PRE-FLIGHT ABORT]: Provider health probe raised exception: {e}")
        print("PHASE_8D_ATTEMPT8 = INVALID — PROVIDER FAILURE")
        return

    # --------------------------------------------------------------------------
    # 6. Initialize Fresh Attempt #8 Output Dataset
    # --------------------------------------------------------------------------
    experiment_id = "phase8d-corrected-pilot-01"
    raw_results: list[dict[str, Any]] = []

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
    # 7. Sequential Execution Loop (15 Tasks x 3 Conditions = 45 Runs)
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

            # Explicit inter-task garbage collection and pause
            gc.collect()
            time.sleep(0.3)

    total_suite_dur = time.perf_counter() - t_suite_start
    print("\n================================================================================")
    print(f"PILOT EXECUTION HALTED/FINISHED in {total_suite_dur:.2f}s")
    print(f"Total raw observations collected: {len(raw_results)}")
    print("================================================================================")

    # 8. Final Persistence
    out_raw_path.write_text(json.dumps(raw_results, indent=2), encoding="utf-8")
    print(f"Raw telemetry saved to {out_raw_path}")

    # Compute hash of resulting file
    res_bytes = out_raw_path.read_bytes()
    res_hash = hashlib.sha256(res_bytes).hexdigest()
    print(f"Attempt #8 Dataset SHA256: {res_hash}")

    if pilot_aborted:
        # Preserve partial dataset as forensic evidence
        partial_path = Path(f"scratch/phase8d_partial_{len(raw_results)}_attempt8_forensic_raw.json")
        partial_path.write_bytes(res_bytes)
        print(f"Preserved partial forensic artifact: {partial_path}")
        print("\n================================================================================")
        print("ATTEMPT #8 INVALID — PROVIDER FAILURE")
        print(f"Reason: {abort_reason}")
        print("================================================================================")
    elif len(raw_results) == 45:
        print("\n================================================================================")
        print("ATTEMPT #8 COMPLETE — DATASET ELIGIBLE FOR PRE-REGISTERED ANALYSIS")
        print("================================================================================")
    else:
        print("\n================================================================================")
        print("ATTEMPT #8 INVALID — INCOMPLETE SAMPLE")
        print(f"Reason: Expected 45 observations, obtained {len(raw_results)}")
        print("================================================================================")


if __name__ == "__main__":
    run_attempt8_pilot()
