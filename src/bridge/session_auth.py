"""IPC Session Identity, Challenge-Response Authentication & Centralized Authorization (Stage 0.6.26 — Workstream A).

Implements cryptographically authenticated loopback IPC sessions within Scope A
while preserving explicit honesty about trust-boundary limitations on a single-user
Windows Control Plane host:

1. Endpoint reachability: Loopback 127.0.0.1 binding only; does NOT prove peer identity.
2. Session capability possession: Per-launch CSPRNG secret verified via challenge-response HMAC.
3. Message integrity: Castagnoli CRC-32C detects wire corruption; session HMAC-SHA256 detects tampering.
4. Session authorization: Centralized Role x Action x Dispatch policy matrix with expiry & revocation.
5. Worker process identity: Self-asserted PID/worker_id; same-user Windows processes share OS trust boundary.
6. OS identity isolation: Absent in Scope A (single user principal; no aeo-worker SIDs provisioned).
7. Execution isolation: Absent for arbitrary candidate code (subprocess separation only).
"""

from __future__ import annotations

import dataclasses
import datetime
import enum
import hashlib
import hmac
import json
import secrets
import threading
import time
import uuid
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Tuple


class SessionAuthenticationError(ValueError):
    """Raised when IPC session handshake or message authentication fails."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "AUTH_FAILED",
        session_id: Optional[str] = None,
    ) -> None:
        self.error_code = error_code
        self.session_id = session_id
        super().__init__(message)


class SessionAuthorizationError(PermissionError):
    """Raised when an authenticated or unauthenticated peer attempts an unauthorized action."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "UNAUTHORIZED_ACTION",
        session_id: Optional[str] = None,
        action: Optional[str] = None,
        role: Optional[str] = None,
    ) -> None:
        self.error_code = error_code
        self.session_id = session_id
        self.action = action
        self.role = role
        super().__init__(message)


class SessionRole(str, enum.Enum):
    """Centralized security roles for IPC actors."""

    CONTROL_PLANE = "CONTROL_PLANE"
    WORKER = "WORKER"
    RECONNECTED_WORKER = "RECONNECTED_WORKER"
    UNAUTHENTICATED_CLIENT = "UNAUTHENTICATED_CLIENT"
    STALE_SESSION = "STALE_SESSION"
    INVALID_SESSION = "INVALID_SESSION"
    UNAUTHENTICATED_LEGACY = "UNAUTHENTICATED_LEGACY"


class SessionState(str, enum.Enum):
    """Lifecycle states of an IPC session."""

    PENDING_CHALLENGE = "PENDING_CHALLENGE"
    ACTIVE = "ACTIVE"
    RECONNECTED = "RECONNECTED"
    SUPERSEDED = "SUPERSEDED"
    EXPIRED = "EXPIRED"
    INVALIDATED = "INVALIDATED"


class ProtocolAction(str, enum.Enum):
    """Centralized enumerations of security-sensitive protocol operations."""

    # Control Plane actions
    CREATE_SESSION = "CREATE_SESSION"
    AUTHORIZE_DISPATCH = "AUTHORIZE_DISPATCH"
    DISPATCH_TASK = "DISPATCH_TASK"
    RECONCILE_STATE = "RECONCILE_STATE"
    CANCEL_TASK = "CANCEL_TASK"
    VERIFY_RESULT = "VERIFY_RESULT"
    SEND_RESULT_ACK = "SEND_RESULT_ACK"

    # Worker protocol actions
    SEND_HEARTBEAT = "SEND_HEARTBEAT"
    ACCEPT_DISPATCH = "ACCEPT_DISPATCH"
    SEND_PROGRESS = "SEND_PROGRESS"
    STREAM_ARTIFACT = "STREAM_ARTIFACT"
    SUBMIT_RESULT = "SUBMIT_RESULT"
    SEND_TASK_ERROR = "SEND_TASK_ERROR"
    SEND_CANCEL_ACK = "SEND_CANCEL_ACK"
    SEND_CANCELLED = "SEND_CANCELLED"
    SEND_DISPATCH_REJECTED = "SEND_DISPATCH_REJECTED"
    SEND_WORKER_STATE_RESPONSE = "SEND_WORKER_STATE_RESPONSE"
    RECONCILE_EXISTING_EXECUTION = "RECONCILE_EXISTING_EXECUTION"
    CLOSE_SESSION = "CLOSE_SESSION"


WORKER_PERMITTED_ACTIONS: FrozenSet[ProtocolAction] = frozenset(
    {
        ProtocolAction.SEND_HEARTBEAT,
        ProtocolAction.ACCEPT_DISPATCH,
        ProtocolAction.SEND_PROGRESS,
        ProtocolAction.STREAM_ARTIFACT,
        ProtocolAction.SUBMIT_RESULT,
        ProtocolAction.SEND_TASK_ERROR,
        ProtocolAction.SEND_CANCEL_ACK,
        ProtocolAction.SEND_CANCELLED,
        ProtocolAction.SEND_DISPATCH_REJECTED,
        ProtocolAction.SEND_WORKER_STATE_RESPONSE,
        ProtocolAction.RECONCILE_EXISTING_EXECUTION,
        ProtocolAction.CLOSE_SESSION,
    }
)

RECONNECTED_WORKER_PERMITTED_ACTIONS: FrozenSet[ProtocolAction] = frozenset(
    {
        ProtocolAction.SEND_HEARTBEAT,
        ProtocolAction.RECONCILE_EXISTING_EXECUTION,
        ProtocolAction.SEND_WORKER_STATE_RESPONSE,
        ProtocolAction.STREAM_ARTIFACT,
        ProtocolAction.SUBMIT_RESULT,
        ProtocolAction.SEND_TASK_ERROR,
        ProtocolAction.SEND_CANCEL_ACK,
        ProtocolAction.SEND_CANCELLED,
        ProtocolAction.SEND_DISPATCH_REJECTED,
        ProtocolAction.CLOSE_SESSION,
    }
)

DISPATCH_SCOPED_ACTIONS: FrozenSet[ProtocolAction] = frozenset(
    {
        ProtocolAction.ACCEPT_DISPATCH,
        ProtocolAction.SEND_PROGRESS,
        ProtocolAction.STREAM_ARTIFACT,
        ProtocolAction.SUBMIT_RESULT,
        ProtocolAction.SEND_TASK_ERROR,
        ProtocolAction.SEND_CANCEL_ACK,
        ProtocolAction.SEND_CANCELLED,
        ProtocolAction.SEND_DISPATCH_REJECTED,
        ProtocolAction.RECONCILE_EXISTING_EXECUTION,
    }
)

AUTHORIZATION_MATRIX: Dict[SessionRole, FrozenSet[ProtocolAction]] = {
    SessionRole.CONTROL_PLANE: frozenset(
        {
            ProtocolAction.CREATE_SESSION,
            ProtocolAction.AUTHORIZE_DISPATCH,
            ProtocolAction.DISPATCH_TASK,
            ProtocolAction.RECONCILE_STATE,
            ProtocolAction.CANCEL_TASK,
            ProtocolAction.VERIFY_RESULT,
            ProtocolAction.SEND_RESULT_ACK,
            ProtocolAction.CLOSE_SESSION,
        }
    ),
    SessionRole.WORKER: WORKER_PERMITTED_ACTIONS,
    SessionRole.RECONNECTED_WORKER: RECONNECTED_WORKER_PERMITTED_ACTIONS,
    SessionRole.UNAUTHENTICATED_CLIENT: frozenset(),
    SessionRole.STALE_SESSION: frozenset(),
    SessionRole.INVALID_SESSION: frozenset(),
    # Explicitly limited legacy compatibility mode when require_session_auth is not enabled
    SessionRole.UNAUTHENTICATED_LEGACY: WORKER_PERMITTED_ACTIONS,
}


SECURITY_DISTINCTIONS: Dict[str, Dict[str, str]] = {
    "1_endpoint_reachability": {
        "status": "IMPLEMENTED_AND_ENFORCED",
        "scope_a_guarantee": "Loopback TCP transport binds exclusively to 127.0.0.1; 0.0.0.0 and external interfaces are rejected.",
        "limitation": "Loopback reachability proves local network namespace connectivity only, not peer identity.",
    },
    "2_session_capability_possession": {
        "status": "IMPLEMENTED_AND_VERIFIED",
        "scope_a_guarantee": "Per-launch CSPRNG 256-bit capability verified by HMAC-SHA256 challenge-response (HELLO -> AUTH_CHALLENGE -> AUTH_RESPONSE -> HELLO_ACK).",
        "limitation": "Proves knowledge of the bootstrap secret at handshake time; any same-user process able to read the bootstrap channel could present it.",
    },
    "3_message_integrity": {
        "status": "IMPLEMENTED_AND_VERIFIED",
        "scope_a_guarantee": "24-byte wire frame uses Castagnoli CRC-32C for accidental corruption detection, plus per-message HMAC-SHA256 over canonical payload, message type, session_id, stream_id, wire_seq, and monotonic auth_seq.",
        "limitation": "Symmetric session HMAC protects against peers lacking capability/session key; does not isolate CP memory from same-user OS debugger.",
    },
    "4_session_authorization": {
        "status": "IMPLEMENTED_AND_VERIFIED",
        "scope_a_guarantee": "Centralized SessionAuthorizer enforces role permissions, session state/expiry, monotonic sequence anti-replay, worker_id match, and dispatch-to-session ownership.",
        "limitation": "Authorization decisions trust Control Plane SQLite state and session registry.",
    },
    "5_worker_process_identity": {
        "status": "SELF_ASSERTED_WITH_SESSION_CAPABILITY_ONLY",
        "scope_a_guarantee": "Worker reports capabilities.pid over authenticated session channel; CP compares OS Popen PID only when CP spawned the child directly.",
        "limitation": "Loopback TCP provides no OS SO_PEERCRED / SCM_CREDENTIALS verification across arbitrary external processes under the same user.",
    },
    "6_os_identity_isolation": {
        "status": "NOT_IMPLEMENTED_IN_SCOPE_A",
        "scope_a_guarantee": "None. Both Control Plane and worker subprocess run under standard unprivileged Windows account HPV\\tamil.",
        "limitation": "Zero aeo-worker accounts or registry/ACL isolation provisioned in Scope A.",
    },
    "7_execution_isolation": {
        "status": "SUBPROCESS_SEPARATION_ONLY",
        "scope_a_guarantee": "Separate OS PID and address space for crash containment and bounded SQLite ledger separation.",
        "limitation": "Not an OS sandbox for arbitrary untrusted candidate code execution (explicitly out of Scope A authorization).",
    },
}


def sanitize_secret_free(text: str, *secrets_to_scrub: Optional[str | bytes]) -> str:
    """Removes any accidental secret capability strings from diagnostic messages or logs."""
    result = str(text or "")
    for sec in secrets_to_scrub:
        if not sec:
            continue
        sec_str = sec.hex() if isinstance(sec, bytes) else str(sec)
        if len(sec_str) >= 6:
            result = result.replace(sec_str, "[REDACTED_CAPABILITY]")
        if isinstance(sec, bytes):
            raw_utf8 = sec.decode("utf-8", errors="ignore")
            if len(raw_utf8) >= 6:
                result = result.replace(raw_utf8, "[REDACTED_CAPABILITY]")
    return result


def normalize_capability_bytes(capability: str | bytes) -> bytes:
    """Converts a non-empty secret string or bytes into canonical bytes for HMAC derivation."""
    if isinstance(capability, bytes):
        if len(capability) < 16:
            raise SessionAuthenticationError(
                "Session capability must be at least 16 bytes",
                error_code="WEAK_CAPABILITY",
            )
        return capability
    if not isinstance(capability, str) or len(capability.strip()) < 16:
        raise SessionAuthenticationError(
            "Session capability string must be at least 16 characters",
            error_code="WEAK_CAPABILITY",
        )
    return capability.strip().encode("utf-8")


def compute_capability_id(capability: bytes) -> str:
    """Computes a non-secret public identifier for a capability (prefix of SHA-256)."""
    return f"cap_{hashlib.sha256(b'AEO-CAP-ID|' + capability).hexdigest()[:16]}"


def canonical_json_bytes(obj: Any) -> bytes:
    """Deterministic canonical JSON serialization used for cryptographic digests and HMACs."""
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")


def payload_without_auth(payload: dict[str, Any]) -> dict[str, Any]:
    """Returns a shallow copy of payload excluding the `_auth` envelope."""
    return {k: v for k, v in payload.items() if k != "_auth"}


def derive_session_key(
    capability: bytes,
    *,
    session_id: str,
    server_nonce: str,
    client_nonce: str,
    worker_id: str,
) -> bytes:
    """Derives a per-session symmetric HMAC key bound to both nonces and session/worker IDs."""
    info = f"AEO-SESSION-KEY-V1|{session_id}|{server_nonce}|{client_nonce}|{worker_id}".encode("utf-8")
    return hmac.new(capability, info, hashlib.sha256).digest()


def compute_handshake_proof(
    capability: bytes,
    *,
    worker_id: str,
    session_id: str,
    challenge_id: str,
    server_nonce: str,
    client_nonce: str,
    is_reconnect: bool = False,
    previous_session_id: str = "",
) -> str:
    """Computes worker challenge-response HMAC proof using the launch capability."""
    msg = canonical_json_bytes(
        {
            "kind": "WORKER_PROOF_V1",
            "worker_id": str(worker_id),
            "session_id": str(session_id),
            "challenge_id": str(challenge_id),
            "server_nonce": str(server_nonce),
            "client_nonce": str(client_nonce),
            "is_reconnect": bool(is_reconnect),
            "previous_session_id": str(previous_session_id or ""),
        }
    )
    return hmac.new(capability, msg, hashlib.sha256).hexdigest()


def compute_server_ack_proof(
    capability: bytes,
    *,
    worker_id: str,
    session_id: str,
    challenge_id: str,
    server_nonce: str,
    client_nonce: str,
    role: str,
) -> str:
    """Computes mutual server-authentication proof returned in HELLO_ACK."""
    msg = canonical_json_bytes(
        {
            "kind": "SERVER_ACK_V1",
            "worker_id": str(worker_id),
            "session_id": str(session_id),
            "challenge_id": str(challenge_id),
            "server_nonce": str(server_nonce),
            "client_nonce": str(client_nonce),
            "role": str(role),
        }
    )
    return hmac.new(capability, msg, hashlib.sha256).hexdigest()


def compute_message_hmac(
    session_key: bytes,
    *,
    session_id: str,
    msg_type: str,
    auth_seq: int,
    stream_id: int,
    wire_seq: int,
    payload: dict[str, Any],
) -> str:
    """Computes per-message HMAC-SHA256 bound to session, sequence numbers, message type, and body."""
    body_digest = hashlib.sha256(canonical_json_bytes(payload_without_auth(payload))).hexdigest()
    transcript = canonical_json_bytes(
        {
            "v": 1,
            "session_id": str(session_id),
            "msg_type": str(msg_type),
            "auth_seq": int(auth_seq),
            "stream_id": int(stream_id),
            "wire_seq": int(wire_seq),
            "body_sha256": body_digest,
        }
    )
    return hmac.new(session_key, transcript, hashlib.sha256).hexdigest()


def sign_message_payload(
    session_key: bytes,
    *,
    session_id: str,
    msg_type: str,
    auth_seq: int,
    stream_id: int,
    wire_seq: int,
    payload: dict[str, Any],
    capability_id: str = "",
) -> dict[str, Any]:
    """Returns a copy of payload containing a fresh `_auth` authentication tag."""
    clean = payload_without_auth(payload)
    tag = compute_message_hmac(
        session_key,
        session_id=session_id,
        msg_type=msg_type,
        auth_seq=auth_seq,
        stream_id=stream_id,
        wire_seq=wire_seq,
        payload=clean,
    )
    out = dict(clean)
    out["_auth"] = {
        "v": 1,
        "session_id": session_id,
        "auth_seq": int(auth_seq),
        "capability_id": capability_id,
        "hmac": tag,
    }
    return out


def verify_message_payload(
    session_key: bytes,
    *,
    expected_session_id: str,
    msg_type: str,
    payload: dict[str, Any],
    stream_id: int,
    wire_seq: int,
    last_rx_seq: int,
) -> Tuple[bool, int, str, str]:
    """Verifies `_auth` envelope integrity, session match, and strictly increasing auth_seq.

    Returns (ok, auth_seq, error_code, error_reason).
    """
    auth = payload.get("_auth")
    if not isinstance(auth, dict):
        return (False, last_rx_seq, "MISSING_AUTH_ENVELOPE", "Message lacks required '_auth' envelope")

    if auth.get("v") != 1:
        return (False, last_rx_seq, "MALFORMED_AUTH_VERSION", "Unsupported or missing _auth.v")

    msg_sid = auth.get("session_id")
    if not isinstance(msg_sid, str) or not msg_sid:
        return (False, last_rx_seq, "MISSING_SESSION_ID", "Missing _auth.session_id")

    if msg_sid != expected_session_id:
        return (
            False,
            last_rx_seq,
            "CROSS_SESSION_MESSAGE",
            f"Message session_id '{msg_sid}' does not match connection session '{expected_session_id}'",
        )

    raw_seq = auth.get("auth_seq")
    if isinstance(raw_seq, bool) or not isinstance(raw_seq, int) or raw_seq < 1:
        return (False, last_rx_seq, "INVALID_AUTH_SEQUENCE", f"Invalid auth_seq: {raw_seq!r}")

    if raw_seq <= last_rx_seq:
        return (
            False,
            last_rx_seq,
            "REPLAY_OR_OUT_OF_ORDER_SEQUENCE",
            f"Message auth_seq {raw_seq} <= last verified auth_seq {last_rx_seq}",
        )

    tag = auth.get("hmac")
    if not isinstance(tag, str) or len(tag) != 64:
        return (False, last_rx_seq, "MALFORMED_HMAC", "Invalid or missing _auth.hmac")

    expected_tag = compute_message_hmac(
        session_key,
        session_id=expected_session_id,
        msg_type=msg_type,
        auth_seq=raw_seq,
        stream_id=stream_id,
        wire_seq=wire_seq,
        payload=payload,
    )
    if not hmac.compare_digest(tag.lower(), expected_tag.lower()):
        return (False, last_rx_seq, "INVALID_HMAC", "Message HMAC verification failed")

    return (True, raw_seq, "OK", "Authenticated")


@dataclasses.dataclass
class PendingChallenge:
    challenge_id: str
    session_id: str
    worker_id: str
    server_nonce: str
    client_nonce: str
    issued_mono: float
    expires_mono: float
    is_reconnect: bool = False
    previous_session_id: str = ""
    claimed_pid: Optional[int] = None


@dataclasses.dataclass
class IpcSessionRecord:
    """Authoritative Control Plane state for an IPC worker or legacy session."""

    session_id: str
    worker_id: str
    role: SessionRole
    state: SessionState
    capability_id: str
    server_nonce: str
    client_nonce: str
    session_key: Optional[bytes]
    issued_mono: float
    expires_mono: float
    issued_at_iso: str
    expires_at_epoch: float
    epoch: int = 1
    parent_session_id: Optional[str] = None
    claimed_pid: Optional[int] = None
    last_rx_auth_seq: int = 0
    tx_auth_seq: int = 0
    authenticated: bool = True
    invalidated_reason: Optional[str] = None
    authorized_dispatch_ids: set[str] = dataclasses.field(default_factory=set)

    def next_tx_auth_seq(self) -> int:
        self.tx_auth_seq += 1
        return self.tx_auth_seq

    def is_expired(self, now_mono: float, now_epoch: Optional[float] = None) -> bool:
        if self.state == SessionState.EXPIRED:
            return True
        if now_mono >= self.expires_mono:
            return True
        if now_epoch is not None and self.expires_at_epoch > 0 and now_epoch >= self.expires_at_epoch:
            return True
        return False

    def to_public_dict(self) -> dict[str, Any]:
        """Serializes non-secret session metadata (safe for SQLite, logs, and reports)."""
        return {
            "session_id": self.session_id,
            "worker_id": self.worker_id,
            "role": self.role.value,
            "state": self.state.value,
            "capability_id": self.capability_id,
            "epoch": self.epoch,
            "parent_session_id": self.parent_session_id,
            "claimed_pid": self.claimed_pid,
            "authenticated": self.authenticated,
            "issued_at_iso": self.issued_at_iso,
            "expires_at_epoch": self.expires_at_epoch,
            "last_rx_auth_seq": self.last_rx_auth_seq,
            "tx_auth_seq": self.tx_auth_seq,
            "invalidated_reason": self.invalidated_reason,
            "authorized_dispatch_ids": sorted(self.authorized_dispatch_ids),
        }


@dataclasses.dataclass
class AuthorizationDecision:
    allowed: bool
    role: SessionRole
    action: ProtocolAction
    error_code: str
    reason: str
    session_id: Optional[str] = None
    worker_id: Optional[str] = None
    dispatch_id: Optional[str] = None


class SessionAuthorizer:
    """Centralized authorization policy enforcer for all IPC sessions and protocol actions."""

    def __init__(
        self,
        *,
        capability: Optional[str | bytes] = None,
        require_auth: bool = True,
        session_ttl_seconds: float = 3600.0,
        challenge_ttl_seconds: float = 30.0,
        clock_mono: Callable[[], float] = time.monotonic,
        clock_wall: Callable[[], float] = time.time,
    ) -> None:
        self._lock = threading.RLock()
        self._require_auth = bool(require_auth)
        self._capability_bytes: Optional[bytes] = (
            normalize_capability_bytes(capability) if capability is not None else None
        )
        self.capability_id: str = (
            compute_capability_id(self._capability_bytes)
            if self._capability_bytes is not None
            else "unconfigured"
        )
        self.session_ttl_seconds = max(0.05, float(session_ttl_seconds))
        self.challenge_ttl_seconds = max(0.1, float(challenge_ttl_seconds))
        self._clock_mono = clock_mono
        self._clock_wall = clock_wall

        self._sessions: dict[str, IpcSessionRecord] = {}
        self._active_by_worker: dict[str, str] = {}
        self._pending_challenges: dict[str, PendingChallenge] = {}
        self._used_challenge_ids: set[str] = set()
        self._used_client_nonces: set[str] = set()
        self._dispatch_owners: dict[str, tuple[str, str]] = {}  # dispatch_id -> (session_id, worker_id)

        self.failed_auth_attempts: int = 0
        self.failed_authz_attempts: int = 0
        self._audit_log: list[dict[str, Any]] = []

    @property
    def require_auth(self) -> bool:
        return self._require_auth

    @property
    def has_capability(self) -> bool:
        return self._capability_bytes is not None

    def configure_capability(self, capability: str | bytes, *, require_auth: bool = True) -> str:
        """Sets or rotates the active launch capability (does not mutate existing sessions)."""
        with self._lock:
            self._capability_bytes = normalize_capability_bytes(capability)
            self.capability_id = compute_capability_id(self._capability_bytes)
            self._require_auth = bool(require_auth)
            return self.capability_id

    def export_capability_hex(self) -> Optional[str]:
        """Returns UTF-8/hex capability string ONLY for parent->child worker bootstrap."""
        if self._capability_bytes is None:
            return None
        try:
            return self._capability_bytes.decode("utf-8")
        except UnicodeDecodeError:
            return self._capability_bytes.hex()

    def _record_failure(self, kind: str, error_code: str, reason: str, **meta: Any) -> str:
        clean_reason = sanitize_secret_free(reason, self._capability_bytes)
        if kind == "AUTH":
            self.failed_auth_attempts += 1
        else:
            self.failed_authz_attempts += 1
        entry = {
            "kind": kind,
            "error_code": error_code,
            "reason": clean_reason,
            "timestamp_wall": self._clock_wall(),
            **{k: v for k, v in meta.items() if v is not None},
        }
        self._audit_log.append(entry)
        if len(self._audit_log) > 2000:
            self._audit_log = self._audit_log[-1000:]
        return clean_reason

    def get_audit_log(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._audit_log)

    def hydrate_persisted_session(self, meta: dict[str, Any]) -> None:
        """Restores non-secret historical session metadata after CP restart for authenticated reconnect checks."""
        with self._lock:
            sid = str(meta.get("session_id") or "")
            if not sid or sid in self._sessions:
                return
            wid = str(meta.get("worker_id") or "")
            state_str = str(meta.get("state") or SessionState.ACTIVE.value)
            try:
                st = SessionState(state_str)
            except ValueError:
                st = SessionState.INVALIDATED
            exp_epoch = float(meta.get("expires_at_epoch") or 0.0)
            now_wall = self._clock_wall()
            now_mono = self._clock_mono()
            rem_ttl = max(0.0, exp_epoch - now_wall) if exp_epoch > 0 else self.session_ttl_seconds
            if rem_ttl <= 0.0 or st == SessionState.EXPIRED:
                st = SessionState.EXPIRED
                role = SessionRole.INVALID_SESSION
            elif st in {SessionState.INVALIDATED, SessionState.SUPERSEDED}:
                role = SessionRole.STALE_SESSION if st == SessionState.SUPERSEDED else SessionRole.INVALID_SESSION
            else:
                try:
                    role = SessionRole(str(meta.get("role") or SessionRole.WORKER.value))
                except ValueError:
                    role = SessionRole.WORKER

            rec = IpcSessionRecord(
                session_id=sid,
                worker_id=wid,
                role=role,
                state=st,
                capability_id=str(meta.get("capability_id") or ""),
                server_nonce="",
                client_nonce="",
                session_key=None,
                issued_mono=now_mono,
                expires_mono=now_mono + rem_ttl,
                issued_at_iso=str(meta.get("issued_at_iso") or ""),
                expires_at_epoch=exp_epoch,
                epoch=int(meta.get("epoch") or 1),
                parent_session_id=meta.get("parent_session_id"),
                claimed_pid=meta.get("claimed_pid"),
                authenticated=bool(meta.get("authenticated", True)),
                invalidated_reason=meta.get("invalidated_reason"),
                authorized_dispatch_ids=set(meta.get("authorized_dispatch_ids") or []),
            )
            self._sessions[sid] = rec
            for did in rec.authorized_dispatch_ids:
                self._dispatch_owners.setdefault(did, (sid, wid))

    def create_challenge(
        self,
        *,
        worker_id: str,
        client_nonce: str,
        is_reconnect: bool = False,
        previous_session_id: str = "",
        claimed_pid: Optional[int] = None,
    ) -> dict[str, Any]:
        """Validates client HELLO fields and issues a single-use cryptographic challenge."""
        with self._lock:
            if not self._capability_bytes:
                msg = self._record_failure(
                    "AUTH",
                    "SERVER_CAPABILITY_UNCONFIGURED",
                    "Control Plane has no session capability configured for authenticated handshake",
                    worker_id=worker_id,
                )
                raise SessionAuthenticationError(msg, error_code="SERVER_CAPABILITY_UNCONFIGURED")

            if not isinstance(worker_id, str) or not worker_id.strip():
                msg = self._record_failure("AUTH", "MALFORMED_WORKER_ID", "Missing or invalid worker_id in HELLO")
                raise SessionAuthenticationError(msg, error_code="MALFORMED_AUTH_PAYLOAD")

            if not isinstance(client_nonce, str) or len(client_nonce) < 16 or len(client_nonce) > 128:
                msg = self._record_failure(
                    "AUTH",
                    "MISSING_OR_INVALID_CLIENT_NONCE",
                    "HELLO requires a fresh client_nonce (16..128 chars)",
                    worker_id=worker_id,
                )
                raise SessionAuthenticationError(msg, error_code="MALFORMED_AUTH_PAYLOAD")

            if client_nonce in self._used_client_nonces:
                msg = self._record_failure(
                    "AUTH",
                    "REPLAYED_CLIENT_NONCE",
                    "HELLO client_nonce has already been used (replay attempt rejected)",
                    worker_id=worker_id,
                )
                raise SessionAuthenticationError(msg, error_code="REPLAYED_HANDSHAKE")

            if is_reconnect:
                if not previous_session_id or not isinstance(previous_session_id, str):
                    msg = self._record_failure(
                        "AUTH",
                        "MISSING_PREVIOUS_SESSION_ID",
                        "Reconnect handshake must present non-empty previous_session_id",
                        worker_id=worker_id,
                    )
                    raise SessionAuthenticationError(msg, error_code="INVALID_RECONNECT_IDENTITY")
                prev = self._sessions.get(previous_session_id)
                if prev is None:
                    msg = self._record_failure(
                        "AUTH",
                        "UNKNOWN_PREVIOUS_SESSION",
                        f"Reconnect rejected: unknown previous_session_id '{previous_session_id}'",
                        worker_id=worker_id,
                    )
                    raise SessionAuthenticationError(msg, error_code="UNKNOWN_RECONNECT_SESSION")
                if prev.worker_id != worker_id:
                    msg = self._record_failure(
                        "AUTH",
                        "RECONNECT_WORKER_MISMATCH",
                        f"Reconnect rejected: worker_id '{worker_id}' does not own '{previous_session_id}'",
                        worker_id=worker_id,
                        session_id=previous_session_id,
                    )
                    raise SessionAuthenticationError(msg, error_code="RECONNECT_WORKER_MISMATCH")
                if prev.is_expired(self._clock_mono(), self._clock_wall()):
                    prev.state = SessionState.EXPIRED
                    prev.role = SessionRole.INVALID_SESSION
                    msg = self._record_failure(
                        "AUTH",
                        "EXPIRED_IDENTITY_RECONNECT",
                        f"Reconnect rejected: previous session '{previous_session_id}' is expired",
                        worker_id=worker_id,
                        session_id=previous_session_id,
                    )
                    raise SessionAuthenticationError(msg, error_code="EXPIRED_IDENTITY_RECONNECT")
                if prev.state in {SessionState.INVALIDATED, SessionState.SUPERSEDED}:
                    msg = self._record_failure(
                        "AUTH",
                        "INVALIDATED_IDENTITY_RECONNECT",
                        f"Reconnect rejected: previous session '{previous_session_id}' was {prev.state.value.lower()}",
                        worker_id=worker_id,
                        session_id=previous_session_id,
                    )
                    raise SessionAuthenticationError(msg, error_code="INVALIDATED_IDENTITY_RECONNECT")

            now_mono = self._clock_mono()
            challenge_id = f"chg_{secrets.token_hex(12)}"
            session_id = f"sess_{secrets.token_hex(16)}"
            server_nonce = secrets.token_hex(24)

            self._used_client_nonces.add(client_nonce)
            self._pending_challenges[challenge_id] = PendingChallenge(
                challenge_id=challenge_id,
                session_id=session_id,
                worker_id=worker_id,
                server_nonce=server_nonce,
                client_nonce=client_nonce,
                issued_mono=now_mono,
                expires_mono=now_mono + self.challenge_ttl_seconds,
                is_reconnect=bool(is_reconnect),
                previous_session_id=str(previous_session_id or ""),
                claimed_pid=claimed_pid,
            )
            now_wall = self._clock_wall()
            return {
                "challenge_id": challenge_id,
                "session_id": session_id,
                "server_nonce": server_nonce,
                "capability_id": self.capability_id,
                "worker_id": worker_id,
                "issued_at": now_wall,
                "expires_at": now_wall + self.challenge_ttl_seconds,
                "auth_required": True,
            }

    def verify_challenge_response(self, response_payload: dict[str, Any]) -> Tuple[IpcSessionRecord, dict[str, Any]]:
        """Verifies worker AUTH_RESPONSE proof, consumes single-use challenge, and activates session."""
        with self._lock:
            if not isinstance(response_payload, dict):
                msg = self._record_failure("AUTH", "MALFORMED_AUTH_PAYLOAD", "AUTH_RESPONSE payload is not a dict")
                raise SessionAuthenticationError(msg, error_code="MALFORMED_AUTH_PAYLOAD")

            challenge_id = response_payload.get("challenge_id")
            session_id = response_payload.get("session_id")
            worker_id = response_payload.get("worker_id")
            proof = response_payload.get("hmac_proof")
            client_nonce = response_payload.get("client_nonce")
            server_nonce = response_payload.get("server_nonce")

            for name, val in (
                ("challenge_id", challenge_id),
                ("session_id", session_id),
                ("worker_id", worker_id),
                ("hmac_proof", proof),
                ("client_nonce", client_nonce),
                ("server_nonce", server_nonce),
            ):
                if not isinstance(val, str) or not val:
                    msg = self._record_failure(
                        "AUTH",
                        "MALFORMED_AUTH_PAYLOAD",
                        f"AUTH_RESPONSE missing or invalid '{name}'",
                        session_id=session_id if isinstance(session_id, str) else None,
                    )
                    raise SessionAuthenticationError(msg, error_code="MALFORMED_AUTH_PAYLOAD")

            if challenge_id in self._used_challenge_ids:
                msg = self._record_failure(
                    "AUTH",
                    "REPLAYED_HANDSHAKE",
                    f"Handshake replay detected for challenge '{challenge_id}'",
                    worker_id=worker_id,
                    session_id=session_id,
                )
                raise SessionAuthenticationError(msg, error_code="REPLAYED_HANDSHAKE", session_id=session_id)

            pending = self._pending_challenges.pop(challenge_id, None)
            if pending is None:
                msg = self._record_failure(
                    "AUTH",
                    "UNKNOWN_CHALLENGE",
                    f"Unknown or expired challenge '{challenge_id}'",
                    worker_id=worker_id,
                    session_id=session_id,
                )
                raise SessionAuthenticationError(msg, error_code="UNKNOWN_CHALLENGE", session_id=session_id)

            # Consume challenge immediately (single-use even if proof fails!)
            self._used_challenge_ids.add(challenge_id)

            now_mono = self._clock_mono()
            if now_mono >= pending.expires_mono:
                msg = self._record_failure(
                    "AUTH",
                    "CHALLENGE_EXPIRED",
                    f"Authentication challenge '{challenge_id}' expired",
                    worker_id=worker_id,
                    session_id=session_id,
                )
                raise SessionAuthenticationError(msg, error_code="CHALLENGE_EXPIRED", session_id=session_id)

            if (
                session_id != pending.session_id
                or worker_id != pending.worker_id
                or client_nonce != pending.client_nonce
                or server_nonce != pending.server_nonce
            ):
                msg = self._record_failure(
                    "AUTH",
                    "HANDSHAKE_BINDING_MISMATCH",
                    "AUTH_RESPONSE identity or nonce does not match issued challenge",
                    worker_id=worker_id,
                    session_id=session_id,
                )
                raise SessionAuthenticationError(msg, error_code="HANDSHAKE_BINDING_MISMATCH", session_id=session_id)

            if len(proof) != 64 or any(c not in "0123456789abcdefABCDEF" for c in proof):
                msg = self._record_failure(
                    "AUTH",
                    "MALFORMED_AUTH_PROOF",
                    "AUTH_RESPONSE hmac_proof is not a valid 64-char hex digest",
                    worker_id=worker_id,
                    session_id=session_id,
                )
                raise SessionAuthenticationError(msg, error_code="MALFORMED_AUTH_PAYLOAD", session_id=session_id)

            assert self._capability_bytes is not None
            expected_proof = compute_handshake_proof(
                self._capability_bytes,
                worker_id=pending.worker_id,
                session_id=pending.session_id,
                challenge_id=pending.challenge_id,
                server_nonce=pending.server_nonce,
                client_nonce=pending.client_nonce,
                is_reconnect=pending.is_reconnect,
                previous_session_id=pending.previous_session_id,
            )
            if not hmac.compare_digest(proof.lower(), expected_proof.lower()):
                msg = self._record_failure(
                    "AUTH",
                    "INVALID_CAPABILITY",
                    f"Worker '{worker_id}' failed session capability challenge-response",
                    worker_id=worker_id,
                    session_id=session_id,
                )
                raise SessionAuthenticationError(msg, error_code="INVALID_CAPABILITY", session_id=session_id)

            epoch = 1
            inherited_dispatches: set[str] = set()
            if pending.is_reconnect and pending.previous_session_id:
                prev = self._sessions.get(pending.previous_session_id)
                if (
                    prev is None
                    or prev.is_expired(now_mono, self._clock_wall())
                    or prev.state in {SessionState.INVALIDATED, SessionState.SUPERSEDED}
                ):
                    msg = self._record_failure(
                        "AUTH",
                        "EXPIRED_IDENTITY_RECONNECT",
                        f"Reconnect rejected at verification: session '{pending.previous_session_id}' invalid or expired",
                        worker_id=worker_id,
                        session_id=session_id,
                    )
                    raise SessionAuthenticationError(msg, error_code="EXPIRED_IDENTITY_RECONNECT", session_id=session_id)
                prev.state = SessionState.SUPERSEDED
                prev.role = SessionRole.STALE_SESSION
                prev.invalidated_reason = f"Superseded by reconnect session {session_id}"
                epoch = prev.epoch + 1
                inherited_dispatches = set(prev.authorized_dispatch_ids)
                role = SessionRole.RECONNECTED_WORKER
                state = SessionState.RECONNECTED
            else:
                role = SessionRole.WORKER
                state = SessionState.ACTIVE
                # Supersede any prior active session for this worker_id on clean fresh restart
                old_sid = self._active_by_worker.get(worker_id)
                if old_sid and old_sid in self._sessions:
                    old_rec = self._sessions[old_sid]
                    if old_rec.state in {SessionState.ACTIVE, SessionState.RECONNECTED}:
                        old_rec.state = SessionState.SUPERSEDED
                        old_rec.role = SessionRole.STALE_SESSION
                        old_rec.invalidated_reason = f"Superseded by fresh session {session_id}"

            session_key = derive_session_key(
                self._capability_bytes,
                session_id=session_id,
                server_nonce=pending.server_nonce,
                client_nonce=pending.client_nonce,
                worker_id=worker_id,
            )
            now_wall = self._clock_wall()
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
            rec = IpcSessionRecord(
                session_id=session_id,
                worker_id=worker_id,
                role=role,
                state=state,
                capability_id=self.capability_id,
                server_nonce=pending.server_nonce,
                client_nonce=pending.client_nonce,
                session_key=session_key,
                issued_mono=now_mono,
                expires_mono=now_mono + self.session_ttl_seconds,
                issued_at_iso=now_iso,
                expires_at_epoch=now_wall + self.session_ttl_seconds,
                epoch=epoch,
                parent_session_id=pending.previous_session_id or None,
                claimed_pid=pending.claimed_pid,
                authenticated=True,
                authorized_dispatch_ids=inherited_dispatches,
            )
            self._sessions[session_id] = rec
            self._active_by_worker[worker_id] = session_id

            server_hmac = compute_server_ack_proof(
                self._capability_bytes,
                worker_id=worker_id,
                session_id=session_id,
                challenge_id=challenge_id,
                server_nonce=pending.server_nonce,
                client_nonce=pending.client_nonce,
                role=role.value,
            )
            ack_payload = {
                "status": "REGISTERED",
                "worker_id": worker_id,
                "session_id": session_id,
                "capability_id": self.capability_id,
                "role": role.value,
                "epoch": epoch,
                "expires_at": rec.expires_at_epoch,
                "expires_in_seconds": self.session_ttl_seconds,
                "server_hmac": server_hmac,
                "timestamp": now_wall,
            }
            return rec, ack_payload

    def register_legacy_session(self, worker_id: str, claimed_pid: Optional[int] = None) -> IpcSessionRecord:
        """Creates an explicit UNAUTHENTICATED_LEGACY session ONLY when require_auth is False."""
        with self._lock:
            if self._require_auth:
                msg = self._record_failure(
                    "AUTH",
                    "MISSING_SESSION_CAPABILITY",
                    "Unauthenticated HELLO rejected while session authentication is required",
                    worker_id=worker_id,
                )
                raise SessionAuthenticationError(msg, error_code="MISSING_SESSION_CAPABILITY")

            now_mono = self._clock_mono()
            now_wall = self._clock_wall()
            sid = f"legacy_{secrets.token_hex(8)}"
            old_sid = self._active_by_worker.get(worker_id)
            if old_sid and old_sid in self._sessions:
                self._sessions[old_sid].state = SessionState.SUPERSEDED
                self._sessions[old_sid].role = SessionRole.STALE_SESSION
            rec = IpcSessionRecord(
                session_id=sid,
                worker_id=worker_id,
                role=SessionRole.UNAUTHENTICATED_LEGACY,
                state=SessionState.ACTIVE,
                capability_id="legacy-unauthenticated",
                server_nonce="",
                client_nonce="",
                session_key=None,
                issued_mono=now_mono,
                expires_mono=now_mono + self.session_ttl_seconds,
                issued_at_iso=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                expires_at_epoch=now_wall + self.session_ttl_seconds,
                claimed_pid=claimed_pid,
                authenticated=False,
            )
            self._sessions[sid] = rec
            self._active_by_worker[worker_id] = sid
            return rec

    def bind_dispatch(self, session_id: str, worker_id: str, dispatch_id: str) -> None:
        """Associates a Control-Plane-authorized dispatch_id with a specific worker session."""
        with self._lock:
            rec = self._sessions.get(session_id)
            if rec is None:
                raise SessionAuthorizationError(
                    f"Cannot bind dispatch '{dispatch_id}': unknown session '{session_id}'",
                    error_code="INVALID_SESSION",
                    session_id=session_id,
                )
            rec.authorized_dispatch_ids.add(dispatch_id)
            self._dispatch_owners[dispatch_id] = (session_id, worker_id)

    def promote_reconnected_session(self, session_id: str) -> None:
        """Promotes a RECONNECTED_WORKER session to active WORKER after reconciliation completes."""
        with self._lock:
            rec = self._sessions.get(session_id)
            if rec is not None and rec.role == SessionRole.RECONNECTED_WORKER and rec.state == SessionState.RECONNECTED:
                rec.role = SessionRole.WORKER
                rec.state = SessionState.ACTIVE

    def expire_session(self, session_id: str, reason: str = "Session TTL elapsed") -> None:
        with self._lock:
            rec = self._sessions.get(session_id)
            if rec is not None:
                rec.state = SessionState.EXPIRED
                rec.role = SessionRole.INVALID_SESSION
                rec.invalidated_reason = reason

    def invalidate_session(self, session_id: str, reason: str = "Explicitly invalidated") -> None:
        with self._lock:
            rec = self._sessions.get(session_id)
            if rec is not None:
                rec.state = SessionState.INVALIDATED
                rec.role = SessionRole.INVALID_SESSION
                rec.invalidated_reason = reason

    def invalidate_worker_sessions(self, worker_id: str, reason: str = "Worker restarted or disconnected") -> None:
        with self._lock:
            for rec in self._sessions.values():
                if rec.worker_id == worker_id and rec.state in {SessionState.ACTIVE, SessionState.RECONNECTED}:
                    rec.state = SessionState.INVALIDATED
                    rec.role = SessionRole.INVALID_SESSION
                    rec.invalidated_reason = reason

    def get_session(self, session_id: str) -> Optional[IpcSessionRecord]:
        with self._lock:
            return self._sessions.get(session_id)

    def get_active_session_for_worker(self, worker_id: str) -> Optional[IpcSessionRecord]:
        with self._lock:
            sid = self._active_by_worker.get(worker_id)
            return self._sessions.get(sid) if sid else None

    def authorize_action(
        self,
        *,
        session_id: Optional[str],
        action: ProtocolAction,
        msg_type: str = "",
        payload: Optional[dict[str, Any]] = None,
        stream_id: int = 0,
        wire_seq: int = 0,
        dispatch_id: Optional[str] = None,
        claimed_worker_id: Optional[str] = None,
        skip_hmac_for_cp_internal: bool = False,
    ) -> AuthorizationDecision:
        """Single centralized authorization check for every IPC protocol message and action."""
        with self._lock:
            if not session_id:
                msg = self._record_failure(
                    "AUTHZ",
                    "UNAUTHENTICATED_CLIENT",
                    f"Action {action.value} denied: no authenticated session established",
                )
                return AuthorizationDecision(
                    allowed=False,
                    role=SessionRole.UNAUTHENTICATED_CLIENT,
                    action=action,
                    error_code="UNAUTHENTICATED_CLIENT",
                    reason=msg,
                )

            rec = self._sessions.get(session_id)
            if rec is None:
                msg = self._record_failure(
                    "AUTHZ",
                    "INVALID_SESSION",
                    f"Action {action.value} denied: unknown session '{session_id}'",
                    session_id=session_id,
                )
                return AuthorizationDecision(
                    allowed=False,
                    role=SessionRole.INVALID_SESSION,
                    action=action,
                    error_code="INVALID_SESSION",
                    reason=msg,
                    session_id=session_id,
                )

            now_mono = self._clock_mono()
            now_wall = self._clock_wall()
            if rec.is_expired(now_mono, now_wall):
                rec.state = SessionState.EXPIRED
                rec.role = SessionRole.INVALID_SESSION
                msg = self._record_failure(
                    "AUTHZ",
                    "SESSION_EXPIRED",
                    f"Action {action.value} denied: session '{session_id}' expired",
                    session_id=session_id,
                    worker_id=rec.worker_id,
                )
                return AuthorizationDecision(
                    allowed=False,
                    role=rec.role,
                    action=action,
                    error_code="SESSION_EXPIRED",
                    reason=msg,
                    session_id=session_id,
                    worker_id=rec.worker_id,
                )

            if rec.state == SessionState.SUPERSEDED or rec.role == SessionRole.STALE_SESSION:
                msg = self._record_failure(
                    "AUTHZ",
                    "STALE_SESSION",
                    f"Action {action.value} denied: session '{session_id}' is stale/superseded",
                    session_id=session_id,
                    worker_id=rec.worker_id,
                )
                return AuthorizationDecision(
                    allowed=False,
                    role=SessionRole.STALE_SESSION,
                    action=action,
                    error_code="STALE_SESSION",
                    reason=msg,
                    session_id=session_id,
                    worker_id=rec.worker_id,
                )

            if rec.state == SessionState.INVALIDATED or rec.role == SessionRole.INVALID_SESSION:
                msg = self._record_failure(
                    "AUTHZ",
                    "INVALIDATED_SESSION",
                    f"Action {action.value} denied: session '{session_id}' was invalidated ({rec.invalidated_reason})",
                    session_id=session_id,
                    worker_id=rec.worker_id,
                )
                return AuthorizationDecision(
                    allowed=False,
                    role=SessionRole.INVALID_SESSION,
                    action=action,
                    error_code="INVALIDATED_SESSION",
                    reason=msg,
                    session_id=session_id,
                    worker_id=rec.worker_id,
                )

            permitted = AUTHORIZATION_MATRIX.get(rec.role, frozenset())
            if action not in permitted:
                msg = self._record_failure(
                    "AUTHZ",
                    "ROLE_ACTION_FORBIDDEN",
                    f"Role '{rec.role.value}' is not authorized to perform '{action.value}'",
                    session_id=session_id,
                    worker_id=rec.worker_id,
                )
                return AuthorizationDecision(
                    allowed=False,
                    role=rec.role,
                    action=action,
                    error_code="ROLE_ACTION_FORBIDDEN",
                    reason=msg,
                    session_id=session_id,
                    worker_id=rec.worker_id,
                )

            # Verify per-message HMAC and sequence numbers for authenticated sessions
            if rec.authenticated and not skip_hmac_for_cp_internal:
                if payload is None or rec.session_key is None:
                    msg = self._record_failure(
                        "AUTH",
                        "MISSING_SESSION_KEY_OR_PAYLOAD",
                        f"Missing payload or session key verifying {msg_type}",
                        session_id=session_id,
                    )
                    return AuthorizationDecision(
                        allowed=False,
                        role=rec.role,
                        action=action,
                        error_code="MISSING_AUTH_ENVELOPE",
                        reason=msg,
                        session_id=session_id,
                        worker_id=rec.worker_id,
                    )
                ok, new_seq, err_code, err_reason = verify_message_payload(
                    rec.session_key,
                    expected_session_id=rec.session_id,
                    msg_type=msg_type,
                    payload=payload,
                    stream_id=stream_id,
                    wire_seq=wire_seq,
                    last_rx_seq=rec.last_rx_auth_seq,
                )
                if not ok:
                    msg = self._record_failure(
                        "AUTH",
                        err_code,
                        err_reason,
                        session_id=session_id,
                        worker_id=rec.worker_id,
                    )
                    return AuthorizationDecision(
                        allowed=False,
                        role=rec.role,
                        action=action,
                        error_code=err_code,
                        reason=msg,
                        session_id=session_id,
                        worker_id=rec.worker_id,
                    )
                rec.last_rx_auth_seq = new_seq

            if claimed_worker_id and claimed_worker_id != rec.worker_id:
                msg = self._record_failure(
                    "AUTHZ",
                    "WORKER_IDENTITY_MISMATCH",
                    f"Message claimed worker_id '{claimed_worker_id}' != authenticated session worker '{rec.worker_id}'",
                    session_id=session_id,
                    worker_id=rec.worker_id,
                )
                return AuthorizationDecision(
                    allowed=False,
                    role=rec.role,
                    action=action,
                    error_code="WORKER_IDENTITY_MISMATCH",
                    reason=msg,
                    session_id=session_id,
                    worker_id=rec.worker_id,
                )

            # Dispatch ownership and cross-session / unknown-dispatch checks
            if action in DISPATCH_SCOPED_ACTIONS and rec.authenticated:
                if not dispatch_id:
                    msg = self._record_failure(
                        "AUTHZ",
                        "UNKNOWN_DISPATCH",
                        f"Action {action.value} rejected: missing dispatch_id",
                        session_id=session_id,
                        worker_id=rec.worker_id,
                    )
                    return AuthorizationDecision(
                        allowed=False,
                        role=rec.role,
                        action=action,
                        error_code="UNKNOWN_DISPATCH",
                        reason=msg,
                        session_id=session_id,
                        worker_id=rec.worker_id,
                    )
                else:
                    owner = self._dispatch_owners.get(dispatch_id)
                    if owner is None:
                        msg = self._record_failure(
                            "AUTHZ",
                            "UNKNOWN_DISPATCH",
                            f"Action {action.value} rejected: unknown dispatch_id '{dispatch_id}'",
                            session_id=session_id,
                            worker_id=rec.worker_id,
                            dispatch_id=dispatch_id,
                        )
                        return AuthorizationDecision(
                            allowed=False,
                            role=rec.role,
                            action=action,
                            error_code="UNKNOWN_DISPATCH",
                            reason=msg,
                            session_id=session_id,
                            worker_id=rec.worker_id,
                            dispatch_id=dispatch_id,
                        )
                    owner_sid, owner_wid = owner
                    if owner_wid != rec.worker_id:
                        msg = self._record_failure(
                            "AUTHZ",
                            "CROSS_SESSION_DISPATCH",
                            f"Dispatch '{dispatch_id}' owned by '{owner_wid}' cannot be accessed by '{rec.worker_id}'",
                            session_id=session_id,
                            worker_id=rec.worker_id,
                            dispatch_id=dispatch_id,
                        )
                        return AuthorizationDecision(
                            allowed=False,
                            role=rec.role,
                            action=action,
                            error_code="CROSS_SESSION_DISPATCH",
                            reason=msg,
                            session_id=session_id,
                            worker_id=rec.worker_id,
                            dispatch_id=dispatch_id,
                        )
                    if dispatch_id not in rec.authorized_dispatch_ids:
                        msg = self._record_failure(
                            "AUTHZ",
                            "CROSS_SESSION_DISPATCH",
                            f"Session '{session_id}' (owner '{owner_sid}') is not authorized for dispatch '{dispatch_id}'",
                            session_id=session_id,
                            worker_id=rec.worker_id,
                            dispatch_id=dispatch_id,
                        )
                        return AuthorizationDecision(
                            allowed=False,
                            role=rec.role,
                            action=action,
                            error_code="CROSS_SESSION_DISPATCH",
                            reason=msg,
                            session_id=session_id,
                            worker_id=rec.worker_id,
                            dispatch_id=dispatch_id,
                        )

            return AuthorizationDecision(
                allowed=True,
                role=rec.role,
                action=action,
                error_code="OK",
                reason="Authorized",
                session_id=session_id,
                worker_id=rec.worker_id,
                dispatch_id=dispatch_id,
            )


def authorize_control_plane_action(
    authorizer: Optional[SessionAuthorizer],
    action: ProtocolAction,
    *,
    dispatch_id: Optional[str] = None,
) -> AuthorizationDecision:
    """Explicit centralized policy check for Control-Plane-initiated actions."""
    permitted = AUTHORIZATION_MATRIX[SessionRole.CONTROL_PLANE]
    if action not in permitted:
        if authorizer is not None:
            authorizer._record_failure(
                "AUTHZ",
                "CP_ACTION_FORBIDDEN",
                f"Control Plane role is not permitted to perform '{action.value}'",
                dispatch_id=dispatch_id,
            )
        return AuthorizationDecision(
            allowed=False,
            role=SessionRole.CONTROL_PLANE,
            action=action,
            error_code="CP_ACTION_FORBIDDEN",
            reason=f"Control Plane cannot execute '{action.value}'",
            dispatch_id=dispatch_id,
        )
    return AuthorizationDecision(
        allowed=True,
        role=SessionRole.CONTROL_PLANE,
        action=action,
        error_code="OK",
        reason="Control Plane authorized",
        dispatch_id=dispatch_id,
    )
