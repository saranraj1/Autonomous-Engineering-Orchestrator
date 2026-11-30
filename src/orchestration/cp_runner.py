"""Standalone Control Plane OS Process Runner for Crash-Consistency Verification (Stage 0.6.25.1 Workstream B).

Allows external test suites and demonstrations to spawn real independent AEO Control Plane
OS processes (`dispatch-pause`, `recover-reconcile`), pause at any of the 13 critical
crash boundaries, sustain ungraceful `Popen.kill()` (`TerminateProcess`), restart a
separate Control Plane process against the same SQLite database + staging directory,
reconnect surviving workers, reconcile state, and emit structured verification output.

Note: This validates ungraceful OS process termination crash consistency under SQLite
transactions, NOT hardware power-loss disk/fsync durability.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Optional

from src.bridge.messages import (
    AppMessageType,
    DispatchPayload,
    compute_dispatch_digest,
    create_app_frame,
    parse_app_frame,
)
from src.bridge.session_auth import ProtocolAction
from src.bridge.transport import TransportTimeoutError
from src.orchestration.control_plane import AEOControlPlane
from src.orchestration.secure_staging import ArtifactResourceLimits
from src.tasks.lifecycle import ControlPlaneTaskStatus


BOUNDARY_NAMES = (
    "BEFORE_INTENT_COMMIT",
    "AFTER_INTENT_COMMIT",
    "BEFORE_SOCKET_SEND",
    "AFTER_SOCKET_SEND",
    "BEFORE_TRANSMISSION_CONFIRMATION_COMMIT",
    "AFTER_TRANSMISSION_CONFIRMATION_COMMIT",
    "MID_ARTIFACT_TRANSFER",
    "BEFORE_STAGING_COMMIT",
    "AFTER_STAGING_COMMIT",
    "BEFORE_GIT_QUARANTINE_IMPORT",
    "BEFORE_FINAL_RESULT_COMMIT",
    "BEFORE_CANCELLATION_DISPATCH",
    "AFTER_CANCELLATION_ACK",
)


def _atomic_write_json(path: str | Path, payload: dict[str, Any]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(str(tmp), str(p))


def _build_limits(args: argparse.Namespace) -> Optional[ArtifactResourceLimits]:
    if (
        getattr(args, "max_total_bytes_across_staging", None) is None
        and getattr(args, "max_concurrent_partial_transfers", None) is None
    ):
        return None
    lim = ArtifactResourceLimits()
    if args.max_total_bytes_across_staging is not None:
        lim.max_total_bytes_across_staging = int(args.max_total_bytes_across_staging)
    if args.max_concurrent_partial_transfers is not None:
        lim.max_concurrent_partial_transfers = int(args.max_concurrent_partial_transfers)
    return lim


def _load_cap_from_args(args: argparse.Namespace) -> Optional[str]:
    cap_file = getattr(args, "auth_cap_file", "")
    if cap_file:
        p = Path(cap_file)
        if p.exists():
            return p.read_text(encoding="utf-8").strip()
    return None


def _cmd_dispatch_pause(args: argparse.Namespace) -> int:
    current_task_id: Optional[str] = args.task_id or None
    cp_holder: dict[str, AEOControlPlane] = {}

    def _on_boundary(name: str, meta: dict[str, Any]) -> None:
        if name != args.boundary:
            return
        cp_obj = cp_holder["cp"]
        payload = {
            "boundary": name,
            "cp_pid": os.getpid(),
            "task_id": meta.get("task_id") or current_task_id,
            "dispatch_id": meta.get("dispatch_id"),
            "attempt_id": meta.get("attempt_id"),
            "ipc_port": cp_obj.ipc_port,
            "worker_id": cp_obj.active_worker_id,
            "worker_pid": cp_obj.active_worker_pid,
            "timestamp": time.time(),
            "meta": meta,
        }
        _atomic_write_json(args.signal_file, payload)
        # Hold process cleanly in exact boundary state until killed via Popen.kill()
        while True:
            time.sleep(0.25)

    cap_secret = _load_cap_from_args(args)
    cp = AEOControlPlane(
        db_path=args.db_path,
        staging_root=args.staging_root,
        artifact_limits=_build_limits(args),
        boundary_observer=_on_boundary,
        session_capability=cap_secret,
        require_session_auth=bool(getattr(args, "require_session_auth", False) or cap_secret is not None),
    )
    cp_holder["cp"] = cp
    cp.startup()
    port = cp.start_ipc_server()
    _atomic_write_json(
        args.port_file,
        {"port": port, "cp_pid": os.getpid(), "timestamp": time.time()},
    )

    try:
        cp.wait_for_worker_registration(timeout=args.worker_wait_timeout, start_watchdog=True)
        if args.task_id:
            task = cp.store.create_task(args.objective, task_id=args.task_id)
            task = cp.store.transition_task(
                task.task_id,
                ControlPlaneTaskStatus.QUEUED,
                reason="Objective accepted and queued for execution dispatch",
            )
        else:
            task = cp.submit_objective(args.objective)
        current_task_id = task.task_id

        if args.boundary in {"BEFORE_CANCELLATION_DISPATCH", "AFTER_CANCELLATION_ACK"}:
            # Enter live execution, confirm TASK_ACCEPTED + TASK_PROGRESS, then issue cancel_task
            assert cp.worker_transport is not None
            assert cp.active_worker_id is not None
            task = cp.store.transition_task(task.task_id, ControlPlaneTaskStatus.DISPATCHED)
            disp_id = f"disp_{task.task_id}_1"
            dig = compute_dispatch_digest(
                task.task_id, 1, disp_id, task.objective, task.metadata, 300.0
            )
            cp.store.record_dispatch_intent(
                task.task_id, 1, cp.active_worker_id, disp_id, 1, dispatch_digest=dig
            )
            if cp.active_session_id:
                cp.session_authorizer.bind_dispatch(cp.active_session_id, cp.active_worker_id, disp_id)
                cp._persist_session_record(cp.session_authorizer.get_session(cp.active_session_id))
            cp.store.record_transmission_attempted(disp_id)
            cp._send_cp_app_frame(
                msg_type=AppMessageType.TASK_SUBMIT,
                payload_dict=DispatchPayload(
                    dispatch_id=disp_id,
                    task_id=task.task_id,
                    attempt_id=1,
                    objective=task.objective,
                    parameters=task.metadata,
                    timeout_seconds=300.0,
                    dispatch_digest=dig,
                ).to_dict(),
                worker_id=cp.active_worker_id,
                transport=cp.worker_transport,
                stream_id=1,
                action=ProtocolAction.DISPATCH_TASK,
                dispatch_id=disp_id,
            )
            cp.store.record_dispatch_transmitted(disp_id)

            deadline = time.monotonic() + args.worker_wait_timeout
            accepted = False
            progressed = False
            while time.monotonic() < deadline and not (accepted and progressed):
                try:
                    frame, mtype, mpay, _dec = cp._receive_and_authorize_frame(
                        cp.worker_transport, timeout=1.0, worker_id=cp.active_worker_id
                    )
                except TransportTimeoutError:
                    continue
                if mtype == AppMessageType.HEARTBEAT:
                    cp._handle_incoming_heartbeat(mpay, frame.stream_id, frame.sequence_number)
                elif mtype == AppMessageType.TASK_ACCEPTED:
                    accepted = True
                    cp.store.record_attempt_acknowledged(disp_id)
                    cp.store.transition_task(task.task_id, ControlPlaneTaskStatus.RUNNING)
                elif mtype == AppMessageType.TASK_PROGRESS:
                    progressed = True
                    cp.store.record_attempt_progress(disp_id)

            cp.cancel_task(
                task.task_id,
                reason=f"Crash boundary cancel at {args.boundary}",
                confirm_timeout=5.0,
            )

        elif args.boundary == "BEFORE_GIT_QUARANTINE_IMPORT":
            cp.dispatch_task_to_worker_process(task.task_id)
            cp.prepare_git_quarantine(
                task.task_id,
                attempt_id=1,
                quarantine_root=args.quarantine_root or None,
            )

        else:
            cp.dispatch_task_to_worker_process(task.task_id)
    finally:
        cp.close()

    return 0


def _send_close_frame(cp: AEOControlPlane) -> None:
    if cp.worker_transport and not cp.worker_transport.is_closed:
        try:
            cp._send_cp_app_frame(
                msg_type=AppMessageType.CLOSE,
                payload_dict={"reason": "CP2 completed recovery"},
                worker_id=cp.active_worker_id,
                transport=cp.worker_transport,
                stream_id=0,
                action=ProtocolAction.DISPATCH_TASK,
                timeout=2.0,
            )
        except Exception:
            pass


def _cmd_recover_reconcile(args: argparse.Namespace) -> int:
    cap_secret = _load_cap_from_args(args)
    cp2 = AEOControlPlane(
        db_path=args.db_path,
        staging_root=args.staging_root,
        artifact_limits=_build_limits(args),
        session_capability=cap_secret,
        require_session_auth=bool(getattr(args, "require_session_auth", False) or cap_secret is not None),
    )
    try:
        startup_recovery = cp2.startup()
        recovered_tasks: dict[str, Any] = {}
        for t in cp2.store.list_tasks():
            att = cp2.store.get_latest_attempt(t.task_id)
            recovered_tasks[t.task_id] = {
                "status": t.status.value,
                "attempt_count": t.attempt_count,
                "attempt_status": att.status.value if att else None,
                "dispatch_id": att.dispatch_id if att else None,
            }

        quota_after_startup = cp2.staging_manager.get_quota_snapshot()

        if args.port_file:
            port = cp2.start_ipc_server()
            _atomic_write_json(
                args.port_file,
                {"port": port, "cp_pid": os.getpid(), "timestamp": time.time()},
            )
            cp2.wait_for_worker_registration(
                timeout=args.worker_wait_timeout, start_watchdog=True
            )

            # Reconcile uncertain / cancel-uncertain tasks from surviving worker ledger
            cp2.reconcile_with_worker(timeout=args.worker_wait_timeout)
            # Finalize any local un-finalized results (e.g. BEFORE_FINAL_RESULT_COMMIT)
            cp2.reconcile_local_results()

            # Dispatch any recovered QUEUED tasks (pre-transmission boundaries)
            if args.dispatch_if_queued:
                for qt in cp2.store.list_tasks(ControlPlaneTaskStatus.QUEUED):
                    cp2.dispatch_task_to_worker_process(qt.task_id)
        else:
            cp2.reconcile_local_results()

        quarantine_info: Optional[dict[str, Any]] = None
        if args.run_quarantine:
            completed_tasks = cp2.store.list_tasks(ControlPlaneTaskStatus.COMPLETED)
            target_t = (
                cp2.store.get_task(args.task_id)
                if args.task_id
                else (completed_tasks[0] if completed_tasks else None)
            )
            if target_t is not None:
                qres = cp2.prepare_git_quarantine(
                    target_t.task_id,
                    attempt_id=target_t.attempt_count,
                    quarantine_root=args.quarantine_root or None,
                )
                quarantine_info = {
                    "task_id": qres.task_id,
                    "attempt_id": qres.attempt_id,
                    "quarantine_repo_path": str(qres.quarantine_repo_path),
                    "tree_sha": qres.tree_sha,
                    "commit_sha": qres.commit_sha,
                    "blob_count": len(qres.blob_manifest),
                    "is_valid": bool(qres.is_valid),
                }

        _send_close_frame(cp2)

        final_tasks: dict[str, Any] = {}
        for t in cp2.store.list_tasks():
            att = cp2.store.get_latest_attempt(t.task_id)
            res_list = cp2.store.get_task_results(t.task_id)
            res = res_list[-1] if res_list else None
            reqs = cp2.store.get_cancellation_requests(t.task_id)
            final_tasks[t.task_id] = {
                "status": t.status.value,
                "attempt_count": t.attempt_count,
                "result_reference": t.result_reference,
                "error_message": t.error_message,
                "attempt_status": att.status.value if att else None,
                "dispatch_id": att.dispatch_id if att else None,
                "cancel_request_status": reqs[-1].status if reqs else None,
                "result_id": res["result_id"] if res else None,
                "result_validation_status": res["validation_status"] if res else None,
            }

        report_md = cp2.generate_morning_report()
        output = {
            "cp2_pid": os.getpid(),
            "worker_id": cp2.active_worker_id,
            "worker_pid": cp2.active_worker_pid,
            "startup_recovery_count": len(startup_recovery),
            "recovered_tasks": recovered_tasks,
            "final_tasks": final_tasks,
            "quota_after_startup": quota_after_startup,
            "quota_after_reconcile": cp2.staging_manager.get_quota_snapshot(),
            "quarantine": quarantine_info,
            "morning_report": report_md,
        }
        if args.output_json:
            _atomic_write_json(args.output_json, output)
        print(json.dumps(output))
        return 0
    finally:
        cp2.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="AEO Control Plane Subprocess Runner")
    sub = parser.add_subparsers(dest="command", required=True)

    p_dp = sub.add_parser("dispatch-pause", help="Run CP1 until reaching target crash boundary")
    p_dp.add_argument("--db-path", required=True)
    p_dp.add_argument("--staging-root", required=True)
    p_dp.add_argument("--port-file", required=True)
    p_dp.add_argument("--boundary", required=True, choices=list(BOUNDARY_NAMES))
    p_dp.add_argument("--signal-file", required=True)
    p_dp.add_argument("--objective", default="Stage 0.6.25.1 live CP kill boundary test")
    p_dp.add_argument("--task-id", default="")
    p_dp.add_argument("--quarantine-root", default="")
    p_dp.add_argument("--worker-wait-timeout", type=float, default=15.0)
    p_dp.add_argument("--max-total-bytes-across-staging", type=int, default=None)
    p_dp.add_argument("--max-concurrent-partial-transfers", type=int, default=None)
    p_dp.add_argument("--auth-cap-file", default="")
    p_dp.add_argument("--require-session-auth", action="store_true")

    p_rr = sub.add_parser("recover-reconcile", help="Restart CP2, reconnect worker, reconcile and report")
    p_rr.add_argument("--db-path", required=True)
    p_rr.add_argument("--staging-root", required=True)
    p_rr.add_argument("--port-file", default="")
    p_rr.add_argument("--task-id", default="")
    p_rr.add_argument("--quarantine-root", default="")
    p_rr.add_argument("--run-quarantine", action="store_true")
    p_rr.add_argument("--no-dispatch-if-queued", dest="dispatch_if_queued", action="store_false")
    p_rr.set_defaults(dispatch_if_queued=True)
    p_rr.add_argument("--worker-wait-timeout", type=float, default=15.0)
    p_rr.add_argument("--output-json", default="")
    p_rr.add_argument("--max-total-bytes-across-staging", type=int, default=None)
    p_rr.add_argument("--max-concurrent-partial-transfers", type=int, default=None)
    p_rr.add_argument("--auth-cap-file", default="")
    p_rr.add_argument("--require-session-auth", action="store_true")

    args = parser.parse_args()
    if args.command == "dispatch-pause":
        sys.exit(_cmd_dispatch_pause(args))
    elif args.command == "recover-reconcile":
        sys.exit(_cmd_recover_reconcile(args))


if __name__ == "__main__":
    main()
