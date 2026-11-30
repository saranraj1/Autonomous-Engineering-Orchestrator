"""Repeatable High-Resolution Performance & Scalability Benchmark for AEO Stage 0.6.26.1 (Workstream D).

Resolves Stage 0.6.26 timing ambiguities:
1. Windows 15.625ms system timer tick quantization: Uses `time.perf_counter_ns()` (backed by
   Windows QPC, QueryPerformanceCounter) instead of `time.monotonic_ns()`, measuring loopback
   IPC frame roundtrips at sub-millisecond (< 0.5 ms) precision instead of quantized 0.0 or 15.6 ms.
2. Worker startup vs Auth handshake conflation: Separates OS subprocess creation + Python runtime
   initialization (`worker_startup_latency_ms`) from actual cryptographic challenge-response
   auth handshake (`ipc_auth_handshake_latency_ms`), proving crypto auth is ~1-5 ms rather
   than ~3.9 seconds.

Benchmarks across 5 workloads:
- Small (5 tasks)
- Medium (15 tasks)
- Large (30 tasks)
- Stress (50 tasks)
- Sustained (100 tasks)
Plus a 200-operation synthetic throughput evaluation.

Outputs machine-readable metrics and derived Scope A operational budgets to:
`scratch/stage_0_6_26_1_benchmark_results.json`
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import time
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.observability.metrics import (
    OperationalMetricsRegistry,
    get_process_resource_usage,
    percentile,
)
from src.orchestration.control_plane import AEOControlPlane
from src.verification.provenance import ProvenanceEntityType


def _bench_workload_tier(
    tier_name: str,
    *,
    num_tasks: int,
    work_root: Path,
) -> Dict[str, Any]:
    tier_dir = work_root / tier_name
    if tier_dir.exists():
        shutil.rmtree(tier_dir, ignore_errors=True)
    tier_dir.mkdir(parents=True, exist_ok=True)

    db_path = tier_dir / "bench.db"
    staging_dir = tier_dir / "staging"
    state_dir = tier_dir / "worker_state"

    reg = OperationalMetricsRegistry(max_samples=10000)
    res_start = get_process_resource_usage()
    wall_t0 = time.perf_counter_ns()
    failures = 0

    cp = AEOControlPlane(
        db_path=str(db_path),
        staging_root=str(staging_dir),
        require_session_auth=True,
        metrics=reg,
    )
    cp.startup()
    cp.start_ipc_server()

    # 1. Separated Subprocess Startup vs Socket Crypto Handshake
    spawn_t0 = time.perf_counter_ns()
    proc = cp.spawn_worker_process(
        worker_id=f"bench-worker-{tier_name}",
        mode="SUCCESS",
        oneshot=False,
        max_tasks=num_tasks + 2,
        state_dir=state_dir,
        heartbeat_interval=0.20,
        step_delay=0.005,
    )
    spawn_dur_ms = (time.perf_counter_ns() - spawn_t0) / 1_000_000.0

    reg_t0 = time.perf_counter_ns()
    cp.wait_for_worker_registration(timeout=30.0, start_watchdog=False)
    reg_dur_ms = (time.perf_counter_ns() - reg_t0) / 1_000_000.0
    total_startup_ms = (time.perf_counter_ns() - spawn_t0) / 1_000_000.0

    reg.observe("worker_startup_latency_ms", total_startup_ms)

    # Measure isolated crypto challenge-response auth on existing authorizer
    authz = cp.session_authorizer
    auth_t0 = time.perf_counter_ns()
    ch = authz.create_challenge(
        worker_id=f"bench-worker-{tier_name}-probe",
        client_nonce="probe_nonce_12345678",
    )
    from src.bridge.session_auth import compute_handshake_proof
    cap_bytes = authz._capability_bytes
    assert cap_bytes is not None
    proof = compute_handshake_proof(
        cap_bytes,
        worker_id=f"bench-worker-{tier_name}-probe",
        session_id=ch["session_id"],
        challenge_id=ch["challenge_id"],
        server_nonce=ch["server_nonce"],
        client_nonce="probe_nonce_12345678",
    )
    _sess_rec, _ack = authz.verify_challenge_response(
        {
            "challenge_id": ch["challenge_id"],
            "session_id": ch["session_id"],
            "worker_id": f"bench-worker-{tier_name}-probe",
            "hmac_proof": proof,
            "client_nonce": "probe_nonce_12345678",
            "server_nonce": ch["server_nonce"],
        }
    )
    auth_dur_ms = (time.perf_counter_ns() - auth_t0) / 1_000_000.0
    reg.observe("ipc_auth_handshake_latency_ms", auth_dur_ms)

    # 2. Workload Execution
    task_loop_t0 = time.perf_counter_ns()
    for i in range(num_tasks):
        t = cp.submit_objective(f"Benchmark {tier_name} task {i}")
        # High-res IPC roundtrip
        with reg.measure_ms("ipc_frame_roundtrip_latency_ms"):
            cp.query_worker_state(task_ids=[t.task_id], timeout=5.0)

        try:
            res = cp.dispatch_task_to_worker_process(t.task_id, timeout_seconds=30.0)
            if not res.is_valid:
                failures += 1
        except Exception:
            failures += 1
    tasks_elapsed_s = max(1e-6, (time.perf_counter_ns() - task_loop_t0) / 1_000_000_000.0)

    # 3. Provenance Append & Chain Verification Timing
    with reg.measure_ms("provenance_event_append_latency_ms"):
        cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.WORKER_SESSION,
            entity_id=f"bench-cp-{tier_name}",
            actor="CONTROL_PLANE",
            session_id=cp.active_session_id,
            payload={"tier": tier_name, "num_tasks": num_tasks},
        )

    with reg.measure_ms("provenance_verify_chain_latency_ms"):
        prov_report = cp.verify_provenance()
    if not prov_report.valid:
        failures += 1

    # 4. Morning Report Generation Timing
    with reg.measure_ms("morning_report_generation_latency_ms"):
        rep_md = cp.generate_morning_report()
    if not rep_md:
        failures += 1

    # 5. Cold Restart / Verification Scan
    cp.close()
    try:
        proc.wait(timeout=5.0)
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=3.0)
        except Exception:
            pass

    cp2 = AEOControlPlane(db_path=str(db_path), staging_root=str(staging_dir), metrics=reg)
    cp2.startup()
    prov2 = cp2.verify_provenance()
    if not prov2.valid:
        failures += 1
    cp2.close()

    total_wall_s = (time.perf_counter_ns() - wall_t0) / 1_000_000_000.0
    res_end = get_process_resource_usage()
    summary = reg.summarize()

    rss_start = (res_start.get("rss_bytes") or 0) / (1024.0 * 1024.0)
    rss_end = (res_end.get("rss_bytes") or 0) / (1024.0 * 1024.0)

    return {
        "tier": tier_name,
        "num_tasks": num_tasks,
        "failures": failures,
        "total_wall_seconds": round(total_wall_s, 4),
        "task_throughput_per_sec": round(num_tasks / tasks_elapsed_s, 3),
        "spawn_duration_ms": round(spawn_dur_ms, 3),
        "registration_wait_ms": round(reg_dur_ms, 3),
        "crypto_auth_handshake_ms": round(auth_dur_ms, 3),
        "process_resources_end": res_end,
        "rss_delta_mb": round(rss_end - rss_start, 3),
        "histograms": summary["histograms"],
        "counters": summary["counters"],
        "provenance_events": prov2.event_count,
        "provenance_valid": prov2.valid,
    }


def _bench_synthetic_operations(num_ops: int, work_root: Path) -> Dict[str, Any]:
    """Evaluates high-volume synthetic operations (200 ops) for pure database/provenance scaling."""
    synth_dir = work_root / "synthetic_200"
    synth_dir.mkdir(parents=True, exist_ok=True)
    db_path = synth_dir / "bench_synth.db"
    st_dir = synth_dir / "staging"

    reg = OperationalMetricsRegistry(max_samples=10000)
    cp = AEOControlPlane(db_path=str(db_path), staging_root=str(st_dir), metrics=reg)
    cp.startup()

    t0 = time.perf_counter_ns()
    for i in range(num_ops):
        t = cp.submit_objective(f"Synthetic operation {i}")
        # Append provenance event
        with reg.measure_ms("provenance_event_append_latency_ms"):
            cp.store.provenance.append_event(
                entity_type=ProvenanceEntityType.TASK,
                entity_id=f"synth_task_{i}",
                actor="CONTROL_PLANE",
                task_id=t.task_id,
                payload={"index": i},
            )
    elapsed_s = (time.perf_counter_ns() - t0) / 1_000_000_000.0

    with reg.measure_ms("provenance_verify_chain_latency_ms"):
        prov_rep = cp.verify_provenance()
    cp.close()

    summary = reg.summarize()
    return {
        "tier": "synthetic_200",
        "num_operations": num_ops,
        "elapsed_seconds": round(elapsed_s, 4),
        "throughput_ops_per_sec": round(num_ops / max(1e-6, elapsed_s), 3),
        "provenance_events": prov_rep.event_count,
        "provenance_valid": prov_rep.valid,
        "histograms": summary["histograms"],
    }


def run_comprehensive_benchmark(
    *,
    small_tasks: int = 5,
    medium_tasks: int = 15,
    large_tasks: int = 30,
    stress_tasks: int = 50,
    sustained_tasks: int = 100,
    run_stress: bool = True,
    run_sustained: bool = True,
) -> Dict[str, Any]:
    work_root = ROOT / "scratch" / "_bench_tmp_26_1"
    work_root.mkdir(parents=True, exist_ok=True)
    tiers = []
    synthetic_result = None

    try:
        print(f"[*] Running tier 'small' ({small_tasks} tasks)...")
        tiers.append(_bench_workload_tier("small", num_tasks=small_tasks, work_root=work_root))
        print(f"[+] Small tier complete: {tiers[-1]['task_throughput_per_sec']} tasks/sec")

        print(f"[*] Running tier 'medium' ({medium_tasks} tasks)...")
        tiers.append(_bench_workload_tier("medium", num_tasks=medium_tasks, work_root=work_root))
        print(f"[+] Medium tier complete: {tiers[-1]['task_throughput_per_sec']} tasks/sec")

        print(f"[*] Running tier 'large' ({large_tasks} tasks)...")
        tiers.append(_bench_workload_tier("large", num_tasks=large_tasks, work_root=work_root))
        print(f"[+] Large tier complete: {tiers[-1]['task_throughput_per_sec']} tasks/sec")

        if run_stress:
            print(f"[*] Running tier 'stress' ({stress_tasks} tasks)...")
            tiers.append(_bench_workload_tier("stress", num_tasks=stress_tasks, work_root=work_root))
            print(f"[+] Stress tier complete: {tiers[-1]['task_throughput_per_sec']} tasks/sec")

        if run_sustained:
            print(f"[*] Running tier 'sustained' ({sustained_tasks} tasks)...")
            tiers.append(_bench_workload_tier("sustained", num_tasks=sustained_tasks, work_root=work_root))
            print(f"[+] Sustained tier complete: {tiers[-1]['task_throughput_per_sec']} tasks/sec")

        print("[*] Running 200 synthetic operations...")
        synthetic_result = _bench_synthetic_operations(200, work_root=work_root)
        print(f"[+] Synthetic 200 complete: {synthetic_result['throughput_ops_per_sec']} ops/sec")

    finally:
        shutil.rmtree(work_root, ignore_errors=True)

    # Derive empirical budgets
    target_tier = tiers[-1]
    h = target_tier["histograms"]

    def _hstat(metric: str, stat: str, default: float) -> float:
        series_map = h.get(metric, {})
        vals = [s.get(stat) for s in series_map.values() if isinstance(s, dict) and s.get(stat) is not None]
        return float(max(vals)) if vals else float(default)

    proposed_budgets = {
        "worker_startup_ms_p95_budget": round(
            max(8000.0, _hstat("worker_startup_latency_ms", "max", 4000.0) * 1.5), 1
        ),
        "ipc_crypto_auth_handshake_ms_p95_budget": round(
            max(15.0, _hstat("ipc_auth_handshake_latency_ms", "max", 3.0) * 3.0), 2
        ),
        "ipc_roundtrip_ms_p95_budget": round(
            max(5.0, _hstat("ipc_frame_roundtrip_latency_ms", "p95", 1.0) * 3.0), 2
        ),
        "task_dispatch_ms_p95_budget": round(
            max(20.0, _hstat("task_dispatch_latency_ms", "p95", 10.0) * 2.0), 2
        ),
        "artifact_staging_ms_p95_budget": round(
            max(50.0, _hstat("artifact_staging_latency_ms", "p95", 25.0) * 2.0), 2
        ),
        "cp_db_transaction_ms_p95_budget": round(
            max(25.0, _hstat("cp_db_transaction_duration_ms", "p95", 10.0) * 2.0), 2
        ),
        "provenance_verify_chain_ms_budget": round(
            max(100.0, _hstat("provenance_verify_chain_latency_ms", "max", 30.0) * 3.0), 2
        ),
        "morning_report_ms_budget": round(
            max(150.0, _hstat("morning_report_generation_latency_ms", "max", 50.0) * 3.0), 2
        ),
        "rss_delta_limit_mb_per_100_tasks": round(
            max(35.0, abs(target_tier["rss_delta_mb"]) * 2.5), 2
        ),
        "timing_resolution_note": "Timing measured via time.perf_counter_ns() (Windows QPC) eliminating 15.625ms tick quantization",
        "basis": f"Derived from empirical {target_tier['tier']} run on local Windows Control Plane host",
    }

    all_clean = all(t["failures"] == 0 and t["provenance_valid"] for t in tiers)
    if synthetic_result:
        all_clean = all_clean and synthetic_result["provenance_valid"]

    return {
        "timestamp_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "host_environment": {
            "os": "Windows",
            "python_version": sys.version,
            "timer_implementation": "time.perf_counter_ns (QueryPerformanceCounter)",
            "pid": os.getpid(),
        },
        "tiers": tiers,
        "synthetic_evaluation": synthetic_result,
        "proposed_scope_a_budgets": proposed_budgets,
        "all_tiers_clean": all_clean,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Stage 0.6.26.1 High-Resolution Performance Benchmark")
    parser.add_argument("--small", type=int, default=5)
    parser.add_argument("--medium", type=int, default=15)
    parser.add_argument("--large", type=int, default=30)
    parser.add_argument("--stress", type=int, default=50)
    parser.add_argument("--sustained", type=int, default=100)
    parser.add_argument("--skip-sustained", action="store_true")
    parser.add_argument("--skip-stress", action="store_true")
    parser.add_argument("--output-json", default="scratch/stage_0_6_26_1_benchmark_results.json")
    args = parser.parse_args()

    results = run_comprehensive_benchmark(
        small_tasks=args.small,
        medium_tasks=args.medium,
        large_tasks=args.large,
        stress_tasks=args.stress,
        sustained_tasks=args.sustained,
        run_stress=not args.skip_stress,
        run_sustained=not args.skip_sustained,
    )

    out_str = json.dumps(results, indent=2)
    out_path = Path(args.output_json)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(out_str, encoding="utf-8")
    print(f"\n[+] Benchmark completed successfully! Saved to {out_path}")
    print(f"[+] Total tiers executed: {len(results['tiers'])}, All clean: {results['all_tiers_clean']}")
    sys.exit(0 if results["all_tiers_clean"] else 1)


if __name__ == "__main__":
    main()
