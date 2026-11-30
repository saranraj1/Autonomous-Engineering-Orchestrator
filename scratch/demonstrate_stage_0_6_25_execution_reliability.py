"""Standalone Stage 0.6.25 Execution Reliability & Recovery Demonstration.

Demonstrates end-to-end execution across Workstreams A-H using genuine local
IPC subprocesses, SQLite durable recovery, 17-checkpoint deterministic fault
injection + real OS kill/exit boundaries, watchdog health monitoring, 8
pre-allocation staging limits, partial-transfer cleanup, 6-stage evidence
reporting, and fail-closed Scope B / canonical Git promotion gates.
"""

from __future__ import annotations

import hashlib
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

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
from src.orchestration.control_plane import (
    AEOControlPlane,
    ExecutionBackendUnavailableError,
    PromotionNotAvailableError,
)
from src.orchestration.secure_staging import (
    ArtifactResourceLimits,
    ResourceQuotaExceededError,
    SecureStagingManager,
)
from src.orchestration.watchdog import WatchdogConfig, WorkerHealthState
from src.runtime.worker_interface import WorkerResultReport, WorkerStatus
from src.tasks.lifecycle import AttemptStatus, ControlPlaneTaskStatus
from src.verification.result_collector import (
    ResultCollector,
    ResultValidationStatus,
    VerificationStage,
)


def main() -> int:
    work_dir = Path(tempfile.mkdtemp(prefix="aeo_demo_0_6_25_"))
    print(f"[STAGE 0.6.25 DEMO] Isolated workspace: {work_dir}")
    milestones: list[str] = []

    try:
        # ------------------------------------------------------------------
        # 1. Workstream A + D: Crash AFTER_SOCKET_SEND & WORKER_STATE_QUERY
        # ------------------------------------------------------------------
        db_recon = str(work_dir / "cp_recon.db")
        stg_recon = str(work_dir / "stg_recon")
        inj_a = FaultInjector(enabled=True)
        inj_a.register(FaultCheckpoint.AFTER_SOCKET_SEND, FaultAction.RAISE)

        cp1 = AEOControlPlane(db_path=db_recon, staging_root=stg_recon, fault_injector=inj_a)
        cp1.start_ipc_server()
        p1 = cp1.spawn_worker_process(worker_id="w-recon-demo", mode="SUCCESS", oneshot=True, max_tasks=1)
        cp1.wait_for_worker_registration(timeout=15.0)
        t_recon = cp1.submit_objective("Fix concurrency deadlock in dispatcher")
        try:
            cp1.dispatch_task_to_worker_process(t_recon.task_id)
            raise AssertionError("Expected InjectedFaultError at AFTER_SOCKET_SEND")
        except InjectedFaultError as exc:
            assert exc.checkpoint == FaultCheckpoint.AFTER_SOCKET_SEND
        p1.wait(timeout=15.0)
        att_pre = cp1.store.get_latest_attempt(t_recon.task_id)
        assert att_pre is not None and att_pre.status == AttemptStatus.TRANSMISSION_ATTEMPTED
        disp_recon = att_pre.dispatch_id
        cp1.close()
        milestones.append("1. Crash at AFTER_SOCKET_SEND persisted TRANSMISSION_ATTEMPTED")

        # Restart Control Plane and verify truthful OUTCOME_UNKNOWN recovery + WORKER_STATE_QUERY
        cp2 = AEOControlPlane(db_path=db_recon, staging_root=stg_recon)
        rec = cp2.startup()
        assert len(rec) == 1 and rec[0].new_status == ControlPlaneTaskStatus.OUTCOME_UNKNOWN
        assert cp2.store.get_task(t_recon.task_id).status == ControlPlaneTaskStatus.OUTCOME_UNKNOWN
        cp2.start_ipc_server()
        p2 = cp2.spawn_worker_process(worker_id="w-recon-demo", mode="SUCCESS", oneshot=False, max_tasks=3)
        cp2.wait_for_worker_registration(timeout=15.0)
        reconciled = cp2.reconcile_with_worker(timeout=10.0)
        assert len(reconciled) == 1 and reconciled[0].status == ControlPlaneTaskStatus.COMPLETED
        assert reconciled[0].attempt_count == 1
        milestones.append("2. Fresh CP startup recovered OUTCOME_UNKNOWN -> reconciled via WORKER_STATE_QUERY without re-execution")

        # Idempotent replay + tampered digest rejection over live IPC
        assert cp2.worker_transport is not None
        tampered = {
            "dispatch_id": disp_recon,
            "task_id": t_recon.task_id,
            "attempt_id": 1,
            "objective": "TAMPERED OBJECTIVE",
            "parameters": {},
            "timeout_seconds": 300.0,
            "dispatch_digest": att_pre.dispatch_digest,
        }
        cp2.worker_transport.send_frame(
            create_app_frame(AppMessageType.TASK_SUBMIT, tampered, stream_id=8, sequence_number=10),
            timeout=5.0,
        )
        rtype, rpay = parse_app_frame(cp2.worker_transport.receive_frame(timeout=5.0))
        assert rtype == AppMessageType.DISPATCH_REJECTED and rpay["error_code"] == "DIGEST_MISMATCH"
        qresp = cp2.query_worker_state(dispatch_ids=[disp_recon], timeout=5.0)
        assert qresp.entries[disp_recon]["execution_count"] == 1
        cp2.close()
        p2.wait(timeout=5.0)
        milestones.append("3. Tampered digest replay rejected with DISPATCH_REJECTED (execution_count stayed 1)")

        # ------------------------------------------------------------------
        # 2. Workstream B: Truthful Cancellation (Offline, Live Confirm, Crash)
        # ------------------------------------------------------------------
        cp_b = AEOControlPlane(db_path=str(work_dir / "cp_b.db"), staging_root=str(work_dir / "stg_b"))
        t_offline = cp_b.submit_objective("Cancelled while worker absent")
        cp_b.store.transition_task(t_offline.task_id, ControlPlaneTaskStatus.DISPATCHED)
        cp_b.store.record_dispatch_attempt(t_offline.task_id, 1, "w-dead", "disp_b_dead", 1)
        cp_b.store.transition_task(t_offline.task_id, ControlPlaneTaskStatus.RUNNING)
        t_off_out = cp_b.cancel_task(t_offline.task_id, reason="No live transport")
        assert t_off_out.status == ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN
        milestones.append("4. Offline cancellation truthfully settled in CANCEL_OUTCOME_UNKNOWN")

        cp_b.start_ipc_server()
        p_b = cp_b.spawn_worker_process(
            worker_id="w-cancel-demo", mode="SUCCESS", oneshot=True, max_tasks=1, step_delay=0.35
        )
        cp_b.wait_for_worker_registration(timeout=15.0)
        t_live = cp_b.submit_objective("Live cooperative cancellation")
        cp_b.store.transition_task(t_live.task_id, ControlPlaneTaskStatus.DISPATCHED)
        d_live = "disp_live_cancel"
        dig_live = compute_dispatch_digest(t_live.task_id, 1, d_live, t_live.objective, {}, 300.0)
        cp_b.store.record_dispatch_intent(t_live.task_id, 1, "w-cancel-demo", d_live, 2, dispatch_digest=dig_live)
        cp_b.store.record_transmission_attempted(d_live)
        cp_b.worker_transport.send_frame(
            create_app_frame(
                AppMessageType.TASK_SUBMIT,
                DispatchPayload(d_live, t_live.task_id, 1, t_live.objective, {}, 300.0, dig_live).to_dict(),
                stream_id=2,
                sequence_number=0,
            )
        )
        cp_b.store.record_dispatch_transmitted(d_live)
        while True:
            mt, _ = parse_app_frame(cp_b.worker_transport.receive_frame(timeout=10.0))
            if mt == AppMessageType.TASK_ACCEPTED:
                cp_b.store.record_attempt_acknowledged(d_live)
                cp_b.store.transition_task(t_live.task_id, ControlPlaneTaskStatus.RUNNING)
                break
        t_live_out = cp_b.cancel_task(t_live.task_id, reason="Operator abort", confirm_timeout=5.0)
        assert t_live_out.status == ControlPlaneTaskStatus.CANCELLED
        p_b.wait(timeout=5.0)
        cp_b.close()
        milestones.append("5. Live worker cooperative cancel confirmed ACK -> TASK_CANCELLED -> CANCELLED")

        # ------------------------------------------------------------------
        # 3. Workstream C: Operational Watchdog & Monotonic Transitions
        # ------------------------------------------------------------------
        wd_cfg = WatchdogConfig(
            heartbeat_interval_seconds=0.1,
            delayed_after_seconds=0.25,
            suspected_unavailable_after_seconds=0.5,
            disconnected_after_seconds=0.9,
            poll_interval_seconds=0.05,
        )
        cp_c = AEOControlPlane(
            db_path=str(work_dir / "cp_c.db"),
            staging_root=str(work_dir / "stg_c"),
            watchdog_config=wd_cfg,
        )
        cp_c.watchdog.register_worker("w-wd", now_mono=10.0, now_wall=1000.0)
        assert cp_c.watchdog.evaluate_once(now_mono=10.30)[0].health_state == WorkerHealthState.DELAYED
        assert cp_c.watchdog.evaluate_once(now_mono=10.60)[0].health_state == WorkerHealthState.SUSPECTED_UNAVAILABLE
        assert cp_c.watchdog.evaluate_once(now_mono=11.00)[0].health_state == WorkerHealthState.DISCONNECTED
        assert cp_c.watchdog.record_heartbeat("w-wd", now_mono=11.10).health_state == WorkerHealthState.RECONNECTED
        assert cp_c.watchdog.record_heartbeat("w-wd", now_mono=11.20).health_state == WorkerHealthState.HEALTHY
        cp_c.watchdog.start()
        time.sleep(0.15)
        cp_c.watchdog.stop(timeout=2.0)
        assert not cp_c.watchdog.is_running
        milestones.append("6. HeartbeatWatchdog verified monotonic state machine + clean daemon stop")

        # ------------------------------------------------------------------
        # 4. Workstream D: Real Worker OS_EXIT + Respawn Recovery
        # ------------------------------------------------------------------
        state_file = str(work_dir / "fault_state.json")
        inj_d = FaultInjector(enabled=True, state_file=state_file)
        inj_d.register(FaultCheckpoint.BEFORE_WORKER_EXECUTION, FaultAction.OS_EXIT, trigger_on_hit=1, max_triggers=1, exit_code=77)
        cp_c.fault_injector = inj_d
        cp_c.start_ipc_server()
        p_crash = cp_c.spawn_worker_process(worker_id="w-osexit", mode="SUCCESS", oneshot=True)
        cp_c.wait_for_worker_registration(timeout=15.0)
        t_os = cp_c.submit_objective("Recover after OS_EXIT")
        r_fail = cp_c.dispatch_task_to_worker_process(t_os.task_id)
        assert p_crash.wait(timeout=10.0) == 77 and r_fail.is_valid is False
        cp_c.store.transition_task(t_os.task_id, ControlPlaneTaskStatus.QUEUED, reason="Respawn retry")
        p_ok = cp_c.spawn_worker_process(worker_id="w-osexit-2", mode="SUCCESS", oneshot=True)
        cp_c.wait_for_worker_registration(timeout=15.0)
        r_ok = cp_c.dispatch_task_to_worker_process(t_os.task_id)
        assert p_ok.wait(timeout=10.0) == 0 and r_ok.is_valid is True
        milestones.append("7. Worker abrupt os._exit(77) detected + clean respawn succeeded")

        # ------------------------------------------------------------------
        # 5. Workstream E: Conflict & Stale Result Rejection
        # ------------------------------------------------------------------
        t_res = cp_c.submit_objective("Conflict test")
        cp_c.store.transition_task(t_res.task_id, ControlPlaneTaskStatus.DISPATCHED)
        cp_c.store.record_dispatch_attempt(t_res.task_id, 1, "w-e", "disp_e", 10)
        cp_c.store.transition_task(t_res.task_id, ControlPlaneTaskStatus.RUNNING)
        ahash = hashlib.sha256(b"x=1").hexdigest()
        pay_ok = {
            "result_id": "res_e1",
            "task_id": t_res.task_id,
            "attempt_id": 1,
            "status": "COMPLETED",
            "artifact_manifest": {"x.py": ahash},
            "exit_code": 0,
            "duration_seconds": 0.1,
            "stdout_summary": "ok",
            "stderr_summary": "",
        }
        pay_ok["result_digest"] = compute_result_digest(pay_ok)
        r_first = cp_c.process_result_payload(
            task_id=t_res.task_id, attempt_number=1, dispatch_id="disp_e",
            worker_id="w-e", worker_report_dict=pay_ok, reconstructed_artifacts={"x.py": "x=1"},
        )
        assert r_first.is_valid
        r_dup = cp_c.process_result_payload(
            task_id=t_res.task_id, attempt_number=1, dispatch_id="disp_e",
            worker_id="w-e", worker_report_dict=pay_ok, reconstructed_artifacts={"x.py": "x=1"},
        )
        assert r_dup.execution_metadata.get("duplicate_idempotent") is True
        pay_cnf = dict(pay_ok, result_id="res_e2", exit_code=2, status="FAILED")
        pay_cnf["result_digest"] = compute_result_digest(pay_cnf)
        r_cnf = cp_c.process_result_payload(
            task_id=t_res.task_id, attempt_number=1, dispatch_id="disp_e",
            worker_id="w-e", worker_report_dict=pay_cnf, reconstructed_artifacts={"x.py": "x=1"},
        )
        assert r_cnf.validation_status == ResultValidationStatus.CONFLICTING_RESULT
        assert len(cp_c.store.get_result_conflicts(t_res.task_id)) == 1
        milestones.append("8. Duplicate result idempotent; conflicting result rejected & audited")

        # ------------------------------------------------------------------
        # 6. Workstream F: All 8 Resource Quotas & Partial Cleanup
        # ------------------------------------------------------------------
        all_8_specs = [
            ("max_chunk_size_bytes", ArtifactResourceLimits(max_chunk_size_bytes=16), [], {"task_id": "t", "attempt_id": 1, "artifact_key": "a", "expected_size": 32, "total_chunks": 2, "chunk_size": 32}),
            ("max_chunks_per_artifact", ArtifactResourceLimits(max_chunks_per_artifact=2), [], {"task_id": "t", "attempt_id": 1, "artifact_key": "a", "expected_size": 30, "total_chunks": 3, "chunk_size": 10}),
            ("max_artifact_size_bytes", ArtifactResourceLimits(max_artifact_size_bytes=50), [], {"task_id": "t", "attempt_id": 1, "artifact_key": "a", "expected_size": 51, "total_chunks": 2, "chunk_size": 26}),
            ("max_artifacts_per_attempt", ArtifactResourceLimits(max_artifacts_per_attempt=1), [{"task_id": "t", "attempt_id": 1, "artifact_key": "a", "expected_size": 10, "total_chunks": 1, "chunk_size": 10}], {"task_id": "t", "attempt_id": 1, "artifact_key": "b", "expected_size": 10, "total_chunks": 1, "chunk_size": 10}),
            ("max_total_bytes_per_attempt", ArtifactResourceLimits(max_total_bytes_per_attempt=25), [{"task_id": "t", "attempt_id": 1, "artifact_key": "a", "expected_size": 15, "total_chunks": 1, "chunk_size": 15}], {"task_id": "t", "attempt_id": 1, "artifact_key": "b", "expected_size": 15, "total_chunks": 1, "chunk_size": 15}),
            ("max_total_bytes_across_staging", ArtifactResourceLimits(max_total_bytes_across_staging=25), [{"task_id": "t1", "attempt_id": 1, "artifact_key": "a", "expected_size": 15, "total_chunks": 1, "chunk_size": 15}], {"task_id": "t2", "attempt_id": 1, "artifact_key": "b", "expected_size": 15, "total_chunks": 1, "chunk_size": 15}),
            ("max_concurrent_partial_transfers", ArtifactResourceLimits(max_concurrent_partial_transfers=1), [{"task_id": "t1", "attempt_id": 1, "artifact_key": "a", "expected_size": 10, "total_chunks": 1, "chunk_size": 10}], {"task_id": "t1", "attempt_id": 1, "artifact_key": "b", "expected_size": 10, "total_chunks": 1, "chunk_size": 10}),
            ("max_transfer_lifetime_seconds", ArtifactResourceLimits(max_transfer_lifetime_seconds=5.0), [{"task_id": "t1", "attempt_id": 1, "artifact_key": "a", "expected_size": 20, "total_chunks": 2, "chunk_size": 10, "now_mono": 100.0}], {"task_id": "t1", "attempt_id": 1, "artifact_key": "a", "expected_size": 20, "total_chunks": 2, "chunk_size": 10, "now_mono": 106.0}),
        ]
        for idx, (limit_name, lim, pre_calls, fail_kw) in enumerate(all_8_specs):
            mgr = SecureStagingManager(work_dir / f"q_{idx}", lim)
            for pc in pre_calls:
                mgr.validate_transfer_declaration(**pc)
            try:
                mgr.validate_transfer_declaration(**fail_kw)
                raise AssertionError(f"Expected {limit_name}")
            except ResourceQuotaExceededError as qe:
                assert qe.limit_name == limit_name

        # Interrupted partial transfer cleanup preserves committed file
        tgt_keep, part_keep = cp_c.staging_manager.prepare_artifact_paths("t_keep", 1, "keep.py")
        data_keep = b"keep = True\n"
        part_keep.write_bytes(data_keep)
        cp_c.staging_manager.commit_artifact(part_keep, tgt_keep, hashlib.sha256(data_keep).hexdigest(), len(data_keep))
        _, part_bad = cp_c.staging_manager.prepare_artifact_paths("t_bad", 1, "bad.py")
        part_bad.write_bytes(b"incomplete")
        cp_c.store.upsert_artifact_transfer(
            task_id="t_bad", attempt_number=1, dispatch_id="d_bad", artifact_id="bad.py",
            relative_path="bad.py", expected_sha256="b" * 64, expected_length=50,
            total_chunks=2, received_chunk_indices=[0], bytes_written=10,
            temp_path=str(part_bad), status="IN_PROGRESS",
        )
        cp_c.startup()
        assert not part_bad.exists() and tgt_keep.exists() and tgt_keep.read_bytes() == data_keep
        milestones.append("9. All 8 pre-allocation quotas & interrupted partial cleanup preserved committed files")

        # ------------------------------------------------------------------
        # 7. Workstreams G & H + Fail-Closed Scope B & Promotion Gates
        # ------------------------------------------------------------------
        col = ResultCollector()
        c_res = col.collect_and_validate(
            WorkerResultReport(
                task_id="tv",
                attempt_id=1,
                status=WorkerStatus.COMPLETED,
                artifacts={"a.py": "x=1"},
                artifact_hashes={"a.py": hashlib.sha256(b"x=1").hexdigest()},
            ),
            "tv",
            1,
        )
        assert c_res.verification_stage == VerificationStage.ARTIFACT_INTEGRITY_VERIFIED
        report = cp_c.generate_morning_report()
        assert "6-Stage Verification & Evidence Hierarchy" in report
        assert "ARTIFACT_INTEGRITY_VERIFIED" in report
        assert "ARTIFACTS_VERIFIED" not in report
        assert "Base64-encoded JSON" in report
        assert "Operational Event History Summary" in report
        assert "PROMOTION_NOT_AVAILABLE" in report

        try:
            cp_c.request_production_execution(t_res.task_id)
            raise AssertionError("Expected ExecutionBackendUnavailableError")
        except ExecutionBackendUnavailableError:
            pass
        try:
            cp_c.request_canonical_promotion(t_res.task_id)
            raise AssertionError("Expected PromotionNotAvailableError")
        except PromotionNotAvailableError:
            pass
        cp_c.close()
        milestones.append("10. 6-stage taxonomy, operational morning report & fail-closed Scope B/Git gates verified")

        print("\n=== ALL 10 STAGE 0.6.25 DEMO MILESTONES PASSED ===")
        for m in milestones:
            print(f"  [OK] {m}")
        return 0
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
