"""AEO Control-Plane Orchestrator (Stage 0.6.22 - 0.6.25).

Integrates the hardened control-plane pipeline:
  1. Receives engineering objectives and manages durable SQLite task & attempt lifecycles.
  2. Tracks `INTENT_PERSISTED -> TRANSMISSION_ATTEMPTED -> TRANSMITTED -> ACKNOWLEDGED`
     with deterministic `dispatch_digest` and recoverable `dispatch_id` identity.
  3. Runs local loopback (`127.0.0.1`) IPC server over 24-byte `BridgeFrame` framing.
  4. Enforces truthful cancellation (`CANCEL_REQUESTED -> CANCEL_DELIVERED -> CANCEL_ACKNOWLEDGED -> CANCELLED`
     or `CANCEL_OUTCOME_UNKNOWN` / `COMPLETED` on race).
  5. Operates a monotonic heartbeat watchdog (`HeartbeatWatchdog`) with background thread monitoring.
  6. Enforces SQLite result idempotency, conflict detection, and stale/late result rejection.
  7. Enforces bounded artifact resource limits pre-allocation and safe partial-transfer recovery/cleanup.
  8. Exposes deterministic boundary fault-injection hooks (disabled by default) and quarantined Git import.
  9. Fails closed on unauthorized operations (`EXECUTION_BACKEND_UNAVAILABLE`, `PROMOTION_NOT_AVAILABLE`).
"""

from __future__ import annotations

import base64
import collections
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from src.bridge.fault_injection import (
    ENV_FAULT_CONFIG,
    ENV_FAULT_STATE_FILE,
    FaultCheckpoint,
    FaultInjector,
    PersistenceFaultCheckpoint,
)
from src.bridge.messages import (
    AppMessageType,
    ApplicationProtocolError,
    ArtifactChunkPayload,
    AuthChallengePayload,
    AuthRejectedPayload,
    AuthResponsePayload,
    CancellationAckPayload,
    CancellationRequestPayload,
    CancellationResponsePayload,
    DispatchPayload,
    DispatchRejectedPayload,
    HeartbeatPayload,
    ResultAckPayload,
    WorkerStateQueryPayload,
    WorkerStateResponsePayload,
    compute_dispatch_digest,
    compute_result_digest,
    create_app_frame,
    parse_app_frame,
)
from src.bridge.session_auth import (
    AuthorizationDecision,
    IpcSessionRecord,
    ProtocolAction,
    SessionAuthenticationError,
    SessionAuthorizationError,
    SessionAuthorizer,
    SessionRole,
    SessionState,
    authorize_control_plane_action,
    sanitize_secret_free,
    sign_message_payload,
)
from src.bridge.protocol import (
    BridgeFrame,
    FrameFlags,
    FrameType,
    SequenceAction,
    StreamSequenceTracker,
    decode_frame,
    encode_frame,
)
from src.bridge.transport import (
    BridgeTransportServer,
    FrameTransport,
    TransportClosedError,
    TransportTimeoutError,
)
from src.observability.metrics import (
    OperationalMetricsRegistry,
    get_process_resource_usage,
)
from src.persistence.durability import (
    DatabaseDurabilityError,
    check_sqlite_integrity,
    checkpoint_wal,
    verify_sqlite_file_header,
)
from src.orchestration.secure_staging import (
    ArtifactResourceLimits,
    CaseCollisionError,
    PathTraversalError,
    ReparsePointDetectedError,
    ResourceQuotaExceededError,
    SecureStagingManager,
    StagingError,
    sanitize_artifact_path,
)
from src.orchestration.watchdog import (
    HeartbeatWatchdog,
    WatchdogConfig,
    WorkerHealthRecord,
    WorkerHealthState,
)
from src.reporting.morning_report import MorningReportGenerator
from src.runtime.simulated_worker import SimulatedWorker
from src.runtime.worker_interface import (
    TaskExecutionSpec,
    WorkerInterface,
    WorkerProgressEvent,
    WorkerResultReport,
    WorkerStatus,
)
from src.tasks.lifecycle import (
    AttemptStatus,
    ControlPlaneTask,
    ControlPlaneTaskStatus,
    RecoveryRecord,
    ResultIngestionDecision,
    TaskAttempt,
    TaskLifecycleStore,
    utc_now_iso,
)
from src.verification.provenance import (
    ProvenanceEntityType,
    ProvenanceError,
    ProvenanceVerificationReport,
    VERIFICATION_STAGE_ORDER,
)
from src.verification.result_collector import (
    EvidenceLevel,
    ResultCollector,
    ResultValidationStatus,
    StructuredTaskResult,
    VerificationStage,
)
from src.worktree.git_plumbing import (
    QuarantineGitImporter,
    QuarantineImportResult,
)


class ExecutionBackendUnavailableError(Exception):
    """Raised when an unauthorized or unprovisioned production execution backend is requested."""


class PromotionNotAvailableError(Exception):
    """Raised when canonical repository promotion is requested while locked/unprovisioned."""


class StagedArtifactCorruptionError(StagingError):
    """Raised when reassembled artifact hash fails verification against wire manifest or conflicts."""


class AEOControlPlane:
    """The central orchestrator for the AEO Control Plane."""

    def __init__(
        self,
        db_path: str = ":memory:",
        staging_root: str = "scratch/staging",
        *,
        artifact_limits: Optional[ArtifactResourceLimits] = None,
        watchdog_config: Optional[WatchdogConfig] = None,
        fault_injector: Optional[FaultInjector] = None,
        boundary_observer: Optional[Callable[[str, dict[str, Any]], None]] = None,
        session_capability: Optional[str | bytes] = None,
        require_session_auth: Optional[bool] = None,
        session_ttl_seconds: float = 3600.0,
        allow_legacy_unauthenticated: bool = True,
        metrics: Optional[OperationalMetricsRegistry] = None,
    ) -> None:
        self.db_path = db_path
        if self.db_path != ":memory:" and Path(self.db_path).exists():
            verify_sqlite_file_header(self.db_path)

        self.staging_root = Path(staging_root).resolve()
        self.worker_state_dir = self.staging_root.parent / "worker_state"
        self.fault_injector = fault_injector or FaultInjector(enabled=False)
        self.staging_manager = SecureStagingManager(
            self.staging_root, limits=artifact_limits, fault_injector=self.fault_injector
        )
        self.metrics = metrics or OperationalMetricsRegistry()
        self.boundary_observer = boundary_observer

        self._conn = sqlite3.connect(self.db_path)
        self.store = TaskLifecycleStore(
            self._conn,
            fault_injector=self.fault_injector,
            metrics=self.metrics,
        )
        self.validator = ResultCollector()
        self.reporter = MorningReportGenerator(self.store)
        self._stream_trackers: dict[int, StreamSequenceTracker] = {}
        self._stream_counter: int = 1

        # Workstream A: Centralized IPC Session Auth & Policy Enforcer
        self._allow_legacy_unauthenticated = bool(allow_legacy_unauthenticated)
        eff_require_auth = (
            bool(require_session_auth)
            if require_session_auth is not None
            else bool(session_capability is not None or (not self._allow_legacy_unauthenticated))
        )
        self.session_authorizer = SessionAuthorizer(
            capability=session_capability,
            require_auth=eff_require_auth,
            session_ttl_seconds=session_ttl_seconds,
        )
        for persisted_sess in self.store.list_ipc_sessions():
            self.session_authorizer.hydrate_persisted_session(persisted_sess)

        # Watchdog & buffered health persistence (avoids cross-thread SQLite ProgrammingError)
        self._health_lock = threading.Lock()
        self._pending_health_updates: Deque[
            tuple[WorkerHealthRecord, Optional[WorkerHealthState], WorkerHealthState, str]
        ] = collections.deque()
        self.watchdog = HeartbeatWatchdog(
            config=watchdog_config,
            on_state_change=self._on_worker_health_change,
        )

        # IPC Transport Server & Connected Worker state
        self.ipc_server: Optional[BridgeTransportServer] = None
        self.ipc_port: Optional[int] = None
        self.worker_transport: Optional[FrameTransport] = None
        self._worker_transports: dict[str, FrameTransport] = {}
        self._worker_capabilities: dict[str, dict[str, Any]] = {}
        self._worker_sessions: dict[str, str] = {}
        self.active_session_id: Optional[str] = None
        self.active_worker_id: Optional[str] = None
        self.active_worker_pid: Optional[int] = None
        self._worker_process: Optional[subprocess.Popen] = None
        self._ephemeral_cap_file: Optional[Path] = None
        self._worker_spawn_mono: Optional[int] = None
        self.last_heartbeat_time: float = time.monotonic()
        self.heartbeat_timeout: float = 30.0
        self._cp_seq: int = 10

    def _notify_boundary(self, name: str, metadata: Optional[dict[str, Any]] = None) -> None:
        if self.boundary_observer is not None:
            self.boundary_observer(name, dict(metadata or {}))

    def _trigger_boundary(
        self, checkpoint: FaultCheckpoint, metadata: Optional[dict[str, Any]] = None
    ) -> None:
        ctx = dict(metadata or {})
        self.fault_injector.maybe_trigger(checkpoint, ctx)
        self._notify_boundary(checkpoint.value, ctx)

    def _persist_session_record(self, rec: Optional[IpcSessionRecord]) -> None:
        if rec is None:
            return
        if self.fault_injector is not None and self.fault_injector.enabled:
            self.fault_injector.maybe_trigger(
                PersistenceFaultCheckpoint.SESSION_STATE_SAVE,
                {"session_id": rec.session_id, "worker_id": rec.worker_id},
            )
        self.store.upsert_ipc_session(rec.to_public_dict())

    def get_active_capability_secret(self) -> Optional[str]:
        """Returns configured hex capability only for explicitly authorized worker bootstrap."""
        return self.session_authorizer.export_capability_hex()

    @staticmethod
    def _map_msg_to_action(msg_type: AppMessageType) -> ProtocolAction:
        mapping = {
            AppMessageType.HELLO: ProtocolAction.CREATE_SESSION,
            AppMessageType.AUTH_RESPONSE: ProtocolAction.CREATE_SESSION,
            AppMessageType.HEARTBEAT: ProtocolAction.SEND_HEARTBEAT,
            AppMessageType.TASK_ACCEPTED: ProtocolAction.ACCEPT_DISPATCH,
            AppMessageType.DISPATCH_REJECTED: ProtocolAction.SEND_DISPATCH_REJECTED,
            AppMessageType.TASK_PROGRESS: ProtocolAction.SEND_PROGRESS,
            AppMessageType.ARTIFACT_CHUNK: ProtocolAction.STREAM_ARTIFACT,
            AppMessageType.TASK_RESULT: ProtocolAction.SUBMIT_RESULT,
            AppMessageType.TASK_ERROR: ProtocolAction.SEND_TASK_ERROR,
            AppMessageType.TASK_CANCEL_ACK: ProtocolAction.SEND_CANCEL_ACK,
            AppMessageType.TASK_CANCELLED: ProtocolAction.SEND_CANCELLED,
            AppMessageType.WORKER_STATE_RESPONSE: ProtocolAction.SEND_WORKER_STATE_RESPONSE,
        }
        return mapping.get(msg_type, ProtocolAction.DISPATCH_TASK)

    def _send_cp_app_frame(
        self,
        msg_type: AppMessageType,
        payload_dict: dict[str, Any],
        *,
        worker_id: Optional[str] = None,
        transport: Optional[FrameTransport] = None,
        stream_id: int = 0,
        sequence_number: Optional[int] = None,
        flags: FrameFlags = FrameFlags.NONE,
        action: ProtocolAction = ProtocolAction.DISPATCH_TASK,
        dispatch_id: Optional[str] = None,
        timeout: float = 2.0,
    ) -> None:
        target_wid = worker_id or self.active_worker_id
        tr = transport or (
            (self._worker_transports.get(target_wid) if target_wid else None)
            or self.worker_transport
        )
        if tr is None:
            raise TransportClosedError("No active worker IPC transport")

        cp_decision = authorize_control_plane_action(
            self.session_authorizer, action, dispatch_id=dispatch_id
        )
        if not cp_decision.allowed:
            self.metrics.inc_counter("failed_authz_attempts_total")
            raise SessionAuthorizationError(
                cp_decision.reason,
                error_code=cp_decision.error_code,
                dispatch_id=dispatch_id,
            )

        seq = self._next_cp_seq() if sequence_number is None else int(sequence_number)
        out_payload = dict(payload_dict)
        sid = (self._worker_sessions.get(target_wid) if target_wid else None) or self.active_session_id
        rec = self.session_authorizer.get_session(sid) if sid else None
        if rec is not None and rec.authenticated and rec.session_key:
            out_payload = sign_message_payload(
                rec.session_key,
                session_id=rec.session_id,
                msg_type=msg_type.name,
                auth_seq=rec.next_tx_auth_seq(),
                stream_id=stream_id,
                wire_seq=seq,
                payload=out_payload,
                capability_id=rec.capability_id,
            )
            self._persist_session_record(rec)

        frame = create_app_frame(
            msg_type=msg_type,
            payload_dict=out_payload,
            stream_id=stream_id,
            sequence_number=seq,
            flags=flags,
        )
        tr.send_frame(frame, timeout=timeout)

    def _receive_and_authorize_frame(
        self,
        transport: FrameTransport,
        *,
        timeout: float = 10.0,
        worker_id: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> tuple[BridgeFrame, AppMessageType, dict[str, Any], AuthorizationDecision]:
        frame = transport.receive_frame(timeout=timeout)
        msg_type, payload = parse_app_frame(frame)
        target_wid = worker_id or self.active_worker_id
        sid = session_id or (
            self._worker_sessions.get(target_wid) if target_wid else None
        ) or self.active_session_id
        action = self._map_msg_to_action(msg_type)
        decision = self.session_authorizer.authorize_action(
            session_id=sid,
            action=action,
            msg_type=msg_type.name,
            payload=payload,
            stream_id=frame.stream_id,
            wire_seq=frame.sequence_number,
            dispatch_id=payload.get("dispatch_id"),
            claimed_worker_id=payload.get("worker_id"),
        )
        if not decision.allowed:
            cap_secret = self.session_authorizer.export_capability_hex()
            safe_reason = sanitize_secret_free(decision.reason, cap_secret)
            is_auth = decision.error_code in {
                "INVALID_AUTH",
                "UNAUTHENTICATED_CLIENT",
                "INVALID_SESSION",
                "REPLAY_OR_OUT_OF_ORDER",
                "SESSION_EXPIRED",
                "SESSION_INVALIDATED",
            }
            self.metrics.inc_counter(
                "failed_auth_attempts_total" if is_auth else "failed_authz_attempts_total"
            )
            self.store.record_operational_event(
                category="SECURITY",
                event_type="IPC_AUTH_DENIED" if is_auth else "IPC_AUTHZ_DENIED",
                summary=safe_reason,
                dispatch_id=payload.get("dispatch_id"),
                worker_id=target_wid,
                details={
                    "error_code": decision.error_code,
                    "action": action.value,
                    "role": decision.role.value,
                    "session_id": sid,
                },
            )
            if is_auth:
                raise SessionAuthenticationError(safe_reason, error_code=decision.error_code)
            raise SessionAuthorizationError(
                safe_reason,
                error_code=decision.error_code,
                session_id=sid,
                dispatch_id=payload.get("dispatch_id"),
            )
        rec = self.session_authorizer.get_session(sid) if sid else None
        if rec is not None:
            self._persist_session_record(rec)
        return frame, msg_type, payload, decision

    def send_result_ack(
        self, dispatch_ids: list[str], worker_id: Optional[str] = None
    ) -> bool:
        """Sends durable RESULT_ACK so worker may safely compact reconciled entries."""
        ids = [str(d) for d in dispatch_ids if d]
        if not ids:
            return False
        target_wid = worker_id or self.active_worker_id
        transport = (
            self._worker_transports.get(target_wid) if target_wid else None
        ) or self.worker_transport
        if transport is None:
            return False
        wid = target_wid or self.active_worker_id or "unknown-worker"
        ack = ResultAckPayload(worker_id=wid, dispatch_ids=ids, acknowledged_at=time.time())
        try:
            self._send_cp_app_frame(
                msg_type=AppMessageType.RESULT_ACK,
                payload_dict=ack.to_dict(),
                worker_id=wid,
                transport=transport,
                stream_id=0,
                action=ProtocolAction.SEND_RESULT_ACK,
                dispatch_id=ids[0],
                timeout=2.0,
            )
            return True
        except Exception:
            return False

    def _next_cp_seq(self) -> int:
        s = self._cp_seq
        self._cp_seq = (self._cp_seq + 1) & 0xFFFFFFFF
        return s

    def _on_worker_health_change(
        self,
        record: WorkerHealthRecord,
        old_state: Optional[WorkerHealthState],
        new_state: WorkerHealthState,
        reason: str,
    ) -> None:
        with self._health_lock:
            self._pending_health_updates.append((record, old_state, new_state, reason))

    def sync_worker_health(self) -> None:
        """Flushes pending watchdog health transitions safely into durable SQLite on CP thread."""
        with self._health_lock:
            items = list(self._pending_health_updates)
            self._pending_health_updates.clear()
        for rec, old_state, new_state, reason in items:
            self.store.record_worker_health(
                rec.worker_id,
                new_state.value,
                last_heartbeat_at=rec.last_heartbeat_wall,
                last_heartbeat_mono=rec.last_heartbeat_mono,
                missed_heartbeats=rec.missed_heartbeats,
                active_task_id=rec.active_task_id,
                active_dispatch_id=rec.active_dispatch_id,
                details={"reason": reason, "reconnection_count": rec.reconnection_count},
            )
            self.store.record_operational_event(
                category="WATCHDOG",
                event_type=f"WORKER_{new_state.value}",
                summary=reason,
                task_id=rec.active_task_id,
                dispatch_id=rec.active_dispatch_id,
                worker_id=rec.worker_id,
                details={
                    "old_state": old_state.value if old_state else None,
                    "new_state": new_state.value,
                    "missed_heartbeats": rec.missed_heartbeats,
                },
            )

    def _cleanup_ephemeral_cap_file(self) -> None:
        p = self._ephemeral_cap_file
        if p is not None:
            try:
                if p.exists():
                    p.unlink()
            except Exception:
                pass
            self._ephemeral_cap_file = None

    def startup(self, reconcile_to_unknown: bool = False) -> list[RecoveryRecord]:
        """Performs control-plane startup routines including crash recovery and partial cleanup."""
        t0 = time.monotonic_ns()
        self.store.verify_integrity()
        with self.metrics.measure_ms("cp_recovery_duration_ms"):
            records = self.store.recover_interrupted_tasks(reconcile_to_unknown=reconcile_to_unknown)
        if records:
            self.metrics.inc_counter("recovery_attempts_total", len(records))
        # Recover / clean orphaned .partial_* temp files without disturbing committed artifacts
        self.staging_manager.cleanup_partial_files(preserve_committed=True)
        self.sync_worker_health()
        elapsed_ms = (time.monotonic_ns() - t0) / 1_000_000.0
        self.metrics.observe("cp_startup_duration_ms", elapsed_ms)
        return records

    def recover_and_cleanup_partial_transfers(self, max_age_seconds: Optional[float] = None) -> dict[str, int]:
        """Sweeps incomplete partial staging files while keeping committed artifacts safe."""
        return self.staging_manager.cleanup_partial_files(
            max_age_seconds=max_age_seconds,
            preserve_committed=True,
        )

    # --- IPC Server & Worker Management ---
    def start_ipc_server(self, port: int = 0) -> int:
        """Initializes the local loopback IPC server. Binds to an ephemeral port if port=0."""
        self.ipc_server = BridgeTransportServer(host="127.0.0.1", port=port)
        self.ipc_port = self.ipc_server.port
        return self.ipc_port

    def wait_for_worker_registration(
        self,
        timeout: float = 10.0,
        start_watchdog: bool = False,
    ) -> str:
        """Accepts incoming worker connection, executes authenticated or legacy HELLO handshake."""
        if not self.ipc_server:
            raise RuntimeError("IPC server has not been started. Call start_ipc_server() first.")

        reg_start_ns = time.monotonic_ns()
        tr = self.ipc_server.accept(timeout=timeout)
        try:
            frame = tr.receive_frame(timeout=timeout)
            msg_type, payload = parse_app_frame(frame)
        except Exception:
            tr.close()
            raise

        if msg_type != AppMessageType.HELLO:
            tr.close()
            raise ApplicationProtocolError(f"Expected HELLO handshake frame, got {msg_type.name}")

        wid = str(payload.get("worker_id") or "unknown-worker")
        caps = dict(payload.get("capabilities") or {})
        claimed_pid = caps.get("pid")
        is_reconnect = bool(payload.get("reconnect") or payload.get("previous_session_id"))
        prev_sid = payload.get("previous_session_id")
        if is_reconnect:
            self.metrics.inc_counter("reconnect_attempts_total")

        auth_requested = bool(payload.get("auth_requested"))
        require_auth = self.session_authorizer.require_auth or auth_requested

        if require_auth:
            if not self.session_authorizer.has_capability:
                rej = AuthRejectedPayload(
                    error_code="CAPABILITY_NOT_CONFIGURED",
                    reason="Control Plane has no active session capability configured",
                    worker_id=wid,
                )
                try:
                    tr.send_frame(
                        create_app_frame(
                            msg_type=AppMessageType.AUTH_REJECTED,
                            payload_dict=rej.to_dict(),
                            stream_id=frame.stream_id,
                            sequence_number=self._next_cp_seq(),
                        ),
                        timeout=timeout,
                    )
                finally:
                    tr.close()
                self.metrics.inc_counter("failed_auth_attempts_total")
                raise SessionAuthenticationError(rej.reason, error_code=rej.error_code)

            if not is_reconnect:
                self.session_authorizer.invalidate_worker_sessions(
                    wid, reason="Fresh worker registration superseded prior sessions"
                )

            try:
                challenge_dict = self.session_authorizer.create_challenge(
                    worker_id=wid,
                    client_nonce=str(payload.get("client_nonce") or ""),
                    is_reconnect=is_reconnect,
                    previous_session_id=prev_sid,
                    claimed_pid=claimed_pid,
                )
                tr.send_frame(
                    create_app_frame(
                        msg_type=AppMessageType.AUTH_CHALLENGE,
                        payload_dict=challenge_dict,
                        stream_id=frame.stream_id,
                        sequence_number=self._next_cp_seq(),
                    ),
                    timeout=timeout,
                )
                resp_frame = tr.receive_frame(timeout=timeout)
                resp_type, resp_payload = parse_app_frame(resp_frame)
                if resp_type != AppMessageType.AUTH_RESPONSE:
                    raise SessionAuthenticationError(
                        f"Expected AUTH_RESPONSE after AUTH_CHALLENGE, got {resp_type.name}",
                        error_code="HANDSHAKE_PROTOCOL_ERROR",
                    )
                AuthResponsePayload.from_dict(resp_payload)
                session_rec, ack_extra = self.session_authorizer.verify_challenge_response(resp_payload)
            except (SessionAuthenticationError, SessionAuthorizationError, ApplicationProtocolError) as auth_err:
                self.metrics.inc_counter("failed_auth_attempts_total")
                err_code = getattr(auth_err, "error_code", "AUTH_FAILED")
                safe_msg = sanitize_secret_free(str(auth_err), self.session_authorizer.export_capability_hex())
                rej = AuthRejectedPayload(error_code=err_code, reason=safe_msg, worker_id=wid)
                try:
                    tr.send_frame(
                        create_app_frame(
                            msg_type=AppMessageType.AUTH_REJECTED,
                            payload_dict=rej.to_dict(),
                            stream_id=frame.stream_id,
                            sequence_number=self._next_cp_seq(),
                        ),
                        timeout=2.0,
                    )
                except Exception:
                    pass
                tr.close()
                self.store.record_operational_event(
                    category="SECURITY",
                    event_type="IPC_AUTH_DENIED",
                    summary=safe_msg,
                    worker_id=wid,
                    details={"error_code": err_code, "is_reconnect": is_reconnect},
                )
                raise

            if prev_sid:
                self._persist_session_record(self.session_authorizer.get_session(str(prev_sid)))
            self._persist_session_record(session_rec)
            self._cleanup_ephemeral_cap_file()
        else:
            if not is_reconnect:
                self.session_authorizer.invalidate_worker_sessions(
                    wid, reason="Fresh legacy worker registration"
                )
            session_rec = self.session_authorizer.register_legacy_session(
                wid, claimed_pid=claimed_pid
            )
            self._persist_session_record(session_rec)
            ack_extra = {
                "session_id": session_rec.session_id,
                "role": session_rec.role.value,
                "authenticated": False,
                "reconnected": False,
            }
            self.store.record_operational_event(
                category="SECURITY",
                event_type="LEGACY_UNAUTHENTICATED_SESSION_WARNING",
                summary=f"Legacy unauthenticated worker '{wid}' registered (session={session_rec.session_id})",
                worker_id=wid,
                details={"session_id": session_rec.session_id, "role": session_rec.role.value},
            )

        self.worker_transport = tr
        self.active_worker_id = wid
        self.active_worker_pid = claimed_pid
        self.active_session_id = session_rec.session_id
        self._worker_transports[wid] = tr
        self._worker_sessions[wid] = session_rec.session_id
        self._worker_capabilities[wid] = caps
        self.last_heartbeat_time = time.monotonic()

        self.store.provenance.append_event(
            entity_type=ProvenanceEntityType.WORKER_SESSION,
            entity_id=session_rec.session_id,
            actor="CONTROL_PLANE",
            session_id=session_rec.session_id,
            payload={
                **session_rec.to_public_dict(),
                "worker_id": wid,
            },
        )

        self.watchdog.register_worker(wid)
        if start_watchdog and not self.watchdog.is_running:
            self.watchdog.start()
        self.sync_worker_health()

        # Send HELLO_ACK (signed by server session_key when authenticated)
        ack_payload = {
            "status": "REGISTERED",
            "worker_id": wid,
            "timestamp": time.time(),
            **ack_extra,
        }
        self._send_cp_app_frame(
            msg_type=AppMessageType.HELLO_ACK,
            payload_dict=ack_payload,
            worker_id=wid,
            transport=tr,
            stream_id=frame.stream_id,
            sequence_number=0,
            action=ProtocolAction.CREATE_SESSION,
            timeout=timeout,
        )

        self.metrics.observe(
            "worker_registration_latency_ms",
            (time.monotonic_ns() - reg_start_ns) / 1_000_000.0,
        )
        if self._worker_spawn_mono is not None:
            self.metrics.observe(
                "worker_startup_latency_ms",
                (time.monotonic_ns() - self._worker_spawn_mono) / 1_000_000.0,
            )
            self._worker_spawn_mono = None
        return wid

    def spawn_worker_process(
        self,
        worker_id: str = "worker-proc-01",
        mode: str = "SUCCESS",
        oneshot: bool = True,
        max_tasks: Optional[int] = None,
        state_dir: Optional[str | Path] = None,
        heartbeat_interval: float = 0.4,
        step_delay: float = 0.05,
        propagate_faults: bool = True,
        *,
        max_ledger_entries: Optional[int] = None,
        max_tombstones: Optional[int] = None,
        tombstone_ttl_seconds: Optional[float] = None,
        reconnect: bool = False,
        reconnect_delay: float = 0.1,
        port_file: Optional[str | Path] = None,
        require_session_auth: Optional[bool] = None,
    ) -> subprocess.Popen:
        """Launches a separate worker OS process configured to connect to this control plane."""
        if not self.ipc_port and not port_file:
            raise RuntimeError("Cannot spawn worker before starting IPC server.")

        eff_state_dir = Path(state_dir) if state_dir is not None else self.worker_state_dir
        eff_state_dir.mkdir(parents=True, exist_ok=True)

        use_auth = (
            bool(require_session_auth)
            if require_session_auth is not None
            else bool(
                self.session_authorizer.require_auth
                or self.session_authorizer.has_capability
                or (not self._allow_legacy_unauthenticated)
            )
        )
        if use_auth and not self.session_authorizer.has_capability:
            self.session_authorizer.configure_capability(
                secrets.token_hex(32), require_auth=True
            )

        cap_hex = self.session_authorizer.export_capability_hex()
        cap_file_path: Optional[Path] = None
        if use_auth and cap_hex:
            cap_file_path = (eff_state_dir / f".cap_{uuid.uuid4().hex[:12]}.secret").resolve()
            cap_file_path.write_text(cap_hex, encoding="utf-8")
            try:
                os.chmod(cap_file_path, 0o600)
            except Exception:
                pass
            self._ephemeral_cap_file = cap_file_path

        cmd = [
            sys.executable,
            "-m",
            "src.runtime.worker_process",
            "--port",
            str(self.ipc_port or 0),
            "--worker-id",
            worker_id,
            "--mode",
            mode,
            "--state-dir",
            str(eff_state_dir),
            "--heartbeat-interval",
            str(heartbeat_interval),
            "--step-delay",
            str(step_delay),
        ]
        if cap_file_path is not None:
            cmd.extend(["--auth-cap-file", str(cap_file_path), "--require-session-auth"])
        if max_tasks is not None:
            cmd.extend(["--max-tasks", str(max_tasks)])
        if max_ledger_entries is not None:
            cmd.extend(["--max-ledger-entries", str(max_ledger_entries)])
        if max_tombstones is not None:
            cmd.extend(["--max-tombstones", str(max_tombstones)])
        if tombstone_ttl_seconds is not None:
            cmd.extend(["--tombstone-ttl-seconds", str(tombstone_ttl_seconds)])
        if port_file is not None:
            cmd.extend(["--port-file", str(port_file)])
        if reconnect:
            cmd.append("--reconnect")
            cmd.extend(["--reconnect-delay", str(reconnect_delay)])
        if oneshot:
            cmd.append("--oneshot")

        env = dict(os.environ)
        env["PYTHONPATH"] = str(Path.cwd())
        if propagate_faults and self.fault_injector.enabled:
            env[ENV_FAULT_CONFIG] = self.fault_injector.to_env_json()
            if self.fault_injector.state_file:
                env[ENV_FAULT_STATE_FILE] = self.fault_injector.state_file
        else:
            env.pop(ENV_FAULT_CONFIG, None)

        self._worker_spawn_mono = time.monotonic_ns()
        self._worker_process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(Path.cwd()),
            env=env,
        )
        return self._worker_process

    # --- Core Task Submission & Ingestion ---
    def submit_objective(
        self,
        objective: str,
        metadata: Optional[dict[str, Any]] = None,
        max_attempts: int = 3,
    ) -> ControlPlaneTask:
        """Accepts an engineering objective, registers a persistent task, and queues it."""
        obj_id = f"obj_{uuid.uuid4().hex[:12]}"
        plan_id = f"plan_{uuid.uuid4().hex[:12]}"
        meta = dict(metadata or {})
        meta.setdefault("objective_id", obj_id)
        meta.setdefault("plan_id", plan_id)

        obj_ev = self.store.provenance.append_event(
            entity_type=ProvenanceEntityType.OBJECTIVE,
            entity_id=obj_id,
            actor="CONTROL_PLANE",
            payload={"objective": objective, "max_attempts": max_attempts},
        )
        plan_ev = self.store.provenance.append_event(
            entity_type=ProvenanceEntityType.PLAN,
            entity_id=plan_id,
            actor="CONTROL_PLANE",
            predecessor_event_id=obj_ev.event_id,
            payload={"objective_id": obj_id, "plan_id": plan_id, "strategy": "SINGLE_TASK_DISPATCH"},
        )

        task = self.store.create_task(
            objective=objective,
            metadata=meta,
            max_attempts=max_attempts,
        )
        self.store.provenance.append_event(
            entity_type=ProvenanceEntityType.TASK,
            entity_id=task.task_id,
            actor="CONTROL_PLANE",
            task_id=task.task_id,
            predecessor_event_id=plan_ev.event_id,
            payload={"task_id": task.task_id, "objective": objective, "plan_id": plan_id},
        )
        queued_task = self.store.transition_task(
            task_id=task.task_id,
            target_status=ControlPlaneTaskStatus.QUEUED,
            reason="Objective accepted and queued for execution dispatch",
        )
        self.metrics.inc_counter("tasks_submitted_total")
        return queued_task

    def _handle_incoming_heartbeat(
        self,
        payload: dict[str, Any],
        stream_id: int,
        seq_num: int,
    ) -> None:
        self.last_heartbeat_time = time.monotonic()
        hb = HeartbeatPayload.from_dict(payload)
        wid = hb.worker_id or self.active_worker_id or "unknown-worker"
        self.watchdog.record_heartbeat(
            wid,
            active_task_id=hb.current_task_id,
            active_dispatch_id=hb.dispatch_id,
            worker_reported_state=hb.state,
        )
        self.metrics.record_worker_heartbeat_tick(wid)
        self.sync_worker_health()
        transport = self._worker_transports.get(wid) or self.worker_transport
        if transport and not transport.is_closed:
            try:
                self._send_cp_app_frame(
                    msg_type=AppMessageType.HEARTBEAT_ACK,
                    payload_dict={"worker_id": wid, "timestamp": time.time()},
                    worker_id=wid,
                    transport=transport,
                    stream_id=stream_id,
                    sequence_number=seq_num,
                    action=ProtocolAction.CREATE_SESSION,
                    timeout=2.0,
                )
            except Exception:
                pass

    def poll_ipc_heartbeats(
        self, max_frames: int = 5, timeout: float = 0.25, worker_id: Optional[str] = None
    ) -> int:
        """Drains pending heartbeat frames from connected worker socket(s) and updates watchdog health."""
        if worker_id is not None:
            tr = self._worker_transports.get(worker_id)
            targets = [(worker_id, tr)] if tr is not None else []
        elif self._worker_transports:
            targets = list(self._worker_transports.items())
        elif self.worker_transport is not None:
            targets = [(self.active_worker_id or "unknown-worker", self.worker_transport)]
        else:
            return 0

        count = 0
        for wid, transport in targets:
            if not transport or transport.is_closed:
                continue
            for _ in range(max_frames):
                try:
                    frame, msg_type, payload, _dec = self._receive_and_authorize_frame(
                        transport, timeout=timeout, worker_id=wid
                    )
                except TransportTimeoutError:
                    break
                except (TransportClosedError, OSError) as e:
                    try:
                        transport.close()
                    except Exception:
                        pass
                    self.watchdog.mark_disconnected(
                        wid,
                        f"Worker IPC transport closed ({e}); heartbeat silence does not confirm process death",
                    )
                    self.sync_worker_health()
                    break
                if msg_type == AppMessageType.HEARTBEAT:
                    self._handle_incoming_heartbeat(payload, frame.stream_id, frame.sequence_number)
                    count += 1
        return count

    def query_worker_state(
        self,
        *,
        task_ids: Optional[list[str]] = None,
        dispatch_ids: Optional[list[str]] = None,
        ack_dispatch_ids: Optional[list[str]] = None,
        worker_id: Optional[str] = None,
        timeout: float = 5.0,
    ) -> WorkerStateResponsePayload:
        """Queries a connected worker's ledger for crash-boundary state reconciliation."""
        target_wid = worker_id or self.active_worker_id
        transport = (
            self._worker_transports.get(target_wid) if target_wid else None
        ) or self.worker_transport
        if not transport or not target_wid:
            raise RuntimeError("No active worker connected over IPC.")

        query_id = f"qry_{uuid.uuid4().hex[:10]}"
        qry = WorkerStateQueryPayload(
            worker_id=target_wid,
            query_id=query_id,
            task_ids=list(task_ids or []),
            dispatch_ids=list(dispatch_ids or []),
            ack_dispatch_ids=list(ack_dispatch_ids or []),
        )
        self._send_cp_app_frame(
            msg_type=AppMessageType.WORKER_STATE_QUERY,
            payload_dict=qry.to_dict(),
            worker_id=target_wid,
            transport=transport,
            stream_id=1,
            action=ProtocolAction.RECONCILE_STATE,
            timeout=timeout,
        )

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            rem = max(0.05, deadline - time.monotonic())
            frame, mtype, mpay, _dec = self._receive_and_authorize_frame(
                transport, timeout=rem, worker_id=target_wid
            )
            if mtype == AppMessageType.HEARTBEAT:
                self._handle_incoming_heartbeat(mpay, frame.stream_id, frame.sequence_number)
                continue
            if mtype == AppMessageType.WORKER_STATE_RESPONSE and mpay.get("query_id") == query_id:
                return WorkerStateResponsePayload.from_dict(mpay)

        raise TransportTimeoutError(f"Timed out waiting for WORKER_STATE_RESPONSE for query '{query_id}'")

    def reconcile_with_worker(
        self,
        task_ids: Optional[list[str]] = None,
        timeout: float = 10.0,
    ) -> list[ControlPlaneTask]:
        """Reconciles OUTCOME_UNKNOWN / CANCEL_OUTCOME_UNKNOWN tasks against the worker's ledger."""
        t0 = time.monotonic_ns()
        candidates = (
            [self.store.get_task(tid) for tid in task_ids]
            if task_ids is not None
            else (
                self.store.list_tasks(ControlPlaneTaskStatus.OUTCOME_UNKNOWN)
                + self.store.list_tasks(ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN)
            )
        )
        target_tasks = [t for t in candidates if t is not None]
        if not target_tasks:
            if self.active_session_id:
                self.session_authorizer.promote_reconnected_session(self.active_session_id)
                self._persist_session_record(self.session_authorizer.get_session(self.active_session_id))
            self.metrics.observe(
                "cp_reconciliation_duration_ms",
                (time.monotonic_ns() - t0) / 1_000_000.0,
            )
            return []

        disp_ids: list[str] = []
        latest_by_task: dict[str, TaskAttempt] = {}
        for t in target_tasks:
            att = self.store.get_latest_attempt(t.task_id)
            if att:
                latest_by_task[t.task_id] = att
                disp_ids.append(att.dispatch_id)

        state_resp = self.query_worker_state(
            task_ids=[t.task_id for t in target_tasks],
            dispatch_ids=disp_ids,
            timeout=timeout,
        )

        reconciled: list[ControlPlaneTask] = []
        for t in target_tasks:
            att = latest_by_task.get(t.task_id)
            if not att:
                continue
            entry = state_resp.entries.get(att.dispatch_id)
            if entry is None:
                if getattr(state_resp, "compaction_horizon_exceeded", False):
                    self.metrics.inc_counter("ledger_compaction_horizon_failures_total")
                    # Worker pruned records past finite retention horizon -> fail closed, never blindly re-queue
                    self.store.record_operational_event(
                        category="RECOVERY",
                        event_type="RECONCILE_HORIZON_EXCEEDED_FAIL_CLOSED",
                        summary=(
                            f"Worker finite retention horizon exceeded for {att.dispatch_id}; "
                            f"failing closed in OUTCOME_UNKNOWN/BLOCKED instead of blind re-queue"
                        ),
                        task_id=t.task_id,
                        attempt_number=att.attempt_number,
                        dispatch_id=att.dispatch_id,
                        worker_id=self.active_worker_id,
                    )
                    updated = self.store.get_task(t.task_id)
                    if updated:
                        reconciled.append(updated)
                    continue

                # Worker truly never saw this dispatch within active horizon -> safe to re-queue
                self.store.record_attempt_completion(
                    dispatch_id=att.dispatch_id,
                    status=AttemptStatus.FAILED,
                    error_message="Reconciled with worker: dispatch_id absent from worker ledger",
                )
                self.store.transition_task(
                    t.task_id,
                    ControlPlaneTaskStatus.QUEUED,
                    reason=f"Worker confirmed dispatch {att.dispatch_id} was never received; re-queued safely",
                )
                self.store.record_operational_event(
                    category="RECOVERY",
                    event_type="RECONCILED_NEVER_RECEIVED",
                    summary=f"Worker confirmed {att.dispatch_id} absent; task re-queued",
                    task_id=t.task_id,
                    attempt_number=att.attempt_number,
                    dispatch_id=att.dispatch_id,
                    worker_id=self.active_worker_id,
                )
                updated = self.store.get_task(t.task_id)
                if updated:
                    reconciled.append(updated)
                continue

            w_state = entry.get("status", "")
            if w_state == "CANCELLED":
                self.store.record_attempt_cancelled(
                    att.dispatch_id,
                    error_message="Reconciled via WORKER_STATE_QUERY: worker confirmed cancellation",
                    cancel_request_id=att.cancel_request_id,
                )
                self.store.transition_task(
                    t.task_id,
                    ControlPlaneTaskStatus.CANCELLED,
                    reason="Reconciled via WORKER_STATE_QUERY: cancellation confirmed",
                )
            elif w_state in {"COMPLETED", "FAILED", "TIMEOUT"} and entry.get("result_payload"):
                rp = dict(entry["result_payload"])
                artifacts_b64 = dict(entry.get("artifacts_b64") or {})
                staged_artifacts: dict[str, str] = {}
                for rel_p, b64_str in artifacts_b64.items():
                    clean_rel = sanitize_artifact_path(rel_p)
                    raw_bytes = base64.b64decode(b64_str.encode("ascii"))
                    staged_artifacts[clean_rel] = self._ensure_staged_artifact_bytes(
                        task_id=t.task_id,
                        attempt_number=att.attempt_number,
                        dispatch_id=att.dispatch_id,
                        rel_path=clean_rel,
                        raw_bytes=raw_bytes,
                        artifact_id=clean_rel,
                    )

                self.process_result_payload(
                    task_id=t.task_id,
                    attempt_number=att.attempt_number,
                    dispatch_id=att.dispatch_id,
                    worker_id=self.active_worker_id or att.worker_id,
                    worker_report_dict=rp,
                    reconstructed_artifacts=staged_artifacts,
                )
                self.store.record_operational_event(
                    category="RECOVERY",
                    event_type="RECONCILED_COMPLETED_FROM_WORKER",
                    summary=f"Recovered completed outcome for {att.dispatch_id} via WORKER_STATE_QUERY without re-execution",
                    task_id=t.task_id,
                    attempt_number=att.attempt_number,
                    dispatch_id=att.dispatch_id,
                    worker_id=self.active_worker_id,
                )
            elif w_state in {"COMPLETED", "FAILED", "TIMEOUT"}:
                # Worker entry was compacted to tombstone (metadata preserved, large payload pruned)
                local_res = self.store.get_task_result_by_dispatch(att.dispatch_id)
                tomb_res_id = entry.get("result_id") or ""
                tomb_res_dig = entry.get("result_digest") or ""
                if (
                    local_res is not None
                    and (not tomb_res_id or local_res["result_id"] == tomb_res_id)
                    and (not tomb_res_dig or local_res["result_digest"] == tomb_res_dig)
                ):
                    rp = json.loads(local_res["payload_json"])
                    manifest = dict(rp.get("artifact_manifest") or rp.get("artifact_hashes") or {})
                    staged_artifacts = self._load_committed_artifacts_for_attempt(
                        t.task_id, att.attempt_number, manifest
                    )
                    self.process_result_payload(
                        task_id=t.task_id,
                        attempt_number=att.attempt_number,
                        dispatch_id=att.dispatch_id,
                        worker_id=self.active_worker_id or att.worker_id,
                        worker_report_dict=rp,
                        reconstructed_artifacts=staged_artifacts,
                    )
                    self.store.record_operational_event(
                        category="RECOVERY",
                        event_type="RECONCILED_COMPACTED_TOMBSTONE_WITH_LOCAL_RESULT",
                        summary=(
                            f"Reconciled compacted worker tombstone {att.dispatch_id} using local "
                            f"persisted task_results and verified staged artifacts"
                        ),
                        task_id=t.task_id,
                        attempt_number=att.attempt_number,
                        dispatch_id=att.dispatch_id,
                        worker_id=self.active_worker_id,
                    )
                else:
                    # Fail closed: tombstone proves worker executed once, but payload is absent locally
                    self.store.transition_task(
                        t.task_id,
                        ControlPlaneTaskStatus.BLOCKED,
                        blocker_reason=(
                            f"Worker tombstone confirms {att.dispatch_id} terminated as {w_state} "
                            f"(execution_count={entry.get('execution_count', 1)}), but full payload "
                            f"was compacted before Control Plane persisted result; manual review required"
                        ),
                    )
                    self.store.record_operational_event(
                        category="RECOVERY",
                        event_type="RECONCILED_COMPACTED_TOMBSTONE_BLOCKED",
                        summary=f"Blocked {att.dispatch_id}: worker tombstone present without recoverable payload",
                        task_id=t.task_id,
                        attempt_number=att.attempt_number,
                        dispatch_id=att.dispatch_id,
                        worker_id=self.active_worker_id,
                    )
            elif w_state in {"ACCEPTED", "EXECUTING"}:
                self.store.record_attempt_acknowledged(att.dispatch_id)
                self.store.transition_task(
                    t.task_id,
                    ControlPlaneTaskStatus.RUNNING,
                    reason=f"Reconciled via WORKER_STATE_QUERY: worker actively executing {att.dispatch_id}",
                )

            updated = self.store.get_task(t.task_id)
            if updated:
                reconciled.append(updated)

        if self.active_session_id:
            self.session_authorizer.promote_reconnected_session(self.active_session_id)
            self._persist_session_record(self.session_authorizer.get_session(self.active_session_id))
        if self.active_worker_id:
            self.watchdog.mark_reconciled(self.active_worker_id, "Post-recovery worker state reconciled")
            self.sync_worker_health()
        self.metrics.observe(
            "cp_reconciliation_duration_ms",
            (time.monotonic_ns() - t0) / 1_000_000.0,
        )
        return reconciled

    def _ensure_staged_artifact_bytes(
        self,
        *,
        task_id: str,
        attempt_number: int,
        dispatch_id: str,
        rel_path: str,
        raw_bytes: bytes,
        artifact_id: Optional[str] = None,
    ) -> str:
        """Idempotently commits artifact bytes or reuses already-committed identical staged file."""
        clean_rel = sanitize_artifact_path(rel_path)
        sha = hashlib.sha256(raw_bytes).hexdigest()
        attempt_dir = self.staging_manager.get_attempt_dir(task_id, attempt_number)

        probe = attempt_dir
        for part in clean_rel.split("/"):
            probe = probe / part
            if probe.exists():
                from src.orchestration.secure_staging import is_reparse_point
                if is_reparse_point(probe):
                    raise ReparsePointDetectedError(f"Reparse point detected in artifact path: {probe}")

        candidate_target = (attempt_dir / clean_rel).resolve()
        if candidate_target.exists() and candidate_target.is_file():
            existing_bytes = candidate_target.read_bytes()
            existing_sha = hashlib.sha256(existing_bytes).hexdigest()
            if len(existing_bytes) == len(raw_bytes) and existing_sha.lower() == sha.lower():
                return existing_bytes.decode("utf-8", errors="replace")

        art_key = clean_rel.lower()
        self.staging_manager.validate_transfer_declaration(
            task_id=task_id,
            attempt_id=attempt_number,
            artifact_key=art_key,
            expected_size=len(raw_bytes),
            total_chunks=1,
            chunk_size=len(raw_bytes),
        )
        committed_ok = False
        try:
            tgt, part = self.staging_manager.prepare_artifact_paths(
                task_id=task_id, attempt_id=attempt_number, rel_path=clean_rel
            )
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(raw_bytes)
            self.staging_manager.commit_artifact(
                part, tgt, expected_sha256=sha, expected_size=len(raw_bytes)
            )
            self.staging_manager.release_active_transfer(
                task_id, attempt_number, art_key, committed_bytes=len(raw_bytes)
            )
            committed_ok = True
            self.store.upsert_artifact_transfer(
                task_id=task_id,
                attempt_number=attempt_number,
                dispatch_id=dispatch_id,
                artifact_id=artifact_id or clean_rel,
                relative_path=clean_rel,
                expected_sha256=sha,
                expected_length=len(raw_bytes),
                total_chunks=1,
                received_chunk_indices=[0],
                bytes_written=len(raw_bytes),
                temp_path=str(part),
                status="COMMITTED",
                committed_path=str(tgt),
            )
        except Exception:
            if not committed_ok:
                self.staging_manager.release_active_transfer(
                    task_id, attempt_number, art_key
                )
            raise
        return raw_bytes.decode("utf-8", errors="replace")

    def _cleanup_aborted_attempt_staging(
        self,
        task_id: str,
        attempt_number: int,
        partial_handles: dict[str, dict[str, Any]],
    ) -> None:
        """Releases uncommitted staging reservations, partial files, and case registrations on abort/error."""
        try:
            self.staging_manager.cleanup_partial_files(
                task_id=task_id, attempt_id=attempt_number, preserve_committed=True
            )
        except Exception:
            pass
        for clean_p in list(partial_handles.keys()):
            try:
                self.staging_manager.rollback_registered_path(task_id, attempt_number, clean_p)
            except Exception:
                pass

    def _load_committed_artifacts_for_attempt(
        self,
        task_id: str,
        attempt_number: int,
        artifact_manifest: dict[str, str],
    ) -> dict[str, str]:
        """Reads and integrity-verifies already-committed staged artifacts on disk for an attempt."""
        from src.orchestration.secure_staging import StagingEscapeError, is_reparse_point

        attempt_dir = self.staging_manager.get_attempt_dir(task_id, attempt_number)
        loaded: dict[str, str] = {}
        for rel_p, expected_sha in artifact_manifest.items():
            clean_rel = sanitize_artifact_path(rel_p)
            probe = attempt_dir
            for part in clean_rel.split("/"):
                probe = probe / part
                if probe.exists() and is_reparse_point(probe):
                    raise ReparsePointDetectedError(f"Reparse point detected in committed artifact: {probe}")
            target = (attempt_dir / clean_rel).resolve()
            if not str(target).startswith(str(attempt_dir)):
                raise StagingEscapeError(f"Committed path '{clean_rel}' escapes attempt dir")
            if not target.exists() or not target.is_file():
                raise StagedArtifactCorruptionError(
                    f"Committed artifact missing on disk for reconciliation: '{clean_rel}'"
                )
            raw = target.read_bytes()
            actual_sha = hashlib.sha256(raw).hexdigest()
            if actual_sha.lower() != str(expected_sha).lower():
                raise StagedArtifactCorruptionError(
                    f"Committed artifact SHA-256 mismatch for '{clean_rel}': expected {expected_sha}, got {actual_sha}"
                )
            loaded[clean_rel] = raw.decode("utf-8", errors="replace")
        return loaded

    def reconcile_local_results(self, task_ids: Optional[list[str]] = None) -> list[ControlPlaneTask]:
        """Finalizes OUTCOME_UNKNOWN tasks that already persisted un-finalized results & committed staging."""
        candidates = (
            [self.store.get_task(tid) for tid in task_ids]
            if task_ids is not None
            else self.store.list_tasks(ControlPlaneTaskStatus.OUTCOME_UNKNOWN)
        )
        reconciled: list[ControlPlaneTask] = []
        for t in candidates:
            if t is None or t.status != ControlPlaneTaskStatus.OUTCOME_UNKNOWN:
                continue
            att = self.store.get_latest_attempt(t.task_id)
            if not att:
                continue
            res_row = self.store.get_task_result_by_dispatch(att.dispatch_id)
            if not res_row or res_row.get("validation_status") not in ("RECEIVED", "", None):
                continue
            rp = json.loads(res_row["payload_json"])
            manifest = dict(rp.get("artifact_manifest") or rp.get("artifact_hashes") or {})
            try:
                staged_artifacts = self._load_committed_artifacts_for_attempt(
                    t.task_id, att.attempt_number, manifest
                )
            except StagingError:
                continue
            self.process_result_payload(
                task_id=t.task_id,
                attempt_number=att.attempt_number,
                dispatch_id=att.dispatch_id,
                worker_id=res_row.get("worker_id") or att.worker_id,
                worker_report_dict=rp,
                reconstructed_artifacts=staged_artifacts,
            )
            self.store.record_operational_event(
                category="RECOVERY",
                event_type="RECONCILED_LOCAL_COMMITTED_RESULT",
                summary=f"Finalized pre-commit persisted result {res_row['result_id']} for {att.dispatch_id} from disk",
                task_id=t.task_id,
                attempt_number=att.attempt_number,
                dispatch_id=att.dispatch_id,
                worker_id=att.worker_id,
            )
            updated = self.store.get_task(t.task_id)
            if updated:
                reconciled.append(updated)
        return reconciled

    # --- Multi-Process Dispatcher & Binary Staging ---
    def dispatch_task_to_worker_process(
        self,
        task_id: str,
        timeout_seconds: float = 300.0,
        *,
        reuse_dispatch_id: Optional[str] = None,
    ) -> StructuredTaskResult:
        """Dispatches task across the real IPC transport to a separate worker process."""
        if not self.worker_transport or not self.active_worker_id:
            raise RuntimeError("No active worker connected over IPC.")

        sid = self._worker_sessions.get(self.active_worker_id) or self.active_session_id
        if sid:
            srec = self.session_authorizer.get_session(sid)
            if srec is not None and srec.role == SessionRole.RECONNECTED_WORKER:
                self.metrics.inc_counter("failed_authz_attempts_total")
                raise SessionAuthorizationError(
                    "RECONNECT_RECONCILIATION_REQUIRED: RECONNECTED_WORKER session cannot accept new dispatches until reconciled",
                    error_code="RECONNECT_RECONCILIATION_REQUIRED",
                    session_id=sid,
                )

        dispatch_t0 = time.monotonic_ns()
        task = self.store.get_task(task_id)
        if not task:
            raise KeyError(f"Task '{task_id}' not found.")

        reused_att = self.store.get_attempt_by_dispatch(reuse_dispatch_id) if reuse_dispatch_id else None
        if reused_att is not None:
            dispatch_id = reused_att.dispatch_id
            stream_id = reused_att.stream_id
            attempt_number = reused_att.attempt_number
            created_at = reused_att.created_at or reused_att.dispatched_at
            dispatch_digest = reused_att.dispatch_digest or compute_dispatch_digest(
                task_id=task.task_id,
                attempt_id=attempt_number,
                dispatch_id=dispatch_id,
                objective=task.objective,
                parameters=task.metadata,
                timeout_seconds=timeout_seconds,
            )
            if task.status == ControlPlaneTaskStatus.QUEUED:
                task = self.store.transition_task(
                    task_id=task_id,
                    target_status=ControlPlaneTaskStatus.DISPATCHED,
                    reason=f"Retransmitting existing dispatch {dispatch_id} to '{self.active_worker_id}'",
                )
        else:
            # 1. Increment attempt count and transition to DISPATCHED
            task = self.store.transition_task(
                task_id=task_id,
                target_status=ControlPlaneTaskStatus.DISPATCHED,
                reason=f"Dispatching task execution attempt to worker process '{self.active_worker_id}'",
            )
            attempt_number = task.attempt_count
            dispatch_id = f"disp_{uuid.uuid4().hex[:12]}"
            stream_id = self._stream_counter
            self._stream_counter += 1
            created_at = utc_now_iso()
            dispatch_digest = compute_dispatch_digest(
                task_id=task.task_id,
                attempt_id=attempt_number,
                dispatch_id=dispatch_id,
                objective=task.objective,
                parameters=task.metadata,
                timeout_seconds=timeout_seconds,
            )

            # 2. Persist durable dispatch intent BEFORE transmission (Workstream A outbox pattern)
            self._trigger_boundary(
                FaultCheckpoint.BEFORE_INTENT_COMMIT,
                {"task_id": task.task_id, "dispatch_id": dispatch_id},
            )
            self.store.record_dispatch_intent(
                task_id=task.task_id,
                attempt_number=attempt_number,
                worker_id=self.active_worker_id,
                dispatch_id=dispatch_id,
                stream_id=stream_id,
                dispatch_digest=dispatch_digest,
                created_at=created_at,
            )
            self._trigger_boundary(
                FaultCheckpoint.AFTER_INTENT_COMMIT,
                {"task_id": task.task_id, "dispatch_id": dispatch_id},
            )

        if sid:
            self.session_authorizer.bind_dispatch(sid, self.active_worker_id, dispatch_id)
            self._persist_session_record(self.session_authorizer.get_session(sid))

        task_ev = self.store.provenance.get_latest_event(
            entity_type=ProvenanceEntityType.TASK.value, entity_id=task.task_id
        )
        if task_ev is None:
            task_ev = self.store.provenance.append_event(
                entity_type=ProvenanceEntityType.TASK,
                entity_id=task.task_id,
                actor="CONTROL_PLANE",
                task_id=task.task_id,
                payload={"task_id": task.task_id, "objective": task.objective},
            )
        att_entity_id = f"{task.task_id}:att:{attempt_number}"
        att_ev = self.store.provenance.append_event(
            entity_type=ProvenanceEntityType.ATTEMPT,
            entity_id=att_entity_id,
            actor="CONTROL_PLANE",
            task_id=task.task_id,
            attempt_number=attempt_number,
            session_id=sid,
            predecessor_event_id=task_ev.event_id,
            payload={"task_id": task.task_id, "attempt_number": attempt_number, "worker_id": self.active_worker_id},
        )
        self.store.provenance.append_event(
            entity_type=ProvenanceEntityType.DISPATCH,
            entity_id=dispatch_id,
            actor="CONTROL_PLANE",
            task_id=task.task_id,
            attempt_number=attempt_number,
            dispatch_id=dispatch_id,
            session_id=sid,
            predecessor_event_id=att_ev.event_id,
            payload={
                "dispatch_id": dispatch_id,
                "dispatch_digest": dispatch_digest,
                "stream_id": stream_id,
                "session_id": sid,
                "worker_id": self.active_worker_id,
            },
        )

        # 3. Record TRANSMISSION_ATTEMPTED immediately before socket write (closes crash-before-confirm blind spot)
        self._trigger_boundary(
            FaultCheckpoint.BEFORE_SOCKET_SEND,
            {"task_id": task.task_id, "dispatch_id": dispatch_id},
        )
        self.store.record_transmission_attempted(dispatch_id)
        self.metrics.inc_counter("tasks_dispatched_total")

        dispatch_payload = DispatchPayload(
            dispatch_id=dispatch_id,
            task_id=task.task_id,
            attempt_id=attempt_number,
            objective=task.objective,
            parameters=task.metadata,
            timeout_seconds=timeout_seconds,
            dispatch_digest=dispatch_digest,
            created_at=created_at,
        )
        self._send_cp_app_frame(
            msg_type=AppMessageType.TASK_SUBMIT,
            payload_dict=dispatch_payload.to_dict(),
            worker_id=self.active_worker_id,
            transport=self.worker_transport,
            stream_id=stream_id,
            sequence_number=0,
            action=ProtocolAction.DISPATCH_TASK,
            dispatch_id=dispatch_id,
            timeout=5.0,
        )
        self.metrics.observe(
            "task_dispatch_latency_ms",
            (time.monotonic_ns() - dispatch_t0) / 1_000_000.0,
        )
        self._trigger_boundary(
            FaultCheckpoint.AFTER_SOCKET_SEND,
            {"task_id": task.task_id, "dispatch_id": dispatch_id},
        )

        # 3b. Record dispatch transmitted
        self._trigger_boundary(
            FaultCheckpoint.BEFORE_TRANSMISSION_CONFIRMATION_COMMIT,
            {"task_id": task.task_id, "dispatch_id": dispatch_id},
        )
        self.store.record_dispatch_transmitted(dispatch_id)
        self._trigger_boundary(
            FaultCheckpoint.AFTER_TRANSMISSION_CONFIRMATION_COMMIT,
            {"task_id": task.task_id, "dispatch_id": dispatch_id},
        )

        # 4. Wait for TASK_ACCEPTED (or DISPATCH_REJECTED)
        while True:
            try:
                frame, msg_type, payload, _dec = self._receive_and_authorize_frame(
                    self.worker_transport, timeout=15.0, worker_id=self.active_worker_id
                )
            except (TransportClosedError, TransportTimeoutError) as e:
                self.watchdog.mark_disconnected(self.active_worker_id, f"IPC lost waiting acceptance: {e}")
                self.sync_worker_health()
                self.store.record_attempt_completion(
                    dispatch_id=dispatch_id,
                    status=AttemptStatus.OUTCOME_UNKNOWN,
                    error_message=f"Worker disconnected before TASK_ACCEPTED: {e}",
                )
                self.store.transition_task(
                    task_id=task_id,
                    target_status=ControlPlaneTaskStatus.OUTCOME_UNKNOWN,
                    error_message=f"Worker disconnected waiting for acceptance: {e}",
                )
                return self._build_error_result(task_id, attempt_number, f"Worker disconnected: {e}")

            if msg_type == AppMessageType.HEARTBEAT:
                self._handle_incoming_heartbeat(payload, frame.stream_id, frame.sequence_number)
                continue
            elif msg_type == AppMessageType.DISPATCH_REJECTED:
                rej = DispatchRejectedPayload.from_dict(payload)
                self.store.record_attempt_completion(
                    dispatch_id=dispatch_id,
                    status=AttemptStatus.REJECTED,
                    error_message=f"Dispatch rejected by worker ({rej.error_code}): {rej.reason}",
                )
                self.store.record_operational_event(
                    category="DISPATCH",
                    event_type="DISPATCH_REJECTED",
                    summary=rej.reason,
                    task_id=task_id,
                    attempt_number=attempt_number,
                    dispatch_id=dispatch_id,
                    worker_id=self.active_worker_id,
                    details=rej.to_dict(),
                )
                self.store.transition_task(
                    task_id=task_id,
                    target_status=ControlPlaneTaskStatus.FAILED,
                    error_message=f"Worker rejected dispatch ({rej.error_code}): {rej.reason}",
                )
                return self._build_error_result(task_id, attempt_number, rej.reason)
            elif msg_type == AppMessageType.TASK_ACCEPTED:
                self.store.record_attempt_acknowledged(dispatch_id)
                cur = self.store.get_task(task_id)
                if cur and cur.status != ControlPlaneTaskStatus.RUNNING:
                    task = self.store.transition_task(
                        task_id=task_id,
                        target_status=ControlPlaneTaskStatus.RUNNING,
                        reason=f"Worker '{self.active_worker_id}' accepted task on stream {stream_id}",
                    )
                break
            elif msg_type == AppMessageType.TASK_CANCELLED:
                can_resp = CancellationResponsePayload.from_dict(payload)
                self.store.record_attempt_cancelled(
                    dispatch_id, error_message=can_resp.reason, cancel_request_id=can_resp.cancel_request_id
                )
                self.store.transition_task(task_id, ControlPlaneTaskStatus.CANCELLED, reason=can_resp.reason)
                return self._build_error_result(task_id, attempt_number, "Task cancelled before execution")

        # 5. Receive Progress Events, Heartbeats, Artifact Chunks (Base64 JSON in FrameType.DATA), and Result
        partial_handles: dict[str, dict[str, Any]] = {}
        reconstructed_artifacts: dict[str, str] = {}
        reconstructed_hashes: dict[str, str] = {}
        worker_report_dict: Optional[dict[str, Any]] = None

        while True:
            try:
                frame, msg_type, payload, _dec = self._receive_and_authorize_frame(
                    self.worker_transport, timeout=30.0, worker_id=self.active_worker_id
                )
            except (TransportClosedError, TransportTimeoutError) as e:
                # Worker crashed/disconnected mid-execution: mark partial transfers interrupted
                for info in partial_handles.values():
                    self.staging_manager.release_active_transfer(
                        task_id, attempt_number, info["artifact_key"]
                    )
                    self.store.upsert_artifact_transfer(
                        task_id=task_id,
                        attempt_number=attempt_number,
                        dispatch_id=dispatch_id,
                        artifact_id=info["artifact_id"],
                        relative_path=info["clean_path"],
                        expected_sha256=info["artifact_sha256"],
                        expected_length=info["artifact_length"],
                        total_chunks=info["total_chunks"],
                        received_chunk_indices=sorted(info["chunks_map"].keys()),
                        bytes_written=info["bytes_written"],
                        temp_path=str(info["partial_path"]),
                        status="INTERRUPTED",
                    )
                self._cleanup_aborted_attempt_staging(task_id, attempt_number, partial_handles)
                self.watchdog.mark_disconnected(self.active_worker_id, f"IPC disconnected mid-execution: {e}")
                self.sync_worker_health()
                # Check if CP owns the child worker process and can observe an actual OS exit
                child_confirmed_dead = False
                if self._worker_process is not None:
                    poll_rc = self._worker_process.poll()
                    if poll_rc is not None:
                        child_confirmed_dead = True
                    elif isinstance(e, TransportClosedError):
                        try:
                            self._worker_process.wait(timeout=1.2)
                            child_confirmed_dead = self._worker_process.returncode is not None
                        except subprocess.TimeoutExpired:
                            child_confirmed_dead = False

                self.store.record_attempt_completion(
                    dispatch_id=dispatch_id,
                    status=AttemptStatus.OUTCOME_UNKNOWN,
                    error_message=f"Worker process disconnected mid-execution: {e}",
                )
                target_task_status = (
                    ControlPlaneTaskStatus.FAILED
                    if child_confirmed_dead
                    else ControlPlaneTaskStatus.OUTCOME_UNKNOWN
                )
                self.store.transition_task(
                    task_id=task_id,
                    target_status=target_task_status,
                    error_message=(
                        f"Worker subprocess crashed or disconnected unexpectedly mid-execution (rc={self._worker_process.returncode}): {e}"
                        if child_confirmed_dead and self._worker_process is not None
                        else f"Worker IPC disconnected while execution outcome unknown: {e}"
                    ),
                )
                return self._build_error_result(task_id, attempt_number, f"Worker process disconnected: {e}")

            if msg_type == AppMessageType.HEARTBEAT:
                self._handle_incoming_heartbeat(payload, frame.stream_id, frame.sequence_number)
                continue

            elif msg_type == AppMessageType.TASK_PROGRESS:
                self.store.record_attempt_progress(dispatch_id)
                continue

            elif msg_type == AppMessageType.ARTIFACT_CHUNK:
                try:
                    chunk = ArtifactChunkPayload.from_dict(payload)

                    if chunk.task_id and chunk.task_id != task.task_id:
                        raise StagedArtifactCorruptionError(
                            f"Cross-task chunk injection detected: chunk task_id '{chunk.task_id}' != '{task.task_id}'"
                        )
                    if chunk.dispatch_id and chunk.dispatch_id != dispatch_id:
                        raise StagedArtifactCorruptionError(
                            f"Cross-dispatch chunk injection detected: chunk dispatch_id '{chunk.dispatch_id}' != '{dispatch_id}'"
                        )
                    if chunk.attempt_id and str(chunk.attempt_id) != str(attempt_number):
                        raise StagedArtifactCorruptionError(
                            f"Cross-attempt chunk injection detected: chunk attempt_id '{chunk.attempt_id}' != '{attempt_number}'"
                        )

                    clean_path = sanitize_artifact_path(chunk.relative_path)
                    try:
                        chunk_raw = base64.b64decode(chunk.chunk_data_b64, validate=True)
                    except Exception as b64_err:
                        raise StagedArtifactCorruptionError(
                            f"Invalid Base64 chunk payload for '{clean_path}': {b64_err}"
                        ) from b64_err

                    if chunk.chunk_length and len(chunk_raw) != chunk.chunk_length:
                        raise StagedArtifactCorruptionError(
                            f"Declared chunk length {chunk.chunk_length} != decoded bytes {len(chunk_raw)}"
                        )

                    if chunk.total_chunks <= 0:
                        raise StagedArtifactCorruptionError(
                            f"Invalid total_chunks {chunk.total_chunks} for artifact '{clean_path}'"
                        )

                    if chunk.chunk_index < 0 or chunk.chunk_index >= chunk.total_chunks:
                        raise StagedArtifactCorruptionError(
                            f"Chunk index {chunk.chunk_index} out of bounds for total_chunks {chunk.total_chunks}"
                        )

                    # Pre-allocation resource quota validation (Workstream F)
                    art_key = clean_path.lower()
                    try:
                        self.staging_manager.validate_transfer_declaration(
                            task_id=task.task_id,
                            attempt_id=attempt_number,
                            artifact_key=art_key,
                            expected_size=chunk.artifact_length,
                            total_chunks=chunk.total_chunks,
                            chunk_size=len(chunk_raw),
                        )
                    except ResourceQuotaExceededError as quota_err:
                        self._cleanup_aborted_attempt_staging(
                            task.task_id, attempt_number, partial_handles
                        )
                        self.store.record_operational_event(
                            category="STAGING",
                            event_type="ARTIFACT_QUOTA_EXCEEDED",
                            summary=str(quota_err),
                            task_id=task_id,
                            attempt_number=attempt_number,
                            dispatch_id=dispatch_id,
                            worker_id=self.active_worker_id,
                            details={"limit": quota_err.limit_name, "path": clean_path},
                        )
                        self.store.record_attempt_completion(
                            dispatch_id=dispatch_id,
                            status=AttemptStatus.FAILED,
                            error_message=str(quota_err),
                        )
                        self.store.transition_task(
                            task_id=task_id,
                            target_status=ControlPlaneTaskStatus.FAILED,
                            error_message=str(quota_err),
                        )
                        return StructuredTaskResult(
                            result_id=f"res_{uuid.uuid4().hex[:12]}",
                            task_id=task_id,
                            attempt_id=attempt_number,
                            candidate_id="",
                            worker_status=WorkerStatus.FAILED.value,
                            artifact_manifest={},
                            artifacts={},
                            execution_metadata={},
                            collection_timestamp=utc_now_iso(),
                            validation_status=ResultValidationStatus.RESOURCE_QUOTA_EXCEEDED,
                            evidence_level=EvidenceLevel.WORKER_REPORTED_CLAIM,
                            validation_errors=[str(quota_err)],
                        )

                    if clean_path not in partial_handles:
                        target_path, partial_path = self.staging_manager.prepare_artifact_paths(
                            task_id=task_id,
                            attempt_id=attempt_number,
                            rel_path=clean_path,
                        )
                        partial_handles[clean_path] = {
                            "artifact_key": art_key,
                            "clean_path": clean_path,
                            "artifact_id": chunk.artifact_id,
                            "total_chunks": chunk.total_chunks,
                            "artifact_sha256": chunk.artifact_sha256,
                            "artifact_length": chunk.artifact_length,
                            "target_path": target_path,
                            "partial_path": partial_path,
                            "chunks_map": {},
                            "bytes_written": 0,
                        }
                    else:
                        info = partial_handles[clean_path]
                        if chunk.total_chunks != info["total_chunks"]:
                            raise StagedArtifactCorruptionError(
                                f"Chunk total_chunks mismatch for '{clean_path}': "
                                f"{chunk.total_chunks} != {info['total_chunks']}"
                            )
                        if chunk.artifact_sha256.lower() != info["artifact_sha256"].lower():
                            raise StagedArtifactCorruptionError(
                                f"Chunk artifact_sha256 mismatch for '{clean_path}'"
                            )
                        if chunk.artifact_length != info["artifact_length"]:
                            raise StagedArtifactCorruptionError(
                                f"Chunk artifact_length mismatch for '{clean_path}': "
                                f"{chunk.artifact_length} != {info['artifact_length']}"
                            )
                        if chunk.artifact_id and info["artifact_id"] and chunk.artifact_id != info["artifact_id"]:
                            raise StagedArtifactCorruptionError(
                                f"Chunk artifact_id mismatch for '{clean_path}'"
                            )

                    info = partial_handles[clean_path]
                    chunks_map: dict[int, bytes] = info["chunks_map"]
                    if chunk.chunk_index in chunks_map:
                        if chunks_map[chunk.chunk_index] == chunk_raw:
                            continue
                        raise StagedArtifactCorruptionError(
                            f"Conflicting duplicate chunk {chunk.chunk_index} for artifact '{clean_path}'"
                        )

                    chunks_map[chunk.chunk_index] = chunk_raw
                    info["bytes_written"] += len(chunk_raw)
                    # Flush current partial bytes onto disk so partial crash state is observable & cleanable
                    ordered_so_far = b"".join(chunks_map[i] for i in sorted(chunks_map.keys()))
                    info["partial_path"].write_bytes(ordered_so_far)
                    self.store.upsert_artifact_transfer(
                        task_id=task_id,
                        attempt_number=attempt_number,
                        dispatch_id=dispatch_id,
                        artifact_id=info["artifact_id"],
                        relative_path=clean_path,
                        expected_sha256=info["artifact_sha256"],
                        expected_length=info["artifact_length"],
                        total_chunks=info["total_chunks"],
                        received_chunk_indices=sorted(chunks_map.keys()),
                        bytes_written=info["bytes_written"],
                        temp_path=str(info["partial_path"]),
                        status="IN_PROGRESS",
                    )
                    self._trigger_boundary(
                        FaultCheckpoint.MID_ARTIFACT_TRANSFER,
                        {"task_id": task_id, "dispatch_id": dispatch_id, "path": clean_path, "chunk_index": chunk.chunk_index},
                    )
                    continue
                except (StagingError, ApplicationProtocolError):
                    self._cleanup_aborted_attempt_staging(
                        task.task_id, attempt_number, partial_handles
                    )
                    raise

            elif msg_type == AppMessageType.TASK_RESULT:
                self.store.record_attempt_result_received(dispatch_id)
                worker_report_dict = payload
                break

            elif msg_type == AppMessageType.TASK_ERROR:
                self._cleanup_aborted_attempt_staging(
                    task.task_id, attempt_number, partial_handles
                )
                err_msg = payload.get("error_message", "Unknown worker error")
                self.store.record_attempt_completion(
                    dispatch_id=dispatch_id,
                    status=AttemptStatus.FAILED,
                    error_message=err_msg,
                )
                self.store.transition_task(
                    task_id=task_id,
                    target_status=ControlPlaneTaskStatus.FAILED,
                    error_message=err_msg,
                )
                return self._build_error_result(task_id, attempt_number, err_msg)

        assert worker_report_dict is not None

        # 6. Verify completeness & atomically commit staged artifacts
        staging_t0 = time.monotonic_ns()
        try:
            for art_path, info in partial_handles.items():
                expected_total = info["total_chunks"]
                chunks_map = info["chunks_map"]
                for i in range(expected_total):
                    if i not in chunks_map:
                        raise StagedArtifactCorruptionError(
                            f"Incomplete artifact '{art_path}': missing chunk {i} of {expected_total}"
                        )

                full_bytes = bytearray()
                for i in range(expected_total):
                    full_bytes.extend(chunks_map[i])

                expected_len = info["artifact_length"]
                if len(full_bytes) != expected_len:
                    raise StagedArtifactCorruptionError(
                        f"Reassembled artifact length mismatch for '{art_path}': "
                        f"declared {expected_len} bytes, assembled {len(full_bytes)} bytes"
                    )

                info["partial_path"].write_bytes(full_bytes)
                self._trigger_boundary(
                    FaultCheckpoint.BEFORE_STAGING_COMMIT,
                    {"task_id": task_id, "dispatch_id": dispatch_id, "path": art_path},
                )
                computed_sha = self.staging_manager.commit_artifact(
                    partial_path=info["partial_path"],
                    target_path=info["target_path"],
                    expected_sha256=info["artifact_sha256"],
                    expected_size=len(full_bytes),
                )
                self.staging_manager.release_active_transfer(
                    task_id, attempt_number, info["artifact_key"], committed_bytes=len(full_bytes)
                )
                self.metrics.inc_counter("artifact_bytes_committed_total", len(full_bytes))
                self.store.upsert_artifact_transfer(
                    task_id=task_id,
                    attempt_number=attempt_number,
                    dispatch_id=dispatch_id,
                    artifact_id=info["artifact_id"],
                    relative_path=art_path,
                    expected_sha256=info["artifact_sha256"],
                    expected_length=expected_len,
                    total_chunks=expected_total,
                    received_chunk_indices=list(range(expected_total)),
                    bytes_written=len(full_bytes),
                    temp_path=str(info["partial_path"]),
                    status="COMMITTED",
                    committed_path=str(info["target_path"]),
                )
                reconstructed_artifacts[art_path] = full_bytes.decode("utf-8", errors="replace")
                reconstructed_hashes[art_path] = computed_sha
        except (StagingError, ApplicationProtocolError):
            self._cleanup_aborted_attempt_staging(
                task.task_id, attempt_number, partial_handles
            )
            raise

        self.metrics.observe(
            "artifact_staging_latency_ms",
            (time.monotonic_ns() - staging_t0) / 1_000_000.0,
        )
        self._notify_boundary(
            "AFTER_STAGING_COMMIT",
            {"task_id": task_id, "dispatch_id": dispatch_id, "attempt_id": attempt_number},
        )
        return self.process_result_payload(
            task_id=task_id,
            attempt_number=attempt_number,
            dispatch_id=dispatch_id,
            worker_id=self.active_worker_id,
            worker_report_dict=worker_report_dict,
            reconstructed_artifacts=reconstructed_artifacts,
        )

    def process_result_payload(
        self,
        *,
        task_id: str,
        attempt_number: int,
        dispatch_id: str,
        worker_id: str,
        worker_report_dict: dict[str, Any],
        reconstructed_artifacts: dict[str, str],
    ) -> StructuredTaskResult:
        """Applies durable Workstream E idempotency/conflict/stale checks, validates, and commits result."""
        reported_task = str(worker_report_dict.get("task_id", task_id))
        reported_att = worker_report_dict.get("attempt_id", attempt_number)
        result_id = str(worker_report_dict.get("result_id") or f"res_{dispatch_id}_{uuid.uuid4().hex[:6]}")
        result_digest = str(
            worker_report_dict.get("result_digest") or compute_result_digest(worker_report_dict)
        )

        # First enforce idempotency / conflict / stale / cancel-race in SQLite `task_results`
        ing = self.store.ingest_worker_result(
            result_id=result_id,
            task_id=task_id,
            attempt_number=int(reported_att) if str(reported_att).isdigit() else attempt_number,
            dispatch_id=dispatch_id,
            worker_id=worker_id,
            result_digest=result_digest,
            status=str(worker_report_dict.get("status", WorkerStatus.ERROR.value)),
            exit_code=int(worker_report_dict.get("exit_code", 0)),
            payload_dict=worker_report_dict,
        )

        if ing.decision == "DUPLICATE_IDEMPOTENT":
            existing_rows = self.store.get_task_results(task_id)
            existing_row = self.store.get_task_result_by_dispatch(dispatch_id)
            existing_val = (existing_row or {}).get("validation_status", "")
            cur = self.store.get_task(task_id)
            already_finalized = cur is not None and (
                cur.status in {ControlPlaneTaskStatus.COMPLETED, ControlPlaneTaskStatus.CANCELLED}
                or (
                    cur.status in {ControlPlaneTaskStatus.FAILED, ControlPlaneTaskStatus.BLOCKED}
                    and existing_val not in ("RECEIVED", "", None)
                )
            )
            if already_finalized:
                return StructuredTaskResult(
                    result_id=ing.result_id,
                    task_id=task_id,
                    attempt_id=attempt_number,
                    candidate_id="",
                    worker_status=str(worker_report_dict.get("status", "COMPLETED")),
                    artifact_manifest=dict(worker_report_dict.get("artifact_manifest", {})),
                    artifacts=reconstructed_artifacts,
                    execution_metadata={"duplicate_idempotent": True, "stored_rows": len(existing_rows)},
                    collection_timestamp=utc_now_iso(),
                    validation_status=ResultValidationStatus.VALID
                    if cur and cur.status == ControlPlaneTaskStatus.COMPLETED
                    else ResultValidationStatus.VALIDATION_FAILED,
                    evidence_level=EvidenceLevel.STRUCTURALLY_VALIDATED,
                    verification_stage=VerificationStage.ARTIFACT_INTEGRITY_VERIFIED,
                    dispatch_id=dispatch_id,
                    result_digest=result_digest,
                )
            # Recovery path (e.g. crash at BEFORE_FINAL_RESULT_COMMIT): result row exists as RECEIVED
            # while task is nonterminal/OUTCOME_UNKNOWN/VALIDATING. Resume structural validation & commit!
            manifest = dict(
                worker_report_dict.get("artifact_manifest")
                or worker_report_dict.get("artifact_hashes")
                or {}
            )
            if not reconstructed_artifacts and manifest:
                try:
                    reconstructed_artifacts = self._load_committed_artifacts_for_attempt(
                        task_id, attempt_number, manifest
                    )
                except StagingError:
                    pass

        if ing.decision == "CONFLICTING_RESULT":
            self.metrics.inc_counter("result_conflicts_total")
            cur = self.store.get_task(task_id)
            if cur and cur.status not in {
                ControlPlaneTaskStatus.BLOCKED,
                ControlPlaneTaskStatus.CANCELLED,
            }:
                if ControlPlaneTaskStatus.BLOCKED in self._legal_targets(cur.status):
                    self.store.transition_task(
                        task_id=task_id,
                        target_status=ControlPlaneTaskStatus.BLOCKED,
                        blocker_reason=ing.conflict_reason or "Conflicting worker result detected",
                    )
            return StructuredTaskResult(
                result_id=result_id,
                task_id=task_id,
                attempt_id=attempt_number,
                candidate_id="",
                worker_status=str(worker_report_dict.get("status", "ERROR")),
                artifact_manifest={},
                artifacts={},
                execution_metadata={"conflict_detected": True},
                collection_timestamp=utc_now_iso(),
                validation_status=ResultValidationStatus.CONFLICTING_RESULT,
                evidence_level=EvidenceLevel.WORKER_REPORTED_CLAIM,
                validation_errors=[ing.conflict_reason or "Conflicting worker result"],
                verification_stage=VerificationStage.RESULT_RECEIVED,
                dispatch_id=dispatch_id,
                result_digest=result_digest,
            )

        if ing.decision in {"STALE_ATTEMPT", "REJECTED_ALREADY_CANCELLED"}:
            self.metrics.inc_counter("stale_results_rejected_total")
            return StructuredTaskResult(
                result_id=result_id,
                task_id=task_id,
                attempt_id=attempt_number,
                candidate_id="",
                worker_status=str(worker_report_dict.get("status", "ERROR")),
                artifact_manifest={},
                artifacts={},
                execution_metadata={"rejected_decision": ing.decision},
                collection_timestamp=utc_now_iso(),
                validation_status=ResultValidationStatus.STALE_ATTEMPT,
                evidence_level=EvidenceLevel.WORKER_REPORTED_CLAIM,
                validation_errors=[ing.conflict_reason or ing.decision],
                verification_stage=VerificationStage.RESULT_RECEIVED,
                dispatch_id=dispatch_id,
                result_digest=result_digest,
            )

        # Transition through RESULT_RECEIVED & VALIDATING (when valid from current state)
        cur = self.store.get_task(task_id)
        if cur and cur.status not in {
            ControlPlaneTaskStatus.RESULT_RECEIVED,
            ControlPlaneTaskStatus.VALIDATING,
        }:
            if ControlPlaneTaskStatus.RESULT_RECEIVED in self._legal_targets(cur.status):
                self.store.transition_task(
                    task_id=task_id,
                    target_status=ControlPlaneTaskStatus.RESULT_RECEIVED,
                    reason="Raw result and reassembled staged artifacts received over IPC",
                )
        cur = self.store.get_task(task_id)
        if cur and cur.status == ControlPlaneTaskStatus.RESULT_RECEIVED:
            self.store.transition_task(
                task_id=task_id,
                target_status=ControlPlaneTaskStatus.VALIDATING,
                reason="Validating task binding, manifest integrity, and staged SHA-256 digests",
            )

        worker_report = WorkerResultReport(
            task_id=reported_task,
            attempt_id=reported_att,
            status=WorkerStatus(worker_report_dict["status"]),
            artifacts=reconstructed_artifacts,
            artifact_hashes=worker_report_dict.get("artifact_manifest", {}),
            exit_code=worker_report_dict.get("exit_code", 0),
            duration_seconds=worker_report_dict.get("duration_seconds", 0.0),
            stdout_summary=worker_report_dict.get("stdout_summary", ""),
            stderr_summary=worker_report_dict.get("stderr_summary", ""),
        )

        validated_result = self.validator.collect_and_validate(
            report=worker_report,
            expected_task_id=task_id,
            expected_attempt_id=attempt_number,
        )
        validated_result.result_id = result_id
        validated_result.dispatch_id = dispatch_id
        validated_result.result_digest = result_digest

        self._trigger_boundary(
            FaultCheckpoint.BEFORE_FINAL_RESULT_COMMIT,
            {"task_id": task_id, "dispatch_id": dispatch_id, "result_id": validated_result.result_id},
        )

        # Record provenance ARTIFACT -> RESULT -> VERIFICATION (idempotent across crash recovery)
        sid = self._worker_sessions.get(worker_id) or self.active_session_id
        att_row = self.store.get_attempt_by_dispatch(dispatch_id)
        disp_digest = att_row.dispatch_digest if att_row else ""
        disp_ev = self.store.provenance.get_latest_event(
            entity_type=ProvenanceEntityType.DISPATCH.value, dispatch_id=dispatch_id
        )
        disp_ev_id = disp_ev.event_id if disp_ev else None

        manifest_hashes = dict(worker_report_dict.get("artifact_manifest") or {})
        last_art_ev_id = disp_ev_id
        for rel_p in sorted(reconstructed_artifacts.keys()):
            art_ent_id = f"{dispatch_id}:{rel_p}"
            existing_art = self.store.provenance.get_latest_event(
                entity_type=ProvenanceEntityType.ARTIFACT.value, entity_id=art_ent_id
            )
            if existing_art is None:
                raw_text = reconstructed_artifacts[rel_p]
                sha = hashlib.sha256(raw_text.encode("utf-8", errors="replace")).hexdigest()
                exp_sha = str(manifest_hashes.get(rel_p) or sha)
                digest_ok = (sha == exp_sha)
                art_ev_obj = self.store.provenance.append_event(
                    entity_type=ProvenanceEntityType.ARTIFACT,
                    entity_id=art_ent_id,
                    actor="CONTROL_PLANE",
                    task_id=task_id,
                    attempt_number=attempt_number,
                    dispatch_id=dispatch_id,
                    session_id=sid,
                    predecessor_event_id=disp_ev_id,
                    expected_artifact_hashes=(manifest_hashes or None) if digest_ok else None,
                    payload={
                        "relative_path": rel_p,
                        "sha256": sha,
                        "expected_sha256": exp_sha,
                        "integrity_verified": digest_ok,
                        "bytes": len(raw_text),
                    },
                )
                last_art_ev_id = art_ev_obj.event_id
            else:
                last_art_ev_id = existing_art.event_id

        res_ev = self.store.provenance.get_latest_event(
            entity_type=ProvenanceEntityType.RESULT.value, entity_id=result_id
        )
        if res_ev is None and disp_ev_id is not None:
            res_ev_obj = self.store.provenance.append_event(
                entity_type=ProvenanceEntityType.RESULT,
                entity_id=result_id,
                actor="CONTROL_PLANE",
                task_id=task_id,
                attempt_number=attempt_number,
                dispatch_id=dispatch_id,
                session_id=sid,
                predecessor_event_id=last_art_ev_id,
                payload={
                    "result_id": result_id,
                    "result_digest": result_digest,
                    "dispatch_digest": disp_digest,
                    "session_id": sid,
                    "worker_id": worker_id,
                    "worker_status": worker_report.status.value,
                    "artifact_hashes": manifest_hashes,
                },
            )
            res_ev_id = res_ev_obj.event_id
        elif res_ev is not None:
            res_ev_id = res_ev.event_id
        else:
            res_ev_id = None

        verif_ent_id = f"{dispatch_id}:verification"
        if (
            self.store.provenance.get_latest_event(
                entity_type=ProvenanceEntityType.VERIFICATION.value, entity_id=verif_ent_id
            )
            is None
        ):
            self.store.provenance.append_event(
                entity_type=ProvenanceEntityType.VERIFICATION,
                entity_id=verif_ent_id,
                actor="CONTROL_PLANE",
                task_id=task_id,
                attempt_number=attempt_number,
                dispatch_id=dispatch_id,
                session_id=sid,
                predecessor_event_id=res_ev_id,
                payload={
                    "stage": validated_result.verification_stage.value,
                    "is_valid": validated_result.is_valid,
                    "evidence_level": validated_result.evidence_level.value,
                },
            )

        # Final persistence
        if not validated_result.is_valid:
            err = "; ".join(validated_result.validation_errors)
            self.metrics.inc_counter("tasks_failed_total")
            self.store.update_result_validation_status(task_id, attempt_number, dispatch_id, "FAILED")
            self.store.record_attempt_completion(
                dispatch_id=dispatch_id,
                status=AttemptStatus.FAILED,
                error_message=f"Validation failed: {err}",
            )
            self.store.transition_task(
                task_id=task_id,
                target_status=ControlPlaneTaskStatus.FAILED,
                error_message=f"Validation failed: {err}",
            )
        elif worker_report.status != WorkerStatus.COMPLETED:
            err = worker_report.stderr_summary or f"Worker reported status {worker_report.status.value}"
            self.metrics.inc_counter("tasks_failed_total")
            self.store.update_result_validation_status(task_id, attempt_number, dispatch_id, "WORKER_FAILED")
            self.store.record_attempt_completion(
                dispatch_id=dispatch_id,
                status=AttemptStatus.FAILED,
                error_message=err,
            )
            self.store.transition_task(
                task_id=task_id,
                target_status=ControlPlaneTaskStatus.FAILED,
                error_message=err,
            )
        else:
            self.metrics.inc_counter("tasks_completed_total")
            self.store.update_result_validation_status(
                task_id, attempt_number, dispatch_id, validated_result.verification_stage.value
            )
            self.store.record_attempt_completion(
                dispatch_id=dispatch_id,
                status=AttemptStatus.COMPLETED,
                result_reference=validated_result.result_id,
            )
            self.store.transition_task(
                task_id=task_id,
                target_status=ControlPlaneTaskStatus.COMPLETED,
                reason="Task completed and structurally/integrity validated successfully",
                result_reference=validated_result.result_id,
            )

        if self._worker_capabilities.get(worker_id, {}).get("result_ack"):
            self.send_result_ack([dispatch_id], worker_id=worker_id)

        return validated_result

    @staticmethod
    def _legal_targets(status: ControlPlaneTaskStatus) -> set[ControlPlaneTaskStatus]:
        from src.tasks.lifecycle import LEGAL_LIFECYCLE_TRANSITIONS
        return LEGAL_LIFECYCLE_TRANSITIONS.get(status, set())

    def cancel_task(
        self,
        task_id: str,
        reason: str = "Cancelled by operator",
        confirm_timeout: float = 3.0,
        wait_for_confirmation: bool = True,
    ) -> ControlPlaneTask:
        """Truthful cancellation state machine (Stage 0.6.25 — Workstream B).

        NEVER transitions an actively dispatched/running task to `CANCELLED` solely
        upon socket send! Requires explicit `TASK_CANCELLED` confirmation from the
        worker. If IPC fails or worker disappears before confirming, marks
        `CANCEL_OUTCOME_UNKNOWN`. If worker completed before cancel took effect,
        accurately transitions to `COMPLETED`.
        """
        task = self.store.get_task(task_id)
        if not task:
            raise KeyError(f"Task '{task_id}' not found.")

        if task.status in {
            ControlPlaneTaskStatus.COMPLETED,
            ControlPlaneTaskStatus.CANCELLED,
        }:
            return task

        active_att = self.store.get_active_attempt(task_id)
        if active_att is None and task.status in {
            ControlPlaneTaskStatus.CREATED,
            ControlPlaneTaskStatus.QUEUED,
            ControlPlaneTaskStatus.BLOCKED,
        }:
            return self.store.transition_task(
                task_id, ControlPlaneTaskStatus.CANCELLED, reason=reason
            )

        if active_att is None:
            return self.store.transition_task(
                task_id,
                ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN,
                reason=f"Cannot cancel without active attempt tracking: {reason}",
            )

        # 1. Persist CANCEL_REQUESTED & transition task -> CANCELLING (NOT CANCELLED)
        cancel_req_id = self.store.record_attempt_cancellation_requested(
            active_att.dispatch_id, reason=reason
        )
        if task.status != ControlPlaneTaskStatus.CANCELLING:
            task = self.store.transition_task(
                task_id,
                ControlPlaneTaskStatus.CANCELLING,
                reason=f"Cancellation requested ({cancel_req_id}): {reason}",
            )

        self._trigger_boundary(
            FaultCheckpoint.BEFORE_CANCELLATION_DISPATCH,
            {"task_id": task_id, "dispatch_id": active_att.dispatch_id, "cancel_request_id": cancel_req_id},
        )

        # 2. Check transport liveness before attempting wire send
        if not self.worker_transport or self.worker_transport.is_closed:
            msg = "IPC transport unavailable or closed before TASK_CANCEL could be delivered"
            self.store.record_attempt_cancellation_unknown(
                active_att.dispatch_id, msg, cancel_request_id=cancel_req_id
            )
            return self.store.transition_task(
                task_id, ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN, error_message=msg, reason=msg
            )

        cancel_req = CancellationRequestPayload(
            task_id=task_id,
            attempt_id=active_att.attempt_number,
            dispatch_id=active_att.dispatch_id,
            reason=reason,
            cancel_request_id=cancel_req_id,
            requested_at=time.time(),
        )
        self.metrics.inc_counter("cancellations_requested_total")

        try:
            self._send_cp_app_frame(
                msg_type=AppMessageType.TASK_CANCEL,
                payload_dict=cancel_req.to_dict(),
                worker_id=self.active_worker_id or active_att.worker_id,
                transport=self.worker_transport,
                stream_id=active_att.stream_id,
                action=ProtocolAction.CANCEL_TASK,
                dispatch_id=active_att.dispatch_id,
                timeout=2.0,
            )
        except Exception as send_err:
            msg = f"Failed to send TASK_CANCEL over IPC: {send_err}"
            self.metrics.inc_counter("cancellations_unknown_total")
            self.store.record_attempt_cancellation_unknown(
                active_att.dispatch_id, msg, cancel_request_id=cancel_req_id
            )
            return self.store.transition_task(
                task_id, ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN, error_message=msg, reason=msg
            )

        self.store.record_attempt_cancellation_delivered(active_att.dispatch_id, cancel_req_id)

        if not wait_for_confirmation:
            cur = self.store.get_task(task_id)
            assert cur is not None
            return cur

        # 3. Wait explicitly for worker confirmation (or completion race / timeout)
        deadline = time.monotonic() + max(0.1, float(confirm_timeout))
        staged_artifacts: dict[str, str] = {}
        staged_chunks: dict[str, dict[int, bytes]] = {}
        staged_hashes: dict[str, str] = {}
        staged_lengths: dict[str, int] = {}

        while time.monotonic() < deadline:
            rem = max(0.05, deadline - time.monotonic())
            try:
                frame, mtype, mpay, _dec = self._receive_and_authorize_frame(
                    self.worker_transport,
                    timeout=rem,
                    worker_id=self.active_worker_id or active_att.worker_id,
                )
            except (TransportTimeoutError, TransportClosedError) as wait_err:
                msg = f"Worker did not confirm cancellation before IPC close/timeout: {wait_err}"
                self.metrics.inc_counter("cancellations_unknown_total")
                self.store.record_attempt_cancellation_unknown(
                    active_att.dispatch_id, msg, cancel_request_id=cancel_req_id
                )
                return self.store.transition_task(
                    task_id,
                    ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN,
                    error_message=msg,
                    reason=msg,
                )

            if mtype == AppMessageType.HEARTBEAT:
                self._handle_incoming_heartbeat(mpay, frame.stream_id, frame.sequence_number)
                continue
            elif mtype == AppMessageType.TASK_PROGRESS:
                self.store.record_attempt_progress(active_att.dispatch_id)
                continue
            elif mtype == AppMessageType.ARTIFACT_CHUNK:
                chunk = ArtifactChunkPayload.from_dict(mpay)
                if (not chunk.dispatch_id or chunk.dispatch_id == active_att.dispatch_id) and chunk.task_id == task_id:
                    clean_p = sanitize_artifact_path(chunk.relative_path)
                    raw_b = base64.b64decode(chunk.chunk_data_b64)
                    staged_chunks.setdefault(clean_p, {})[chunk.chunk_index] = raw_b
                    staged_hashes[clean_p] = chunk.artifact_sha256
                    staged_lengths[clean_p] = chunk.artifact_length
                continue
            elif mtype == AppMessageType.TASK_CANCEL_ACK:
                ack = CancellationAckPayload.from_dict(mpay)
                if ack.worker_state == "UNKNOWN_DISPATCH":
                    msg = "Worker reported UNKNOWN_DISPATCH for cancellation request"
                    self.metrics.inc_counter("cancellations_unknown_total")
                    self.store.record_attempt_cancellation_unknown(
                        active_att.dispatch_id, msg, cancel_request_id=cancel_req_id
                    )
                    return self.store.transition_task(
                        task_id,
                        ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN,
                        error_message=msg,
                        reason=msg,
                    )
                self.store.record_attempt_cancellation_acknowledged(
                    active_att.dispatch_id, cancel_req_id
                )
                self._trigger_boundary(
                    FaultCheckpoint.AFTER_CANCELLATION_ACK,
                    {"task_id": task_id, "dispatch_id": active_att.dispatch_id, "cancel_request_id": cancel_req_id},
                )
                if ack.worker_state == "ALREADY_COMPLETED":
                    # Result either already processed or incoming next; stay loop briefly or mark unknown if no result
                    continue
            elif mtype == AppMessageType.TASK_CANCELLED:
                resp = CancellationResponsePayload.from_dict(mpay)
                if resp.dispatch_id and resp.dispatch_id != active_att.dispatch_id:
                    continue
                self.metrics.inc_counter("cancellations_confirmed_total")
                self.store.record_attempt_cancelled(
                    active_att.dispatch_id,
                    error_message=resp.reason or reason,
                    cancel_request_id=resp.cancel_request_id or cancel_req_id,
                )
                return self.store.transition_task(
                    task_id,
                    ControlPlaneTaskStatus.CANCELLED,
                    reason=resp.reason or f"Cancellation confirmed by worker: {reason}",
                )
            elif mtype == AppMessageType.TASK_RESULT:
                # Cancellation vs Completion race: worker completed before cancellation took effect!
                for rel_p, cmap in staged_chunks.items():
                    full_b = b"".join(cmap[i] for i in sorted(cmap.keys()))
                    tgt, part = self.staging_manager.prepare_artifact_paths(
                        task_id, active_att.attempt_number, rel_p
                    )
                    part.write_bytes(full_b)
                    self.staging_manager.commit_artifact(
                        part, tgt, expected_sha256=staged_hashes[rel_p], expected_size=staged_lengths[rel_p]
                    )
                    staged_artifacts[rel_p] = full_b.decode("utf-8", errors="replace")
                self.process_result_payload(
                    task_id=task_id,
                    attempt_number=active_att.attempt_number,
                    dispatch_id=active_att.dispatch_id,
                    worker_id=self.active_worker_id or active_att.worker_id,
                    worker_report_dict=mpay,
                    reconstructed_artifacts=staged_artifacts,
                )
                cur = self.store.get_task(task_id)
                assert cur is not None
                return cur

        msg = "Cancellation confirmation timed out before worker sent TASK_CANCELLED"
        self.metrics.inc_counter("cancellations_unknown_total")
        self.store.record_attempt_cancellation_unknown(
            active_att.dispatch_id, msg, cancel_request_id=cancel_req_id
        )
        return self.store.transition_task(
            task_id, ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN, error_message=msg, reason=msg
        )

    def prepare_git_quarantine(
        self,
        task_id: str,
        attempt_id: int | str,
        quarantine_root: Optional[str | Path] = None,
        commit_message: str = "AEO Candidate Execution Artifacts",
        parent_commit: Optional[str] = None,
    ) -> QuarantineImportResult:
        """Imports staged artifacts into an isolated bare Git quarantine repository."""
        self._trigger_boundary(
            FaultCheckpoint.BEFORE_GIT_QUARANTINE_IMPORT,
            {"task_id": task_id, "attempt_id": attempt_id},
        )
        root = quarantine_root or (self.staging_root.parent / "quarantine")
        importer = QuarantineGitImporter(root)
        attempt_dir = self.staging_manager.get_attempt_dir(task_id, attempt_id)

        staged_files: dict[str, Path] = {}
        for p in attempt_dir.rglob("*"):
            if p.is_file() and not p.name.startswith("."):
                rel = p.relative_to(attempt_dir).as_posix()
                staged_files[rel] = p

        return importer.ingest_staged_artifacts(
            task_id=task_id,
            attempt_id=attempt_id,
            staged_files=staged_files,
            commit_message=commit_message,
            parent_commit=parent_commit,
        )

    # --- Backward-Compatible In-Process Dispatcher (Stage 0.6.22) ---
    def dispatch_and_execute(
        self,
        task_id: str,
        worker: WorkerInterface,
        timeout_seconds: float = 300.0,
    ) -> StructuredTaskResult:
        """Executes the in-process vertical slice: dispatch -> bridge frames -> worker -> validate -> persist."""
        task = self.store.get_task(task_id)
        if not task:
            raise KeyError(f"Task '{task_id}' not found.")

        task = self.store.transition_task(
            task_id=task_id,
            target_status=ControlPlaneTaskStatus.DISPATCHED,
            reason="Dispatching task execution spec to worker",
        )

        dispatch_id = f"disp_{uuid.uuid4().hex[:12]}"
        stream_id = self._stream_counter
        self._stream_counter += 1
        tracker = StreamSequenceTracker(stream_id=stream_id, initial_seq=0)
        self._stream_trackers[stream_id] = tracker

        self.store.record_dispatch_attempt(
            task_id=task.task_id,
            attempt_number=task.attempt_count,
            worker_id=getattr(worker, "worker_id", "inprocess-worker"),
            dispatch_id=dispatch_id,
            stream_id=stream_id,
        )

        spec = TaskExecutionSpec(
            task_id=task.task_id,
            attempt_id=task.attempt_count,
            objective=task.objective,
            parameters=task.metadata,
            timeout_seconds=timeout_seconds,
            session_nonce=uuid.uuid4().hex,
        )

        spec_payload = json.dumps(
            {
                "task_id": spec.task_id,
                "attempt_id": spec.attempt_id,
                "objective": spec.objective,
                "timeout_seconds": spec.timeout_seconds,
                "session_nonce": spec.session_nonce,
            }
        ).encode("utf-8")

        wire_frame = BridgeFrame(
            frame_type=FrameType.DATA,
            stream_id=stream_id,
            sequence_number=0,
            flags=FrameFlags.FIN,
            payload=spec_payload,
        )
        wire_bytes = encode_frame(wire_frame)

        received_frame = decode_frame(wire_bytes)
        action, _ = tracker.process_incoming_frame(received_frame)
        if action != SequenceAction.ACCEPTED_IN_ORDER:
            raise RuntimeError(f"Bridge protocol failed to accept dispatch frame: {action}")

        self.store.record_attempt_acknowledged(dispatch_id)
        task = self.store.transition_task(
            task_id=task_id,
            target_status=ControlPlaneTaskStatus.RUNNING,
            reason=f"Worker accepted task execution request on bridge stream {stream_id}",
        )

        worker.submit_task(spec)
        self.store.record_attempt_progress(dispatch_id)

        if isinstance(worker, SimulatedWorker):
            worker.run_to_completion()

        report = worker.get_result(task_id)
        if not report:
            self.store.record_attempt_completion(
                dispatch_id=dispatch_id,
                status=AttemptStatus.FAILED,
                error_message="Worker terminated without returning a result report",
            )
            self.store.transition_task(
                task_id=task_id,
                target_status=ControlPlaneTaskStatus.FAILED,
                error_message="Worker terminated without returning a result report",
            )
            return self._build_error_result(task_id, task.attempt_count, "Worker terminated without report")

        self.store.transition_task(
            task_id=task_id,
            target_status=ControlPlaneTaskStatus.RESULT_RECEIVED,
            reason="Raw result report received from worker",
        )
        self.store.transition_task(
            task_id=task_id,
            target_status=ControlPlaneTaskStatus.VALIDATING,
            reason="Beginning structural and hash integrity validation",
        )

        validated_result = self.validator.collect_and_validate(
            report=report,
            expected_task_id=task_id,
            expected_attempt_id=task.attempt_count,
        )

        if not validated_result.is_valid:
            err = "; ".join(validated_result.validation_errors)
            self.store.record_attempt_completion(
                dispatch_id=dispatch_id,
                status=AttemptStatus.FAILED,
                error_message=f"Validation failed: {err}",
            )
            self.store.transition_task(
                task_id=task_id,
                target_status=ControlPlaneTaskStatus.FAILED,
                error_message=f"Validation failed: {err}",
            )
        elif report.status != WorkerStatus.COMPLETED:
            err = report.stderr_summary or f"Worker reported status {report.status.value}"
            self.store.record_attempt_completion(
                dispatch_id=dispatch_id,
                status=AttemptStatus.FAILED,
                error_message=err,
            )
            self.store.transition_task(
                task_id=task_id,
                target_status=ControlPlaneTaskStatus.FAILED,
                error_message=err,
            )
        else:
            self.store.record_attempt_completion(
                dispatch_id=dispatch_id,
                status=AttemptStatus.COMPLETED,
                result_reference=validated_result.result_id,
            )
            self.store.transition_task(
                task_id=task_id,
                target_status=ControlPlaneTaskStatus.COMPLETED,
                reason="Task completed and structurally validated successfully",
                result_reference=validated_result.result_id,
            )

        return validated_result

    def record_human_acceptance(
        self,
        task_id: str,
        attempt_number: int,
        operator_id: str,
        notes: str = "",
    ) -> Any:
        """Records explicit human operator review and advances provenance to ENGINEERING_ACCEPTED."""
        att = self.store.get_latest_attempt(task_id)
        disp_id = att.dispatch_id if att else None
        verif_ent_id = f"{disp_id}:verification" if disp_id else f"{task_id}:verification"
        verif_ev = self.store.provenance.get_latest_event(
            entity_type=ProvenanceEntityType.VERIFICATION.value, entity_id=verif_ent_id
        )
        if verif_ev is None:
            verif_ev = self.store.provenance.get_latest_event(
                entity_type=ProvenanceEntityType.VERIFICATION.value, task_id=task_id
            )
        if verif_ev is None:
            raise ProvenanceError(
                f"Cannot record human acceptance for task '{task_id}' before verification is recorded",
                error_code="ACCEPTANCE_WITHOUT_VERIFICATION",
            )
        return self.store.provenance.append_event(
            entity_type=ProvenanceEntityType.HUMAN_ACCEPTANCE,
            entity_id=f"{task_id}:att:{attempt_number}:human_acceptance",
            actor=f"HUMAN:{operator_id}",
            task_id=task_id,
            attempt_number=attempt_number,
            dispatch_id=disp_id,
            predecessor_event_id=verif_ev.event_id if verif_ev else None,
            payload={
                "operator_id": operator_id,
                "notes": notes,
                "explicit_human_approval": True,
                "stage": VerificationStage.ENGINEERING_ACCEPTED.value,
            },
        )

    def verify_provenance(
        self,
        *,
        expected_tip_digest: Optional[str] = None,
        require_complete_chain_for_tasks: Optional[list[str]] = None,
    ) -> ProvenanceVerificationReport:
        """Runs full fail-closed provenance integrity verification across stored chain events."""
        return self.store.provenance.verify_chain(
            expected_tip_digest=expected_tip_digest,
            require_complete_chain_for_tasks=require_complete_chain_for_tasks,
        )

    def get_security_summary(self) -> dict[str, Any]:
        counters = self.metrics.summarize().get("counters", {})
        return {
            "denied_auth": counters.get("failed_auth_attempts_total", 0),
            "denied_authz": counters.get("failed_authz_attempts_total", 0),
            "capability_configured": self.session_authorizer.has_capability,
            "require_auth": self.session_authorizer.require_auth,
        }

    def generate_morning_report(self) -> str:
        """Generates the morning engineering report from persisted state and live telemetry."""
        self.sync_worker_health()
        prov_report = self.verify_provenance()
        metrics_sum = self.metrics.summarize()
        sec_sum = self.get_security_summary()
        return self.reporter.generate_markdown_report(
            watchdog_snapshots=self.watchdog.get_all_worker_health(),
            metrics_summary=metrics_sum,
            provenance_report=prov_report,
            security_summary=sec_sum,
        )

    def request_production_execution(self, task_id: str) -> None:
        """Fail-closed gate for production remote execution."""
        raise ExecutionBackendUnavailableError(
            "EXECUTION_BACKEND_UNAVAILABLE: External Linux Execution Plane (Scope B) "
            "is unprovisioned and unauthorized. Untrusted execution on host is prohibited."
        )

    def request_canonical_promotion(self, task_id: str) -> None:
        """Fail-closed gate for canonical repository promotion."""
        raise PromotionNotAvailableError(
            "PROMOTION_NOT_AVAILABLE: Production Git promotion pipeline is unprovisioned and locked. "
            "Operator manual review required."
        )

    def close_ipc(self) -> None:
        """Closes IPC server, watchdog thread, and worker connections gracefully."""
        self._cleanup_ephemeral_cap_file()
        self.watchdog.stop(timeout=2.0)
        try:
            self.sync_worker_health()
        except Exception:
            pass

        for wid, tr in list(self._worker_transports.items()):
            try:
                tr.close()
            except Exception:
                pass
        self._worker_transports.clear()

        if self.worker_transport:
            try:
                self.worker_transport.close()
            except Exception:
                pass
            self.worker_transport = None

        if self.ipc_server:
            try:
                self.ipc_server.close()
            except Exception:
                pass
            self.ipc_server = None

        if self._worker_process:
            try:
                self._worker_process.terminate()
                self._worker_process.wait(timeout=2.0)
            except Exception:
                pass
            self._worker_process = None

    def close(self) -> None:
        """Closes IPC resources, staging coordinator, AND SQLite connection cleanly."""
        self.close_ipc()
        try:
            if hasattr(self.staging_manager, "close"):
                self.staging_manager.close()
        except Exception:
            pass
        try:
            self._conn.close()
        except Exception:
            pass

    def _build_error_result(self, task_id: str, attempt_id: int, error_msg: str) -> StructuredTaskResult:
        return StructuredTaskResult(
            result_id=f"res_{uuid.uuid4().hex[:12]}",
            task_id=task_id,
            attempt_id=attempt_id,
            candidate_id="",
            worker_status=WorkerStatus.ERROR.value,
            artifact_manifest={},
            artifacts={},
            execution_metadata={},
            collection_timestamp="",
            validation_status=ResultValidationStatus.VALIDATION_FAILED,
            evidence_level=EvidenceLevel.WORKER_REPORTED_CLAIM,
            validation_errors=[error_msg],
        )
