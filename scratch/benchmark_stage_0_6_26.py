"""Repeatable Performance & Scalability Benchmark for AEO Stage 0.6.26 (Workstream D).

Measures empirical Scope A latency, throughput, SQLite/provenance scaling, and process RSS/CPU
across Small, Medium, and Sustained workloads for all 10 required operational dimensions before
proposing Scope A operational budgets.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys
import time
from typing import Any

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


def _bench_tier(
    name: str,
    *,
    num_tasks: int,
    work_root: Path,
) -> dict[str, Any]:
    tier_dir = work_root / name
    if tier_dir.exists():
        shutil.rmtree(tier_dir, ignore_errors=True)
    tier_dir.mkdir(parents=True, exist_ok=True)
    db_path = tier_dir / "bench.db"
    staging_dir = tier_dir / "staging"
    state_dir = tier_dir / "worker_state"

    reg = OperationalMetricsRegistry(max_samples=5000)
    res_start = get_process_resource_usage()
    wall_t0 = time.monotonic_ns()
    failures = 0

    cp = AEOControlPlane(
        db_path=str(db_path),
        staging_root=str(staging_dir),
        require_session_auth=True,
        metrics=reg,
    )
    cp.startup()
    cp.start_ipc_server()

    # Measure authenticated worker spawn + handshake
    hs_t0 = time.monotonic_ns()
    proc = cp.spawn_worker_process(
        worker_id=f"bench-worker-{name}",
        mode="SUCCESS",
        oneshot=False,
        max_tasks=num_tasks + 1,
        state_dir=state_dir,
        heartbeat_interval=0.25,
        step_delay=0.01,
    )
    cp.wait_for_worker_registration(timeout=30.0, start_watchdog=False)
    hs_ms = (time.monotonic_ns() - hs_t0) / 1_000_000.0
    reg.observe("ipc_auth_handshake_latency_ms", hs_ms)

    # Execute tasks cleanly over authenticated IPC session
    task_t0 = time.monotonic_ns()
    for i in range(num_tasks):
        t = cp.submit_objective(f"Benchmark {name} task {i}")
        with reg.measure_ms("ipc_frame_roundtrip_latency_ms"):
            cp.query_worker_state(task_ids=[t.task_id], timeout=5.0)
        try:
            res = cp.dispatch_task_to_worker_process(t.task_id, timeout_seconds=30.0)
            if not res.is_valid:
                failures += 1
        except Exception:
            failures += 1
    tasks_elapsed_s = max(1e-6, (time.monotonic_ns() - task_t0) / 1_000_000_000.0)

    # Explicit provenance append & chain verification timing
    with reg.measure_ms("provenance_event_append_latency_ms"):
        ev = cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.WORKER_SESSION,
            entity_id=f"bench-checkpoint-{name}",
            actor="CONTROL_PLANE",
            session_id=cp.active_session_id,
            payload={"tier": name, "completed_tasks": num_tasks},
        )
        _ = ev

    prov_report = None
    with reg.measure_ms("provenance_verify_chain_latency_ms"):
        prov_report = cp.verify_provenance()
    if prov_report is not None and not prov_report.valid:
        failures += 1

    # Morning report generation timing
    with reg.measure_ms("morning_report_generation_latency_ms"):
        report_md = cp.generate_morning_report()
    if not report_md:
        failures += 1

    # Restart / recovery scan timing against populated DB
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

    total_wall_s = max(1e-6, (time.monotonic_ns() - wall_t0) / 1_000_000_000.0)
    res_end = get_process_resource_usage()
    summary = reg.summarize()

    rss_start = (res_start.get("rss_bytes") or 0) / (1024.0 * 1024.0)
    rss_end = (res_end.get("rss_bytes") or 0) / (1024.0 * 1024.0)
    return {
        "tier": name,
        "num_tasks": num_tasks,
        "failures": failures,
        "total_wall_seconds": round(total_wall_s, 4),
        "task_throughput_per_sec": round(num_tasks / tasks_elapsed_s, 3),
        "process_resources_end": res_end,
        "rss_delta_mb": round(rss_end - rss_start, 3),
        "histograms": summary["histograms"],
        "counters": summary["counters"],
        "provenance_events": prov2.event_count,
        "provenance_valid": prov2.valid,
    }


def run_benchmark(
    *,
    small_tasks: int = 5,
    medium_tasks: int = 15,
    sustained_tasks: int = 30,
) -> dict[str, Any]:
    work_root = ROOT / "scratch" / "_bench_tmp"
    work_root.mkdir(parents=True, exist_ok=True)
    tiers = []
    try:
        tiers.append(_bench_tier("small", num_tasks=small_tasks, work_root=work_root))
        tiers.append(_bench_tier("medium", num_tasks=medium_tasks, work_root=work_root))
        tiers.append(_bench_tier("sustained", num_tasks=sustained_tasks, work_root=work_root))
    finally:
        shutil.rmtree(work_root, ignore_errors=True)

    # Derive Scope A budgets strictly from observed p95/max empirical baselines with clear margin
    sustained = tiers[-1]
    h = sustained["histograms"]

    def _hstat(metric: str, stat: str, default: float) -> float:
        series_map = h.get(metric, {})
        vals = [s.get(stat) for s in series_map.values() if isinstance(s, dict) and s.get(stat) is not None]
        return float(max(vals)) if vals else float(default)

    proposed_budgets = {
        "worker_startup_plus_auth_ms_p95_budget": round(
            max(8000.0, _hstat("ipc_auth_handshake_latency_ms", "max", 4000.0) * 2.0), 1
        ),
        "ipc_roundtrip_ms_p95_budget": round(
            max(25.0, _hstat("ipc_frame_roundtrip_latency_ms", "p95", 10.0) * 2.5), 2
        ),
        "task_dispatch_ms_p95_budget": round(
            max(25.0, _hstat("task_dispatch_latency_ms", "p95", 10.0) * 2.5), 2
        ),
        "artifact_staging_ms_p95_budget": round(
            max(50.0, _hstat("artifact_staging_latency_ms", "p95", 30.0) * 2.0), 2
        ),
        "cp_db_transaction_ms_p95_budget": round(
            max(25.0, _hstat("cp_db_transaction_duration_ms", "p95", 10.0) * 2.5), 2
        ),
        "provenance_verify_chain_ms_budget": round(
            max(50.0, _hstat("provenance_verify_chain_latency_ms", "max", 20.0) * 4.0), 2
        ),
        "morning_report_ms_budget": round(
            max(100.0, _hstat("morning_report_generation_latency_ms", "max", 30.0) * 3.0), 2
        ),
        "rss_delta_limit_mb_per_30_tasks": round(
            max(25.0, abs(sustained["rss_delta_mb"]) * 3.0), 2
        ),
        "basis": "Derived from empirical sustained run on local Windows Control Plane host",
    }

    return {
        "tiers": tiers,
        "proposed_scope_a_budgets": proposed_budgets,
        "all_tiers_clean": all(t["failures"] == 0 and t["provenance_valid"] for t in tiers),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Stage 0.6.26 Performance & Scalability Benchmark")
    parser.add_argument("--small", type=int, default=5)
    parser.add_argument("--medium", type=int, default=15)
    parser.add_argument("--sustained", type=int, default=30)
    parser.add_argument("--output-json", default="")
    args = parser.parse_args()

    res = run_benchmark(
        small_tasks=args.small,
        medium_tasks=args.medium,
        sustained_tasks=args.sustained,
    )
    out_str = json.dumps(res, indent=2)
    if args.output_json:
        Path(args.output_json).write_text(out_str, encoding="utf-8")
    print(out_str)
    sys.exit(0 if res["all_tiers_clean"] else 1)


if __name__ == "__main__":
    main()
