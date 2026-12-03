"""Stage 0.6.25.1 — 20-Scenario Reproducible Live Recovery & Crash-Consistency Demonstration.

Demonstrates:
  Scenarios 01-13: Real ungraceful Control Plane OS process termination (`Popen.kill()`) across
                   all 13 crash boundaries against a live surviving `--reconnect` worker OS process,
                   independent CP2 OS process recovery/reconciliation, single execution guarantee
                   (`execution_count == 1`), quarantine `git fsck --full --strict`, and disclosures.
  Scenario  14:    Offline BEFORE_FINAL_RESULT_COMMIT local reconciliation (`COMPLETED` without worker IPC).
  Scenario  15:    Live worker mid-execution IPC disconnect -> OUTCOME_UNKNOWN -> reconnect reconcile.
  Scenario  16:    Unconfirmed cancel -> CANCEL_OUTCOME_UNKNOWN when transport closes before ACK.
  Scenario  17:    WorkerExecutionLedger durable compaction, 9-field tombstones, watermarks,
                   protected nonterminal/unreconciled rows, and finite horizon fail-closed behavior.
  Scenario  18:    HeartbeatWatchdog silent live worker non-inference (`poll() is None`), reconnect
                   health transitions, and zero-thread-leak start/stop cycles.
  Scenario  19:    SecureStagingManager atomic SQLite quota concurrency barrier race & restart persistence.
  Scenario  20:    MorningReportGenerator explicit Stage 0.6.25.1 disclosures & fail-closed reporting.

Usage:
  python -u scratch/demonstrate_stage_0_6_25_1_recovery_closure.py
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.bridge.fault_injection import (
    FaultAction,
    FaultCheckpoint,
    FaultInjector,
    InjectedFaultError,
)
from src.bridge.messages import (
    AppMessageType,
    DispatchPayload,
    compute_dispatch_digest,
    create_app_frame,
    parse_app_frame,
)
from src.orchestration.control_plane import AEOControlPlane
from src.orchestration.cp_runner import BOUNDARY_NAMES
from src.orchestration.secure_staging import (
    ArtifactResourceLimits,
    SecureStagingManager,
    StagingError,
)
from src.orchestration.watchdog import HeartbeatWatchdog, WatchdogConfig, WorkerHealthState
from src.runtime.worker_process import WorkerExecutionLedger
from src.tasks.lifecycle import ControlPlaneTaskStatus


PYTHON_EXE = sys.executable


def _terminate_proc(proc: Optional[subprocess.Popen]) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        else:
            proc.wait(timeout=5)
    except Exception:
        pass


def _wait_for_json(path: Path, *, timeout: float = 30.0, proc: Optional[subprocess.Popen] = None) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None and not path.exists():
            raise RuntimeError(f"Process {proc.pid} exited (rc={proc.returncode}) before writing {path}")
        if path.exists():
            try:
                raw = path.read_text(encoding="utf-8")
                if raw.strip():
                    return json.loads(raw)
            except Exception:
                pass
        time.sleep(0.05)
    raise TimeoutError(f"Timed out waiting for JSON file: {path}")


def _write_port_file(port_file: Path, port: int) -> None:
    port_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = port_file.with_name(f".{port_file.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"port": port, "cp_pid": os.getpid()}), encoding="utf-8")
    os.replace(str(tmp), str(port_file))


def _spawn_reconnect_worker(
    *,
    worker_id: str,
    port_file: Path,
    state_dir: Path,
    log_path: Path,
    heartbeat_interval: float = 0.2,
    step_delay: float = 0.02,
    mode: str = "SUCCESS",
    max_tasks: int = 0,
    max_ledger_entries: Optional[int] = None,
    max_tombstones: Optional[int] = None,
    tombstone_ttl_seconds: Optional[float] = None,
) -> tuple[subprocess.Popen, Any]:
    cmd = [
        PYTHON_EXE,
        "-m",
        "src.runtime.worker_process",
        "--port",
        "0",
        "--port-file",
        str(port_file),
        "--worker-id",
        worker_id,
        "--mode",
        mode,
        "--max-tasks",
        str(max_tasks),
        "--state-dir",
        str(state_dir),
        "--heartbeat-interval",
        str(heartbeat_interval),
        "--step-delay",
        str(step_delay),
        "--reconnect",
        "--reconnect-delay",
        "0.1",
    ]
    if max_ledger_entries is not None:
        cmd.extend(["--max-ledger-entries", str(max_ledger_entries)])
    if max_tombstones is not None:
        cmd.extend(["--max-tombstones", str(max_tombstones)])
    if tombstone_ttl_seconds is not None:
        cmd.extend(["--tombstone-ttl-seconds", str(tombstone_ttl_seconds)])
    log_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, text=True)
    return proc, fh


def _run_cp_kill_boundary_scenario(root: Path, boundary: str) -> dict[str, Any]:
    bdir = root / f"boundary_{boundary.lower()}"
    bdir.mkdir(parents=True, exist_ok=True)
    db_path = bdir / "cp.db"
    staging_root = bdir / "staging"
    quarantine_root = bdir / "quarantine"
    port_file = bdir / "port.json"
    signal_file = bdir / f"signal_{boundary}.json"
    out_json = bdir / f"cp2_out_{boundary}.json"
    worker_state = bdir / "worker_state"
    worker_id = f"w-demo-{boundary[:14]}"
    step_delay = 0.45 if boundary in {"BEFORE_CANCELLATION_DISPATCH", "AFTER_CANCELLATION_ACK"} else 0.02

    wproc, wfh = _spawn_reconnect_worker(
        worker_id=worker_id,
        port_file=port_file,
        state_dir=worker_state,
        log_path=bdir / "worker.log",
        heartbeat_interval=0.2,
        step_delay=step_delay,
        max_tasks=0,
    )
    cp1_log = open(bdir / "cp1.log", "w", encoding="utf-8")
    cp1_proc: Optional[subprocess.Popen] = None
    cp2_proc: Optional[subprocess.Popen] = None
    try:
        cp1_cmd = [
            PYTHON_EXE,
            "-m",
            "src.orchestration.cp_runner",
            "dispatch-pause",
            "--db-path",
            str(db_path),
            "--staging-root",
            str(staging_root),
            "--port-file",
            str(port_file),
            "--boundary",
            boundary,
            "--signal-file",
            str(signal_file),
            "--task-id",
            f"demo_{boundary.lower()}",
            "--quarantine-root",
            str(quarantine_root),
            "--worker-wait-timeout",
            "30.0",
        ]
        cp1_proc = subprocess.Popen(cp1_cmd, stdout=cp1_log, stderr=subprocess.STDOUT, text=True)
        sig = _wait_for_json(signal_file, timeout=30.0, proc=cp1_proc)
        cp1_pid = int(sig["cp_pid"])
        worker_pid = int(sig["worker_pid"])
        task_id = str(sig["task_id"])
        assert cp1_pid == cp1_proc.pid
        assert worker_pid == wproc.pid
        assert len({os.getpid(), cp1_pid, worker_pid}) == 3
        assert wproc.poll() is None

        cp1_proc.kill()
        cp1_proc.wait(timeout=10)
        cp1_log.close()
        assert wproc.poll() is None

        cp2_cmd = [
            PYTHON_EXE,
            "-m",
            "src.orchestration.cp_runner",
            "recover-reconcile",
            "--db-path",
            str(db_path),
            "--staging-root",
            str(staging_root),
            "--port-file",
            str(port_file),
            "--task-id",
            task_id,
            "--quarantine-root",
            str(quarantine_root),
            "--run-quarantine",
            "--worker-wait-timeout",
            "30.0",
            "--output-json",
            str(out_json),
        ]
        cp2_proc = subprocess.Popen(cp2_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        stdout2, stderr2 = cp2_proc.communicate(timeout=45)
        assert cp2_proc.returncode == 0, f"CP2 exited {cp2_proc.returncode}: {stderr2}\n{stdout2}"

        cp2_res = json.loads(out_json.read_text(encoding="utf-8"))
        cp2_pid = int(cp2_res["cp2_pid"])
        assert len({os.getpid(), cp1_pid, cp2_pid, worker_pid}) == 4
        assert int(cp2_res["worker_pid"]) == worker_pid
        assert wproc.wait(timeout=15) == 0

        rec_state = cp2_res["recovered_tasks"][task_id]["status"]
        fin = cp2_res["final_tasks"][task_id]
        pre_tx = {"BEFORE_INTENT_COMMIT", "AFTER_INTENT_COMMIT", "BEFORE_SOCKET_SEND"}
        post_tx = {
            "AFTER_SOCKET_SEND",
            "BEFORE_TRANSMISSION_CONFIRMATION_COMMIT",
            "AFTER_TRANSMISSION_CONFIRMATION_COMMIT",
            "MID_ARTIFACT_TRANSFER",
            "BEFORE_STAGING_COMMIT",
            "AFTER_STAGING_COMMIT",
            "BEFORE_FINAL_RESULT_COMMIT",
        }
        if boundary in pre_tx:
            assert rec_state == "QUEUED"
            assert fin["status"] == "COMPLETED"
            assert fin["attempt_count"] == 2
        elif boundary in post_tx:
            assert rec_state == "OUTCOME_UNKNOWN"
            assert fin["status"] == "COMPLETED"
            assert fin["attempt_count"] == 1
        elif boundary == "BEFORE_GIT_QUARANTINE_IMPORT":
            assert rec_state == "COMPLETED"
            assert fin["status"] == "COMPLETED"
            assert fin["attempt_count"] == 1
        elif boundary == "BEFORE_CANCELLATION_DISPATCH":
            assert rec_state == "CANCEL_OUTCOME_UNKNOWN"
            assert fin["status"] in {"COMPLETED", "CANCELLED"}
        elif boundary == "AFTER_CANCELLATION_ACK":
            assert rec_state == "CANCEL_OUTCOME_UNKNOWN"
            assert fin["status"] == "CANCELLED"

        ledger = WorkerExecutionLedger(worker_state / f"worker_ledger_{worker_id}.db")
        try:
            entry = ledger.get_entry(fin["dispatch_id"])
            assert entry is not None and entry["execution_count"] == 1
            exec_count = entry["execution_count"]
        finally:
            ledger.close()

        git_fsck_rc = None
        if fin["status"] == "COMPLETED":
            qinfo = cp2_res["quarantine"]
            assert qinfo is not None
            fsck = subprocess.run(
                ["git", "-C", qinfo["quarantine_repo_path"], "fsck", "--full", "--strict"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            assert fsck.returncode == 0, fsck.stderr
            git_fsck_rc = fsck.returncode

        mr = cp2_res["morning_report"]
        assert "Popen.kill()" in mr
        assert "process death is NEVER inferred" in mr
        assert "PROMOTION_NOT_AVAILABLE" in mr

        return {
            "boundary": boundary,
            "driver_pid": os.getpid(),
            "cp1_pid": cp1_pid,
            "cp2_pid": cp2_pid,
            "worker_pid": worker_pid,
            "recovered_status": rec_state,
            "final_status": fin["status"],
            "attempt_count": fin["attempt_count"],
            "worker_execution_count": exec_count,
            "git_fsck_rc": git_fsck_rc,
        }
    finally:
        try:
            if not cp1_log.closed:
                cp1_log.close()
        except Exception:
            pass
        _terminate_proc(cp1_proc)
        _terminate_proc(cp2_proc)
        _terminate_proc(wproc)
        try:
            wfh.close()
        except Exception:
            pass


def _scenario_14_offline_bfrc(root: Path) -> dict[str, Any]:
    sdir = root / "s14_offline_bfrc"
    sdir.mkdir(parents=True, exist_ok=True)
    db_path = str(sdir / "cp.db")
    staging = str(sdir / "staging")
    fi = FaultInjector(enabled=True)
    fi.register(FaultCheckpoint.BEFORE_FINAL_RESULT_COMMIT, action=FaultAction.RAISE, message="DEMO_BFRC")
    cp1 = AEOControlPlane(db_path=db_path, staging_root=staging, fault_injector=fi)
    cp1.start_ipc_server()
    wproc = cp1.spawn_worker_process(worker_id="w-s14", state_dir=sdir / "ws", propagate_faults=False)
    try:
        cp1.wait_for_worker_registration(timeout=30.0)
        t = cp1.submit_objective("Offline BEFORE_FINAL_RESULT_COMMIT demo")
        raised = False
        try:
            cp1.dispatch_task_to_worker_process(t.task_id)
        except InjectedFaultError:
            raised = True
        assert raised
    finally:
        cp1.close()
        _terminate_proc(wproc)

    cp2 = AEOControlPlane(db_path=db_path, staging_root=staging)
    try:
        cp2.startup()
        pre_status = cp2.store.get_task(t.task_id).status.value
        cp2.reconcile_local_results()
        fin = cp2.store.get_task(t.task_id)
        val_status = cp2.store.get_task_results(t.task_id)[-1]["validation_status"]
        assert pre_status == "OUTCOME_UNKNOWN"
        assert fin.status == ControlPlaneTaskStatus.COMPLETED
        assert fin.attempt_count == 1
        assert val_status == "ARTIFACT_INTEGRITY_VERIFIED"
        return {
            "pre_reconcile_status": pre_status,
            "final_status": fin.status.value,
            "attempt_count": fin.attempt_count,
            "validation_status": val_status,
        }
    finally:
        cp2.close()


def _scenario_15_live_disconnect_reconnect(root: Path) -> dict[str, Any]:
    sdir = root / "s15_disconnect"
    sdir.mkdir(parents=True, exist_ok=True)
    db_path = str(sdir / "cp.db")
    staging = str(sdir / "staging")
    port_file = sdir / "port.json"
    cp1 = AEOControlPlane(db_path=db_path, staging_root=staging)
    _write_port_file(port_file, cp1.start_ipc_server())
    wproc, wfh = _spawn_reconnect_worker(
        worker_id="w-s15",
        port_file=port_file,
        state_dir=sdir / "ws",
        log_path=sdir / "worker.log",
        step_delay=0.2,
    )
    try:
        cp1.wait_for_worker_registration(timeout=30.0)
        task = cp1.submit_objective("Live disconnect & reconnect")
        fi = FaultInjector(enabled=True)
        fi.register(
            FaultCheckpoint.MID_ARTIFACT_TRANSFER,
            action=FaultAction.CALLBACK,
            callback=lambda _c, _ctx: cp1.worker_transport.close() if cp1.worker_transport else None,
        )
        cp1.fault_injector = fi
        res = cp1.dispatch_task_to_worker_process(task.task_id)
        assert not res.is_valid
        mid_status = cp1.store.get_task(task.task_id).status.value
        assert mid_status == "OUTCOME_UNKNOWN"
        assert wproc.poll() is None
    finally:
        cp1.close()

    cp2 = AEOControlPlane(db_path=db_path, staging_root=staging)
    try:
        cp2.startup()
        _write_port_file(port_file, cp2.start_ipc_server())
        cp2.wait_for_worker_registration(timeout=30.0)
        cp2.reconcile_with_worker(timeout=15.0)
        fin = cp2.store.get_task(task.task_id)
        assert fin.status == ControlPlaneTaskStatus.COMPLETED
        assert fin.attempt_count == 1
        return {
            "mid_disconnect_status": mid_status,
            "final_status": fin.status.value,
            "attempt_count": fin.attempt_count,
            "worker_pid": wproc.pid,
        }
    finally:
        if cp2.worker_transport and not cp2.worker_transport.is_closed:
            try:
                cp2.worker_transport.send_frame(
                    create_app_frame(AppMessageType.CLOSE, {}, stream_id=0, sequence_number=cp2._next_cp_seq()),
                    timeout=1.0,
                )
            except Exception:
                pass
        cp2.close()
        _terminate_proc(wproc)
        wfh.close()


def _scenario_16_unconfirmed_cancel(root: Path) -> dict[str, Any]:
    sdir = root / "s16_cancel"
    sdir.mkdir(parents=True, exist_ok=True)
    cp = AEOControlPlane(db_path=str(sdir / "cp.db"), staging_root=str(sdir / "staging"))
    cp.start_ipc_server()
    wproc = cp.spawn_worker_process(
        worker_id="w-s16",
        state_dir=sdir / "ws",
        oneshot=False,
        max_tasks=1,
        step_delay=0.6,
    )
    try:
        cp.wait_for_worker_registration(timeout=30.0)
        task = cp.submit_objective("Unconfirmed cancel demo")
        task = cp.store.transition_task(task.task_id, ControlPlaneTaskStatus.DISPATCHED)
        did = f"disp_{task.task_id}"
        dig = compute_dispatch_digest(task.task_id, 1, did, task.objective, task.metadata, 300.0)
        cp.store.record_dispatch_intent(task.task_id, 1, "w-s16", did, 1, dispatch_digest=dig)
        cp.store.record_dispatch_transmitted(did)
        cp.worker_transport.send_frame(
            create_app_frame(
                AppMessageType.TASK_SUBMIT,
                DispatchPayload(
                    dispatch_id=did,
                    task_id=task.task_id,
                    attempt_id=1,
                    objective=task.objective,
                    parameters=task.metadata,
                    timeout_seconds=300.0,
                    dispatch_digest=dig,
                ).to_dict(),
                stream_id=1,
                sequence_number=cp._next_cp_seq(),
            )
        )
        while True:
            mt, _ = parse_app_frame(cp.worker_transport.receive_frame(timeout=5.0))
            if mt == AppMessageType.TASK_ACCEPTED:
                cp.store.transition_task(task.task_id, ControlPlaneTaskStatus.RUNNING)
                break
        cp.worker_transport.close()
        creq = cp.cancel_task(task.task_id, reason="Socket lost before CANCEL_ACK", confirm_timeout=1.0)
        t_after = cp.store.get_task(task.task_id)
        assert creq.status == "CANCEL_OUTCOME_UNKNOWN"
        assert t_after.status == ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN
        return {"cancel_request_status": creq.status.value, "task_status": t_after.status.value}
    finally:
        cp.close()
        _terminate_proc(wproc)


def _scenario_17_ledger_compaction_and_horizon(root: Path) -> dict[str, Any]:
    sdir = root / "s17_ledger"
    sdir.mkdir(parents=True, exist_ok=True)
    ledger = WorkerExecutionLedger(sdir / "worker_ledger_w-s17.db", max_entries=1, max_tombstones=2)
    try:
        d_unrec = "d_unrec"
        ledger.record_accepted(d_unrec, compute_dispatch_digest("t_u", 1, d_unrec, "u"), "t_u", 1)
        ledger.update_status(d_unrec, "COMPLETED", result_id="r_u", result_digest="h_u", reconciled=False)

        for i in range(4):
            d = f"d_{i}"
            t = f"t_{i}"
            dig = compute_dispatch_digest(t, i + 1, d, f"obj_{i}")
            ledger.record_accepted(d, dig, t, i + 1)
            ledger.update_status(d, "COMPLETED", result_id=f"r_{i}", result_digest=f"h_{i}", reconciled=True)

        assert ledger.get_entry(d_unrec) is not None  # Protected from compaction!
        stats = ledger.get_horizon_stats()
        elig_old = ledger.check_dispatch_eligibility("t_0", 1, "d_0", compute_dispatch_digest("t_0", 1, "d_0", "obj_0"))
        elig_stale = ledger.check_dispatch_eligibility("t_3", 2, "d_stale", compute_dispatch_digest("t_3", 2, "d_stale", "x"))
        assert stats["compaction_horizon_exceeded"] is True
        assert elig_old[0] == "COMPACTION_HORIZON_EXCEEDED"
        assert elig_stale[0] == "STALE_ATTEMPT"
        return {
            "unreconciled_protected": True,
            "horizon_exceeded": stats["compaction_horizon_exceeded"],
            "pruned_tombstones": stats["pruned_tombstone_count"],
            "elig_pruned": elig_old[0],
            "elig_stale_watermark": elig_stale[0],
        }
    finally:
        ledger.close()


def _scenario_18_watchdog_non_inference_and_threads(root: Path) -> dict[str, Any]:
    sdir = root / "s18_wd"
    sdir.mkdir(parents=True, exist_ok=True)
    cp = AEOControlPlane(db_path=str(sdir / "cp.db"), staging_root=str(sdir / "staging"))
    cp.watchdog = HeartbeatWatchdog(
        WatchdogConfig(
            heartbeat_interval_seconds=0.1,
            delayed_after_seconds=0.25,
            suspected_unavailable_after_seconds=0.45,
            disconnected_after_seconds=0.70,
            poll_interval_seconds=0.04,
        )
    )
    cp.start_ipc_server()
    wproc = cp.spawn_worker_process(
        worker_id="w-s18",
        state_dir=sdir / "ws",
        heartbeat_interval=60.0,
        oneshot=False,
        max_tasks=1,
    )
    try:
        cp.wait_for_worker_registration(timeout=30.0, start_watchdog=True)
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            cp.poll_ipc_heartbeats(max_frames=4, timeout=0.03)
            rec = cp.watchdog.get_worker_health("w-s18")
            if rec and rec.health_state == WorkerHealthState.DISCONNECTED:
                break
            time.sleep(0.05)
        rec = cp.watchdog.get_worker_health("w-s18")
        assert rec is not None and rec.health_state == WorkerHealthState.DISCONNECTED
        assert wproc.poll() is None  # Live worker NOT falsely declared dead
        assert "process death not inferred" in rec.last_reason.lower()

        rec1 = cp.watchdog.record_heartbeat("w-s18")
        rec2 = cp.watchdog.record_heartbeat("w-s18")
        assert rec1.health_state == WorkerHealthState.RECONNECTED
        assert rec2.health_state == WorkerHealthState.HEALTHY

        base_threads = threading.active_count()
        for _ in range(8):
            cp.watchdog.start()
            time.sleep(0.02)
            cp.watchdog.stop(timeout=2.0)
        assert threading.active_count() <= base_threads
        return {
            "worker_alive_during_disconnected": True,
            "reconnect_sequence": [rec1.health_state.value, rec2.health_state.value],
            "zero_thread_leak": True,
        }
    finally:
        cp.close()
        _terminate_proc(wproc)


def _scenario_19_staging_atomic_quota_and_restart(root: Path) -> dict[str, Any]:
    sdir = root / "s19_staging"
    sdir.mkdir(parents=True, exist_ok=True)
    db_path = str(sdir / "cp.db")
    st_dir = sdir / "st"
    limits = ArtifactResourceLimits(max_total_bytes_across_staging=150, max_concurrent_partial_transfers=1)

    mgr = SecureStagingManager(st_dir, limits=limits)
    try:
        barrier = threading.Barrier(2)
        outcomes: list[str] = []
        lock = threading.Lock()

        def _claim(idx: int) -> None:
            barrier.wait(timeout=5.0)
            try:
                mgr.validate_transfer_declaration(
                    task_id=f"t{idx}",
                    attempt_id=1,
                    artifact_key="patch.py",
                    expected_size=100,
                    total_chunks=1,
                    chunk_size=100,
                )
                with lock:
                    outcomes.append("OK")
            except StagingError:
                with lock:
                    outcomes.append("REJECTED")

        threads = [threading.Thread(target=_claim, args=(i,)) for i in range(2)]
        for th in threads:
            th.start()
        for th in threads:
            th.join(timeout=5.0)
        assert outcomes.count("OK") == 1 and outcomes.count("REJECTED") == 1
        mgr.cleanup_partial_files()

        # Commit 100 bytes and leave 50-byte orphan, then restart CP
        data = b"A" * 100
        mgr.validate_transfer_declaration(
            task_id="t_c", attempt_id=1, artifact_key="a.py", expected_size=100, total_chunks=1, chunk_size=100
        )
        t1, p1 = mgr.prepare_artifact_paths("t_c", 1, "a.py")
        p1.write_bytes(data)
        mgr.commit_artifact(p1, t1, expected_sha256=hashlib.sha256(data).hexdigest(), expected_size=100)
    finally:
        mgr.close()

    cp2 = AEOControlPlane(db_path=db_path, staging_root=str(st_dir), artifact_limits=limits)
    try:
        cp2.startup()
        snap = cp2.staging_manager.get_quota_snapshot()
        assert snap["global_committed_bytes"] == 100
        assert snap["active_reservation_count"] == 0
        return {"barrier_race": sorted(outcomes), "post_restart_committed_bytes": snap["global_committed_bytes"]}
    finally:
        cp2.close()


def _scenario_20_morning_report_disclosures(root: Path) -> dict[str, Any]:
    sdir = root / "s20_report"
    sdir.mkdir(parents=True, exist_ok=True)
    cp = AEOControlPlane(db_path=str(sdir / "cp.db"), staging_root=str(sdir / "staging"))
    try:
        t = cp.submit_objective("Morning report Stage 0.6.25.1 disclosures")
        cp.watchdog.register_worker("w-mr", active_task_id=t.task_id)
        cp.watchdog.mark_disconnected("w-mr", "Silent beats")
        cp.sync_worker_health()
        cp.store.record_operational_event(
            category="RECOVERY",
            event_type="RECONCILE_HORIZON_EXCEEDED_FAIL_CLOSED",
            summary="Horizon pruned; fail closed to OUTCOME_UNKNOWN",
            task_id=t.task_id,
            dispatch_id="disp_s20",
            worker_id="w-mr",
        )
        report = cp.generate_morning_report()
        required = [
            "Stage 0.6.25.1 (Recovery Integrity & Crash-Consistency Closure)",
            "Popen.kill()",
            "NOT hardware power-loss durability",
            "process death is NEVER inferred",
            "Finite Worker Ledger Retention",
            "Atomic Staging Quotas",
            "RECONCILE_HORIZON_EXCEEDED_FAIL_CLOSED",
            "process death NOT inferred",
            "PROMOTION_NOT_AVAILABLE",
        ]
        for token in required:
            assert token in report, f"Missing token: {token}"
        return {"verified_disclosure_tokens": len(required), "report_length": len(report)}
    finally:
        cp.close()


def main() -> int:
    start_all = time.monotonic()
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="aeo_demo_0_6_25_1_") as td:
        root = Path(td)
        scenarios: list[tuple[str, str, Callable[[], dict[str, Any]]]] = []
        for idx, b in enumerate(BOUNDARY_NAMES, 1):
            scenarios.append((f"{idx:02d}", f"Workstream B OS Kill Boundary: {b}", lambda b=b: _run_cp_kill_boundary_scenario(root, b)))
        scenarios.extend(
            [
                ("14", "Workstream A: Offline BEFORE_FINAL_RESULT_COMMIT Local Recovery", lambda: _scenario_14_offline_bfrc(root)),
                ("15", "Workstream A: Live Worker IPC Disconnect -> OUTCOME_UNKNOWN -> Reconnect", lambda: _scenario_15_live_disconnect_reconnect(root)),
                ("16", "Workstream A: Unconfirmed Cancel -> CANCEL_OUTCOME_UNKNOWN", lambda: _scenario_16_unconfirmed_cancel(root)),
                ("17", "Workstream C: WorkerExecutionLedger Compaction, 9-Field Tombstones & Horizon Fail-Closed", lambda: _scenario_17_ledger_compaction_and_horizon(root)),
                ("18", "Workstream D: HeartbeatWatchdog Non-Inference, Reconnect & Zero Thread Leak", lambda: _scenario_18_watchdog_non_inference_and_threads(root)),
                ("19", "Workstream E: Atomic SQLite Staging Quotas Under Concurrent Barrier & Restart", lambda: _scenario_19_staging_atomic_quota_and_restart(root)),
                ("20", "Workstream F: MorningReportGenerator Stage 0.6.25.1 Disclosures", lambda: _scenario_20_morning_report_disclosures(root)),
            ]
        )

        print(f"=== AEO Stage 0.6.25.1 Live 20-Scenario Demonstration (driver_pid={os.getpid()}) ===")
        for sid, name, fn in scenarios:
            t0 = time.monotonic()
            info = fn()
            dt = round(time.monotonic() - t0, 2)
            row = {"scenario": sid, "name": name, "passed": True, "elapsed_seconds": dt, "details": info}
            results.append(row)
            print(f"[{sid}/20] PASS ({dt:.2f}s) | {name} | {json.dumps(info, sort_keys=True)}")

    total_elapsed = round(time.monotonic() - start_all, 2)
    summary = {
        "stage": "0.6.25.1",
        "driver_pid": os.getpid(),
        "total_scenarios": len(results),
        "passed_scenarios": sum(1 for r in results if r["passed"]),
        "total_elapsed_seconds": total_elapsed,
        "results": results,
    }
    summary_path = Path("scratch/stage_0_6_25_1_demonstration_summary.json")
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"=== COMPLETE: {summary['passed_scenarios']}/{summary['total_scenarios']} PASSED in {total_elapsed:.2f}s ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
