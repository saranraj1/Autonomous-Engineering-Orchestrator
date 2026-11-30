"""Comprehensive Reliability & Recovery Test Suite — AEO Stage 0.6.25.

Tests Workstreams A through H plus the 17-checkpoint fault-injection matrix
and real OS subprocess crash/kill boundaries under Scope A local execution:
  - Workstream A: Recoverable, idempotent dispatch delivery & worker ledger + WORKER_STATE_QUERY
  - Workstream B: Truthful cancellation state machine, races, and crash recovery
  - Workstream C: Operational heartbeat watchdog & per-worker health state machine
  - Workstream D: 17-checkpoint deterministic fault-injection & real subprocess crash tests
  - Workstream E: SQLite result idempotency, conflict detection & stale result rejection
  - Workstream F: 8 artifact resource limits & partial transfer persistence/cleanup
  - Workstream G: 6-stage evidence taxonomy & accurate wire/verification reporting
  - Workstream H: Structured operational event history & morning report integration
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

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
    compute_result_digest,
    create_app_frame,
    parse_app_frame,
)
from src.bridge.transport import BridgeTransportServer, TransportClosedError
from src.orchestration.control_plane import AEOControlPlane
from src.orchestration.secure_staging import (
    ArtifactResourceLimits,
    ResourceQuotaExceededError,
    SecureStagingManager,
)
from src.orchestration.watchdog import (
    HeartbeatWatchdog,
    WatchdogConfig,
    WorkerHealthState,
)
from src.runtime.worker_interface import WorkerResultReport, WorkerStatus
from src.runtime.worker_process import WorkerExecutionLedger
from src.tasks.lifecycle import (
    AttemptStatus,
    ControlPlaneTaskStatus,
    TaskLifecycleStore,
)
from src.verification.result_collector import (
    ResultCollector,
    ResultValidationStatus,
    VerificationStage,
)


def _close_store_and_cp(cp: AEOControlPlane) -> None:
    cp.close()


# ==============================================================================
# WORKSTREAM A: RECOVERABLE, IDEMPOTENT DISPATCH & WORKER DEDUP LEDGER
# ==============================================================================


class TestWorkstreamA_DispatchDeliveryAndWorkerLedger:
    def test_dispatch_payload_digest_determinism_and_tamper_detection(self) -> None:
        d1 = compute_dispatch_digest("t1", 1, "disp_a", "fix auth bug", {"env": "test"}, 120.0)
        d2 = compute_dispatch_digest("t1", 1, "disp_a", "fix auth bug", {"env": "test"}, 120.0)
        d_tampered = compute_dispatch_digest("t1", 1, "disp_a", "rm -rf /", {"env": "test"}, 120.0)
        assert d1 == d2
        assert len(d1) == 64
        assert d1 != d_tampered

    def test_worker_ledger_dedup_conflict_stale_and_bounded_eviction(self, tmp_path: Path) -> None:
        """
        Stage 0.6.25.1 Update: Replaces destructive FIFO eviction assertion (`get_entry('d1') is None`)
        with durable compaction + tombstone preservation invariants:
          1. Unreconciled terminal entries are protected from eviction.
          2. Reconciled oldest terminal entries compact into tombstones rather than vanishing.
          3. Active buffer stays bounded (`max_entries=3`) while tombstone preserves identity
             and blocks duplicate/conflicting/stale dispatch re-execution.
        """
        ledger_path = tmp_path / "worker_ledger.db"
        ledger = WorkerExecutionLedger(db_path=ledger_path, max_entries=3, max_tombstones=16)
        try:
            dig1 = compute_dispatch_digest("t1", 1, "d1", "obj 1")
            ledger.record_accepted("d1", dig1, "t1", 1)
            ledger.update_status("d1", "COMPLETED", result_id="res_d1", result_digest="abc", result_payload={"ok": True})

            # Same (t1, 1) under DIFFERENT dispatch_id must conflict
            conflict = ledger.has_conflicting_attempt("t1", 1, "d_other")
            assert conflict is not None and "d1" in conflict

            # Attempt 2 allowed; stale attempt 1 under new dispatch blocked once attempt 2 exists
            dig2 = compute_dispatch_digest("t1", 2, "d2", "obj 1")
            ledger.record_accepted("d2", dig2, "t1", 2)
            ledger.update_status("d2", "COMPLETED", result_id="res_d2", result_digest="def")
            stale = ledger.has_conflicting_attempt("t1", 1, "d3_stale")
            assert stale is not None

            # Unreconciled terminal entries must NOT be dropped before reconciliation
            ledger.record_accepted("d3", compute_dispatch_digest("t2", 1, "d3", "x"), "t2", 1)
            ledger.update_status("d3", "FAILED")
            ledger.record_accepted("d4", compute_dispatch_digest("t3", 1, "d4", "y"), "t3", 1)
            assert ledger.count_active_entries() == 4
            assert ledger.get_active_entry("d1") is not None

            # Once reconciled, oldest reconciled terminal entry compacts into tombstone
            ledger.mark_reconciled(["d1", "d2", "d3"])
            assert ledger.count_entries() == 3
            assert ledger.count_active_entries() == 3
            assert ledger.get_active_entry("d1") is None
            d1_tomb = ledger.get_entry("d1")
            assert d1_tomb is not None
            assert d1_tomb["compacted"] is True
            assert d1_tomb["result_payload"] is None
            assert d1_tomb["result_id"] == "res_d1"
            assert d1_tomb["result_digest"] == "abc"
            assert ledger.check_dispatch_eligibility("t1", 1, "d1", dig1)[0] == "ALREADY_EXECUTED_COMPACTED"
            assert ledger.get_entry("d4") is not None
        finally:
            ledger.close()

    def test_worker_idempotent_duplicate_dispatch_and_conflict_rejection_over_ipc(
        self, tmp_path: Path
    ) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "cp.db"), staging_root=str(tmp_path / "staging"))
        port = cp.start_ipc_server()
        proc = cp.spawn_worker_process(worker_id="w-dedup", mode="SUCCESS", oneshot=False, max_tasks=4)
        try:
            cp.wait_for_worker_registration(timeout=15.0)
            task = cp.submit_objective("Implement idempotent fix")

            # 1st live dispatch executes normally
            res1 = cp.dispatch_task_to_worker_process(task.task_id)
            assert res1.is_valid
            att = cp.store.get_latest_attempt(task.task_id)
            assert att is not None

            # 2nd IPC TASK_SUBMIT with EXACT SAME dispatch_id + digest must replay idempotently without re-execution
            dup_payload = DispatchPayload(
                dispatch_id=att.dispatch_id,
                task_id=task.task_id,
                attempt_id=att.attempt_number,
                objective=task.objective,
                parameters=task.metadata,
                timeout_seconds=300.0,
                dispatch_digest=att.dispatch_digest,
                created_at=att.created_at,
            )
            assert cp.worker_transport is not None
            cp.worker_transport.send_frame(
                create_app_frame(AppMessageType.TASK_SUBMIT, dup_payload.to_dict(), stream_id=att.stream_id, sequence_number=50),
                timeout=5.0,
            )
            # Worker replies TASK_ACCEPTED(duplicate_replay=True), chunks, and TASK_RESULT with SAME result_id
            seen_dup_acc = False
            replay_result = None
            while replay_result is None:
                fr = cp.worker_transport.receive_frame(timeout=10.0)
                mtype, mpay = parse_app_frame(fr)
                if mtype == AppMessageType.TASK_ACCEPTED:
                    seen_dup_acc = bool(mpay.get("duplicate_replay"))
                elif mtype == AppMessageType.TASK_RESULT:
                    replay_result = mpay
            assert seen_dup_acc is True
            assert replay_result["result_id"] == res1.result_id

            # Verify worker ledger STILL has execution_count == 1
            qresp = cp.query_worker_state(dispatch_ids=[att.dispatch_id], timeout=5.0)
            assert qresp.entries[att.dispatch_id]["execution_count"] == 1

            # 3rd IPC TASK_SUBMIT reusing SAME dispatch_id with TAMPERED objective -> DISPATCH_REJECTED
            bad_payload = {
                "dispatch_id": att.dispatch_id,
                "task_id": task.task_id,
                "attempt_id": att.attempt_number,
                "objective": "TAMPERED OBJECTIVE",
                "parameters": {},
                "timeout_seconds": 300.0,
                "dispatch_digest": att.dispatch_digest,  # old digest doesn't match tampered payload
            }
            cp.worker_transport.send_frame(
                create_app_frame(AppMessageType.TASK_SUBMIT, bad_payload, stream_id=9, sequence_number=51),
                timeout=5.0,
            )
            fr_rej = cp.worker_transport.receive_frame(timeout=5.0)
            rtype, rpay = parse_app_frame(fr_rej)
            assert rtype == AppMessageType.DISPATCH_REJECTED
            assert rpay["error_code"] == "DIGEST_MISMATCH"
        finally:
            _close_store_and_cp(cp)
            proc.wait(timeout=5.0)

    def test_crash_after_socket_send_reconciles_via_worker_state_query_without_reexecution(
        self, tmp_path: Path
    ) -> None:
        db_file = str(tmp_path / "cp_recover.db")
        staging = str(tmp_path / "staging")

        inj = FaultInjector(enabled=True)
        inj.register(FaultCheckpoint.AFTER_SOCKET_SEND, FaultAction.RAISE, message="Simulated CP crash post-send")

        cp1 = AEOControlPlane(db_path=db_file, staging_root=staging, fault_injector=inj)
        cp1.start_ipc_server()
        proc1 = cp1.spawn_worker_process(worker_id="w-recon", mode="SUCCESS", oneshot=True, max_tasks=1)
        task_id = ""
        disp_id = ""
        try:
            cp1.wait_for_worker_registration(timeout=15.0)
            task = cp1.submit_objective("Fix concurrency deadlock")
            task_id = task.task_id
            with pytest.raises(InjectedFaultError) as exc_info:
                cp1.dispatch_task_to_worker_process(task_id)
            assert exc_info.value.checkpoint == FaultCheckpoint.AFTER_SOCKET_SEND

            # Wait briefly so worker finishes processing what landed on its socket and persists to worker_ledger
            proc1.wait(timeout=15.0)
            att_before = cp1.store.get_latest_attempt(task_id)
            assert att_before is not None
            disp_id = att_before.dispatch_id
            assert att_before.status == AttemptStatus.TRANSMISSION_ATTEMPTED
        finally:
            _close_store_and_cp(cp1)

        # Restart Control Plane #2 from durable SQLite
        cp2 = AEOControlPlane(db_path=db_file, staging_root=staging)
        try:
            rec_records = cp2.startup()
            assert len(rec_records) == 1
            assert rec_records[0].new_status == ControlPlaneTaskStatus.OUTCOME_UNKNOWN
            assert rec_records[0].dispatch_id == disp_id
            # Crucial invariant: TRANSMISSION_ATTEMPTED is NEVER blindly re-queued as pre-tx abort!
            task_after_boot = cp2.store.get_task(task_id)
            assert task_after_boot is not None
            assert task_after_boot.status == ControlPlaneTaskStatus.OUTCOME_UNKNOWN
            assert task_after_boot.attempt_count == 1

            # Spawn worker #2 using persistent state_dir and reconcile via WORKER_STATE_QUERY
            cp2.start_ipc_server()
            proc2 = cp2.spawn_worker_process(worker_id="w-recon", mode="SUCCESS", oneshot=False, max_tasks=2)
            cp2.wait_for_worker_registration(timeout=15.0)
            reconciled = cp2.reconcile_with_worker(timeout=10.0)
            assert len(reconciled) == 1
            assert reconciled[0].task_id == task_id
            assert reconciled[0].status == ControlPlaneTaskStatus.COMPLETED
            assert reconciled[0].attempt_count == 1  # Zero duplicate attempts!
        finally:
            _close_store_and_cp(cp2)
            if "proc2" in locals():
                proc2.wait(timeout=5.0)


# ==============================================================================
# WORKSTREAM B: CANCELLATION SEMANTICS & RACE HANDLING
# ==============================================================================


class TestWorkstreamB_CancellationSemantics:
    def test_cancel_with_closed_transport_never_claims_cancelled(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "cp.db"), staging_root=str(tmp_path / "staging"))
        try:
            task = cp.submit_objective("Long synthesis task")
            task = cp.store.transition_task(task.task_id, ControlPlaneTaskStatus.DISPATCHED)
            cp.store.record_dispatch_attempt(task.task_id, 1, "w-dead", "disp_dead", 1)
            cp.store.record_attempt_acknowledged("disp_dead")
            cp.store.transition_task(task.task_id, ControlPlaneTaskStatus.RUNNING)

            # Transport closed / absent -> MUST become CANCEL_OUTCOME_UNKNOWN, NEVER CANCELLED!
            res_task = cp.cancel_task(task.task_id, reason="User aborted during outage")
            assert res_task.status == ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN
            att = cp.store.get_latest_attempt(task.task_id)
            assert att is not None
            assert att.status == AttemptStatus.CANCEL_OUTCOME_UNKNOWN
        finally:
            _close_store_and_cp(cp)

    def test_cancel_timeout_without_worker_confirm_becomes_cancel_outcome_unknown(
        self, tmp_path: Path
    ) -> None:
        # Silent fake peer receives TASK_CANCEL but sends nothing back
        srv = BridgeTransportServer(host="127.0.0.1", port=0)
        cp = AEOControlPlane(db_path=str(tmp_path / "cp.db"), staging_root=str(tmp_path / "staging"))
        from src.bridge.transport import BridgeTransportClient

        peer = BridgeTransportClient.connect(port=srv.port, host="127.0.0.1", timeout=5.0)
        try:
            cp.worker_transport = srv.accept(timeout=5.0)
            cp.active_worker_id = "w-silent"
            task = cp.submit_objective("Silent hang")
            task = cp.store.transition_task(task.task_id, ControlPlaneTaskStatus.DISPATCHED)
            cp.store.record_dispatch_attempt(task.task_id, 1, "w-silent", "disp_silent", 1)
            cp.store.transition_task(task.task_id, ControlPlaneTaskStatus.RUNNING)

            out = cp.cancel_task(task.task_id, reason="Timeout test", confirm_timeout=0.3)
            assert out.status == ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN
            reqs = cp.store.get_cancellation_requests(task.task_id)
            assert len(reqs) == 1
            assert reqs[0].status == AttemptStatus.CANCEL_OUTCOME_UNKNOWN.value
            assert reqs[0].delivered_at is not None
        finally:
            peer.close()
            _close_store_and_cp(cp)
            srv.close()

    def test_live_worker_cancel_ack_and_confirmed_cancellation(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "cp.db"), staging_root=str(tmp_path / "staging"))
        cp.start_ipc_server()
        # Slow step_delay (0.4s per stage) keeps worker mid-execution long enough for cancel
        proc = cp.spawn_worker_process(
            worker_id="w-cancel", mode="SUCCESS", oneshot=True, max_tasks=1, step_delay=0.4
        )
        try:
            cp.wait_for_worker_registration(timeout=15.0)
            task = cp.submit_objective("Cancellable multi-step run")
            task = cp.store.transition_task(task.task_id, ControlPlaneTaskStatus.DISPATCHED)
            disp_id = "disp_live_cancel"
            dig = compute_dispatch_digest(task.task_id, 1, disp_id, task.objective, task.metadata, 300.0)
            cp.store.record_dispatch_intent(task.task_id, 1, "w-cancel", disp_id, 1, dispatch_digest=dig)
            cp.store.record_transmission_attempted(disp_id)
            assert cp.worker_transport is not None
            cp.worker_transport.send_frame(
                create_app_frame(
                    AppMessageType.TASK_SUBMIT,
                    DispatchPayload(disp_id, task.task_id, 1, task.objective, task.metadata, 300.0, dig).to_dict(),
                    stream_id=1,
                    sequence_number=0,
                )
            )
            cp.store.record_dispatch_transmitted(disp_id)

            # Wait until worker sends TASK_ACCEPTED + first TASK_PROGRESS
            accepted = False
            while not accepted:
                mtype, _ = parse_app_frame(cp.worker_transport.receive_frame(timeout=10.0))
                if mtype == AppMessageType.TASK_ACCEPTED:
                    cp.store.record_attempt_acknowledged(disp_id)
                    cp.store.transition_task(task.task_id, ControlPlaneTaskStatus.RUNNING)
                    accepted = True

            cancelled_task = cp.cancel_task(task.task_id, reason="Operator abort", confirm_timeout=5.0)
            assert cancelled_task.status == ControlPlaneTaskStatus.CANCELLED
            att = cp.store.get_latest_attempt(task.task_id)
            assert att is not None and att.status == AttemptStatus.CANCELLED
            reqs = cp.store.get_cancellation_requests(task.task_id)
            assert reqs[0].acknowledged_at is not None
            assert reqs[0].completed_at is not None
            assert reqs[0].status == "CANCELLED"
        finally:
            _close_store_and_cp(cp)
            proc.wait(timeout=5.0)

    def test_cancellation_vs_completion_race_resolves_to_completed(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "cp.db"), staging_root=str(tmp_path / "staging"))
        cp.start_ipc_server()
        # Fast worker + keep alive for 2 steps so TASK_CANCEL arrives right as result already finished!
        proc = cp.spawn_worker_process(
            worker_id="w-race", mode="SUCCESS", oneshot=False, max_tasks=3, step_delay=0.01
        )
        try:
            cp.wait_for_worker_registration(timeout=15.0)
            task = cp.submit_objective("Fast task racing cancellation")
            task = cp.store.transition_task(task.task_id, ControlPlaneTaskStatus.DISPATCHED)
            disp_id = "disp_race_01"
            dig = compute_dispatch_digest(task.task_id, 1, disp_id, task.objective, task.metadata, 300.0)
            cp.store.record_dispatch_intent(task.task_id, 1, "w-race", disp_id, 1, dispatch_digest=dig)
            cp.store.record_transmission_attempted(disp_id)
            assert cp.worker_transport is not None
            cp.worker_transport.send_frame(
                create_app_frame(
                    AppMessageType.TASK_SUBMIT,
                    DispatchPayload(disp_id, task.task_id, 1, task.objective, task.metadata, 300.0, dig).to_dict(),
                    stream_id=1,
                    sequence_number=0,
                )
            )
            cp.store.record_dispatch_transmitted(disp_id)

            # Wait ONLY until TASK_ACCEPTED, pause slightly so worker finishes and queues TASK_RESULT on socket
            while True:
                mt, _ = parse_app_frame(cp.worker_transport.receive_frame(timeout=10.0))
                if mt == AppMessageType.TASK_ACCEPTED:
                    cp.store.record_attempt_acknowledged(disp_id)
                    cp.store.transition_task(task.task_id, ControlPlaneTaskStatus.RUNNING)
                    break
            time.sleep(0.35)  # Worker sends chunks & TASK_RESULT before CP issues cancel!

            # Now CP requests cancel: receives queued chunks + TASK_RESULT while CANCELLING -> must resolve COMPLETED!
            final_task = cp.cancel_task(task.task_id, reason="Late cancel race", confirm_timeout=5.0)
            assert final_task.status == ControlPlaneTaskStatus.COMPLETED
            reqs = cp.store.get_cancellation_requests(task.task_id)
            assert reqs[0].status == "SUPERSEDED_BY_COMPLETION"
        finally:
            _close_store_and_cp(cp)
            proc.wait(timeout=5.0)

    def test_cp_recovery_after_crash_during_cancellation_sets_cancel_outcome_unknown(
        self, tmp_path: Path
    ) -> None:
        db_file = str(tmp_path / "cp_can_rec.db")
        conn = sqlite3.connect(db_file)
        store = TaskLifecycleStore(conn)
        t = store.create_task("Crash mid-cancel")
        store.transition_task(t.task_id, ControlPlaneTaskStatus.QUEUED)
        store.transition_task(t.task_id, ControlPlaneTaskStatus.DISPATCHED)
        store.record_dispatch_attempt(t.task_id, 1, "w1", "disp_c1", 1)
        store.transition_task(t.task_id, ControlPlaneTaskStatus.RUNNING)
        cid = store.record_attempt_cancellation_requested("disp_c1", reason="Abort before crash")
        store.record_attempt_cancellation_acknowledged("disp_c1", cid)
        store.transition_task(t.task_id, ControlPlaneTaskStatus.CANCELLING)
        conn.close()

        conn2 = sqlite3.connect(db_file)
        store2 = TaskLifecycleStore(conn2)
        recs = store2.recover_interrupted_tasks()
        assert len(recs) == 1
        assert recs[0].new_status == ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN
        recovered_task = store2.get_task(t.task_id)
        assert recovered_task is not None
        assert recovered_task.status == ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN
        assert store2.get_latest_attempt(t.task_id).status == AttemptStatus.CANCEL_OUTCOME_UNKNOWN
        conn2.close()


# ==============================================================================
# WORKSTREAM C: OPERATIONAL HEARTBEAT WATCHDOG
# ==============================================================================


class TestWorkstreamC_HeartbeatWatchdog:
    def test_watchdog_monotonic_health_state_machine_and_reconnect(self) -> None:
        events: list[tuple[str, str]] = []
        wd = HeartbeatWatchdog(
            config=WatchdogConfig(
                heartbeat_interval_seconds=1.0,
                delayed_after_seconds=2.0,
                suspected_unavailable_after_seconds=4.0,
                disconnected_after_seconds=6.0,
            ),
            on_state_change=lambda rec, old, new, reason: events.append((rec.worker_id, new.value)),
        )
        wd.register_worker("w1", active_task_id="t1", active_dispatch_id="d1", now_mono=100.0)
        assert wd.get_worker_health("w1").health_state == WorkerHealthState.HEALTHY

        wd.evaluate_once(now_mono=102.5)
        assert wd.get_worker_health("w1").health_state == WorkerHealthState.DELAYED

        wd.evaluate_once(now_mono=104.5)
        assert wd.get_worker_health("w1").health_state == WorkerHealthState.SUSPECTED_UNAVAILABLE

        wd.evaluate_once(now_mono=106.5)
        h = wd.get_worker_health("w1")
        assert h.health_state == WorkerHealthState.DISCONNECTED
        assert h.missed_heartbeats == 6

        # Reconnect beat -> RECONNECTED, subsequent healthy beat -> HEALTHY
        wd.record_heartbeat("w1", now_mono=107.0)
        assert wd.get_worker_health("w1").health_state == WorkerHealthState.RECONNECTED
        assert wd.get_worker_health("w1").reconnection_count == 1
        wd.record_heartbeat("w1", now_mono=107.5)
        assert wd.get_worker_health("w1").health_state == WorkerHealthState.HEALTHY
        assert [s for _, s in events] == [
            "HEALTHY",
            "DELAYED",
            "SUSPECTED_UNAVAILABLE",
            "DISCONNECTED",
            "RECONNECTED",
            "HEALTHY",
        ]

    def test_watchdog_background_thread_detects_silence_and_stops_cleanly(self) -> None:
        wd = HeartbeatWatchdog(
            config=WatchdogConfig(
                heartbeat_interval_seconds=0.05,
                delayed_after_seconds=0.10,
                suspected_unavailable_after_seconds=0.20,
                disconnected_after_seconds=0.35,
                poll_interval_seconds=0.05,
            )
        )
        wd.register_worker("w-bg")
        wd.start()
        assert wd.is_running is True
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if wd.get_worker_health("w-bg").health_state == WorkerHealthState.DISCONNECTED:
                break
            time.sleep(0.05)
        assert wd.get_worker_health("w-bg").health_state == WorkerHealthState.DISCONNECTED
        wd.stop(timeout=2.0)
        assert wd.is_running is False

    def test_live_worker_emits_heartbeats_received_by_control_plane(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(
            db_path=str(tmp_path / "cp.db"),
            staging_root=str(tmp_path / "staging"),
            watchdog_config=WatchdogConfig(heartbeat_interval_seconds=0.15),
        )
        cp.start_ipc_server()
        proc = cp.spawn_worker_process(
            worker_id="w-hb",
            mode="SUCCESS",
            oneshot=True,
            max_tasks=1,
            heartbeat_interval=0.15,
            step_delay=0.05,
        )
        try:
            wid = cp.wait_for_worker_registration(timeout=15.0, start_watchdog=True)
            assert wid == "w-hb"
            assert cp.watchdog.is_running
            hb_count = cp.poll_ipc_heartbeats(max_frames=3, timeout=0.6)
            assert hb_count >= 1
            t = cp.submit_objective("Heartbeat monitored task")
            res = cp.dispatch_task_to_worker_process(t.task_id)
            assert res.is_valid
            rows = cp.store.get_worker_health_records()
            assert any(r["worker_id"] == "w-hb" for r in rows)
        finally:
            _close_store_and_cp(cp)
            proc.wait(timeout=5.0)
            assert cp.watchdog.is_running is False


# ==============================================================================
# WORKSTREAM D: 17-CHECKPOINT FAULT INJECTION & REAL OS PROCESS CRASH TESTS
# ==============================================================================


class TestWorkstreamD_FaultInjectionMatrixAndRealCrashes:
    def test_fault_injector_disabled_by_default(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "cp.db"), staging_root=str(tmp_path / "staging"))
        try:
            assert cp.fault_injector.enabled is False
            for chk in FaultCheckpoint:
                assert cp.fault_injector.maybe_trigger(chk) is False
        finally:
            cp.close()

    def test_all_17_checkpoints_defined_and_triggerable(self) -> None:
        expected_17 = {
            "BEFORE_INTENT_COMMIT",
            "AFTER_INTENT_COMMIT",
            "BEFORE_SOCKET_SEND",
            "AFTER_SOCKET_SEND",
            "BEFORE_TRANSMISSION_CONFIRMATION_COMMIT",
            "AFTER_TRANSMISSION_CONFIRMATION_COMMIT",
            "BEFORE_WORKER_ACCEPT_COMMIT",
            "BEFORE_WORKER_EXECUTION",
            "AFTER_WORKER_EXECUTION",
            "BEFORE_ARTIFACT_CHUNK_SEND",
            "MID_ARTIFACT_TRANSFER",
            "BEFORE_STAGING_COMMIT",
            "BEFORE_GIT_QUARANTINE_IMPORT",
            "AFTER_RESULT_SEND",
            "BEFORE_FINAL_RESULT_COMMIT",
            "BEFORE_CANCELLATION_DISPATCH",
            "AFTER_CANCELLATION_ACK",
        }
        actual_names = {c.value for c in FaultCheckpoint}
        assert actual_names == expected_17
        assert len(FaultCheckpoint) == 17

        inj = FaultInjector(enabled=True)
        for chk in FaultCheckpoint:
            inj.clear()
            inj.register(chk, FaultAction.RAISE, message=f"hit {chk.value}")
            with pytest.raises(InjectedFaultError) as ei:
                inj.maybe_trigger(chk)
            assert ei.value.checkpoint == chk

    @pytest.mark.parametrize(
        "checkpoint,expected_attempt_status,expected_recovered_task_status",
        [
            (FaultCheckpoint.BEFORE_INTENT_COMMIT, None, ControlPlaneTaskStatus.QUEUED),
            (FaultCheckpoint.AFTER_INTENT_COMMIT, AttemptStatus.FAILED, ControlPlaneTaskStatus.QUEUED),
            (FaultCheckpoint.BEFORE_SOCKET_SEND, AttemptStatus.FAILED, ControlPlaneTaskStatus.QUEUED),
            (FaultCheckpoint.AFTER_SOCKET_SEND, AttemptStatus.OUTCOME_UNKNOWN, ControlPlaneTaskStatus.OUTCOME_UNKNOWN),
            (FaultCheckpoint.BEFORE_TRANSMISSION_CONFIRMATION_COMMIT, AttemptStatus.OUTCOME_UNKNOWN, ControlPlaneTaskStatus.OUTCOME_UNKNOWN),
            # Stage 0.6.25.1 Workstream A Closure: ALL post-transmission/execution/staging/result
            # crashes MUST recover strictly to OUTCOME_UNKNOWN (NEVER blind QUEUED) until reconciled!
            (FaultCheckpoint.AFTER_TRANSMISSION_CONFIRMATION_COMMIT, AttemptStatus.OUTCOME_UNKNOWN, ControlPlaneTaskStatus.OUTCOME_UNKNOWN),
            (FaultCheckpoint.MID_ARTIFACT_TRANSFER, AttemptStatus.OUTCOME_UNKNOWN, ControlPlaneTaskStatus.OUTCOME_UNKNOWN),
            (FaultCheckpoint.BEFORE_STAGING_COMMIT, AttemptStatus.OUTCOME_UNKNOWN, ControlPlaneTaskStatus.OUTCOME_UNKNOWN),
            (FaultCheckpoint.BEFORE_FINAL_RESULT_COMMIT, AttemptStatus.OUTCOME_UNKNOWN, ControlPlaneTaskStatus.OUTCOME_UNKNOWN),
        ],
    )
    def test_cp_dispatch_crash_matrix_across_9_checkpoints(
        self,
        tmp_path: Path,
        checkpoint: FaultCheckpoint,
        expected_attempt_status: AttemptStatus | None,
        expected_recovered_task_status: ControlPlaneTaskStatus,
    ) -> None:
        """Verifies all 9 dispatch crash checkpoints recover deterministically.

        Stage 0.6.25.1 revision rationale: the Stage 0.6.25 baseline previously expected
        QUEUED on the 4 post-transmission checkpoints because recover_interrupted_tasks()
        defaulted reconcile_to_unknown=False. Stage 0.6.25.1 Workstream A closed that
        duplicate-execution defect so all post-transmission crashes recover strictly to
        OUTCOME_UNKNOWN until reconciled via WORKER_STATE_QUERY or committed local result.
        """
        db_file = str(tmp_path / f"db_{checkpoint.value}.db")
        staging = str(tmp_path / f"stg_{checkpoint.value}")
        inj = FaultInjector(enabled=True)
        inj.register(checkpoint, FaultAction.RAISE)

        cp = AEOControlPlane(db_path=db_file, staging_root=staging, fault_injector=inj)
        cp.start_ipc_server()
        proc = cp.spawn_worker_process(
            worker_id=f"w-{checkpoint.value}", mode="SUCCESS", oneshot=True, max_tasks=1
        )
        tid = ""
        pre_recovery_map = {
            FaultCheckpoint.BEFORE_INTENT_COMMIT: None,
            FaultCheckpoint.AFTER_INTENT_COMMIT: AttemptStatus.INTENT_PERSISTED,
            FaultCheckpoint.BEFORE_SOCKET_SEND: AttemptStatus.INTENT_PERSISTED,
            FaultCheckpoint.AFTER_SOCKET_SEND: AttemptStatus.TRANSMISSION_ATTEMPTED,
            FaultCheckpoint.BEFORE_TRANSMISSION_CONFIRMATION_COMMIT: AttemptStatus.TRANSMISSION_ATTEMPTED,
            FaultCheckpoint.AFTER_TRANSMISSION_CONFIRMATION_COMMIT: AttemptStatus.TRANSMITTED,
            FaultCheckpoint.MID_ARTIFACT_TRANSFER: AttemptStatus.PROGRESS_REPORTED,
            FaultCheckpoint.BEFORE_STAGING_COMMIT: AttemptStatus.RESULT_RECEIVED,
            FaultCheckpoint.BEFORE_FINAL_RESULT_COMMIT: AttemptStatus.RESULT_RECEIVED,
        }
        try:
            cp.wait_for_worker_registration(timeout=15.0)
            t = cp.submit_objective(f"Matrix {checkpoint.value}")
            tid = t.task_id
            with pytest.raises(InjectedFaultError) as ei:
                cp.dispatch_task_to_worker_process(tid)
            assert ei.value.checkpoint == checkpoint

            att = cp.store.get_latest_attempt(tid)
            expected_pre = pre_recovery_map[checkpoint]
            if expected_pre is None:
                assert att is None
            else:
                assert att is not None
                assert att.status == expected_pre
        finally:
            _close_store_and_cp(cp)
            proc.wait(timeout=10.0)

        cp_rec = AEOControlPlane(db_path=db_file, staging_root=staging)
        try:
            cp_rec.startup()
            t_after = cp_rec.store.get_task(tid)
            assert t_after is not None
            assert t_after.status == expected_recovered_task_status
            assert t_after.is_recovered is True
            if expected_attempt_status is not None:
                att_after = cp_rec.store.get_latest_attempt(tid)
                assert att_after is not None
                assert att_after.status == expected_attempt_status
        finally:
            cp_rec.close()

    def test_git_quarantine_import_fault_checkpoint_preserves_canonical_repo(self, tmp_path: Path) -> None:
        inj = FaultInjector(enabled=True)
        inj.register(FaultCheckpoint.BEFORE_GIT_QUARANTINE_IMPORT, FaultAction.RAISE)
        cp = AEOControlPlane(
            db_path=str(tmp_path / "cp.db"), staging_root=str(tmp_path / "staging"), fault_injector=inj
        )
        try:
            t = cp.submit_objective("Quarantine hook check")
            with pytest.raises(InjectedFaultError) as ei:
                cp.prepare_git_quarantine(t.task_id, 1)
            assert ei.value.checkpoint == FaultCheckpoint.BEFORE_GIT_QUARANTINE_IMPORT
            assert not (tmp_path / "quarantine").exists()
        finally:
            cp.close()

    def test_cancellation_dispatch_fault_checkpoint(self, tmp_path: Path) -> None:
        inj = FaultInjector(enabled=True)
        inj.register(FaultCheckpoint.BEFORE_CANCELLATION_DISPATCH, FaultAction.RAISE)
        cp = AEOControlPlane(
            db_path=str(tmp_path / "cp.db"), staging_root=str(tmp_path / "staging"), fault_injector=inj
        )
        try:
            t = cp.submit_objective("Cancel dispatch fault")
            cp.store.transition_task(t.task_id, ControlPlaneTaskStatus.DISPATCHED)
            cp.store.record_dispatch_attempt(t.task_id, 1, "w1", "d_cd", 1)
            cp.store.transition_task(t.task_id, ControlPlaneTaskStatus.RUNNING)
            with pytest.raises(InjectedFaultError) as ei:
                cp.cancel_task(t.task_id)
            assert ei.value.checkpoint == FaultCheckpoint.BEFORE_CANCELLATION_DISPATCH
            assert cp.store.get_task(t.task_id).status == ControlPlaneTaskStatus.CANCELLING
        finally:
            cp.close()

    def test_real_worker_os_process_kill_and_os_exit_restart_recovery(self, tmp_path: Path) -> None:
        # Part 1: Real OS process kill via Popen.kill() mid-execution
        db_file = str(tmp_path / "cp_kill.db")
        staging = str(tmp_path / "staging_kill")
        cp = AEOControlPlane(db_path=db_file, staging_root=staging)
        cp.start_ipc_server()
        proc_kill = cp.spawn_worker_process(
            worker_id="w-killed", mode="SUCCESS", oneshot=True, max_tasks=1, step_delay=0.5
        )
        try:
            cp.wait_for_worker_registration(timeout=15.0)
            t = cp.submit_objective("Survive real OS kill")

            def _kill_after_delay() -> None:
                time.sleep(0.25)
                proc_kill.kill()

            killer = threading.Thread(target=_kill_after_delay, daemon=True)
            killer.start()
            res = cp.dispatch_task_to_worker_process(t.task_id)
            killer.join(timeout=2.0)
            proc_kill.wait(timeout=5.0)
            assert res.is_valid is False
            assert cp.store.get_task(t.task_id).status in {
                ControlPlaneTaskStatus.FAILED,
                ControlPlaneTaskStatus.OUTCOME_UNKNOWN,
            }
            assert cp.watchdog.get_worker_health("w-killed").health_state == WorkerHealthState.DISCONNECTED
        finally:
            cp.close_ipc()

        # Part 2: Real worker subprocess abrupt os._exit via propagated FaultInjector + state_file, then respawn!
        state_file = str(tmp_path / "fault_state.json")
        inj = FaultInjector(enabled=True, state_file=state_file)
        inj.register(
            FaultCheckpoint.BEFORE_WORKER_EXECUTION,
            FaultAction.OS_EXIT,
            trigger_on_hit=1,
            max_triggers=1,
            exit_code=77,
        )
        cp.fault_injector = inj
        cp.start_ipc_server()
        proc_exit1 = cp.spawn_worker_process(worker_id="w-osexit", mode="SUCCESS", oneshot=True)
        try:
            cp.wait_for_worker_registration(timeout=15.0)
            t2 = cp.submit_objective("Recover after worker OS_EXIT")
            res2 = cp.dispatch_task_to_worker_process(t2.task_id)
            rc1 = proc_exit1.wait(timeout=10.0)
            assert rc1 == 77
            assert res2.is_valid is False

            # Respawn worker (shared fault_state file has consumed max_triggers=1 so attempt 2 completes!)
            cp.store.transition_task(t2.task_id, ControlPlaneTaskStatus.QUEUED, reason="Retry after worker crash")
            proc_exit2 = cp.spawn_worker_process(worker_id="w-osexit-2", mode="SUCCESS", oneshot=True)
            cp.wait_for_worker_registration(timeout=15.0)
            res3 = cp.dispatch_task_to_worker_process(t2.task_id)
            rc2 = proc_exit2.wait(timeout=10.0)
            assert rc2 == 0
            assert res3.is_valid is True
            assert cp.store.get_task(t2.task_id).status == ControlPlaneTaskStatus.COMPLETED
        finally:
            cp.close()

    @pytest.mark.parametrize(
        "checkpoint,action,exit_code,expect_cp_valid",
        [
            (FaultCheckpoint.BEFORE_WORKER_ACCEPT_COMMIT, FaultAction.OS_EXIT, 81, False),
            (FaultCheckpoint.BEFORE_WORKER_EXECUTION, FaultAction.OS_EXIT, 82, False),
            (FaultCheckpoint.AFTER_WORKER_EXECUTION, FaultAction.OS_EXIT, 83, False),
            (FaultCheckpoint.BEFORE_ARTIFACT_CHUNK_SEND, FaultAction.OS_EXIT, 84, False),
            # FaultAction.RAISE exits cleanly through worker finally: client.close() (TCP FIN)
            # proving AFTER_RESULT_SEND fires strictly after TASK_RESULT was flushed.
            (FaultCheckpoint.AFTER_RESULT_SEND, FaultAction.RAISE, 1, True),
        ],
    )
    def test_worker_execution_fault_checkpoints_end_to_end(
        self,
        tmp_path: Path,
        checkpoint: FaultCheckpoint,
        action: FaultAction,
        exit_code: int,
        expect_cp_valid: bool,
    ) -> None:
        state_file = str(tmp_path / f"fault_{checkpoint.value}.json")
        inj = FaultInjector(enabled=True, state_file=state_file)
        inj.register(checkpoint, action, trigger_on_hit=1, max_triggers=1, exit_code=exit_code)
        cp = AEOControlPlane(
            db_path=str(tmp_path / "cp.db"),
            staging_root=str(tmp_path / "staging"),
            fault_injector=inj,
        )
        cp.start_ipc_server()
        proc = cp.spawn_worker_process(
            worker_id=f"w-{checkpoint.value}",
            mode="SUCCESS",
            oneshot=True,
            max_tasks=1,
            state_dir=str(tmp_path / "worker_state"),
        )
        try:
            cp.wait_for_worker_registration(timeout=15.0)
            t = cp.submit_objective(f"Worker checkpoint {checkpoint.value}")
            res = cp.dispatch_task_to_worker_process(t.task_id)
            rc = proc.wait(timeout=10.0)
            assert rc == exit_code
            assert res.is_valid is expect_cp_valid
        finally:
            _close_store_and_cp(cp)

    def test_worker_crash_after_cancellation_ack_sets_cancel_outcome_unknown(self, tmp_path: Path) -> None:
        inj = FaultInjector(enabled=True, state_file=str(tmp_path / "fault_canc_ack.json"))
        inj.register(
            FaultCheckpoint.AFTER_CANCELLATION_ACK,
            FaultAction.OS_EXIT,
            trigger_on_hit=1,
            max_triggers=1,
            exit_code=86,
        )
        cp = AEOControlPlane(
            db_path=str(tmp_path / "cp.db"),
            staging_root=str(tmp_path / "staging"),
            fault_injector=inj,
        )
        cp.start_ipc_server()
        proc = cp.spawn_worker_process(
            worker_id="w-canc-ack-crash",
            mode="SUCCESS",
            oneshot=True,
            max_tasks=1,
            step_delay=0.5,
        )
        # FaultCheckpoint.AFTER_CANCELLATION_ACK fires in both CP and worker; disable in-process CP injector
        # so OS_EXIT(86) is scoped strictly to the child worker subprocess and cannot terminate pytest.
        cp.fault_injector = FaultInjector(enabled=False)
        try:
            cp.wait_for_worker_registration(timeout=15.0)
            t = cp.submit_objective("Crash right after TASK_CANCEL_ACK")
            cp.store.transition_task(t.task_id, ControlPlaneTaskStatus.DISPATCHED)
            disp_id = "disp_canc_ack_crash"
            dig = compute_dispatch_digest(t.task_id, 1, disp_id, t.objective, t.metadata, 300.0)
            cp.store.record_dispatch_intent(t.task_id, 1, "w-canc-ack-crash", disp_id, 1, dispatch_digest=dig)
            cp.store.record_transmission_attempted(disp_id)
            assert cp.worker_transport is not None
            cp.worker_transport.send_frame(
                create_app_frame(
                    AppMessageType.TASK_SUBMIT,
                    DispatchPayload(disp_id, t.task_id, 1, t.objective, t.metadata, 300.0, dig).to_dict(),
                    stream_id=1,
                    sequence_number=0,
                )
            )
            cp.store.record_dispatch_transmitted(disp_id)

            accepted = False
            while not accepted:
                mtype, _ = parse_app_frame(cp.worker_transport.receive_frame(timeout=10.0))
                if mtype == AppMessageType.TASK_ACCEPTED:
                    cp.store.record_attempt_acknowledged(disp_id)
                    cp.store.transition_task(t.task_id, ControlPlaneTaskStatus.RUNNING)
                    accepted = True

            out = cp.cancel_task(t.task_id, reason="Crash test after ack", confirm_timeout=3.0)
            assert proc.wait(timeout=10.0) == 86
            assert out.status != ControlPlaneTaskStatus.CANCELLED
            assert out.status == ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN

            reqs = cp.store.get_cancellation_requests(t.task_id)
            assert len(reqs) == 1
            assert reqs[0].status == "CANCEL_OUTCOME_UNKNOWN"
            assert reqs[0].acknowledged_at is not None
            assert reqs[0].completed_at is not None
            assert "did not confirm cancellation" in (reqs[0].outcome_detail or "")
        finally:
            _close_store_and_cp(cp)


# ==============================================================================
# WORKSTREAM E: RESULT IDEMPOTENCY, CONFLICT & STALE RESULT HANDLING
# ==============================================================================


class TestWorkstreamE_ResultIdempotencyAndConflicts:
    def test_duplicate_conflicting_stale_and_late_results(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "cp.db"), staging_root=str(tmp_path / "staging"))
        try:
            t = cp.submit_objective("Verify result constraints")
            t = cp.store.transition_task(t.task_id, ControlPlaneTaskStatus.DISPATCHED)
            cp.store.record_dispatch_attempt(t.task_id, 1, "w1", "d1", 1)
            cp.store.record_attempt_acknowledged("d1")
            cp.store.transition_task(t.task_id, ControlPlaneTaskStatus.RUNNING)

            artifacts = {"src/a.py": "print('v1')"}
            ahash = hashlib.sha256(b"print('v1')").hexdigest()
            payload1 = {
                "result_id": "res_unique_1",
                "task_id": t.task_id,
                "attempt_id": 1,
                "status": "COMPLETED",
                "artifact_manifest": {"src/a.py": ahash},
                "exit_code": 0,
                "duration_seconds": 0.2,
                "stdout_summary": "ok",
                "stderr_summary": "",
            }
            payload1["result_digest"] = compute_result_digest(payload1)

            # 1. Accept initial result
            r1 = cp.process_result_payload(
                task_id=t.task_id,
                attempt_number=1,
                dispatch_id="d1",
                worker_id="w1",
                worker_report_dict=payload1,
                reconstructed_artifacts=artifacts,
            )
            assert r1.is_valid is True
            assert cp.store.get_task(t.task_id).status == ControlPlaneTaskStatus.COMPLETED

            # 2. Exact duplicate replay -> DUPLICATE_IDEMPOTENT (task stays COMPLETED, single row)
            r_dup = cp.process_result_payload(
                task_id=t.task_id,
                attempt_number=1,
                dispatch_id="d1",
                worker_id="w1",
                worker_report_dict=payload1,
                reconstructed_artifacts=artifacts,
            )
            assert r_dup.execution_metadata.get("duplicate_idempotent") is True
            assert len(cp.store.get_task_results(t.task_id)) == 1
            assert cp.store.get_task(t.task_id).status == ControlPlaneTaskStatus.COMPLETED

            # 3. Conflicting result for same (task, attempt, dispatch) with changed exit/content -> CONFLICTING_RESULT
            tampered = dict(payload1)
            tampered["result_id"] = "res_unique_2"
            tampered["exit_code"] = 2
            tampered["status"] = "FAILED"
            tampered["result_digest"] = compute_result_digest(tampered)
            r_cnf = cp.process_result_payload(
                task_id=t.task_id,
                attempt_number=1,
                dispatch_id="d1",
                worker_id="w1",
                worker_report_dict=tampered,
                reconstructed_artifacts=artifacts,
            )
            assert r_cnf.validation_status == ResultValidationStatus.CONFLICTING_RESULT
            assert len(cp.store.get_result_conflicts(t.task_id)) == 1

            # 4. Stale attempt rejection
            t2 = cp.submit_objective("Stale test")
            cp.store.transition_task(t2.task_id, ControlPlaneTaskStatus.DISPATCHED)
            cp.store.record_dispatch_attempt(t2.task_id, 1, "w1", "d2_1", 2)
            cp.store.transition_task(t2.task_id, ControlPlaneTaskStatus.RUNNING)
            cp.store.transition_task(t2.task_id, ControlPlaneTaskStatus.FAILED)
            cp.store.transition_task(t2.task_id, ControlPlaneTaskStatus.QUEUED)
            cp.store.transition_task(t2.task_id, ControlPlaneTaskStatus.DISPATCHED)
            cp.store.record_dispatch_attempt(t2.task_id, 2, "w1", "d2_2", 3)

            stale_pay = dict(payload1)
            stale_pay["task_id"] = t2.task_id
            stale_pay["attempt_id"] = 1
            stale_pay["result_id"] = "res_stale_1"
            stale_pay["result_digest"] = compute_result_digest(stale_pay)
            r_stale = cp.process_result_payload(
                task_id=t2.task_id,
                attempt_number=1,
                dispatch_id="d2_1",
                worker_id="w1",
                worker_report_dict=stale_pay,
                reconstructed_artifacts=artifacts,
            )
            assert r_stale.validation_status == ResultValidationStatus.STALE_ATTEMPT

            # 5. Late result after confirmed CANCELLED -> REJECTED_ALREADY_CANCELLED
            t3 = cp.submit_objective("Cancelled test")
            cp.cancel_task(t3.task_id)
            late_pay = dict(payload1)
            late_pay["task_id"] = t3.task_id
            late_pay["attempt_id"] = 1
            late_pay["result_id"] = "res_late_cancel"
            late_pay["result_digest"] = compute_result_digest(late_pay)
            r_late = cp.process_result_payload(
                task_id=t3.task_id,
                attempt_number=1,
                dispatch_id="d3_none",
                worker_id="w1",
                worker_report_dict=late_pay,
                reconstructed_artifacts=artifacts,
            )
            assert r_late.validation_status == ResultValidationStatus.STALE_ATTEMPT
            assert cp.store.get_task(t3.task_id).status == ControlPlaneTaskStatus.CANCELLED
        finally:
            cp.close()


# ==============================================================================
# WORKSTREAM F: 8 RESOURCE LIMITS & PARTIAL TRANSFER CLEANUP
# ==============================================================================


class TestWorkstreamF_ArtifactResourceLimitsAndPartialRecovery:
    def test_all_8_artifact_resource_limits_enforced_pre_allocation(self, tmp_path: Path) -> None:
        # 1. max_chunk_size_bytes
        mgr = SecureStagingManager(tmp_path / "s1", ArtifactResourceLimits(max_chunk_size_bytes=16))
        with pytest.raises(ResourceQuotaExceededError) as e:
            mgr.validate_transfer_declaration(task_id="t", attempt_id=1, artifact_key="a", expected_size=32, total_chunks=2, chunk_size=32)
        assert e.value.limit_name == "max_chunk_size_bytes"

        # 2. max_chunks_per_artifact
        mgr2 = SecureStagingManager(tmp_path / "s2", ArtifactResourceLimits(max_chunks_per_artifact=2))
        with pytest.raises(ResourceQuotaExceededError) as e:
            mgr2.validate_transfer_declaration(task_id="t", attempt_id=1, artifact_key="a", expected_size=30, total_chunks=3, chunk_size=10)
        assert e.value.limit_name == "max_chunks_per_artifact"

        # 3. max_artifact_size_bytes
        mgr3 = SecureStagingManager(tmp_path / "s3", ArtifactResourceLimits(max_artifact_size_bytes=50))
        with pytest.raises(ResourceQuotaExceededError) as e:
            mgr3.validate_transfer_declaration(task_id="t", attempt_id=1, artifact_key="a", expected_size=51, total_chunks=2, chunk_size=26)
        assert e.value.limit_name == "max_artifact_size_bytes"

        # 4. max_artifacts_per_attempt
        mgr4 = SecureStagingManager(tmp_path / "s4", ArtifactResourceLimits(max_artifacts_per_attempt=1))
        mgr4.validate_transfer_declaration(task_id="t", attempt_id=1, artifact_key="a", expected_size=10, total_chunks=1, chunk_size=10)
        with pytest.raises(ResourceQuotaExceededError) as e:
            mgr4.validate_transfer_declaration(task_id="t", attempt_id=1, artifact_key="b", expected_size=10, total_chunks=1, chunk_size=10)
        assert e.value.limit_name == "max_artifacts_per_attempt"

        # 5. max_total_bytes_per_attempt
        mgr5 = SecureStagingManager(tmp_path / "s5", ArtifactResourceLimits(max_total_bytes_per_attempt=25))
        mgr5.validate_transfer_declaration(task_id="t", attempt_id=1, artifact_key="a", expected_size=15, total_chunks=1, chunk_size=15)
        with pytest.raises(ResourceQuotaExceededError) as e:
            mgr5.validate_transfer_declaration(task_id="t", attempt_id=1, artifact_key="b", expected_size=15, total_chunks=1, chunk_size=15)
        assert e.value.limit_name == "max_total_bytes_per_attempt"

        # 6. max_total_bytes_across_staging
        mgr6 = SecureStagingManager(tmp_path / "s6", ArtifactResourceLimits(max_total_bytes_across_staging=25))
        mgr6.validate_transfer_declaration(task_id="t1", attempt_id=1, artifact_key="a", expected_size=15, total_chunks=1, chunk_size=15)
        with pytest.raises(ResourceQuotaExceededError) as e:
            mgr6.validate_transfer_declaration(task_id="t2", attempt_id=1, artifact_key="b", expected_size=15, total_chunks=1, chunk_size=15)
        assert e.value.limit_name == "max_total_bytes_across_staging"

        # 7. max_concurrent_partial_transfers
        mgr7 = SecureStagingManager(tmp_path / "s7", ArtifactResourceLimits(max_concurrent_partial_transfers=1))
        mgr7.validate_transfer_declaration(task_id="t1", attempt_id=1, artifact_key="a", expected_size=10, total_chunks=1, chunk_size=10)
        with pytest.raises(ResourceQuotaExceededError) as e:
            mgr7.validate_transfer_declaration(task_id="t1", attempt_id=1, artifact_key="b", expected_size=10, total_chunks=1, chunk_size=10)
        assert e.value.limit_name == "max_concurrent_partial_transfers"

        # 8. max_transfer_lifetime_seconds
        mgr8 = SecureStagingManager(tmp_path / "s8", ArtifactResourceLimits(max_transfer_lifetime_seconds=5.0))
        mgr8.validate_transfer_declaration(task_id="t1", attempt_id=1, artifact_key="a", expected_size=20, total_chunks=2, chunk_size=10, now_mono=100.0)
        with pytest.raises(ResourceQuotaExceededError) as e:
            mgr8.validate_transfer_declaration(task_id="t1", attempt_id=1, artifact_key="a", expected_size=20, total_chunks=2, chunk_size=10, now_mono=106.0)
        assert e.value.limit_name == "max_transfer_lifetime_seconds"

    def test_interrupted_partial_transfer_cleanup_preserves_committed_artifacts(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "cp.db"), staging_root=str(tmp_path / "staging"))
        try:
            t1 = cp.submit_objective("Completed artifact owner")
            tgt1, part1 = cp.staging_manager.prepare_artifact_paths(t1.task_id, 1, "src/keep.py")
            data1 = b"print('keep me')\n"
            part1.write_bytes(data1)
            cp.staging_manager.commit_artifact(part1, tgt1, hashlib.sha256(data1).hexdigest(), len(data1))

            t2 = cp.submit_objective("Interrupted partial owner")
            _, part2 = cp.staging_manager.prepare_artifact_paths(t2.task_id, 1, "src/partial_abandoned.py")
            part2.write_bytes(b"half written data")
            cp.store.upsert_artifact_transfer(
                task_id=t2.task_id,
                attempt_number=1,
                dispatch_id="disp_part",
                artifact_id="src/partial_abandoned.py",
                relative_path="src/partial_abandoned.py",
                expected_sha256="a" * 64,
                expected_length=100,
                total_chunks=2,
                received_chunk_indices=[0],
                bytes_written=17,
                temp_path=str(part2),
                status="IN_PROGRESS",
            )

            # Startup recovery sweeps .partial_* files and marks IN_PROGRESS transfers INTERRUPTED
            cp.startup()
            assert not part2.exists()
            assert tgt1.exists()
            assert tgt1.read_bytes() == data1
            xfers = cp.store.get_artifact_transfers(t2.task_id)
            assert xfers[0]["status"] == "INTERRUPTED"
        finally:
            cp.close()


# ==============================================================================
# WORKSTREAMS G & H: 6-LEVEL EVIDENCE TAXONOMY & OPERATIONAL REPORT
# ==============================================================================


class TestWorkstreamsGH_TaxonomyAndMorningReport:
    def test_6_stage_verification_taxonomy_and_morning_report_surfaces_all_reliability_telemetry(
        self, tmp_path: Path
    ) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "cp.db"), staging_root=str(tmp_path / "staging"))
        try:
            collector = ResultCollector()
            valid_rep = WorkerResultReport(
                task_id="tx",
                attempt_id=1,
                status=WorkerStatus.COMPLETED,
                artifacts={"a.py": "x=1"},
                artifact_hashes={"a.py": hashlib.sha256(b"x=1").hexdigest()},
            )
            collected = collector.collect_and_validate(valid_rep, "tx", 1)
            assert collected.verification_stage == VerificationStage.ARTIFACT_INTEGRITY_VERIFIED

            t1 = cp.submit_objective("Task with watchdog and cancellation history")
            cp.watchdog.register_worker("w-rep", active_task_id=t1.task_id)
            cp.watchdog.mark_disconnected("w-rep", "Simulated drop for report")
            cp.sync_worker_health()

            t1 = cp.store.transition_task(t1.task_id, ControlPlaneTaskStatus.DISPATCHED)
            cp.store.record_dispatch_attempt(t1.task_id, 1, "w-rep", "disp_rep", 1)
            cp.store.transition_task(t1.task_id, ControlPlaneTaskStatus.RUNNING)
            cp.cancel_task(t1.task_id, reason="Operator morning test")

            report = cp.generate_morning_report()
            for stage_name in (
                "RESULT_RECEIVED",
                "STRUCTURALLY_VALIDATED",
                "ARTIFACT_INTEGRITY_VERIFIED",
                "GIT_OBJECTS_STRUCTURALLY_VALIDATED",
                "EXECUTION_VERIFIED",
                "ENGINEERING_ACCEPTED",
            ):
                assert stage_name in report
            assert "ARTIFACTS_VERIFIED" not in report
            assert "Base64-encoded JSON" in report
            assert "DISCONNECTED" in report
            assert "CANCEL_OUTCOME_UNKNOWN" in report
            assert "Operational Event History Summary" in report
            assert "PROMOTION_NOT_AVAILABLE" in report
        finally:
            cp.close()
