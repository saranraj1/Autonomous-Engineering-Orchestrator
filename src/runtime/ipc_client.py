"""Worker IPC Client Adapter (Stage 0.6.23).

Provides the high-level communications client used by the separate worker process
to interface with the AEO Control Plane over 24-byte wire frames.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time
from typing import Any, Dict, Optional, Tuple

from src.bridge.messages import (
    AppMessageType,
    ApplicationProtocolError,
    AuthChallengePayload,
    AuthRejectedPayload,
    AuthResponsePayload,
    compute_result_digest,
    create_app_frame,
    parse_app_frame,
)
from src.bridge.protocol import (
    PROTOCOL_VERSION,
    BridgeFrame,
    FrameFlags,
    FrameType,
)
from src.bridge.session_auth import (
    SessionAuthenticationError,
    compute_handshake_proof,
    compute_server_ack_proof,
    derive_session_key,
    normalize_capability_bytes,
    sign_message_payload,
    verify_message_payload,
)
from src.bridge.transport import (
    BridgeTransportClient,
    FrameTransport,
    TransportClosedError,
    TransportTimeoutError,
)


class WorkerIpcClient:
    """Manages protocol framing and authenticated application messaging for a worker process."""

    def __init__(
        self,
        worker_id: str,
        host: str = "127.0.0.1",
        port: int = 0,
        *,
        session_capability: Optional[str | bytes] = None,
        require_session_auth: Optional[bool] = None,
    ):
        self.worker_id = worker_id
        self.host = host
        self.port = port
        self.transport: Optional[FrameTransport] = None
        self._seq: int = 0
        self.stream_id: int = 1
        self._session_capability_bytes: Optional[bytes] = (
            normalize_capability_bytes(session_capability)
            if session_capability is not None
            else None
        )
        self._require_session_auth: bool = (
            bool(require_session_auth)
            if require_session_auth is not None
            else (self._session_capability_bytes is not None)
        )
        self.session_id: Optional[str] = None
        self.capability_id: str = ""
        self.session_key: Optional[bytes] = None
        self.session_role: str = ""
        self.session_epoch: int = 0
        self._tx_auth_seq: int = 0
        self._rx_auth_seq: int = 0
        self._pending_client_nonce: str = ""

    def connect(self, timeout: float = 5.0) -> None:
        """Connects to the control plane IPC transport."""
        self.transport = BridgeTransportClient.connect(port=self.port, host=self.host, timeout=timeout)

    def _next_seq(self) -> int:
        s = self._seq
        self._seq = (self._seq + 1) & 0xFFFFFFFF
        return s

    def _send_app_message(
        self,
        msg_type: AppMessageType,
        payload_dict: dict[str, Any],
        *,
        flags: FrameFlags = FrameFlags.NONE,
        timeout: float = 5.0,
        sign: bool = True,
    ) -> None:
        if not self.transport:
            raise TransportClosedError("Not connected")
        seq = self._next_seq()
        payload_to_send = payload_dict
        if sign and self.session_key is not None and self.session_id:
            self._tx_auth_seq += 1
            payload_to_send = sign_message_payload(
                self.session_key,
                session_id=self.session_id,
                msg_type=msg_type.value,
                auth_seq=self._tx_auth_seq,
                stream_id=self.stream_id,
                wire_seq=seq,
                payload=payload_dict,
                capability_id=self.capability_id,
            )
        frame = create_app_frame(
            msg_type=msg_type,
            payload_dict=payload_to_send,
            stream_id=self.stream_id,
            sequence_number=seq,
            flags=flags,
        )
        self.transport.send_frame(frame, timeout=timeout)

    def send_hello(
        self,
        capabilities: Optional[dict[str, Any]] = None,
        timeout: float = 5.0,
        *,
        is_reconnect: bool = False,
        previous_session_id: str = "",
        client_nonce: Optional[str] = None,
    ) -> str:
        """Performs initial registration handshake message with control plane."""
        if not self.transport:
            raise TransportClosedError("Not connected")

        self.session_key = None
        self.session_id = None
        self._tx_auth_seq = 0
        self._rx_auth_seq = 0
        nonce = client_nonce or secrets.token_hex(24)
        auth_active = bool(
            self._session_capability_bytes is not None or self._require_session_auth
        )
        self._pending_client_nonce = nonce if auth_active else ""

        caps = dict(capabilities or {"modes": ["SUCCESS", "WORKER_FAILURE", "TIMEOUT", "INTERRUPTED"]})
        caps.setdefault("pid", os.getpid())
        payload = {
            "worker_id": self.worker_id,
            "protocol_version": PROTOCOL_VERSION,
            "capabilities": caps,
            "client_nonce": nonce if auth_active else "",
            "is_reconnect": bool(is_reconnect),
            "previous_session_id": str(previous_session_id or ""),
            "auth_requested": auth_active,
            "timestamp": time.time(),
        }
        self._send_app_message(AppMessageType.HELLO, payload, timeout=timeout, sign=False)
        return nonce

    def complete_handshake(
        self,
        capabilities: Optional[dict[str, Any]] = None,
        timeout: float = 5.0,
        *,
        is_reconnect: bool = False,
        previous_session_id: str = "",
    ) -> tuple[AppMessageType, dict[str, Any]]:
        """Executes full HELLO -> AUTH_CHALLENGE -> AUTH_RESPONSE -> HELLO_ACK handshake."""
        client_nonce = self.send_hello(
            capabilities=capabilities,
            timeout=timeout,
            is_reconnect=is_reconnect,
            previous_session_id=previous_session_id,
        )
        if not self.transport:
            raise TransportClosedError("Not connected")

        frame = self.transport.receive_frame(timeout=timeout)
        msg_type, payload = parse_app_frame(frame)

        if msg_type == AppMessageType.AUTH_REJECTED:
            rej = AuthRejectedPayload.from_dict(payload)
            raise SessionAuthenticationError(
                rej.reason or "Handshake rejected by Control Plane",
                error_code=rej.error_code,
                session_id=rej.session_id,
            )

        if msg_type == AppMessageType.AUTH_CHALLENGE:
            chg = AuthChallengePayload.from_dict(payload)
            if self._session_capability_bytes is None:
                raise SessionAuthenticationError(
                    "Control Plane requires session capability but worker has no capability secret",
                    error_code="MISSING_WORKER_CAPABILITY",
                    session_id=chg.session_id,
                )
            proof = compute_handshake_proof(
                self._session_capability_bytes,
                worker_id=self.worker_id,
                session_id=chg.session_id,
                challenge_id=chg.challenge_id,
                server_nonce=chg.server_nonce,
                client_nonce=client_nonce,
                is_reconnect=is_reconnect,
                previous_session_id=previous_session_id,
            )
            resp = AuthResponsePayload(
                challenge_id=chg.challenge_id,
                session_id=chg.session_id,
                worker_id=self.worker_id,
                client_nonce=client_nonce,
                server_nonce=chg.server_nonce,
                hmac_proof=proof,
                is_reconnect=bool(is_reconnect),
                previous_session_id=str(previous_session_id or ""),
            )
            self._send_app_message(AppMessageType.AUTH_RESPONSE, resp.to_dict(), timeout=timeout, sign=False)

            ack_frame = self.transport.receive_frame(timeout=timeout)
            ack_type, ack_payload = parse_app_frame(ack_frame)
            if ack_type == AppMessageType.AUTH_REJECTED:
                rej = AuthRejectedPayload.from_dict(ack_payload)
                raise SessionAuthenticationError(
                    rej.reason or "Authentication proof rejected",
                    error_code=rej.error_code,
                    session_id=rej.session_id or chg.session_id,
                )
            if ack_type != AppMessageType.HELLO_ACK:
                raise ApplicationProtocolError(f"Expected HELLO_ACK after AUTH_RESPONSE, got {ack_type.value}")

            role = str(ack_payload.get("role", "WORKER"))
            expected_server_hmac = compute_server_ack_proof(
                self._session_capability_bytes,
                worker_id=self.worker_id,
                session_id=chg.session_id,
                challenge_id=chg.challenge_id,
                server_nonce=chg.server_nonce,
                client_nonce=client_nonce,
                role=role,
            )
            actual_server_hmac = str(ack_payload.get("server_hmac") or "")
            if not hmac.compare_digest(actual_server_hmac.lower(), expected_server_hmac.lower()):
                raise SessionAuthenticationError(
                    "Control Plane HELLO_ACK server proof verification failed",
                    error_code="INVALID_SERVER_ACK_PROOF",
                    session_id=chg.session_id,
                )

            self.session_id = chg.session_id
            self.capability_id = chg.capability_id
            self.session_role = role
            self.session_epoch = int(ack_payload.get("epoch", 1))
            self.session_key = derive_session_key(
                self._session_capability_bytes,
                session_id=chg.session_id,
                server_nonce=chg.server_nonce,
                client_nonce=client_nonce,
                worker_id=self.worker_id,
            )
            self._tx_auth_seq = 0
            self._rx_auth_seq = 0
            return ack_type, ack_payload

        if msg_type == AppMessageType.HELLO_ACK:
            if self._require_session_auth or self._session_capability_bytes is not None:
                raise SessionAuthenticationError(
                    "Control Plane returned unauthenticated HELLO_ACK when session authentication is required",
                    error_code="DOWNGRADE_OR_UNAUTHENTICATED_CP",
                )
            self.session_id = str(payload.get("session_id") or "")
            self.session_role = str(payload.get("role") or "UNAUTHENTICATED_LEGACY")
            return msg_type, payload

        raise ApplicationProtocolError(f"Unexpected handshake response: {msg_type.value}")

    def send_task_accepted(
        self,
        task_id: str,
        attempt_id: int | str,
        dispatch_id: str = "",
        dispatch_digest: str = "",
        duplicate_replay: bool = False,
        timeout: float = 5.0,
    ) -> None:
        """Notifies control plane that a dispatched task has been accepted."""
        payload = {
            "worker_id": self.worker_id,
            "task_id": task_id,
            "attempt_id": attempt_id,
            "dispatch_id": dispatch_id,
            "dispatch_digest": dispatch_digest,
            "duplicate_replay": duplicate_replay,
            "accepted_at": time.time(),
        }
        self._send_app_message(AppMessageType.TASK_ACCEPTED, payload, timeout=timeout)

    def send_dispatch_rejected(
        self,
        task_id: str,
        attempt_id: int | str,
        dispatch_id: str,
        reason: str,
        error_code: str = "DISPATCH_CONFLICT",
        existing_digest: str = "",
        incoming_digest: str = "",
        timeout: float = 5.0,
    ) -> None:
        """Rejects a malformed, conflicting, or stale dispatch."""
        payload = {
            "worker_id": self.worker_id,
            "task_id": str(task_id),
            "attempt_id": attempt_id,
            "dispatch_id": str(dispatch_id),
            "reason": reason,
            "error_code": error_code,
            "existing_digest": existing_digest,
            "incoming_digest": incoming_digest,
        }
        self._send_app_message(AppMessageType.DISPATCH_REJECTED, payload, timeout=timeout)

    def send_progress(
        self,
        task_id: str,
        attempt_id: int,
        step_name: str,
        percentage: float,
        message: str,
        dispatch_id: str = "",
        timeout: float = 5.0,
    ) -> None:
        """Sends step progress event."""
        payload = {
            "worker_id": self.worker_id,
            "task_id": task_id,
            "attempt_id": attempt_id,
            "dispatch_id": dispatch_id,
            "step_name": step_name,
            "percentage": percentage,
            "message": message,
            "timestamp": time.time(),
        }
        self._send_app_message(AppMessageType.TASK_PROGRESS, payload, timeout=timeout)

    def send_artifact_chunk(
        self,
        task_id: str,
        attempt_id: int | str,
        artifact_path: str,
        chunk_index: int,
        total_chunks: int,
        chunk_bytes: bytes,
        total_size: int,
        final_sha256: str,
        dispatch_id: str = "",
        artifact_id: str = "",
        timeout: float = 5.0,
    ) -> None:
        """Transmits a single chunk of a binary artifact with rigorous 10-tuple transfer identity."""
        chunk_b64 = base64.b64encode(chunk_bytes).decode("ascii")
        chunk_sha = hashlib.sha256(chunk_bytes).hexdigest()
        eff_art_id = artifact_id or artifact_path

        payload = {
            "worker_id": self.worker_id,
            "task_id": str(task_id),
            "attempt_id": attempt_id,
            "dispatch_id": str(dispatch_id),
            "artifact_id": eff_art_id,
            "relative_path": artifact_path,
            "artifact_path": artifact_path,
            "chunk_index": chunk_index,
            "total_chunks": total_chunks,
            "chunk_data_b64": chunk_b64,
            "chunk_sha256": chunk_sha,
            "chunk_size": len(chunk_bytes),
            "chunk_length": len(chunk_bytes),
            "total_size": total_size,
            "artifact_length": total_size,
            "final_sha256": final_sha256,
            "artifact_sha256": final_sha256,
        }
        self._send_app_message(AppMessageType.ARTIFACT_CHUNK, payload, timeout=timeout)

    def send_heartbeat(
        self,
        current_task_id: Optional[str] = None,
        attempt_id: Optional[int | str] = None,
        cpu_percent: Optional[float] = None,
        state: Optional[str] = None,
        dispatch_id: Optional[str] = None,
        monotonic_seq: int = 0,
        timeout: float = 5.0,
    ) -> None:
        """Sends a keepalive heartbeat ping to the Control Plane."""
        eff_state = state or ("BUSY" if current_task_id else "IDLE")
        payload = {
            "worker_id": self.worker_id,
            "timestamp": time.time(),
            "current_task_id": current_task_id,
            "attempt_id": attempt_id,
            "cpu_percent": cpu_percent,
            "state": eff_state,
            "dispatch_id": dispatch_id,
            "monotonic_seq": monotonic_seq,
        }
        self._send_app_message(AppMessageType.HEARTBEAT, payload, timeout=timeout)

    def send_cancellation_ack(
        self,
        task_id: str,
        attempt_id: int | str,
        dispatch_id: str,
        cancel_request_id: str = "",
        worker_state: str = "CANCELLING",
        reason: str = "",
        timeout: float = 5.0,
    ) -> None:
        """Sends immediate acknowledgment of TASK_CANCEL receipt prior to final stop confirmation."""
        payload = {
            "worker_id": self.worker_id,
            "task_id": str(task_id),
            "attempt_id": attempt_id,
            "dispatch_id": str(dispatch_id),
            "cancel_request_id": str(cancel_request_id),
            "acknowledged_at": time.time(),
            "worker_state": worker_state,
            "reason": reason,
        }
        self._send_app_message(AppMessageType.TASK_CANCEL_ACK, payload, timeout=timeout)

    def send_cancellation_confirmed(
        self,
        task_id: str,
        attempt_id: int | str,
        dispatch_id: str,
        cancel_request_id: str = "",
        reason: str = "",
        timeout: float = 5.0,
    ) -> None:
        """Sends explicit confirmation that task execution was cancelled."""
        payload = {
            "worker_id": self.worker_id,
            "task_id": str(task_id),
            "attempt_id": attempt_id,
            "dispatch_id": str(dispatch_id),
            "cancel_request_id": str(cancel_request_id),
            "cancelled_at": time.time(),
            "status": "CANCELLED",
            "reason": reason,
        }
        self._send_app_message(AppMessageType.TASK_CANCELLED, payload, timeout=timeout)

    def send_worker_state_response(
        self,
        query_id: str,
        active_task_id: Optional[str],
        active_dispatch_id: Optional[str],
        entries: dict[str, dict[str, Any]],
        compaction_horizon_exceeded: bool = False,
        active_entry_count: int = 0,
        tombstone_count: int = 0,
        pruned_tombstone_count: int = 0,
        max_entries: int = 256,
        max_tombstones: int = 4096,
        tombstone_ttl_seconds: Optional[float] = 7 * 86400.0,
        watermarks: Optional[dict[str, dict[str, Any]]] = None,
        timeout: float = 5.0,
    ) -> None:
        """Replies to Control Plane WORKER_STATE_QUERY with durable worker ledger snapshot."""
        payload = {
            "worker_id": self.worker_id,
            "query_id": query_id,
            "active_task_id": active_task_id,
            "active_dispatch_id": active_dispatch_id,
            "entries": entries,
            "compaction_horizon_exceeded": bool(compaction_horizon_exceeded),
            "active_entry_count": int(active_entry_count),
            "tombstone_count": int(tombstone_count),
            "pruned_tombstone_count": int(pruned_tombstone_count),
            "max_entries": int(max_entries),
            "max_tombstones": int(max_tombstones),
            "tombstone_ttl_seconds": tombstone_ttl_seconds,
            "watermarks": watermarks or {},
        }
        self._send_app_message(AppMessageType.WORKER_STATE_RESPONSE, payload, timeout=timeout)

    def send_task_result(
        self,
        task_id: str,
        attempt_id: int,
        status: str,
        artifact_manifest: dict[str, str],
        exit_code: int,
        duration_seconds: float,
        stdout_summary: str,
        stderr_summary: str,
        dispatch_id: str = "",
        result_id: str = "",
        result_digest: str = "",
        timeout: float = 5.0,
    ) -> None:
        """Sends final structured result metadata."""
        eff_result_id = result_id or (f"res_{dispatch_id}" if dispatch_id else f"res_{task_id}_{attempt_id}")
        payload = {
            "worker_id": self.worker_id,
            "task_id": task_id,
            "attempt_id": attempt_id,
            "dispatch_id": dispatch_id,
            "result_id": eff_result_id,
            "status": status,
            "artifact_manifest": artifact_manifest,
            "artifact_hashes": artifact_manifest,
            "exit_code": exit_code,
            "duration_seconds": duration_seconds,
            "stdout_summary": stdout_summary,
            "stderr_summary": stderr_summary,
            "reported_at": time.time(),
        }
        payload["result_digest"] = result_digest or compute_result_digest(payload)
        self._send_app_message(AppMessageType.TASK_RESULT, payload, flags=FrameFlags.FIN, timeout=timeout)

    def send_task_error(
        self,
        task_id: str,
        attempt_id: int,
        error_message: str,
        dispatch_id: str = "",
        timeout: float = 5.0,
    ) -> None:
        """Reports a fatal worker error."""
        payload = {
            "worker_id": self.worker_id,
            "task_id": task_id,
            "attempt_id": attempt_id,
            "dispatch_id": dispatch_id,
            "error_message": error_message,
            "timestamp": time.time(),
        }
        self._send_app_message(AppMessageType.TASK_ERROR, payload, flags=FrameFlags.FIN, timeout=timeout)

    def receive_message(self, timeout: Optional[float] = 10.0) -> tuple[AppMessageType, dict[str, Any]]:
        """Receives, verifies session authentication if active, and parses next message."""
        if not self.transport:
            raise TransportClosedError("Not connected")
        frame = self.transport.receive_frame(timeout=timeout)
        msg_type, payload = parse_app_frame(frame)
        if self.session_key is not None and self.session_id:
            ok, new_seq, err_code, err_reason = verify_message_payload(
                self.session_key,
                expected_session_id=self.session_id,
                msg_type=msg_type.value,
                payload=payload,
                stream_id=frame.stream_id,
                wire_seq=frame.sequence_number,
                last_rx_seq=self._rx_auth_seq,
            )
            if not ok:
                raise SessionAuthenticationError(
                    f"Incoming Control Plane message {msg_type.value} failed authentication: {err_reason}",
                    error_code=err_code,
                    session_id=self.session_id,
                )
            self._rx_auth_seq = new_seq
        return msg_type, payload

    def close(self) -> None:
        """Closes transport connection."""
        if self.transport:
            try:
                self._send_app_message(
                    AppMessageType.CLOSE,
                    {"worker_id": self.worker_id},
                    flags=FrameFlags.FIN,
                    timeout=1.0,
                )
            except Exception:
                pass
            self.transport.close()
            self.transport = None
