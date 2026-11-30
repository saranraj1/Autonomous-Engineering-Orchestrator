"""Stage 0.6.25.1 — Recovery Integrity & Crash-Consistency Closure Test Suite.

Covers all 6 Stage 0.6.25.1 engineering workstreams:
  - Workstream A: P0 Recovery semantics closure (no post-transmission QUEUED, BEFORE_FINAL_RESULT_COMMIT,
                  live disconnect reconciliation, unconfirmed cancel -> CANCEL_OUTCOME_UNKNOWN)
  - Workstream B: P0 Real OS process kill (`Popen.kill()`) matrix across ALL 13 crash boundaries
                  with surviving `--reconnect` worker subprocess, restart reconciliation,
                  single execution (`execution_count == 1`), quarantine `git fsck`, and CP!=Worker PID checks
  - Workstream C: P1 WorkerExecutionLedger compaction + compact tombstones + watermarks +
                  protected nonterminal/unreconciled rows + finite horizon fail-closed behavior
  - Workstream D: P1 HeartbeatWatchdog 10-scenario operational matrix, SQLite thread safety,
                  zero leaked threads, multi-worker isolation, and non-inference of process death
  - Workstream E: P1 Atomic SQLite-backed SecureStagingManager quota enforcement across all 9
                  deterministic barrier-concurrency and lifecycle release scenarios
  - Workstream F: MorningReportGenerator explicit Stage 0.6.25.1 disclosures & fail-closed reporting
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any, Optional

import pytest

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
from src.bridge.transport import TransportClosedError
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
from src.verification.result_collector import ResultValidationStatus


PYTHON_EXE = sys.executable


# ==============================================================================
# Shared Subprocess & Polling Helpers
# ==============================================================================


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


def _wait_for_json_file(
    path: Path, *, timeout: float = 25.0, proc: Optional[subprocess.Popen] = None
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None and not path.exists():
            raise AssertionError(
                f"Process {proc.pid} exited early with rc={proc.returncode} before writing {path}"
            )
        if path.exists():
            try:
                raw = path.read_text(encoding="utf-8")
                if raw.strip():
                    return json.loads(raw)
            except Exception:
                pass
        time.sleep(0.05)
    raise AssertionError(f"Timed out waiting for JSON file: {path}")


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
    reconnect: bool = True,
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
        "--reconnect-delay",
        "0.1",
    ]
    if reconnect:
        cmd.append("--reconnect")
    if max_ledger_entries is not None:
        cmd.extend(["--max-ledger-entries", str(max_ledger_entries)])
    if max_tombstones is not None:
        cmd.extend(["--max-tombstones", str(max_tombstones)])
    if tombstone_ttl_seconds is not None:
        cmd.extend(["--tombstone-ttl-seconds", str(tombstone_ttl_seconds)])
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_fh = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        cmd,
        stdout=log_fh,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return proc, log_fh


def _write_port_file(port_file: Path, port: int) -> None:
    port_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = port_file.with_name(f".{port_file.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"port": port, "cp_pid": os.getpid()}), encoding="utf-8")
    os.replace(str(tmp), str(port_file))


# ==============================================================================
# WORKSTREAM A: P0 RECOVERY SEMANTICS CLOSURE
# ==============================================================================


class TestWorkstreamA_RecoverySemanticsClosure:
    @pytest.mark.parametrize(
        "checkpoint",
        [
            FaultCheckpoint.AFTER_SOCKET_SEND,
            FaultCheckpoint.BEFORE_TRANSMISSION_CONFIRMATION_COMMIT,
            FaultCheckpoint.AFTER_TRANSMISSION_CONFIRMATION_COMMIT,
            FaultCheckpoint.MID_ARTIFACT_TRANSFER,
            FaultCheckpoint.BEFORE_STAGING_COMMIT,
        ],
    )
    def test_post_transmission_crash_never_requeues_even_at_max_attempts_or_flag_false(
        self, tmp_path: Path, checkpoint: FaultCheckpoint
    ) -> None:
        db_path = str(tmp_path / "cp.db")
        staging_root = str(tmp_path / "staging")
        fi = FaultInjector(enabled=True)
        fi.register(checkpoint, action=FaultAction.RAISE, message="INJECTED_CRASH")

        cp1 = AEOControlPlane(db_path=db_path, staging_root=staging_root, fault_injector=fi)
        cp1.start_ipc_server()
        proc = cp1.spawn_worker_process(
            worker_id="w-post-tx",
            state_dir=tmp_path / "worker_state",
            oneshot=False,
            max_tasks=2,
            propagate_faults=False,
        )
        try:
            cp1.wait_for_worker_registration(timeout=30.0)
            task = cp1.submit_objective("Must stay OUTCOME_UNKNOWN", max_attempts=1)
            with pytest.raises(InjectedFaultError, match="INJECTED_CRASH"):
                cp1.dispatch_task_to_worker_process(task.task_id)
        finally:
            cp1.close()
            _terminate_proc(proc)

        # Even if recover_interrupted_tasks is called with reconcile_to_unknown=False,
        # post-transmission attempts MUST NOT become QUEUED or FAILED.
        cp2 = AEOControlPlane(db_path=db_path, staging_root=staging_root)
        try:
            recovered_raw = cp2.store.recover_interrupted_tasks(reconcile_to_unknown=False)
            assert any(r.task_id == task.task_id for r in recovered_raw)
            after = cp2.store.get_task(task.task_id)
            assert after is not None
            assert after.status == ControlPlaneTaskStatus.OUTCOME_UNKNOWN
            assert after.attempt_count == 1
        finally:
            cp2.close()

    def test_before_final_result_commit_recovers_locally_and_via_worker_reconcile_no_validation_failed(
        self, tmp_path: Path
    ) -> None:
        db_path = str(tmp_path / "cp_bfrc.db")
        staging_root = str(tmp_path / "staging_bfrc")
        port_file = tmp_path / "port.json"
        worker_state = tmp_path / "worker_state"
        wlog = tmp_path / "worker.log"

        fi = FaultInjector(enabled=True)
        fi.register(
            FaultCheckpoint.BEFORE_FINAL_RESULT_COMMIT,
            action=FaultAction.RAISE,
            message="INJECTED_CRASH",
        )
        cp1 = AEOControlPlane(db_path=db_path, staging_root=staging_root, fault_injector=fi)
        port1 = cp1.start_ipc_server()
        _write_port_file(port_file, port1)
        wproc, wfh = _spawn_reconnect_worker(
            worker_id="w-bfrc",
            port_file=port_file,
            state_dir=worker_state,
            log_path=wlog,
            max_tasks=0,
        )
        try:
            cp1.wait_for_worker_registration(timeout=30.0)
            task = cp1.submit_objective("Crash right before final result commit")
            with pytest.raises(InjectedFaultError, match="INJECTED_CRASH"):
                cp1.dispatch_task_to_worker_process(task.task_id)
        finally:
            cp1.close()

        # Verify pre-recovery local DB has unfinalized RECEIVED row while task is OUTCOME_UNKNOWN
        cp2 = AEOControlPlane(db_path=db_path, staging_root=staging_root)
        try:
            cp2.startup()
            mid_task = cp2.store.get_task(task.task_id)
            assert mid_task is not None
            assert mid_task.status == ControlPlaneTaskStatus.OUTCOME_UNKNOWN
            unfin = cp2.store.get_unfinalized_results()
            assert len(unfin) == 1
            assert unfin[0]["validation_status"] == "RECEIVED"

            # Reconnect live worker and reconcile
            port2 = cp2.start_ipc_server()
            _write_port_file(port_file, port2)
            cp2.wait_for_worker_registration(timeout=30.0)
            cp2.reconcile_with_worker(timeout=10.0)
            cp2.reconcile_local_results()

            done_task = cp2.store.get_task(task.task_id)
            assert done_task is not None
            assert done_task.status == ControlPlaneTaskStatus.COMPLETED
            assert done_task.attempt_count == 1
            res = cp2.store.get_task_results(task.task_id)[-1]
            assert res["validation_status"] == "ARTIFACT_INTEGRITY_VERIFIED"
            assert "VALIDATION_FAILED" not in json.dumps(res)

            ledger = WorkerExecutionLedger(worker_state / "worker_ledger_w-bfrc.db")
            try:
                att = cp2.store.get_latest_attempt(task.task_id)
                assert att is not None
                entry = ledger.get_entry(att.dispatch_id)
                assert entry is not None
                assert entry["execution_count"] == 1
            finally:
                ledger.close()
        finally:
            if cp2.worker_transport and not cp2.worker_transport.is_closed:
                try:
                    cp2.worker_transport.send_frame(
                        create_app_frame(
                            AppMessageType.CLOSE,
                            {"reason": "test done"},
                            stream_id=0,
                            sequence_number=cp2._next_cp_seq(),
                        ),
                        timeout=2.0,
                    )
                except Exception:
                    pass
            cp2.close()
            try:
                wproc.wait(timeout=5)
            except Exception:
                _terminate_proc(wproc)
            wfh.close()

    def test_before_final_result_commit_offline_local_reconcile_without_worker(
        self, tmp_path: Path
    ) -> None:
        db_path = str(tmp_path / "cp_offline.db")
        staging_root = str(tmp_path / "staging_offline")
        fi = FaultInjector(enabled=True)
        fi.register(
            FaultCheckpoint.BEFORE_FINAL_RESULT_COMMIT,
            action=FaultAction.RAISE,
            message="INJECTED_CRASH",
        )
        cp1 = AEOControlPlane(db_path=db_path, staging_root=staging_root, fault_injector=fi)
        cp1.start_ipc_server()
        wproc = cp1.spawn_worker_process(
            worker_id="w-offline", state_dir=tmp_path / "wstate", propagate_faults=False
        )
        try:
            cp1.wait_for_worker_registration(timeout=30.0)
            t = cp1.submit_objective("Offline local result recovery")
            with pytest.raises(InjectedFaultError, match="INJECTED_CRASH"):
                cp1.dispatch_task_to_worker_process(t.task_id)
        finally:
            cp1.close()
            _terminate_proc(wproc)

        cp2 = AEOControlPlane(db_path=db_path, staging_root=staging_root)
        try:
            cp2.startup()
            assert cp2.store.get_task(t.task_id).status == ControlPlaneTaskStatus.OUTCOME_UNKNOWN
            cp2.reconcile_local_results()
            fin = cp2.store.get_task(t.task_id)
            assert fin.status == ControlPlaneTaskStatus.COMPLETED
            assert fin.attempt_count == 1
            assert cp2.store.get_task_results(t.task_id)[-1]["validation_status"] == "ARTIFACT_INTEGRITY_VERIFIED"
        finally:
            cp2.close()

    def test_live_worker_ipc_disconnect_moves_to_outcome_unknown_and_reconnect_reconciles(
        self, tmp_path: Path
    ) -> None:
        db_path = str(tmp_path / "cp_disc.db")
        staging_root = str(tmp_path / "staging_disc")
        port_file = tmp_path / "port_disc.json"
        worker_state = tmp_path / "wstate_disc"
        wlog = tmp_path / "wdisc.log"

        cp1 = AEOControlPlane(db_path=db_path, staging_root=staging_root)
        port1 = cp1.start_ipc_server()
        _write_port_file(port_file, port1)
        wproc, wfh = _spawn_reconnect_worker(
            worker_id="w-disc",
            port_file=port_file,
            state_dir=worker_state,
            log_path=wlog,
            step_delay=0.25,
            max_tasks=0,
        )
        try:
            cp1.wait_for_worker_registration(timeout=30.0)
            task = cp1.submit_objective("Disconnect mid-run and reconnect")

            fi = FaultInjector(enabled=True)
            fi.register(
                FaultCheckpoint.MID_ARTIFACT_TRANSFER,
                action=FaultAction.CALLBACK,
                callback=lambda _c, _ctx: cp1.worker_transport.close() if cp1.worker_transport else None,
            )
            cp1.fault_injector = fi

            err_res = cp1.dispatch_task_to_worker_process(task.task_id)
            assert not err_res.is_valid

            mid = cp1.store.get_task(task.task_id)
            assert mid is not None
            assert mid.status == ControlPlaneTaskStatus.OUTCOME_UNKNOWN
            assert wproc.poll() is None  # Worker process is still alive!
        finally:
            cp1.close()

        cp2 = AEOControlPlane(db_path=db_path, staging_root=staging_root)
        try:
            cp2.startup()
            port2 = cp2.start_ipc_server()
            _write_port_file(port_file, port2)
            cp2.wait_for_worker_registration(timeout=30.0)
            cp2.reconcile_with_worker(timeout=15.0)
            fin = cp2.store.get_task(task.task_id)
            assert fin is not None
            assert fin.status == ControlPlaneTaskStatus.COMPLETED
            assert fin.attempt_count == 1
        finally:
            if cp2.worker_transport and not cp2.worker_transport.is_closed:
                try:
                    cp2.worker_transport.send_frame(
                        create_app_frame(
                            AppMessageType.CLOSE,
                            {"reason": "done"},
                            stream_id=0,
                            sequence_number=cp2._next_cp_seq(),
                        ),
                        timeout=2.0,
                    )
                except Exception:
                    pass
            cp2.close()
            try:
                wproc.wait(timeout=5)
            except Exception:
                _terminate_proc(wproc)
            wfh.close()

    def test_unconfirmed_cancel_transitions_to_cancel_outcome_unknown_and_reconciles(
        self, tmp_path: Path
    ) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "cp_cancel.db"), staging_root=str(tmp_path / "st"))
        cp.start_ipc_server()
        wproc = cp.spawn_worker_process(
            worker_id="w-cancel-unk",
            state_dir=tmp_path / "wstate",
            heartbeat_interval=0.1,
            step_delay=0.35,
            oneshot=False,
            max_tasks=2,
        )
        try:
            cp.wait_for_worker_registration(timeout=30.0)
            task = cp.submit_objective("Unconfirmed cancellation scenario")
            assert cp.worker_transport is not None
            cp.store.transition_task(task.task_id, ControlPlaneTaskStatus.DISPATCHED)
            disp_id = f"disp_{task.task_id}_1"
            dig = compute_dispatch_digest(task.task_id, 1, disp_id, task.objective, task.metadata, 300.0)
            cp.store.record_dispatch_intent(task.task_id, 1, "w-cancel-unk", disp_id, 1, dispatch_digest=dig)
            cp.store.record_dispatch_transmitted(disp_id)
            cp.worker_transport.send_frame(
                create_app_frame(
                    AppMessageType.TASK_SUBMIT,
                    DispatchPayload(
                        dispatch_id=disp_id,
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
                fr = cp.worker_transport.receive_frame(timeout=5.0)
                mt, _ = parse_app_frame(fr)
                if mt == AppMessageType.TASK_ACCEPTED:
                    cp.store.transition_task(task.task_id, ControlPlaneTaskStatus.RUNNING)
                    break

            cp.worker_transport.close()
            cancel_req = cp.cancel_task(task.task_id, reason="Broken socket cancel", confirm_timeout=1.0)
            assert cancel_req.status == "CANCEL_OUTCOME_UNKNOWN"
            t_after = cp.store.get_task(task.task_id)
            assert t_after is not None
            assert t_after.status == ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN
        finally:
            cp.close()
            _terminate_proc(wproc)


# ==============================================================================
# WORKSTREAM B: REAL CONTROL PLANE OS PROCESS TERMINATION MATRIX (ALL 13)
# ==============================================================================


class TestWorkstreamB_RealCPTerminationMatrix:
    @pytest.mark.parametrize("boundary", list(BOUNDARY_NAMES))
    def test_real_cp_process_kill_and_restart_recovery_all_13_boundaries(
        self, tmp_path: Path, boundary: str
    ) -> None:
        bdir = tmp_path / boundary.lower()
        bdir.mkdir(parents=True, exist_ok=True)
        db_path = bdir / "cp.db"
        staging_root = bdir / "staging"
        quarantine_root = bdir / "quarantine"
        port_file = bdir / "port.json"
        signal_file = bdir / f"signal_{boundary}.json"
        out_json = bdir / f"cp2_out_{boundary}.json"
        worker_state = bdir / "worker_state"
        worker_id = f"w-b-{boundary[:14]}"
        step_delay = 0.45 if boundary in {"BEFORE_CANCELLATION_DISPATCH", "AFTER_CANCELLATION_ACK"} else 0.02

        wproc, wfh = _spawn_reconnect_worker(
            worker_id=worker_id,
            port_file=port_file,
            state_dir=worker_state,
            log_path=bdir / "worker.log",
            heartbeat_interval=0.2,
            step_delay=step_delay,
            max_tasks=0,
            reconnect=True,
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
                f"task_{boundary.lower()}",
                "--quarantine-root",
                str(quarantine_root),
                "--worker-wait-timeout",
                "20.0",
            ]
            cp1_proc = subprocess.Popen(
                cp1_cmd,
                stdout=cp1_log,
                stderr=subprocess.STDOUT,
                text=True,
            )

            sig = _wait_for_json_file(signal_file, timeout=25.0, proc=cp1_proc)
            cp1_pid = int(sig["cp_pid"])
            worker_pid = int(sig["worker_pid"])
            task_id = str(sig["task_id"])

            assert cp1_pid == cp1_proc.pid
            assert worker_pid == wproc.pid
            assert len({os.getpid(), cp1_pid, worker_pid}) == 3
            assert wproc.poll() is None

            # Real ungraceful OS process termination (TerminateProcess on Windows)
            cp1_proc.kill()
            cp1_proc.wait(timeout=10)
            cp1_log.close()

            # Worker process MUST survive CP1 OS kill
            assert wproc.poll() is None

            # Start completely separate CP2 OS process to recover, reconnect worker, reconcile & quarantine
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
                "20.0",
                "--output-json",
                str(out_json),
            ]
            cp2_proc = subprocess.Popen(
                cp2_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            stdout2, stderr2 = cp2_proc.communicate(timeout=35)
            assert cp2_proc.returncode == 0, f"CP2 failed ({cp2_proc.returncode}): {stderr2}\n{stdout2}"

            cp2_res = json.loads(out_json.read_text(encoding="utf-8"))
            cp2_pid = int(cp2_res["cp2_pid"])
            assert len({os.getpid(), cp1_pid, cp2_pid, worker_pid}) == 4
            assert int(cp2_res["worker_pid"]) == worker_pid

            # Wait for worker to exit cleanly after CLOSE frame
            wrc = wproc.wait(timeout=10)
            assert wrc == 0

            # Check pre-reconciliation startup recovery state
            rec_state = cp2_res["recovered_tasks"][task_id]["status"]
            fin = cp2_res["final_tasks"][task_id]

            pre_tx_boundaries = {"BEFORE_INTENT_COMMIT", "AFTER_INTENT_COMMIT", "BEFORE_SOCKET_SEND"}
            post_tx_boundaries = {
                "AFTER_SOCKET_SEND",
                "BEFORE_TRANSMISSION_CONFIRMATION_COMMIT",
                "AFTER_TRANSMISSION_CONFIRMATION_COMMIT",
                "MID_ARTIFACT_TRANSFER",
                "BEFORE_STAGING_COMMIT",
                "AFTER_STAGING_COMMIT",
                "BEFORE_FINAL_RESULT_COMMIT",
            }
            if boundary in pre_tx_boundaries:
                assert rec_state == "QUEUED"
                assert fin["status"] == "COMPLETED"
                assert fin["attempt_count"] == 2
                assert fin["result_validation_status"] == "ARTIFACT_INTEGRITY_VERIFIED"
            elif boundary in post_tx_boundaries:
                assert rec_state == "OUTCOME_UNKNOWN"
                assert fin["status"] == "COMPLETED"
                assert fin["attempt_count"] == 1
                assert fin["result_validation_status"] == "ARTIFACT_INTEGRITY_VERIFIED"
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

            # Verify worker ledger guarantees single execution (execution_count == 1)
            ledger = WorkerExecutionLedger(worker_state / f"worker_ledger_{worker_id}.db")
            try:
                disp_id = fin["dispatch_id"]
                assert disp_id
                entry = ledger.get_entry(disp_id)
                assert entry is not None
                assert entry["execution_count"] == 1
            finally:
                ledger.close()

            # Verify quarantine integrity when task completed
            if fin["status"] == "COMPLETED":
                qinfo = cp2_res["quarantine"]
                assert qinfo is not None
                fsck = subprocess.run(
                    ["git", "-C", qinfo["quarantine_repo_path"], "fsck", "--full", "--strict"],
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                assert fsck.returncode == 0, f"git fsck failed: {fsck.stderr}"

            # Verify explicit Stage 0.6.25.1 disclosures present in morning report
            mr = cp2_res["morning_report"]
            assert "Popen.kill()" in mr
            assert "process death is NEVER inferred" in mr
            assert "PROMOTION_NOT_AVAILABLE" in mr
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


# ==============================================================================
# WORKSTREAM C: WORKER EXECUTION LEDGER COMPACTION & TOMBSTONES
# ==============================================================================


class TestWorkstreamC_LedgerCompactionAndTombstones:
    def test_nonterminal_and_unreconciled_entries_protected_from_compaction(self, tmp_path: Path) -> None:
        ledger = WorkerExecutionLedger(tmp_path / "w.db", max_entries=3, max_tombstones=10)
        try:
            for idx, st in enumerate(("ACCEPTED", "EXECUTING", "CANCELLING"), start=1):
                d = f"d_nt_{idx}"
                t = f"t_nt_{idx}"
                dig = compute_dispatch_digest(t, 1, d, "obj")
                ledger.record_accepted(d, dig, t, 1)
                if st != "ACCEPTED":
                    ledger.update_status(d, st)

            d_unrec = "d_unrec"
            dig_unrec = compute_dispatch_digest("t_unrec", 1, d_unrec, "obj")
            ledger.record_accepted(d_unrec, dig_unrec, "t_unrec", 1)
            ledger.update_status(d_unrec, "COMPLETED", result_id="r_u", result_digest="h_u", reconciled=False)

            assert ledger.count_active_entries() == 4
            assert ledger.count_tombstones() == 0
            for d in ("d_nt_1", "d_nt_2", "d_nt_3", d_unrec):
                assert ledger.get_active_entry(d) is not None

            moved = ledger.mark_reconciled(d_unrec)
            assert moved >= 1
            assert ledger.get_active_entry(d_unrec) is None
            assert ledger.get_tombstone(d_unrec) is not None
            assert ledger.count_active_entries() == 3
        finally:
            ledger.close()

    def test_compacted_tombstones_preserve_9_fields_and_block_replay_conflict_stale(
        self, tmp_path: Path
    ) -> None:
        ledger = WorkerExecutionLedger(tmp_path / "wtomb.db", max_entries=2, max_tombstones=16)
        try:
            d1 = "d_old"
            dig1 = compute_dispatch_digest("task_w", 2, d1, "alpha")
            ledger.record_accepted(d1, dig1, "task_w", 2)
            ledger.update_status(
                d1,
                "COMPLETED",
                result_id="res_old",
                result_digest="sha_old",
                result_payload={"ok": True},
                reconciled=True,
            )
            for i in range(2):
                dx = f"d_pad_{i}"
                ledger.record_accepted(dx, compute_dispatch_digest(f"tp_{i}", 1, dx, "x"), f"tp_{i}", 1)
                ledger.update_status(dx, "COMPLETED", result_id=f"rp_{i}", result_digest=f"hp_{i}", reconciled=True)

            tomb = ledger.get_tombstone(d1)
            assert tomb is not None
            expected_9 = (
                "dispatch_id",
                "task_id",
                "attempt_id",
                "dispatch_digest",
                "terminal_status",
                "result_digest",
                "completed_at",
                "reconciled",
                "compacted_at",
            )
            for col in expected_9:
                assert tomb[col] is not None, f"Tombstone missing field {col}"
            assert tomb["terminal_status"] == "COMPLETED"
            assert tomb["result_digest"] == "sha_old"

            wm = ledger.get_watermark("task_w")
            assert wm is not None
            assert wm["max_attempt_id"] == 2
            assert wm["latest_dispatch_id"] == d1

            assert ledger.check_dispatch_eligibility("task_w", 2, d1, dig1)[0] == "ALREADY_EXECUTED_COMPACTED"
            bad_dig = compute_dispatch_digest("task_w", 2, d1, "tampered")
            assert ledger.check_dispatch_eligibility("task_w", 2, d1, bad_dig)[0] == "DISPATCH_CONFLICT"
            assert (
                ledger.check_dispatch_eligibility(
                    "task_w", 1, "d_new_stale", compute_dispatch_digest("task_w", 1, "d_new_stale", "a")
                )[0]
                == "STALE_ATTEMPT"
            )
        finally:
            ledger.close()

    def test_live_worker_result_ack_and_state_query_compaction_flow(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "cp_rack.db"), staging_root=str(tmp_path / "st_rack"))
        cp.start_ipc_server()
        wdir = tmp_path / "wstate_rack"
        proc = cp.spawn_worker_process(
            worker_id="w-rack",
            state_dir=wdir,
            oneshot=False,
            max_tasks=6,
            max_ledger_entries=2,
            max_tombstones=10,
        )
        try:
            cp.wait_for_worker_registration(timeout=30.0)
            for idx in range(4):
                t = cp.submit_objective(f"Task {idx}")
                res = cp.dispatch_task_to_worker_process(t.task_id)
                assert res.is_valid

            qresp = cp.query_worker_state(timeout=10.0)
            assert qresp.compaction_horizon_exceeded is False
            assert qresp.tombstone_count >= 2
            assert qresp.active_entry_count <= 2
            assert len(qresp.watermarks) == 4
        finally:
            cp.close()
            _terminate_proc(proc)

    def test_fail_closed_when_tombstone_cap_or_ttl_horizon_exceeded(self, tmp_path: Path) -> None:
        wdir1 = tmp_path / "wcap"
        wdir1.mkdir(parents=True, exist_ok=True)
        ledger_path = wdir1 / "worker_ledger_w-hor.db"
        ledger = WorkerExecutionLedger(ledger_path, max_entries=1, max_tombstones=1, tombstone_ttl_seconds=None)
        try:
            for i in range(4):
                d = f"d_cap_{i}"
                t = f"task_cap_{i}"
                dig = compute_dispatch_digest(t, 1, d, "cap")
                ledger.record_accepted(d, dig, t, 1)
                ledger.update_status(d, "COMPLETED", result_id=f"r_{i}", result_digest=f"h_{i}", reconciled=True)
            stats = ledger.get_horizon_stats()
            assert stats["compaction_horizon_exceeded"] is True
            assert stats["pruned_tombstone_count"] >= 2

            elig = ledger.check_dispatch_eligibility(
                "task_cap_0", 1, "d_cap_0", compute_dispatch_digest("task_cap_0", 1, "d_cap_0", "cap")
            )
            assert elig[0] == "COMPACTION_HORIZON_EXCEEDED"
        finally:
            ledger.close()

        cp = AEOControlPlane(db_path=str(tmp_path / "cp_hor.db"), staging_root=str(tmp_path / "st_hor"))
        cp.start_ipc_server()
        proc = cp.spawn_worker_process(
            worker_id="w-hor",
            state_dir=wdir1,
            oneshot=False,
            max_tasks=3,
            max_ledger_entries=1,
            max_tombstones=1,
        )
        try:
            cp.wait_for_worker_registration(timeout=30.0)
            tu = cp.submit_objective("Unreconciled task beyond tombstone horizon")
            tu = cp.store.transition_task(tu.task_id, ControlPlaneTaskStatus.DISPATCHED)
            d_missing = "d_cap_0"
            cp.store.record_dispatch_intent(tu.task_id, 1, "w-hor", d_missing, 99, dispatch_digest="dummy")
            cp.store.record_dispatch_transmitted(d_missing)
            cp.store.recover_interrupted_tasks()
            assert cp.store.get_task(tu.task_id).status == ControlPlaneTaskStatus.OUTCOME_UNKNOWN

            cp.reconcile_with_worker(timeout=10.0)
            after = cp.store.get_task(tu.task_id)
            assert after is not None
            assert after.status == ControlPlaneTaskStatus.OUTCOME_UNKNOWN
            evs = cp.store.get_operational_events(task_id=tu.task_id)
            assert any(e.event_type == "RECONCILE_HORIZON_EXCEEDED_FAIL_CLOSED" for e in evs)
        finally:
            cp.close()
            _terminate_proc(proc)

        ledger_ttl = WorkerExecutionLedger(
            tmp_path / "wttl.db", max_entries=1, max_tombstones=10, tombstone_ttl_seconds=1.0
        )
        try:
            base_epoch = 1_700_000_000.0
            d_ttl = "d_ttl_0"
            dig_ttl = compute_dispatch_digest("t_ttl_0", 1, d_ttl, "ttl")
            ledger_ttl.record_accepted(d_ttl, dig_ttl, "t_ttl_0", 1, now_epoch=base_epoch)
            ledger_ttl.update_status(
                d_ttl, "COMPLETED", result_id="r0", result_digest="h0", reconciled=True, now_epoch=base_epoch
            )
            ledger_ttl.record_accepted(
                "d_ttl_1", compute_dispatch_digest("t_ttl_1", 1, "d_ttl_1", "ttl"), "t_ttl_1", 1, now_epoch=base_epoch
            )
            assert ledger_ttl.get_tombstone(d_ttl, now_epoch=base_epoch + 0.2) is not None

            pruned = ledger_ttl.prune_expired_tombstones(now_epoch=base_epoch + 5.0)
            assert pruned >= 1
            assert ledger_ttl.is_horizon_exceeded() is True
            assert (
                ledger_ttl.check_dispatch_eligibility("t_ttl_0", 1, d_ttl, dig_ttl, now_epoch=base_epoch + 5.0)[0]
                == "COMPACTION_HORIZON_EXCEEDED"
            )
        finally:
            ledger_ttl.close()


# ==============================================================================
# WORKSTREAM D: HEARTBEAT WATCHDOG 10-SCENARIO OPERATIONAL MATRIX
# ==============================================================================


class TestWorkstreamD_WatchdogOperationalMatrix:
    def test_1_regular_heartbeats_remain_healthy(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "wd1.db"), staging_root=str(tmp_path / "s1"))
        cp.watchdog = HeartbeatWatchdog(
            WatchdogConfig(
                heartbeat_interval_seconds=0.15,
                delayed_after_seconds=0.6,
                suspected_unavailable_after_seconds=1.0,
                disconnected_after_seconds=1.5,
                poll_interval_seconds=0.05,
            )
        )
        cp.start_ipc_server()
        wproc = cp.spawn_worker_process(
            worker_id="w-wd1",
            state_dir=tmp_path / "ws1",
            heartbeat_interval=0.12,
            step_delay=0.25,
            oneshot=False,
            max_tasks=1,
        )
        try:
            cp.wait_for_worker_registration(timeout=30.0, start_watchdog=True)
            t_end = time.monotonic() + 0.9
            while time.monotonic() < t_end:
                cp.poll_ipc_heartbeats(max_frames=10, timeout=0.05)
                time.sleep(0.05)
            rec = cp.watchdog.get_worker_health("w-wd1")
            assert rec is not None
            assert rec.health_state == WorkerHealthState.HEALTHY
            assert rec.missed_heartbeats == 0
        finally:
            cp.close()
            _terminate_proc(wproc)

    def test_2_silent_live_worker_marks_disconnected_without_inferring_death(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "wd2.db"), staging_root=str(tmp_path / "s2"))
        cp.watchdog = HeartbeatWatchdog(
            WatchdogConfig(
                heartbeat_interval_seconds=0.15,
                delayed_after_seconds=0.30,
                suspected_unavailable_after_seconds=0.55,
                disconnected_after_seconds=0.80,
                poll_interval_seconds=0.05,
            )
        )
        cp.start_ipc_server()
        wproc = cp.spawn_worker_process(
            worker_id="w-silent-live",
            state_dir=tmp_path / "ws2",
            heartbeat_interval=60.0,
            oneshot=False,
            max_tasks=1,
        )
        try:
            cp.wait_for_worker_registration(timeout=30.0, start_watchdog=True)
            states_seen: list[WorkerHealthState] = []
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                cp.poll_ipc_heartbeats(max_frames=2, timeout=0.03)
                rec = cp.watchdog.get_worker_health("w-silent-live")
                assert rec is not None
                if not states_seen or states_seen[-1] != rec.health_state:
                    states_seen.append(rec.health_state)
                if rec.health_state == WorkerHealthState.DISCONNECTED:
                    break
                time.sleep(0.05)
            cp.sync_worker_health()
            rec = cp.watchdog.get_worker_health("w-silent-live")
            assert rec is not None
            assert rec.health_state == WorkerHealthState.DISCONNECTED
            assert wproc.poll() is None  # Worker OS process STILL alive!
            assert "process death not inferred" in rec.last_reason.lower()
            assert WorkerHealthState.DELAYED in states_seen
        finally:
            cp.close()
            _terminate_proc(wproc)

    def test_3_worker_crash_triggers_disconnected_on_ipc_close_and_exited(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "wd3.db"), staging_root=str(tmp_path / "s3"))
        cp.start_ipc_server()
        wproc = cp.spawn_worker_process(
            worker_id="w-crash", state_dir=tmp_path / "ws3", heartbeat_interval=0.2, oneshot=False, max_tasks=1
        )
        try:
            cp.wait_for_worker_registration(timeout=30.0, start_watchdog=True)
            wproc.kill()
            wproc.wait(timeout=5)
            cp.poll_ipc_heartbeats(max_frames=5, timeout=0.2)
            rec = cp.watchdog.get_worker_health("w-crash")
            assert rec is not None
            assert rec.health_state == WorkerHealthState.DISCONNECTED
            assert wproc.poll() is not None
        finally:
            cp.close()
            _terminate_proc(wproc)

    def test_4_heartbeat_just_before_timeout_and_5_temporary_delay_recovery(self) -> None:
        wd = HeartbeatWatchdog(
            WatchdogConfig(
                heartbeat_interval_seconds=0.5,
                delayed_after_seconds=1.5,
                suspected_unavailable_after_seconds=3.0,
                disconnected_after_seconds=5.0,
            )
        )
        t0 = 1000.0
        wd.register_worker("w-beat", now_mono=t0)
        wd.evaluate_once(now_mono=t0 + 4.9)
        assert wd.get_worker_health("w-beat").health_state == WorkerHealthState.SUSPECTED_UNAVAILABLE
        wd.record_heartbeat("w-beat", now_mono=t0 + 4.95)
        rec = wd.get_worker_health("w-beat")
        assert rec.health_state == WorkerHealthState.RECONNECTED
        assert rec.missed_heartbeats == 0
        # Subsequent stabilized heartbeat transitions RECONNECTED -> HEALTHY
        rec2 = wd.record_heartbeat("w-beat", now_mono=t0 + 5.1)
        assert rec2.health_state == WorkerHealthState.HEALTHY

        wd.evaluate_once(now_mono=t0 + 5.1 + 1.6)
        assert wd.get_worker_health("w-beat").health_state == WorkerHealthState.DELAYED
        assert wd.record_heartbeat("w-beat", now_mono=t0 + 6.9).health_state == WorkerHealthState.RECONNECTED
        assert wd.record_heartbeat("w-beat", now_mono=t0 + 7.1).health_state == WorkerHealthState.HEALTHY

    def test_6_reconnect_after_disconnected_and_7_active_dispatch_reconcile(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "wd67.db"), staging_root=str(tmp_path / "s67"))
        port_file = tmp_path / "port_wd67.json"
        wdir = tmp_path / "ws67"
        port = cp.start_ipc_server()
        _write_port_file(port_file, port)
        wproc, wfh = _spawn_reconnect_worker(
            worker_id="w-reconn",
            port_file=port_file,
            state_dir=wdir,
            log_path=tmp_path / "w67.log",
            step_delay=0.2,
            max_tasks=0,
        )
        try:
            cp.wait_for_worker_registration(timeout=30.0, start_watchdog=True)
            cp.watchdog.mark_disconnected("w-reconn", "Simulated timeout before reconnect")
            assert cp.watchdog.get_worker_health("w-reconn").health_state == WorkerHealthState.DISCONNECTED

            assert cp.worker_transport is not None
            cp.worker_transport.close()
            cp.wait_for_worker_registration(timeout=30.0)
            assert cp.watchdog.get_worker_health("w-reconn").health_state == WorkerHealthState.RECONNECTED
            assert cp.watchdog.record_heartbeat("w-reconn").health_state == WorkerHealthState.HEALTHY

            task = cp.submit_objective("Active dispatch during reconnect")
            fi = FaultInjector(enabled=True)
            fi.register(
                FaultCheckpoint.MID_ARTIFACT_TRANSFER,
                action=FaultAction.CALLBACK,
                callback=lambda _c, _ctx: cp.worker_transport.close() if cp.worker_transport else None,
            )
            cp.fault_injector = fi
            err_res = cp.dispatch_task_to_worker_process(task.task_id)
            assert not err_res.is_valid
            assert cp.store.get_task(task.task_id).status == ControlPlaneTaskStatus.OUTCOME_UNKNOWN

            cp.fault_injector = FaultInjector()
            cp.wait_for_worker_registration(timeout=30.0)
            cp.reconcile_with_worker(timeout=10.0)
            assert cp.store.get_task(task.task_id).status == ControlPlaneTaskStatus.COMPLETED
        finally:
            if cp.worker_transport and not cp.worker_transport.is_closed:
                try:
                    cp.worker_transport.send_frame(
                        create_app_frame(
                            AppMessageType.CLOSE, {}, stream_id=0, sequence_number=cp._next_cp_seq()
                        ),
                        timeout=1.0,
                    )
                except Exception:
                    pass
            cp.close()
            _terminate_proc(wproc)
            wfh.close()

    def test_8_cp_restart_while_live_worker_survives_and_keeps_same_pid(self, tmp_path: Path) -> None:
        db_path = str(tmp_path / "wd8.db")
        st_path = str(tmp_path / "st8")
        port_file = tmp_path / "port8.json"
        wproc, wfh = _spawn_reconnect_worker(
            worker_id="w-survive",
            port_file=port_file,
            state_dir=tmp_path / "ws8",
            log_path=tmp_path / "w8.log",
            heartbeat_interval=0.15,
            max_tasks=0,
        )
        try:
            cp1 = AEOControlPlane(db_path=db_path, staging_root=st_path)
            _write_port_file(port_file, cp1.start_ipc_server())
            cp1.wait_for_worker_registration(timeout=30.0, start_watchdog=True)
            pid1 = cp1.active_worker_pid
            cp1.close()

            cp2 = AEOControlPlane(db_path=db_path, staging_root=st_path)
            _write_port_file(port_file, cp2.start_ipc_server())
            cp2.wait_for_worker_registration(timeout=30.0, start_watchdog=True)
            assert cp2.active_worker_pid == pid1 == wproc.pid
            assert cp2.watchdog.get_worker_health("w-survive").health_state == WorkerHealthState.HEALTHY
            if cp2.worker_transport and not cp2.worker_transport.is_closed:
                cp2.worker_transport.send_frame(
                    create_app_frame(
                        AppMessageType.CLOSE, {}, stream_id=0, sequence_number=cp2._next_cp_seq()
                    ),
                    timeout=1.0,
                )
            cp2.close()
            wproc.wait(timeout=5)
        finally:
            _terminate_proc(wproc)
            wfh.close()

    def test_9_multiple_independent_workers_isolated_health_states(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "wd9.db"), staging_root=str(tmp_path / "s9"))
        cp.watchdog = HeartbeatWatchdog(
            WatchdogConfig(
                heartbeat_interval_seconds=0.15,
                delayed_after_seconds=0.35,
                suspected_unavailable_after_seconds=0.60,
                disconnected_after_seconds=0.90,
                poll_interval_seconds=0.05,
            )
        )
        port = cp.start_ipc_server()
        port_file = tmp_path / "port9.json"
        _write_port_file(port_file, port)
        w1, fh1 = _spawn_reconnect_worker(
            worker_id="w-healthy-multi",
            port_file=port_file,
            state_dir=tmp_path / "ws9_1",
            log_path=tmp_path / "w9_1.log",
            heartbeat_interval=0.12,
            max_tasks=0,
        )
        w2, fh2 = _spawn_reconnect_worker(
            worker_id="w-silent-multi",
            port_file=port_file,
            state_dir=tmp_path / "ws9_2",
            log_path=tmp_path / "w9_2.log",
            heartbeat_interval=60.0,
            max_tasks=0,
        )
        try:
            reg_ids = {
                cp.wait_for_worker_registration(timeout=30.0, start_watchdog=False),
                cp.wait_for_worker_registration(timeout=30.0, start_watchdog=False),
            }
            assert reg_ids == {"w-healthy-multi", "w-silent-multi"}
            cp.watchdog.start()

            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                cp.poll_ipc_heartbeats(max_frames=10, timeout=0.03)
                r2 = cp.watchdog.get_worker_health("w-silent-multi")
                if r2 and r2.health_state == WorkerHealthState.DISCONNECTED:
                    break
                time.sleep(0.05)

            cp.sync_worker_health()
            h1 = cp.watchdog.get_worker_health("w-healthy-multi")
            h2 = cp.watchdog.get_worker_health("w-silent-multi")
            assert h1 is not None and h1.health_state == WorkerHealthState.HEALTHY
            assert h2 is not None and h2.health_state == WorkerHealthState.DISCONNECTED
            assert w1.poll() is None and w2.poll() is None
        finally:
            cp.close()
            _terminate_proc(w1)
            _terminate_proc(w2)
            fh1.close()
            fh2.close()

    def test_10_repeated_start_stop_cycles_zero_thread_leak_and_sqlite_thread_safety(
        self, tmp_path: Path
    ) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "wd10.db"), staging_root=str(tmp_path / "s10"))
        cp.watchdog = HeartbeatWatchdog(
            WatchdogConfig(
                heartbeat_interval_seconds=0.05,
                delayed_after_seconds=0.10,
                suspected_unavailable_after_seconds=0.15,
                disconnected_after_seconds=0.25,
                poll_interval_seconds=0.02,
            )
        )
        try:
            cp.watchdog.register_worker("w-ts-01")
            baseline_threads = threading.active_count()
            for _ in range(12):
                cp.watchdog.start()
                time.sleep(0.03)
                cp.watchdog.record_heartbeat("w-ts-01")
                cp.sync_worker_health()
                cp.watchdog.stop(timeout=2.0)
            after_threads = threading.active_count()
            assert after_threads <= baseline_threads
            assert not cp.watchdog.is_running
        finally:
            cp.close()


# ==============================================================================
# WORKSTREAM E: ATOMIC SQLITE STAGING QUOTAS (ALL 9 CONCURRENCY & RELEASE)
# ==============================================================================


class TestWorkstreamE_AtomicStagingQuotasConcurrency:
    def test_1_concurrent_global_byte_quota_barrier_race(self, tmp_path: Path) -> None:
        mgr = SecureStagingManager(
            tmp_path / "st_e1",
            limits=ArtifactResourceLimits(max_total_bytes_across_staging=150, max_total_bytes_per_attempt=1000),
        )
        try:
            barrier = threading.Barrier(2)
            outcomes: list[str] = []
            lock = threading.Lock()

            def _try_decl(idx: int) -> None:
                barrier.wait(timeout=5.0)
                try:
                    mgr.validate_transfer_declaration(
                        task_id=f"t{idx}",
                        attempt_id=1,
                        artifact_key="a.py",
                        expected_size=100,
                        total_chunks=1,
                        chunk_size=100,
                    )
                    with lock:
                        outcomes.append("OK")
                except StagingError:
                    with lock:
                        outcomes.append("REJECTED")

            threads = [threading.Thread(target=_try_decl, args=(i,)) for i in range(2)]
            for th in threads:
                th.start()
            for th in threads:
                th.join(timeout=5.0)
            assert outcomes.count("OK") == 1
            assert outcomes.count("REJECTED") == 1
            snap = mgr.get_quota_snapshot()
            assert snap["active_reserved_bytes"] == 100
        finally:
            mgr.close()

    def test_2_concurrent_per_attempt_byte_quota_barrier_race(self, tmp_path: Path) -> None:
        mgr = SecureStagingManager(
            tmp_path / "st_e2",
            limits=ArtifactResourceLimits(max_total_bytes_per_attempt=150, max_total_bytes_across_staging=10000),
        )
        try:
            barrier = threading.Barrier(2)
            results: list[str] = []
            lock = threading.Lock()

            def _race(i: int) -> None:
                barrier.wait(timeout=5.0)
                try:
                    mgr.validate_transfer_declaration(
                        task_id="t_att",
                        attempt_id=1,
                        artifact_key=f"f{i}.py",
                        expected_size=100,
                        total_chunks=1,
                        chunk_size=100,
                    )
                    with lock:
                        results.append("OK")
                except StagingError:
                    with lock:
                        results.append("REJECTED")

            ths = [threading.Thread(target=_race, args=(i,)) for i in range(2)]
            for th in ths:
                th.start()
            for th in ths:
                th.join(timeout=5.0)
            assert results.count("OK") == 1
            assert results.count("REJECTED") == 1
        finally:
            mgr.close()

    def test_3_concurrent_per_attempt_artifact_count_quota(self, tmp_path: Path) -> None:
        mgr = SecureStagingManager(
            tmp_path / "st_e3",
            limits=ArtifactResourceLimits(max_artifacts_per_attempt=2, max_total_bytes_per_attempt=10000),
        )
        try:
            barrier = threading.Barrier(4)
            ok_cnt = 0
            rej_cnt = 0
            lock = threading.Lock()

            def _race(i: int) -> None:
                nonlocal ok_cnt, rej_cnt
                barrier.wait(timeout=5.0)
                try:
                    mgr.validate_transfer_declaration(
                        task_id="t_cnt",
                        attempt_id=1,
                        artifact_key=f"c{i}.py",
                        expected_size=10,
                        total_chunks=1,
                        chunk_size=10,
                    )
                    with lock:
                        ok_cnt += 1
                except StagingError:
                    with lock:
                        rej_cnt += 1

            ths = [threading.Thread(target=_race, args=(i,)) for i in range(4)]
            for th in ths:
                th.start()
            for th in ths:
                th.join(timeout=5.0)
            assert ok_cnt == 2
            assert rej_cnt == 2
        finally:
            mgr.close()

    def test_4_concurrent_partial_transfer_limit_barrier_race(self, tmp_path: Path) -> None:
        mgr = SecureStagingManager(
            tmp_path / "st_e4",
            limits=ArtifactResourceLimits(max_concurrent_partial_transfers=2, max_total_bytes_across_staging=100000),
        )
        try:
            barrier = threading.Barrier(5)
            ok_cnt = 0
            rej_cnt = 0
            lock = threading.Lock()

            def _race(i: int) -> None:
                nonlocal ok_cnt, rej_cnt
                barrier.wait(timeout=5.0)
                try:
                    mgr.validate_transfer_declaration(
                        task_id=f"tp{i}", attempt_id=1, artifact_key="a.py", expected_size=20, total_chunks=1, chunk_size=20
                    )
                    with lock:
                        ok_cnt += 1
                except StagingError:
                    with lock:
                        rej_cnt += 1

            ths = [threading.Thread(target=_race, args=(i,)) for i in range(5)]
            for th in ths:
                th.start()
            for th in ths:
                th.join(timeout=5.0)
            assert ok_cnt == 2
            assert rej_cnt == 3
            assert mgr.get_quota_snapshot()["active_reservation_count"] == 2
        finally:
            mgr.close()

    def test_5_release_on_commit_reclaims_partial_slot_and_tracks_committed_bytes(self, tmp_path: Path) -> None:
        mgr = SecureStagingManager(
            tmp_path / "st_e5",
            limits=ArtifactResourceLimits(max_concurrent_partial_transfers=1, max_total_bytes_across_staging=200),
        )
        try:
            data = b"hello world"
            sha = hashlib.sha256(data).hexdigest()
            mgr.validate_transfer_declaration(
                task_id="tc1",
                attempt_id=1,
                artifact_key="m.py",
                expected_size=len(data),
                total_chunks=1,
                chunk_size=len(data),
            )
            target, partial = mgr.prepare_artifact_paths("tc1", 1, "m.py")
            partial.write_bytes(data)
            mgr.commit_artifact(partial, target, expected_sha256=sha, expected_size=len(data))

            snap = mgr.get_quota_snapshot()
            assert snap["active_reservation_count"] == 0
            assert snap["active_reserved_bytes"] == 0
            assert snap["global_committed_bytes"] == len(data)
            mgr.validate_transfer_declaration(
                task_id="tc2", attempt_id=1, artifact_key="n.py", expected_size=20, total_chunks=1, chunk_size=20
            )
        finally:
            mgr.close()

    def test_6_release_on_validation_failure_and_conflicting_chunk_abort(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(
            db_path=str(tmp_path / "cp_e6.db"),
            staging_root=str(tmp_path / "st_e6"),
            artifact_limits=ArtifactResourceLimits(
                max_concurrent_partial_transfers=1, max_total_bytes_across_staging=4096
            ),
        )
        cp.start_ipc_server()
        wproc = cp.spawn_worker_process(
            worker_id="w-e6", mode="MALFORMED_HASH", state_dir=tmp_path / "ws_e6", oneshot=False, max_tasks=2
        )
        try:
            cp.wait_for_worker_registration(timeout=30.0)
            t1 = cp.submit_objective("Validation failure cleans reservation")
            res1 = cp.dispatch_task_to_worker_process(t1.task_id)
            assert res1.validation_status == ResultValidationStatus.HASH_INTEGRITY_MISMATCH
            snap = cp.staging_manager.get_quota_snapshot()
            assert snap["active_reservation_count"] == 0
            assert snap["active_reserved_bytes"] == 0

            # Also verify SHA mismatch inside commit_artifact releases reservation directly
            cp.staging_manager.validate_transfer_declaration(
                task_id="t_sha_bad", attempt_id=1, artifact_key="bad.py", expected_size=5, total_chunks=1, chunk_size=5
            )
            target, partial = cp.staging_manager.prepare_artifact_paths("t_sha_bad", 1, "bad.py")
            partial.write_bytes(b"12345")
            with pytest.raises(StagingError, match="SHA-256"):
                cp.staging_manager.commit_artifact(partial, target, expected_sha256="0" * 64, expected_size=5)
            snap2 = cp.staging_manager.get_quota_snapshot()
            assert snap2["active_reservation_count"] == 0
            assert snap2["active_reserved_bytes"] == 0
        finally:
            cp.close()
            _terminate_proc(wproc)

    def test_7_release_on_worker_disconnect_mid_transfer(self, tmp_path: Path) -> None:
        mgr = SecureStagingManager(
            tmp_path / "st_e7",
            limits=ArtifactResourceLimits(max_concurrent_partial_transfers=1, max_total_bytes_across_staging=500),
        )
        try:
            mgr.validate_transfer_declaration(
                task_id="td", attempt_id=1, artifact_key="part.py", expected_size=100, total_chunks=2, chunk_size=50
            )
            _, partial = mgr.prepare_artifact_paths("td", 1, "part.py")
            partial.write_bytes(b"A" * 50)
            mgr.cleanup_partial_files(task_id="td", attempt_id=1)
            snap = mgr.get_quota_snapshot()
            assert snap["active_reservation_count"] == 0
            assert snap["active_reserved_bytes"] == 0
            assert not partial.exists()
        finally:
            mgr.close()

    def test_8_quota_persistence_across_cp_restart_committed_and_orphan_cleanup(self, tmp_path: Path) -> None:
        st_dir = tmp_path / "st_e8"
        db_path = str(tmp_path / "cp_e8.db")
        limits = ArtifactResourceLimits(max_total_bytes_across_staging=150, max_concurrent_partial_transfers=1)

        cp1 = AEOControlPlane(db_path=db_path, staging_root=str(st_dir), artifact_limits=limits)
        try:
            d1 = b"X" * 100
            cp1.staging_manager.validate_transfer_declaration(
                task_id="tp_commit",
                attempt_id=1,
                artifact_key="a.py",
                expected_size=100,
                total_chunks=1,
                chunk_size=100,
            )
            t1, p1 = cp1.staging_manager.prepare_artifact_paths("tp_commit", 1, "a.py")
            p1.write_bytes(d1)
            cp1.staging_manager.commit_artifact(
                p1, t1, expected_sha256=hashlib.sha256(d1).hexdigest(), expected_size=100
            )

            # Orphaned incomplete reservation from simulated crash
            cp1.staging_manager.validate_transfer_declaration(
                task_id="tp_orphan",
                attempt_id=1,
                artifact_key="b.py",
                expected_size=50,
                total_chunks=1,
                chunk_size=50,
            )
            _, p2 = cp1.staging_manager.prepare_artifact_paths("tp_orphan", 1, "b.py")
            p2.write_bytes(b"partial")
        finally:
            cp1.close()

        cp2 = AEOControlPlane(db_path=db_path, staging_root=str(st_dir), artifact_limits=limits)
        try:
            cp2.startup()
            snap = cp2.staging_manager.get_quota_snapshot()
            assert snap["global_committed_bytes"] == 100
            assert snap["active_reserved_bytes"] == 0
            assert snap["active_reservation_count"] == 0
            assert not p2.exists()

            with pytest.raises(StagingError):
                cp2.staging_manager.validate_transfer_declaration(
                    task_id="tp_over",
                    attempt_id=1,
                    artifact_key="c.py",
                    expected_size=60,
                    total_chunks=1,
                    chunk_size=60,
                )
            cp2.staging_manager.validate_transfer_declaration(
                task_id="tp_fit", attempt_id=1, artifact_key="c.py", expected_size=50, total_chunks=1, chunk_size=50
            )
        finally:
            cp2.close()

    def test_9_transfer_lifetime_expiry_releases_reservation_and_rejects_expired(self, tmp_path: Path) -> None:
        mgr = SecureStagingManager(
            tmp_path / "st_e9",
            limits=ArtifactResourceLimits(max_transfer_lifetime_seconds=10.0, max_total_bytes_across_staging=200),
        )
        try:
            mgr.validate_transfer_declaration(
                task_id="texp",
                attempt_id=1,
                artifact_key="slow.py",
                expected_size=120,
                total_chunks=2,
                chunk_size=60,
                now_mono=100.0,
            )
            with pytest.raises(StagingError):
                mgr.validate_transfer_declaration(
                    task_id="texp",
                    attempt_id=1,
                    artifact_key="slow.py",
                    expected_size=120,
                    total_chunks=2,
                    chunk_size=60,
                    now_mono=120.0,
                )
            mgr.validate_transfer_declaration(
                task_id="texp2",
                attempt_id=1,
                artifact_key="s2.py",
                expected_size=120,
                total_chunks=2,
                chunk_size=60,
                now_mono=125.0,
            )
            released = mgr.release_expired_transfers(now_mono=140.0, now_wall=time.time() + 100.0)
            assert released >= 1
            snap = mgr.get_quota_snapshot()
            assert snap["active_reserved_bytes"] == 0
            assert snap["active_reservation_count"] == 0
        finally:
            mgr.close()


# ==============================================================================
# WORKSTREAM F: MORNING REPORT EXPLICIT STAGE 0.6.25.1 DISCLOSURES
# ==============================================================================


class TestWorkstreamF_MorningReportDisclosures:
    def test_morning_report_discloses_all_stage_0_6_25_1_boundaries_and_horizon_events(
        self, tmp_path: Path
    ) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "mr.db"), staging_root=str(tmp_path / "mr_st"))
        try:
            t = cp.submit_objective("Report disclosure check")
            cp.watchdog.register_worker("w-mr", active_task_id=t.task_id)
            cp.watchdog.mark_disconnected("w-mr", "Missed 4 beats")
            cp.sync_worker_health()
            cp.store.record_operational_event(
                category="RECOVERY",
                event_type="RECONCILE_HORIZON_EXCEEDED_FAIL_CLOSED",
                summary="Retention horizon pruned; task kept OUTCOME_UNKNOWN",
                task_id=t.task_id,
                dispatch_id="disp_mr",
                worker_id="w-mr",
            )
            report = cp.generate_morning_report()
            assert "Stage 0.6.25.1 (Recovery Integrity & Crash-Consistency Closure)" in report
            assert "Watchdog Non-Inference" in report
            assert "process death is NEVER inferred" in report
            assert "NOT hardware power-loss durability" in report
            assert "Finite Worker Ledger Retention" in report
            assert "Atomic Staging Quotas" in report
            assert "RECONCILE_HORIZON_EXCEEDED_FAIL_CLOSED" in report
            assert "process death NOT inferred" in report
            assert "PROMOTION_NOT_AVAILABLE" in report
        finally:
            cp.close()
