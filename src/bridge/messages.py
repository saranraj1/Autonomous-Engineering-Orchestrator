"""Application-Level Bridge Message Contracts (Stage 0.6.23).

Defines structured message types transported over the 24-byte binary wire frames:
  - HELLO / HELLO_ACK: Worker registration and handshake.
  - TASK_SUBMIT: Task execution request dispatched from control plane.
  - TASK_ACCEPTED: Worker acknowledgement of task execution spec.
  - TASK_PROGRESS: Step progress events from worker.
  - TASK_RESULT: Final structured result report metadata.
  - TASK_ERROR: Worker-reported execution or internal failure.
  - TASK_CANCEL / TASK_CANCELLED: Cancellation request and confirmation.
  - HEARTBEAT / HEARTBEAT_ACK: Keepalive pings.
  - ARTIFACT_CHUNK: Chunked binary artifact transfer.
  - CLOSE: Graceful transport termination.
"""

from __future__ import annotations

import enum
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from src.bridge.protocol import BridgeFrame, FrameFlags, FrameType


class AppMessageType(str, enum.Enum):
    """High-level application message types encapsulated in FrameType.DATA."""
    HELLO = "HELLO"
    AUTH_CHALLENGE = "AUTH_CHALLENGE"
    AUTH_RESPONSE = "AUTH_RESPONSE"
    AUTH_REJECTED = "AUTH_REJECTED"
    HELLO_ACK = "HELLO_ACK"
    TASK_SUBMIT = "TASK_SUBMIT"
    TASK_ACCEPTED = "TASK_ACCEPTED"
    TASK_PROGRESS = "TASK_PROGRESS"
    TASK_RESULT = "TASK_RESULT"
    TASK_ERROR = "TASK_ERROR"
    TASK_CANCEL = "TASK_CANCEL"
    TASK_CANCEL_ACK = "TASK_CANCEL_ACK"
    TASK_CANCELLED = "TASK_CANCELLED"
    DISPATCH_REJECTED = "DISPATCH_REJECTED"
    WORKER_STATE_QUERY = "WORKER_STATE_QUERY"
    WORKER_STATE_RESPONSE = "WORKER_STATE_RESPONSE"
    HEARTBEAT = "HEARTBEAT"
    HEARTBEAT_ACK = "HEARTBEAT_ACK"
    ARTIFACT_CHUNK = "ARTIFACT_CHUNK"
    CLOSE = "CLOSE"
    RESULT_ACK = "RESULT_ACK"


def compute_dispatch_digest(
    task_id: str,
    attempt_id: int | str,
    dispatch_id: str,
    objective: str,
    parameters: Optional[dict[str, Any]] = None,
    timeout_seconds: float = 300.0,
) -> str:
    """Computes canonical SHA-256 digest binding a dispatch identity to its execution payload."""
    canonical = {
        "task_id": str(task_id),
        "attempt_id": attempt_id,
        "dispatch_id": str(dispatch_id),
        "objective": str(objective),
        "parameters": parameters if parameters is not None else {},
        "timeout_seconds": float(timeout_seconds),
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def compute_result_digest(result_dict: dict[str, Any]) -> str:
    """Computes canonical SHA-256 digest over authoritative worker result fields."""
    canonical = {
        "task_id": str(result_dict.get("task_id", "")),
        "attempt_id": result_dict.get("attempt_id", 1),
        "dispatch_id": str(result_dict.get("dispatch_id", "")),
        "status": str(result_dict.get("status", "")),
        "exit_code": int(result_dict.get("exit_code", 0)),
        "artifact_hashes": dict(sorted((result_dict.get("artifact_hashes") or {}).items())),
        "artifacts": dict(sorted((result_dict.get("artifacts") or {}).items())),
        "stdout_summary": str(result_dict.get("stdout_summary", "")),
        "stderr_summary": str(result_dict.get("stderr_summary", "")),
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


MAX_JSON_DEPTH = 32
INT64_MIN = -(1 << 63)
INT64_MAX = (1 << 63) - 1


def _require_dict(data: Any, context: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ApplicationProtocolError(f"{context} must be a JSON object")
    return data


def _require_str(data: dict[str, Any], key: str, context: str, *, allow_empty: bool = False) -> str:
    if key not in data:
        raise ApplicationProtocolError(f"Missing required field '{key}' in {context}")
    val = data[key]
    if not isinstance(val, str):
        raise ApplicationProtocolError(f"Field '{key}' in {context} must be a string")
    if not allow_empty and not val:
        raise ApplicationProtocolError(f"Field '{key}' in {context} cannot be empty")
    return val


def _optional_str(data: dict[str, Any], key: str, context: str, default: str = "") -> str:
    val = data.get(key, default)
    if val is None:
        return default
    if not isinstance(val, str):
        raise ApplicationProtocolError(f"Field '{key}' in {context} must be a string")
    return val


def _require_int(
    data: dict[str, Any],
    key: str,
    context: str,
    *,
    min_value: Optional[int] = None,
    max_value: Optional[int] = INT64_MAX,
) -> int:
    if key not in data:
        raise ApplicationProtocolError(f"Missing required integer field '{key}' in {context}")
    val = data[key]
    if isinstance(val, bool) or not isinstance(val, int):
        raise ApplicationProtocolError(f"Field '{key}' in {context} must be an integer")
    if min_value is not None and val < min_value:
        raise ApplicationProtocolError(f"Field '{key}' in {context} must be >= {min_value}")
    if max_value is not None and val > max_value:
        raise ApplicationProtocolError(f"Field '{key}' in {context} exceeds bounds {max_value}")
    return val


def _optional_int(
    data: dict[str, Any],
    key: str,
    context: str,
    default: int = 0,
    *,
    min_value: Optional[int] = None,
    max_value: Optional[int] = INT64_MAX,
) -> int:
    if key not in data or data[key] is None:
        return default
    return _require_int(data, key, context, min_value=min_value, max_value=max_value)


def _optional_float(
    data: dict[str, Any],
    key: str,
    context: str,
    default: float = 0.0,
    *,
    min_value: Optional[float] = None,
) -> float:
    if key not in data or data[key] is None:
        return default
    val = data[key]
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ApplicationProtocolError(f"Field '{key}' in {context} must be numeric")
    fval = float(val)
    if fval != fval or fval in (float("inf"), float("-inf")):
        raise ApplicationProtocolError(f"Field '{key}' in {context} must be finite")
    if min_value is not None and fval < min_value:
        raise ApplicationProtocolError(f"Field '{key}' in {context} must be >= {min_value}")
    return fval


def _validate_json_tree(obj: Any, *, max_depth: int = MAX_JSON_DEPTH) -> None:
    """Validates bounded nesting depth and integer bounds without stack overflow."""
    stack: list[tuple[Any, int]] = [(obj, 1)]
    while stack:
        current, depth = stack.pop()
        if depth > max_depth:
            raise ApplicationProtocolError(f"Payload exceeds maximum JSON nesting depth ({max_depth})")
        if isinstance(current, dict):
            for k, v in current.items():
                if not isinstance(k, str):
                    raise ApplicationProtocolError("JSON object keys must be strings")
                stack.append((v, depth + 1))
        elif isinstance(current, list):
            for item in current:
                stack.append((item, depth + 1))
        elif isinstance(current, int) and not isinstance(current, bool):
            if current < INT64_MIN or current > INT64_MAX:
                raise ApplicationProtocolError("Integer value exceeds 64-bit protocol bounds")
        elif isinstance(current, float):
            if current != current or current in (float("inf"), float("-inf")):
                raise ApplicationProtocolError("Non-finite float value is not permitted")


def _reject_json_constant(val: str) -> Any:
    raise ApplicationProtocolError(f"Invalid non-standard JSON constant: {val}")


def _parse_bounded_int(raw: str) -> int:
    if len(raw) > 25:
        raise ApplicationProtocolError("Numeric integer literal exceeds protocol width bounds")
    val = int(raw, 10)
    if val < INT64_MIN or val > INT64_MAX:
        raise ApplicationProtocolError("Numeric integer value exceeds 64-bit signed range")
    return val


class ApplicationProtocolError(Exception):
    """Raised when an application-level message violates schema or semantics."""


@dataclass
class ArtifactChunkPayload:
    """Rigorous 10-tuple transfer identity for chunked binary artifact streaming (Stage 0.6.24)."""
    task_id: str
    attempt_id: int | str
    dispatch_id: str
    artifact_id: str
    relative_path: str
    chunk_index: int
    total_chunks: int
    chunk_length: int
    artifact_length: int
    artifact_sha256: str
    chunk_data_b64: str

    def to_dict(self) -> dict[str, Any]:
        """Serializes to application dictionary, preserving legacy keys for backward compatibility."""
        return {
            "task_id": self.task_id,
            "attempt_id": self.attempt_id,
            "dispatch_id": self.dispatch_id,
            "artifact_id": self.artifact_id,
            "relative_path": self.relative_path,
            "chunk_index": self.chunk_index,
            "total_chunks": self.total_chunks,
            "chunk_length": self.chunk_length,
            "artifact_length": self.artifact_length,
            "artifact_sha256": self.artifact_sha256,
            "chunk_data_b64": self.chunk_data_b64,
            # Backward compatibility aliases for Stage 0.6.23:
            "artifact_path": self.relative_path,
            "final_sha256": self.artifact_sha256,
            "chunk_size": self.chunk_length,
            "total_size": self.artifact_length,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ArtifactChunkPayload:
        """Parses dictionary, handling both modern 10-tuple and legacy aliases."""
        data = _require_dict(data, "ArtifactChunkPayload")
        rel_path = data.get("relative_path") or data.get("artifact_path")
        if not isinstance(rel_path, str) or not rel_path:
            raise ApplicationProtocolError("Missing or invalid relative_path/artifact_path in chunk payload")

        sha256 = data.get("artifact_sha256") or data.get("final_sha256")
        if not isinstance(sha256, str) or not sha256:
            raise ApplicationProtocolError("Missing or invalid artifact_sha256/final_sha256 in chunk payload")

        chunk_b64 = _optional_str(data, "chunk_data_b64", "ArtifactChunkPayload", "")
        chunk_len_raw = data.get("chunk_length")
        if chunk_len_raw is None:
            chunk_len_raw = data.get("chunk_size")
        if chunk_len_raw is None:
            chunk_len = len(chunk_b64)
        else:
            if isinstance(chunk_len_raw, bool) or not isinstance(chunk_len_raw, int) or chunk_len_raw < 0 or chunk_len_raw > INT64_MAX:
                raise ApplicationProtocolError("Invalid chunk_length/chunk_size in ArtifactChunkPayload")
            chunk_len = chunk_len_raw

        art_len_raw = data.get("artifact_length")
        if art_len_raw is None:
            art_len_raw = data.get("total_size")
        if art_len_raw is None:
            art_len = chunk_len
        else:
            if isinstance(art_len_raw, bool) or not isinstance(art_len_raw, int) or art_len_raw < 0 or art_len_raw > INT64_MAX:
                raise ApplicationProtocolError("Invalid artifact_length/total_size in ArtifactChunkPayload")
            art_len = art_len_raw

        attempt_val = data.get("attempt_id", 1)
        if isinstance(attempt_val, bool) or not isinstance(attempt_val, (int, str)):
            raise ApplicationProtocolError("Invalid attempt_id in ArtifactChunkPayload")

        return cls(
            task_id=_optional_str(data, "task_id", "ArtifactChunkPayload", ""),
            attempt_id=attempt_val,
            dispatch_id=_optional_str(data, "dispatch_id", "ArtifactChunkPayload", ""),
            artifact_id=_optional_str(data, "artifact_id", "ArtifactChunkPayload", rel_path),
            relative_path=rel_path,
            chunk_index=_require_int(data, "chunk_index", "ArtifactChunkPayload", min_value=0),
            total_chunks=_require_int(data, "total_chunks", "ArtifactChunkPayload", min_value=0),
            chunk_length=chunk_len,
            artifact_length=art_len,
            artifact_sha256=sha256,
            chunk_data_b64=chunk_b64,
        )


@dataclass
class HeartbeatPayload:
    """Payload for worker-to-control-plane keepalive heartbeats."""
    worker_id: str
    timestamp: float = field(default_factory=lambda: 0.0)
    current_task_id: Optional[str] = None
    attempt_id: Optional[int | str] = None
    cpu_percent: Optional[float] = None
    state: str = "IDLE"
    dispatch_id: Optional[str] = None
    monotonic_seq: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "timestamp": self.timestamp,
            "current_task_id": self.current_task_id,
            "attempt_id": self.attempt_id,
            "cpu_percent": self.cpu_percent,
            "state": self.state,
            "dispatch_id": self.dispatch_id,
            "monotonic_seq": self.monotonic_seq,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HeartbeatPayload:
        data = _require_dict(data, "HeartbeatPayload")
        cur_tid = data.get("current_task_id")
        if cur_tid is not None and not isinstance(cur_tid, str):
            raise ApplicationProtocolError("Field 'current_task_id' in HeartbeatPayload must be a string or null")
        attempt_val = data.get("attempt_id")
        if attempt_val is not None and (isinstance(attempt_val, bool) or not isinstance(attempt_val, (int, str))):
            raise ApplicationProtocolError("Field 'attempt_id' in HeartbeatPayload must be int, str, or null")
        cpu_raw = data.get("cpu_percent")
        cpu_val = None if cpu_raw is None else _optional_float(data, "cpu_percent", "HeartbeatPayload", 0.0, min_value=0.0)
        disp_val = data.get("dispatch_id")
        if disp_val is not None and not isinstance(disp_val, str):
            raise ApplicationProtocolError("Field 'dispatch_id' in HeartbeatPayload must be a string or null")
        return cls(
            worker_id=_optional_str(data, "worker_id", "HeartbeatPayload", ""),
            timestamp=_optional_float(data, "timestamp", "HeartbeatPayload", 0.0, min_value=0.0),
            current_task_id=cur_tid,
            attempt_id=attempt_val,
            cpu_percent=cpu_val,
            state=_optional_str(data, "state", "HeartbeatPayload", "BUSY" if cur_tid else "IDLE"),
            dispatch_id=disp_val,
            monotonic_seq=_optional_int(data, "monotonic_seq", "HeartbeatPayload", 0, min_value=0),
        )


@dataclass
class DispatchPayload:
    """Canonical idempotent task dispatch envelope (Stage 0.6.25 — Workstream A)."""
    dispatch_id: str
    task_id: str
    attempt_id: int | str
    objective: str
    parameters: dict[str, Any] = field(default_factory=dict)
    timeout_seconds: float = 300.0
    dispatch_digest: str = ""
    created_at: str = ""

    def __post_init__(self) -> None:
        if not self.dispatch_digest:
            self.dispatch_digest = compute_dispatch_digest(
                task_id=self.task_id,
                attempt_id=self.attempt_id,
                dispatch_id=self.dispatch_id,
                objective=self.objective,
                parameters=self.parameters,
                timeout_seconds=self.timeout_seconds,
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "dispatch_id": self.dispatch_id,
            "task_id": self.task_id,
            "attempt_id": self.attempt_id,
            "objective": self.objective,
            "parameters": self.parameters,
            "timeout_seconds": self.timeout_seconds,
            "dispatch_digest": self.dispatch_digest,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DispatchPayload:
        data = _require_dict(data, "DispatchPayload")
        task_id = _require_str(data, "task_id", "DispatchPayload")
        if "attempt_id" not in data:
            raise ApplicationProtocolError("Missing required field 'attempt_id' in DispatchPayload")
        attempt_val = data["attempt_id"]
        if isinstance(attempt_val, bool) or not isinstance(attempt_val, (int, str)):
            raise ApplicationProtocolError("Field 'attempt_id' in DispatchPayload must be int or str")
        params = data.get("parameters")
        if params is None:
            params = {}
        elif not isinstance(params, dict):
            raise ApplicationProtocolError("Field 'parameters' in DispatchPayload must be a JSON object")
        return cls(
            dispatch_id=_optional_str(data, "dispatch_id", "DispatchPayload", ""),
            task_id=task_id,
            attempt_id=attempt_val,
            objective=_optional_str(data, "objective", "DispatchPayload", ""),
            parameters=params,
            timeout_seconds=_optional_float(data, "timeout_seconds", "DispatchPayload", 300.0, min_value=0.0),
            dispatch_digest=_optional_str(data, "dispatch_digest", "DispatchPayload", ""),
            created_at=_optional_str(data, "created_at", "DispatchPayload", ""),
        )


@dataclass
class DispatchRejectedPayload:
    """Worker rejection when a dispatch has mismatched digest, stale attempt, or invalid binding."""
    worker_id: str
    task_id: str
    attempt_id: int | str
    dispatch_id: str
    reason: str
    error_code: str = "DISPATCH_CONFLICT"
    existing_digest: str = ""
    incoming_digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "task_id": self.task_id,
            "attempt_id": self.attempt_id,
            "dispatch_id": self.dispatch_id,
            "reason": self.reason,
            "error_code": self.error_code,
            "existing_digest": self.existing_digest,
            "incoming_digest": self.incoming_digest,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DispatchRejectedPayload:
        data = _require_dict(data, "DispatchRejectedPayload")
        attempt_val = data.get("attempt_id", 1)
        if isinstance(attempt_val, bool) or not isinstance(attempt_val, (int, str)):
            raise ApplicationProtocolError("Field 'attempt_id' in DispatchRejectedPayload must be int or str")
        return cls(
            worker_id=_optional_str(data, "worker_id", "DispatchRejectedPayload", ""),
            task_id=_optional_str(data, "task_id", "DispatchRejectedPayload", ""),
            attempt_id=attempt_val,
            dispatch_id=_optional_str(data, "dispatch_id", "DispatchRejectedPayload", ""),
            reason=_optional_str(data, "reason", "DispatchRejectedPayload", ""),
            error_code=_optional_str(data, "error_code", "DispatchRejectedPayload", "DISPATCH_CONFLICT"),
            existing_digest=_optional_str(data, "existing_digest", "DispatchRejectedPayload", ""),
            incoming_digest=_optional_str(data, "incoming_digest", "DispatchRejectedPayload", ""),
        )


@dataclass
class CancellationRequestPayload:
    """Payload for control-plane to worker task abort request."""
    task_id: str
    attempt_id: int | str
    dispatch_id: str
    reason: str
    cancel_request_id: str = ""
    requested_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "attempt_id": self.attempt_id,
            "dispatch_id": self.dispatch_id,
            "reason": self.reason,
            "cancel_request_id": self.cancel_request_id,
            "requested_at": self.requested_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CancellationRequestPayload:
        data = _require_dict(data, "CancellationRequestPayload")
        task_id = _require_str(data, "task_id", "CancellationRequestPayload")
        if "attempt_id" not in data:
            raise ApplicationProtocolError("Missing required field 'attempt_id' in CancellationRequestPayload")
        attempt_val = data["attempt_id"]
        if isinstance(attempt_val, bool) or not isinstance(attempt_val, (int, str)):
            raise ApplicationProtocolError("Field 'attempt_id' in CancellationRequestPayload must be int or str")
        dispatch_id = _require_str(data, "dispatch_id", "CancellationRequestPayload")
        return cls(
            task_id=task_id,
            attempt_id=attempt_val,
            dispatch_id=dispatch_id,
            reason=_optional_str(data, "reason", "CancellationRequestPayload", "Cancelled by control plane"),
            cancel_request_id=_optional_str(data, "cancel_request_id", "CancellationRequestPayload", ""),
            requested_at=_optional_float(data, "requested_at", "CancellationRequestPayload", 0.0, min_value=0.0),
        )


@dataclass
class CancellationAckPayload:
    """Immediate worker receipt acknowledgement of TASK_CANCEL before final stop confirmation."""
    worker_id: str
    task_id: str
    attempt_id: int | str
    dispatch_id: str
    cancel_request_id: str
    acknowledged_at: float
    worker_state: str = "CANCELLING"
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "task_id": self.task_id,
            "attempt_id": self.attempt_id,
            "dispatch_id": self.dispatch_id,
            "cancel_request_id": self.cancel_request_id,
            "acknowledged_at": self.acknowledged_at,
            "worker_state": self.worker_state,
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CancellationAckPayload:
        data = _require_dict(data, "CancellationAckPayload")
        task_id = _require_str(data, "task_id", "CancellationAckPayload")
        if "attempt_id" not in data:
            raise ApplicationProtocolError("Missing required field 'attempt_id' in CancellationAckPayload")
        attempt_val = data["attempt_id"]
        if isinstance(attempt_val, bool) or not isinstance(attempt_val, (int, str)):
            raise ApplicationProtocolError("Field 'attempt_id' in CancellationAckPayload must be int or str")
        dispatch_id = _require_str(data, "dispatch_id", "CancellationAckPayload")
        return cls(
            worker_id=_optional_str(data, "worker_id", "CancellationAckPayload", ""),
            task_id=task_id,
            attempt_id=attempt_val,
            dispatch_id=dispatch_id,
            cancel_request_id=_optional_str(data, "cancel_request_id", "CancellationAckPayload", ""),
            acknowledged_at=_optional_float(data, "acknowledged_at", "CancellationAckPayload", 0.0, min_value=0.0),
            worker_state=_optional_str(data, "worker_state", "CancellationAckPayload", "CANCELLING"),
            reason=_optional_str(data, "reason", "CancellationAckPayload", ""),
        )


@dataclass
class CancellationResponsePayload:
    """Payload for worker confirmation of task cancellation."""
    worker_id: str
    task_id: str
    attempt_id: int | str
    dispatch_id: str
    cancelled_at: float
    status: str = "CANCELLED"
    cancel_request_id: str = ""
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "task_id": self.task_id,
            "attempt_id": self.attempt_id,
            "dispatch_id": self.dispatch_id,
            "cancelled_at": self.cancelled_at,
            "status": self.status,
            "cancel_request_id": self.cancel_request_id,
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CancellationResponsePayload:
        data = _require_dict(data, "CancellationResponsePayload")
        task_id = _require_str(data, "task_id", "CancellationResponsePayload")
        if "attempt_id" not in data:
            raise ApplicationProtocolError("Missing required field 'attempt_id' in CancellationResponsePayload")
        attempt_val = data["attempt_id"]
        if isinstance(attempt_val, bool) or not isinstance(attempt_val, (int, str)):
            raise ApplicationProtocolError("Field 'attempt_id' in CancellationResponsePayload must be int or str")
        dispatch_id = _require_str(data, "dispatch_id", "CancellationResponsePayload")
        return cls(
            worker_id=_optional_str(data, "worker_id", "CancellationResponsePayload", ""),
            task_id=task_id,
            attempt_id=attempt_val,
            dispatch_id=dispatch_id,
            cancelled_at=_optional_float(data, "cancelled_at", "CancellationResponsePayload", 0.0, min_value=0.0),
            status=_optional_str(data, "status", "CancellationResponsePayload", "CANCELLED"),
            cancel_request_id=_optional_str(data, "cancel_request_id", "CancellationResponsePayload", ""),
            reason=_optional_str(data, "reason", "CancellationResponsePayload", ""),
        )


@dataclass
class WorkerStateQueryPayload:
    """Control-plane reconciliation query sent to worker on reconnect or recovery."""
    worker_id: str
    query_id: str
    task_ids: list[str] = field(default_factory=list)
    dispatch_ids: list[str] = field(default_factory=list)
    ack_dispatch_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "query_id": self.query_id,
            "task_ids": list(self.task_ids),
            "dispatch_ids": list(self.dispatch_ids),
            "ack_dispatch_ids": list(self.ack_dispatch_ids),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WorkerStateQueryPayload:
        data = _require_dict(data, "WorkerStateQueryPayload")
        task_ids = data.get("task_ids") or []
        dispatch_ids = data.get("dispatch_ids") or []
        ack_ids = data.get("ack_dispatch_ids") or []
        if not isinstance(task_ids, list) or not all(isinstance(x, str) for x in task_ids):
            raise ApplicationProtocolError("Field 'task_ids' in WorkerStateQueryPayload must be list[str]")
        if not isinstance(dispatch_ids, list) or not all(isinstance(x, str) for x in dispatch_ids):
            raise ApplicationProtocolError("Field 'dispatch_ids' in WorkerStateQueryPayload must be list[str]")
        if not isinstance(ack_ids, list) or not all(isinstance(x, str) for x in ack_ids):
            raise ApplicationProtocolError("Field 'ack_dispatch_ids' in WorkerStateQueryPayload must be list[str]")
        return cls(
            worker_id=_optional_str(data, "worker_id", "WorkerStateQueryPayload", ""),
            query_id=_optional_str(data, "query_id", "WorkerStateQueryPayload", ""),
            task_ids=list(task_ids),
            dispatch_ids=list(dispatch_ids),
            ack_dispatch_ids=list(ack_ids),
        )


@dataclass
class WorkerStateResponsePayload:
    """Authoritative snapshot of worker-side dispatch ledger entries for reconciliation."""
    worker_id: str
    query_id: str
    active_task_id: Optional[str] = None
    active_dispatch_id: Optional[str] = None
    entries: dict[str, dict[str, Any]] = field(default_factory=dict)
    compaction_horizon_exceeded: bool = False
    active_entry_count: int = 0
    tombstone_count: int = 0
    pruned_tombstone_count: int = 0
    max_entries: int = 256
    max_tombstones: int = 4096
    tombstone_ttl_seconds: Optional[float] = 7 * 86400.0
    watermarks: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "query_id": self.query_id,
            "active_task_id": self.active_task_id,
            "active_dispatch_id": self.active_dispatch_id,
            "entries": self.entries,
            "compaction_horizon_exceeded": bool(self.compaction_horizon_exceeded),
            "active_entry_count": int(self.active_entry_count),
            "tombstone_count": int(self.tombstone_count),
            "pruned_tombstone_count": int(self.pruned_tombstone_count),
            "max_entries": int(self.max_entries),
            "max_tombstones": int(self.max_tombstones),
            "tombstone_ttl_seconds": self.tombstone_ttl_seconds,
            "watermarks": dict(self.watermarks),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WorkerStateResponsePayload:
        data = _require_dict(data, "WorkerStateResponsePayload")
        entries = data.get("entries") or {}
        watermarks = data.get("watermarks") or {}
        if not isinstance(entries, dict):
            raise ApplicationProtocolError("Field 'entries' in WorkerStateResponsePayload must be a JSON object")
        if not isinstance(watermarks, dict):
            raise ApplicationProtocolError("Field 'watermarks' in WorkerStateResponsePayload must be a JSON object")
        ttl_raw = data.get("tombstone_ttl_seconds", 7 * 86400.0)
        ttl_val = None if ttl_raw is None else _optional_float(
            {"v": ttl_raw}, "v", "WorkerStateResponsePayload.tombstone_ttl_seconds", 7 * 86400.0, min_value=0.0
        )
        active_tid = data.get("active_task_id")
        if active_tid is not None and not isinstance(active_tid, str):
            raise ApplicationProtocolError("Field 'active_task_id' must be string or null")
        active_did = data.get("active_dispatch_id")
        if active_did is not None and not isinstance(active_did, str):
            raise ApplicationProtocolError("Field 'active_dispatch_id' must be string or null")
        return cls(
            worker_id=_optional_str(data, "worker_id", "WorkerStateResponsePayload", ""),
            query_id=_optional_str(data, "query_id", "WorkerStateResponsePayload", ""),
            active_task_id=active_tid,
            active_dispatch_id=active_did,
            entries=dict(entries),
            compaction_horizon_exceeded=bool(data.get("compaction_horizon_exceeded", False)),
            active_entry_count=_optional_int(data, "active_entry_count", "WorkerStateResponsePayload", 0, min_value=0),
            tombstone_count=_optional_int(data, "tombstone_count", "WorkerStateResponsePayload", 0, min_value=0),
            pruned_tombstone_count=_optional_int(data, "pruned_tombstone_count", "WorkerStateResponsePayload", 0, min_value=0),
            max_entries=_optional_int(data, "max_entries", "WorkerStateResponsePayload", 256, min_value=1),
            max_tombstones=_optional_int(data, "max_tombstones", "WorkerStateResponsePayload", 4096, min_value=0),
            tombstone_ttl_seconds=ttl_val,
            watermarks=dict(watermarks),
        )


@dataclass
class ResultAckPayload:
    """Control-plane durable acknowledgment freeing terminal worker dispatches for compaction."""
    worker_id: str
    dispatch_ids: list[str] = field(default_factory=list)
    acknowledged_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "dispatch_ids": list(self.dispatch_ids),
            "acknowledged_at": float(self.acknowledged_at),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ResultAckPayload:
        data = _require_dict(data, "ResultAckPayload")
        dids = data.get("dispatch_ids") or []
        if not isinstance(dids, list) or not all(isinstance(d, str) for d in dids):
            raise ApplicationProtocolError("Field 'dispatch_ids' in ResultAckPayload must be list[str]")
        return cls(
            worker_id=_optional_str(data, "worker_id", "ResultAckPayload", ""),
            dispatch_ids=list(dids),
            acknowledged_at=_optional_float(data, "acknowledged_at", "ResultAckPayload", 0.0, min_value=0.0),
        )


@dataclass
class AuthChallengePayload:
    """Control-plane cryptographic challenge issued after HELLO (Stage 0.6.26)."""
    challenge_id: str
    session_id: str
    server_nonce: str
    capability_id: str
    worker_id: str
    issued_at: float
    expires_at: float
    auth_required: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "challenge_id": self.challenge_id,
            "session_id": self.session_id,
            "server_nonce": self.server_nonce,
            "capability_id": self.capability_id,
            "worker_id": self.worker_id,
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "auth_required": self.auth_required,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AuthChallengePayload:
        data = _require_dict(data, "AuthChallengePayload")
        return cls(
            challenge_id=_require_str(data, "challenge_id", "AuthChallengePayload"),
            session_id=_require_str(data, "session_id", "AuthChallengePayload"),
            server_nonce=_require_str(data, "server_nonce", "AuthChallengePayload"),
            capability_id=_optional_str(data, "capability_id", "AuthChallengePayload", ""),
            worker_id=_require_str(data, "worker_id", "AuthChallengePayload"),
            issued_at=_optional_float(data, "issued_at", "AuthChallengePayload", 0.0, min_value=0.0),
            expires_at=_optional_float(data, "expires_at", "AuthChallengePayload", 0.0, min_value=0.0),
            auth_required=bool(data.get("auth_required", True)),
        )


@dataclass
class AuthResponsePayload:
    """Worker cryptographic response proving possession of the session capability."""
    challenge_id: str
    session_id: str
    worker_id: str
    client_nonce: str
    server_nonce: str
    hmac_proof: str
    is_reconnect: bool = False
    previous_session_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "challenge_id": self.challenge_id,
            "session_id": self.session_id,
            "worker_id": self.worker_id,
            "client_nonce": self.client_nonce,
            "server_nonce": self.server_nonce,
            "hmac_proof": self.hmac_proof,
            "is_reconnect": self.is_reconnect,
            "previous_session_id": self.previous_session_id,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AuthResponsePayload:
        data = _require_dict(data, "AuthResponsePayload")
        is_reconn = data.get("is_reconnect", False)
        if not isinstance(is_reconn, bool):
            raise ApplicationProtocolError("Field 'is_reconnect' in AuthResponsePayload must be boolean")
        return cls(
            challenge_id=_require_str(data, "challenge_id", "AuthResponsePayload"),
            session_id=_require_str(data, "session_id", "AuthResponsePayload"),
            worker_id=_require_str(data, "worker_id", "AuthResponsePayload"),
            client_nonce=_require_str(data, "client_nonce", "AuthResponsePayload"),
            server_nonce=_require_str(data, "server_nonce", "AuthResponsePayload"),
            hmac_proof=_require_str(data, "hmac_proof", "AuthResponsePayload"),
            is_reconnect=is_reconn,
            previous_session_id=_optional_str(data, "previous_session_id", "AuthResponsePayload", ""),
        )


@dataclass
class AuthRejectedPayload:
    """Control-plane explicit failure frame when session authentication or authorization fails."""
    error_code: str
    reason: str
    session_id: Optional[str] = None
    worker_id: Optional[str] = None
    timestamp: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_code": self.error_code,
            "reason": self.reason,
            "session_id": self.session_id,
            "worker_id": self.worker_id,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AuthRejectedPayload:
        data = _require_dict(data, "AuthRejectedPayload")
        sid = data.get("session_id")
        if sid is not None and not isinstance(sid, str):
            raise ApplicationProtocolError("Field 'session_id' in AuthRejectedPayload must be string or null")
        wid = data.get("worker_id")
        if wid is not None and not isinstance(wid, str):
            raise ApplicationProtocolError("Field 'worker_id' in AuthRejectedPayload must be string or null")
        return cls(
            error_code=_require_str(data, "error_code", "AuthRejectedPayload"),
            reason=_optional_str(data, "reason", "AuthRejectedPayload", ""),
            session_id=sid,
            worker_id=wid,
            timestamp=_optional_float(data, "timestamp", "AuthRejectedPayload", 0.0, min_value=0.0),
        )


def create_app_frame(
    msg_type: AppMessageType,
    payload_dict: dict[str, Any],
    stream_id: int,
    sequence_number: int,
    flags: FrameFlags = FrameFlags.NONE,
) -> BridgeFrame:
    """Serializes an application message dictionary into a standard DATA BridgeFrame."""
    envelope = {
        "msg_type": msg_type.value,
        "payload": payload_dict,
    }
    raw_payload = json.dumps(envelope, allow_nan=False).encode("utf-8")
    return BridgeFrame(
        frame_type=FrameType.DATA,
        stream_id=stream_id,
        sequence_number=sequence_number,
        flags=flags,
        payload=raw_payload,
    )


def parse_app_frame(frame: BridgeFrame) -> tuple[AppMessageType, dict[str, Any]]:
    """Parses an application envelope from a BridgeFrame payload with strict structural validation."""
    if frame.frame_type != FrameType.DATA:
        raise ApplicationProtocolError(
            f"Expected FrameType.DATA (0x01) for application message, got {frame.frame_type.name}"
        )
    try:
        envelope = json.loads(
            frame.payload.decode("utf-8"),
            parse_constant=_reject_json_constant,
            parse_int=_parse_bounded_int,
        )
    except ApplicationProtocolError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError) as e:
        raise ApplicationProtocolError(f"Failed to decode application JSON payload: {e}") from e

    _validate_json_tree(envelope, max_depth=MAX_JSON_DEPTH)

    if not isinstance(envelope, dict) or "msg_type" not in envelope or "payload" not in envelope:
        raise ApplicationProtocolError("Malformed application message envelope (missing msg_type or payload)")

    raw_msg_type = envelope["msg_type"]
    if not isinstance(raw_msg_type, str):
        raise ApplicationProtocolError("Application message 'msg_type' must be a string")

    try:
        msg_type = AppMessageType(raw_msg_type)
    except ValueError as e:
        raise ApplicationProtocolError(f"Unknown application message type: {raw_msg_type}") from e

    payload = envelope["payload"]
    if not isinstance(payload, dict):
        raise ApplicationProtocolError(f"Application message payload for {msg_type.value} must be a JSON object")

    return msg_type, payload
