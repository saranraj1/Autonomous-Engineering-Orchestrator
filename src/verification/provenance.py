"""Provenance Integrity & Hash-Linked Evidence Chain (Stage 0.6.26 — Workstream C).

Models the Control-Plane provenance lifecycle:
  OBJECTIVE -> PLAN -> TASK -> ATTEMPT -> DISPATCH -> WORKER_SESSION
  -> RESULT -> ARTIFACT -> VERIFICATION -> HUMAN_ACCEPTANCE

Every event is canonically serialized in JSON and linked chronologically into an
append-only SHA-256 chain inside SQLite (`provenance_events`) via `prev_digest`
and strictly monotonic `seq_no` under serialized transactions.

EXPLICIT TRUST MODEL BOUNDARY (Scope A Honest Disposition):
1. Integrity detection: Implemented. Any single-row modification, deletion,
   reordering, or duplication breaks `prev_digest` or canonical `event_digest`.
2. Cryptographic authenticity: Limited to symmetric per-session IPC HMAC between
   CP and worker for live wire messages; provenance rows themselves are hash-linked
   with SHA-256 inside CP SQLite (not hardware-signed or externally notarized).
3. Tamper evidence: Detects partial tampering relative to an intact external or
   root/tip digest anchor, NOT against an adversary with write access rewriting the
   entire SQLite database and forged anchor simultaneously.
4. Independent trusted storage: NOT IMPLEMENTED in Scope A (single local SQLite file).
5. Hardware-backed attestation: NOT IMPLEMENTED in Scope A (no TPM/HSM/enclave root).
"""

from __future__ import annotations

import dataclasses
import datetime
import enum
import hashlib
import json
import sqlite3
import threading
import uuid
from typing import Any, Dict, Iterable, List, Optional, Tuple

from src.verification.result_collector import VerificationStage


GENESIS_PREV_DIGEST = "0" * 64


class ProvenanceEntityType(str, enum.Enum):
    OBJECTIVE = "OBJECTIVE"
    PLAN = "PLAN"
    TASK = "TASK"
    ATTEMPT = "ATTEMPT"
    DISPATCH = "DISPATCH"
    WORKER_SESSION = "WORKER_SESSION"
    RESULT = "RESULT"
    ARTIFACT = "ARTIFACT"
    VERIFICATION = "VERIFICATION"
    HUMAN_ACCEPTANCE = "HUMAN_ACCEPTANCE"


VERIFICATION_STAGE_ORDER: Dict[str, int] = {
    VerificationStage.RESULT_RECEIVED.value: 1,
    VerificationStage.STRUCTURALLY_VALIDATED.value: 2,
    VerificationStage.ARTIFACT_INTEGRITY_VERIFIED.value: 3,
    VerificationStage.GIT_OBJECTS_STRUCTURALLY_VALIDATED.value: 4,
    VerificationStage.EXECUTION_VERIFIED.value: 5,
    VerificationStage.ENGINEERING_ACCEPTED.value: 6,
}


PROVENANCE_TRUST_MODEL: Dict[str, Dict[str, str]] = {
    "1_integrity_detection": {
        "status": "IMPLEMENTED_AND_VERIFIED",
        "guarantee": "Canonical JSON + SHA-256 chain detects row mutation, deletion, reordering, duplication, and semantic mismatches.",
        "limitation": "Detects corruption/tampering at verification time; does not repair modified rows automatically.",
    },
    "2_cryptographic_authenticity": {
        "status": "SYMMETRIC_SESSION_IPC_ONLY",
        "guarantee": "Live worker wire messages carry session HMAC before CP records DISPATCH/ARTIFACT/RESULT events.",
        "limitation": "Provenance rows in SQLite use unkeyed SHA-256 linkage, not asymmetric PKI signatures.",
    },
    "3_tamper_evidence": {
        "status": "LOCAL_CHAIN_WITH_ANCHOR_CAVEAT",
        "guarantee": "Breaking or rewriting historical events invalidates downstream `prev_digest` and external chain-tip anchors.",
        "limitation": "A local attacker with unrestricted SQLite write access could recompute an entire chain unless tip digests are saved independently.",
    },
    "4_independent_trusted_storage": {
        "status": "NOT_IMPLEMENTED_IN_SCOPE_A",
        "guarantee": "None.",
        "limitation": "Provenance log resides on the same Windows Control Plane filesystem as tasks and attempts.",
    },
    "5_hardware_backed_attestation": {
        "status": "NOT_IMPLEMENTED_IN_SCOPE_A",
        "guarantee": "None.",
        "limitation": "No TPM quote, HSM signing key, or remote attestation is used in Scope A.",
    },
}


class ProvenanceError(ValueError):
    """Raised when provenance chain recording or verification fails closed."""

    def __init__(self, message: str, *, error_code: str = "PROVENANCE_ERROR") -> None:
        self.error_code = error_code
        super().__init__(message)


@dataclasses.dataclass(frozen=True)
class ProvenanceEvent:
    seq_no: int
    event_id: str
    entity_type: str
    entity_id: str
    task_id: Optional[str]
    attempt_number: Optional[int]
    dispatch_id: Optional[str]
    session_id: Optional[str]
    predecessor_event_id: Optional[str]
    actor: str
    payload: Dict[str, Any]
    prev_digest: str
    event_digest: str
    created_at: str


@dataclasses.dataclass
class ProvenanceVerificationReport:
    valid: bool
    event_count: int
    tip_seq_no: int
    tip_digest: str
    errors: List[Dict[str, Any]]
    trust_model: Dict[str, Dict[str, str]]


@dataclasses.dataclass(frozen=True)
class ProvenanceAnchor:
    """Explicit Local Chain-Tip Anchor (Stage 0.6.26.2).
    
    TRUST BOUNDARY DISCLOSURE:
    Classified as LOCAL_ANCHOR / LOCAL_HASH_CHAIN.
    Without an external hardware root of trust (TPM/HSM) or remote append-only notary,
    a local attacker with full SQLite and filesystem write access can rewrite the chain
    and generate a matching local anchor. This anchor guarantees tamper detection against
    uncoordinated modifications, intermediate tampering, and accidental truncation, but
    cannot prevent same-user local SQLite + anchor overwrite.
    """
    tip_digest: str
    tip_seq_no: int
    created_at_iso: str
    anchor_type: str = "LOCAL_ANCHOR"
    anchor_digest: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tip_digest": self.tip_digest,
            "tip_seq_no": self.tip_seq_no,
            "created_at_iso": self.created_at_iso,
            "anchor_type": self.anchor_type,
            "anchor_digest": self.anchor_digest,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ProvenanceAnchor:
        return cls(
            tip_digest=str(data.get("tip_digest") or ""),
            tip_seq_no=int(data.get("tip_seq_no") or 0),
            created_at_iso=str(data.get("created_at_iso") or ""),
            anchor_type=str(data.get("anchor_type") or "LOCAL_ANCHOR"),
            anchor_digest=str(data.get("anchor_digest") or ""),
        )

    def save_to_file(self, path: str) -> None:
        import pathlib
        p = pathlib.Path(path)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        tmp.replace(p)

    @classmethod
    def load_from_file(cls, path: str) -> ProvenanceAnchor:
        import pathlib
        p = pathlib.Path(path)
        data = json.loads(p.read_text(encoding="utf-8"))
        return cls.from_dict(data)


def canonical_json_str(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def compute_provenance_event_digest(
    *,
    seq_no: int,
    event_id: str,
    entity_type: str,
    entity_id: str,
    task_id: Optional[str],
    attempt_number: Optional[int],
    dispatch_id: Optional[str],
    session_id: Optional[str],
    predecessor_event_id: Optional[str],
    actor: str,
    payload: Dict[str, Any],
    prev_digest: str,
    created_at: str,
) -> str:
    body = {
        "v": 1,
        "seq_no": int(seq_no),
        "event_id": str(event_id),
        "entity_type": str(entity_type),
        "entity_id": str(entity_id),
        "task_id": task_id,
        "attempt_number": attempt_number,
        "dispatch_id": dispatch_id,
        "session_id": session_id,
        "predecessor_event_id": predecessor_event_id,
        "actor": str(actor),
        "payload": payload,
        "prev_digest": str(prev_digest),
        "created_at": str(created_at),
    }
    return hashlib.sha256(canonical_json_str(body).encode("utf-8")).hexdigest()


def ensure_provenance_schema(conn: sqlite3.Connection) -> None:
    """Creates provenance_events table and indexes if absent."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS provenance_events (
            seq_no INTEGER PRIMARY KEY,
            event_id TEXT NOT NULL UNIQUE,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            task_id TEXT,
            attempt_number INTEGER,
            dispatch_id TEXT,
            session_id TEXT,
            predecessor_event_id TEXT,
            actor TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            prev_digest TEXT NOT NULL,
            event_digest TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_prov_task ON provenance_events(task_id);"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_prov_entity ON provenance_events(entity_type, entity_id);"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_prov_dispatch ON provenance_events(dispatch_id);"
    )


class ProvenanceChainStore:
    """Thread-safe, serialized hash-linked provenance recorder and fail-closed verifier."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._lock = threading.RLock()
        ensure_provenance_schema(self._conn)

    def _begin_immediate_if_needed(self) -> bool:
        if not self._conn.in_transaction:
            self._conn.execute("BEGIN IMMEDIATE")
            return True
        return False

    def append_event(
        self,
        *,
        entity_type: ProvenanceEntityType | str,
        entity_id: str,
        actor: str,
        payload: Optional[Dict[str, Any]] = None,
        task_id: Optional[str] = None,
        attempt_number: Optional[int] = None,
        dispatch_id: Optional[str] = None,
        session_id: Optional[str] = None,
        predecessor_event_id: Optional[str] = None,
        event_id: Optional[str] = None,
        created_at: Optional[str] = None,
        require_predecessor: bool = False,
        expected_artifact_hashes: Optional[Dict[str, str]] = None,
    ) -> ProvenanceEvent:
        """Appends a new canonically hashed provenance event under serialized lock + transaction."""
        etype = entity_type.value if isinstance(entity_type, ProvenanceEntityType) else str(entity_type)
        if etype not in {e.value for e in ProvenanceEntityType}:
            raise ProvenanceError(f"Unknown provenance entity_type: {etype}", error_code="UNKNOWN_ENTITY_TYPE")

        if etype == ProvenanceEntityType.HUMAN_ACCEPTANCE.value or (
            etype == ProvenanceEntityType.VERIFICATION.value
            and str((payload or {}).get("stage", "")) == VerificationStage.ENGINEERING_ACCEPTED.value
        ):
            norm_actor = str(actor or "").upper()
            if norm_actor.startswith("WORKER") or norm_actor in {"SIMULATED_WORKER", "IPC_WORKER"}:
                raise ProvenanceError(
                    f"Unauthorized actor '{actor}' attempted {etype} / ENGINEERING_ACCEPTED",
                    error_code="UNAUTHORIZED_ACCEPTANCE",
                )
            if not (payload or {}).get("operator_id"):
                raise ProvenanceError(
                    f"{etype} / ENGINEERING_ACCEPTED requires explicit human operator_id",
                    error_code="UNAUTHORIZED_ACCEPTANCE",
                )

        clean_payload = dict(payload or {})
        if expected_artifact_hashes and etype == ProvenanceEntityType.ARTIFACT.value:
            actual_sha = str(clean_payload.get("sha256", ""))
            rel = str(clean_payload.get("relative_path", ""))
            exp_sha = expected_artifact_hashes.get(rel)
            if exp_sha and actual_sha and actual_sha != exp_sha:
                raise ProvenanceError(
                    f"Artifact '{rel}' digest {actual_sha} != expected {exp_sha}",
                    error_code="ARTIFACT_DIGEST_MISMATCH",
                )

        eid = event_id or f"prov_{uuid.uuid4().hex[:14]}"
        ts = created_at or datetime.datetime.now(datetime.timezone.utc).isoformat()

        with self._lock:
            started_tx = self._begin_immediate_if_needed()
            try:
                if require_predecessor:
                    if not predecessor_event_id:
                        raise ProvenanceError(
                            f"Event {etype}:{entity_id} requires predecessor_event_id",
                            error_code="MISSING_PREDECESSOR",
                        )
                    pred_row = self._conn.execute(
                        "SELECT event_id FROM provenance_events WHERE event_id = ?",
                        (predecessor_event_id,),
                    ).fetchone()
                    if pred_row is None:
                        raise ProvenanceError(
                            f"Predecessor event '{predecessor_event_id}' not found",
                            error_code="MISSING_PREDECESSOR",
                        )

                tip = self._conn.execute(
                    "SELECT seq_no, event_digest FROM provenance_events ORDER BY seq_no DESC LIMIT 1"
                ).fetchone()
                next_seq = (int(tip[0]) + 1) if tip is not None else 1
                prev_digest = str(tip[1]) if tip is not None else GENESIS_PREV_DIGEST

                digest = compute_provenance_event_digest(
                    seq_no=next_seq,
                    event_id=eid,
                    entity_type=etype,
                    entity_id=entity_id,
                    task_id=task_id,
                    attempt_number=attempt_number,
                    dispatch_id=dispatch_id,
                    session_id=session_id,
                    predecessor_event_id=predecessor_event_id,
                    actor=actor,
                    payload=clean_payload,
                    prev_digest=prev_digest,
                    created_at=ts,
                )
                canonical_payload_json = canonical_json_str(clean_payload)
                self._conn.execute(
                    """
                    INSERT INTO provenance_events (
                        seq_no, event_id, entity_type, entity_id, task_id, attempt_number,
                        dispatch_id, session_id, predecessor_event_id, actor, payload_json,
                        prev_digest, event_digest, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        next_seq,
                        eid,
                        etype,
                        entity_id,
                        task_id,
                        attempt_number,
                        dispatch_id,
                        session_id,
                        predecessor_event_id,
                        actor,
                        canonical_payload_json,
                        prev_digest,
                        digest,
                        ts,
                    ),
                )
                if started_tx:
                    self._conn.execute("COMMIT")
            except Exception:
                if started_tx and self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise

        return ProvenanceEvent(
            seq_no=next_seq,
            event_id=eid,
            entity_type=etype,
            entity_id=entity_id,
            task_id=task_id,
            attempt_number=attempt_number,
            dispatch_id=dispatch_id,
            session_id=session_id,
            predecessor_event_id=predecessor_event_id,
            actor=actor,
            payload=clean_payload,
            prev_digest=prev_digest,
            event_digest=digest,
            created_at=ts,
        )

    def get_latest_event(
        self,
        *,
        entity_type: Optional[str] = None,
        entity_id: Optional[str] = None,
        task_id: Optional[str] = None,
        dispatch_id: Optional[str] = None,
    ) -> Optional[ProvenanceEvent]:
        clauses: list[str] = []
        params: list[Any] = []
        if entity_type is not None:
            clauses.append("entity_type = ?")
            params.append(entity_type)
        if entity_id is not None:
            clauses.append("entity_id = ?")
            params.append(entity_id)
        if task_id is not None:
            clauses.append("task_id = ?")
            params.append(task_id)
        if dispatch_id is not None:
            clauses.append("dispatch_id = ?")
            params.append(dispatch_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        row = self._conn.execute(
            f"SELECT * FROM provenance_events {where} ORDER BY seq_no DESC LIMIT 1",
            tuple(params),
        ).fetchone()
        return self._row_to_event(row) if row is not None else None

    def list_events(self, *, task_id: Optional[str] = None) -> List[ProvenanceEvent]:
        if task_id is not None:
            rows = self._conn.execute(
                "SELECT * FROM provenance_events WHERE task_id = ? ORDER BY seq_no ASC",
                (task_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM provenance_events ORDER BY seq_no ASC"
            ).fetchall()
        return [self._row_to_event(r) for r in rows]

    def verify_chain(
        self,
        *,
        expected_tip_digest: Optional[str] = None,
        require_complete_chain_for_tasks: Optional[Iterable[str]] = None,
    ) -> ProvenanceVerificationReport:
        """Fail-closed verification of hash linkage, canonical digests, and semantic invariants."""
        rows = self._conn.execute(
            "SELECT * FROM provenance_events ORDER BY seq_no ASC"
        ).fetchall()
        errors: List[Dict[str, Any]] = []
        events_by_id: Dict[str, ProvenanceEvent] = {}
        expected_seq = 1
        expected_prev = GENESIS_PREV_DIGEST
        tip_seq = 0
        tip_digest = GENESIS_PREV_DIGEST

        dispatch_digests: Dict[str, str] = {}
        dispatch_sessions: Dict[str, Tuple[str, str]] = {}  # dispatch_id -> (session_id, worker_id)
        artifact_digests: Dict[Tuple[str, str], str] = {}  # (dispatch_id, relative_path) -> sha256
        seen_dispatches: set[str] = set()
        max_verif_stage: Dict[str, int] = {}
        seen_entity_types_by_task: Dict[str, set[str]] = {}
        session_parents: Dict[str, Tuple[str, str]] = {}

        def _session_matches_or_reconnected(actual_sid: str, expected_sid: str, expected_wid: str) -> bool:
            if actual_sid == expected_sid:
                return True
            cur_sid = actual_sid
            visited: set[str] = set()
            while cur_sid and cur_sid not in visited and len(visited) < 32:
                visited.add(cur_sid)
                info = session_parents.get(cur_sid)
                if info is None:
                    return False
                parent_sid, wid = info
                if expected_wid and wid and wid != expected_wid:
                    return False
                if parent_sid == expected_sid:
                    return True
                cur_sid = parent_sid
            return False

        for row in rows:
            try:
                payload = json.loads(row["payload_json"])
                if not isinstance(payload, dict):
                    raise ValueError("payload_json is not a JSON object")
            except Exception as exc:
                errors.append({"code": "CORRUPT_PAYLOAD_JSON", "seq_no": row["seq_no"], "detail": str(exc)})
                continue

            ev = self._row_to_event(row, decoded_payload=payload)
            if ev.seq_no != expected_seq:
                errors.append(
                    {
                        "code": "SEQUENCE_GAP_OR_REORDER",
                        "seq_no": ev.seq_no,
                        "expected_seq_no": expected_seq,
                        "detail": f"Expected seq_no {expected_seq}, got {ev.seq_no}",
                    }
                )
            if ev.prev_digest != expected_prev:
                errors.append(
                    {
                        "code": "BROKEN_PREV_DIGEST",
                        "seq_no": ev.seq_no,
                        "event_id": ev.event_id,
                        "detail": f"prev_digest mismatch at seq_no {ev.seq_no}",
                    }
                )

            recomputed = compute_provenance_event_digest(
                seq_no=ev.seq_no,
                event_id=ev.event_id,
                entity_type=ev.entity_type,
                entity_id=ev.entity_id,
                task_id=ev.task_id,
                attempt_number=ev.attempt_number,
                dispatch_id=ev.dispatch_id,
                session_id=ev.session_id,
                predecessor_event_id=ev.predecessor_event_id,
                actor=ev.actor,
                payload=ev.payload,
                prev_digest=ev.prev_digest,
                created_at=ev.created_at,
            )
            if recomputed != ev.event_digest:
                errors.append(
                    {
                        "code": "EVENT_DIGEST_MISMATCH",
                        "seq_no": ev.seq_no,
                        "event_id": ev.event_id,
                        "detail": f"Canonical event_digest tamper/corruption detected at seq_no {ev.seq_no}",
                    }
                )

            if ev.predecessor_event_id and ev.predecessor_event_id not in events_by_id:
                errors.append(
                    {
                        "code": "MISSING_PREDECESSOR",
                        "seq_no": ev.seq_no,
                        "event_id": ev.event_id,
                        "detail": f"Predecessor event '{ev.predecessor_event_id}' absent prior to seq_no {ev.seq_no}",
                    }
                )

            # Semantic invariants across entity lifecycle
            if ev.task_id:
                seen_entity_types_by_task.setdefault(ev.task_id, set()).add(ev.entity_type)

            if ev.entity_type == ProvenanceEntityType.WORKER_SESSION.value:
                sid = str(ev.session_id or ev.entity_id or "")
                parent_sid = str(ev.payload.get("parent_session_id") or "")
                wid = str(ev.payload.get("worker_id") or "")
                if sid:
                    session_parents[sid] = (parent_sid, wid)
            elif ev.entity_type == ProvenanceEntityType.TASK.value:
                # If TASK explicitly names PLAN/OBJECTIVE predecessor it was already checked above
                pass
            elif ev.entity_type == ProvenanceEntityType.ATTEMPT.value:
                if ev.task_id and ProvenanceEntityType.TASK.value not in seen_entity_types_by_task.get(ev.task_id, set()):
                    errors.append(
                        {"code": "MISSING_PREDECESSOR", "seq_no": ev.seq_no, "detail": f"ATTEMPT without TASK for {ev.task_id}"}
                    )
            elif ev.entity_type == ProvenanceEntityType.DISPATCH.value:
                if ev.task_id and ProvenanceEntityType.ATTEMPT.value not in seen_entity_types_by_task.get(ev.task_id, set()):
                    errors.append(
                        {"code": "MISSING_PREDECESSOR", "seq_no": ev.seq_no, "detail": f"DISPATCH without ATTEMPT for {ev.task_id}"}
                    )
                if ev.dispatch_id:
                    if ev.dispatch_id in seen_dispatches:
                        errors.append(
                            {
                                "code": "DUPLICATE_EVENT",
                                "seq_no": ev.seq_no,
                                "detail": f"Duplicate DISPATCH provenance event for '{ev.dispatch_id}'",
                            }
                        )
                    seen_dispatches.add(ev.dispatch_id)
                    if ev.payload.get("dispatch_digest"):
                        dispatch_digests[ev.dispatch_id] = str(ev.payload["dispatch_digest"])
                    if ev.session_id or ev.payload.get("worker_id"):
                        dispatch_sessions[ev.dispatch_id] = (
                            str(ev.session_id or ""),
                            str(ev.payload.get("worker_id") or ""),
                        )
            elif ev.entity_type == ProvenanceEntityType.ARTIFACT.value:
                did = ev.dispatch_id or ""
                if not did or did not in seen_dispatches:
                    errors.append(
                        {"code": "MISSING_PREDECESSOR", "seq_no": ev.seq_no, "detail": f"ARTIFACT without prior DISPATCH ({did})"}
                    )
                rel = str(ev.payload.get("relative_path") or "")
                sha = str(ev.payload.get("sha256") or "")
                exp_sha = str(ev.payload.get("expected_sha256") or "")
                if sha and exp_sha and sha != exp_sha:
                    errors.append(
                        {
                            "code": "ARTIFACT_DIGEST_MISMATCH",
                            "seq_no": ev.seq_no,
                            "detail": f"Artifact '{rel}' actual sha256 != expected_sha256",
                        }
                    )
                if did and rel and sha:
                    artifact_digests[(did, rel)] = sha
                if did in dispatch_sessions and ev.session_id and dispatch_sessions[did][0]:
                    exp_sid, exp_wid = dispatch_sessions[did]
                    if not _session_matches_or_reconnected(ev.session_id, exp_sid, exp_wid):
                        errors.append(
                            {
                                "code": "WRONG_WORKER_SESSION",
                                "seq_no": ev.seq_no,
                                "detail": f"ARTIFACT session '{ev.session_id}' != dispatch session '{exp_sid}'",
                            }
                        )
            elif ev.entity_type == ProvenanceEntityType.RESULT.value:
                did = ev.dispatch_id or ""
                if not did or did not in seen_dispatches:
                    errors.append(
                        {"code": "MISSING_PREDECESSOR", "seq_no": ev.seq_no, "detail": f"RESULT without DISPATCH ({did})"}
                    )
                claimed_dd = str(ev.payload.get("dispatch_digest") or "")
                if did in dispatch_digests and claimed_dd and claimed_dd != dispatch_digests[did]:
                    errors.append(
                        {
                            "code": "DISPATCH_DIGEST_MISMATCH",
                            "seq_no": ev.seq_no,
                            "detail": f"RESULT dispatch_digest '{claimed_dd}' != DISPATCH '{dispatch_digests[did]}'",
                        }
                    )
                if did in dispatch_sessions:
                    exp_sid, exp_wid = dispatch_sessions[did]
                    if exp_sid and ev.session_id and not _session_matches_or_reconnected(ev.session_id, exp_sid, exp_wid):
                        errors.append(
                            {
                                "code": "WRONG_WORKER_SESSION",
                                "seq_no": ev.seq_no,
                                "detail": f"RESULT session '{ev.session_id}' != DISPATCH session '{exp_sid}'",
                            }
                        )
                    if exp_wid and ev.payload.get("worker_id") and str(ev.payload["worker_id"]) != exp_wid:
                        errors.append(
                            {
                                "code": "WRONG_WORKER_SESSION",
                                "seq_no": ev.seq_no,
                                "detail": f"RESULT worker '{ev.payload['worker_id']}' != DISPATCH worker '{exp_wid}'",
                            }
                        )
                manifest = ev.payload.get("artifact_hashes") or {}
                if isinstance(manifest, dict):
                    for rel, exp_sha in manifest.items():
                        staged_sha = artifact_digests.get((did, str(rel)))
                        if staged_sha and staged_sha != str(exp_sha):
                            errors.append(
                                {
                                    "code": "ARTIFACT_DIGEST_MISMATCH",
                                    "seq_no": ev.seq_no,
                                    "detail": f"RESULT artifact '{rel}' digest '{exp_sha}' != ARTIFACT '{staged_sha}'",
                                }
                            )
            elif ev.entity_type == ProvenanceEntityType.VERIFICATION.value:
                stage = str(ev.payload.get("stage") or "")
                if stage not in VERIFICATION_STAGE_ORDER:
                    errors.append(
                        {"code": "UNKNOWN_VERIFICATION_STAGE", "seq_no": ev.seq_no, "detail": f"Unknown stage '{stage}'"}
                    )
                else:
                    stage_rank = VERIFICATION_STAGE_ORDER[stage]
                    ver_key = f"{ev.task_id or ''}:{ev.attempt_number or 0}"
                    prev_rank = max_verif_stage.get(ver_key, 0)
                    if stage_rank < prev_rank:
                        errors.append(
                            {
                                "code": "VERIFICATION_STAGE_DOWNGRADE",
                                "seq_no": ev.seq_no,
                                "detail": f"Stage '{stage}' (rank {stage_rank}) regressed below rank {prev_rank}",
                            }
                        )
                    max_verif_stage[ver_key] = max(prev_rank, stage_rank)
                    if stage == VerificationStage.ENGINEERING_ACCEPTED.value:
                        if ev.actor.upper().startswith("WORKER") or not ev.payload.get("operator_id"):
                            errors.append(
                                {
                                    "code": "UNAUTHORIZED_ACCEPTANCE",
                                    "seq_no": ev.seq_no,
                                    "detail": "ENGINEERING_ACCEPTED without authorized human operator",
                                }
                            )
            elif ev.entity_type == ProvenanceEntityType.HUMAN_ACCEPTANCE.value:
                if ev.actor.upper().startswith("WORKER") or not ev.payload.get("operator_id"):
                    errors.append(
                        {
                            "code": "UNAUTHORIZED_ACCEPTANCE",
                            "seq_no": ev.seq_no,
                            "detail": "HUMAN_ACCEPTANCE without human operator_id",
                        }
                    )
                # Check acceptance without prior verification
                ver_key = f"{ev.task_id or ''}:{ev.attempt_number or 0}"
                prev_rank = max_verif_stage.get(ver_key, 0)
                if prev_rank == 0 and ev.task_id:
                    for k, rank in max_verif_stage.items():
                        if k.startswith(f"{ev.task_id}:") and rank > prev_rank:
                            prev_rank = rank
                if prev_rank == 0:
                    errors.append(
                        {
                            "code": "ACCEPTANCE_WITHOUT_VERIFICATION",
                            "seq_no": ev.seq_no,
                            "detail": f"HUMAN_ACCEPTANCE for task '{ev.task_id}' without prior verification",
                        }
                    )

            events_by_id[ev.event_id] = ev
            expected_prev = ev.event_digest
            tip_seq = ev.seq_no
            tip_digest = ev.event_digest
            expected_seq += 1

        if expected_tip_digest and tip_digest != expected_tip_digest:
            errors.append(
                {
                    "code": "ANCHOR_TIP_MISMATCH",
                    "seq_no": tip_seq,
                    "detail": f"Expected tip_digest '{expected_tip_digest}', got '{tip_digest}'",
                }
            )

        if require_complete_chain_for_tasks:
            required = {
                ProvenanceEntityType.TASK.value,
                ProvenanceEntityType.ATTEMPT.value,
                ProvenanceEntityType.DISPATCH.value,
                ProvenanceEntityType.RESULT.value,
                ProvenanceEntityType.VERIFICATION.value,
            }
            for tid in require_complete_chain_for_tasks:
                present = seen_entity_types_by_task.get(tid, set())
                missing = sorted(required - present)
                if missing:
                    errors.append(
                        {
                            "code": "INCOMPLETE_TASK_CHAIN",
                            "task_id": tid,
                            "detail": f"Task '{tid}' missing provenance links: {missing}",
                        }
                    )

        return ProvenanceVerificationReport(
            valid=(len(errors) == 0),
            event_count=len(rows),
            tip_seq_no=tip_seq,
            tip_digest=tip_digest,
            errors=errors,
            trust_model=PROVENANCE_TRUST_MODEL,
        )

    def generate_anchor(self) -> ProvenanceAnchor:
        """Generates a local tip anchor representing the current chain tip."""
        with self._lock:
            tip = self._conn.execute(
                "SELECT seq_no, event_digest, created_at FROM provenance_events ORDER BY seq_no DESC LIMIT 1"
            ).fetchone()
            if tip is None:
                tip_seq = 0
                tip_digest = GENESIS_PREV_DIGEST
                ts = datetime.datetime.now(datetime.timezone.utc).isoformat()
            else:
                tip_seq = int(tip[0])
                tip_digest = str(tip[1])
                ts = str(tip[2])

            raw = f"LOCAL_ANCHOR|{tip_seq}|{tip_digest}|{ts}".encode("utf-8")
            anchor_digest = hashlib.sha256(raw).hexdigest()
            return ProvenanceAnchor(
                tip_digest=tip_digest,
                tip_seq_no=tip_seq,
                created_at_iso=ts,
                anchor_type="LOCAL_ANCHOR",
                anchor_digest=anchor_digest,
            )

    def verify_against_anchor(
        self,
        anchor: ProvenanceAnchor,
        *,
        require_complete_chain_for_tasks: Optional[Iterable[str]] = None,
    ) -> ProvenanceVerificationReport:
        """Verifies the chain integrity against a given ProvenanceAnchor."""
        return self.verify_chain(
            expected_tip_digest=anchor.tip_digest,
            require_complete_chain_for_tasks=require_complete_chain_for_tasks,
        )

    def migrate_historical_records(self) -> int:
        """Migrates existing pre-0.6.26 tasks/attempts/results into canonical provenance_events once."""
        existing = self._conn.execute("SELECT COUNT(*) FROM provenance_events").fetchone()
        if existing and int(existing[0]) > 0:
            return 0

        tasks = self._conn.execute(
            "SELECT * FROM control_plane_tasks ORDER BY created_at ASC, task_id ASC"
        ).fetchall()
        created = 0
        for t in tasks:
            tid = str(t["task_id"])
            obj_ev = self.append_event(
                entity_type=ProvenanceEntityType.OBJECTIVE,
                entity_id=f"obj_{tid}",
                actor="HISTORICAL_MIGRATOR",
                task_id=tid,
                payload={"objective": str(t["objective"]), "migrated_from_legacy": True},
            )
            created += 1
            plan_ev = self.append_event(
                entity_type=ProvenanceEntityType.PLAN,
                entity_id=f"plan_{tid}",
                actor="HISTORICAL_MIGRATOR",
                task_id=tid,
                predecessor_event_id=obj_ev.event_id,
                payload={"plan_kind": "SCOPE_A_HISTORICAL", "migrated_from_legacy": True},
            )
            created += 1
            task_ev = self.append_event(
                entity_type=ProvenanceEntityType.TASK,
                entity_id=tid,
                actor="HISTORICAL_MIGRATOR",
                task_id=tid,
                predecessor_event_id=plan_ev.event_id,
                payload={"status": str(t["status"]), "migrated_from_legacy": True},
            )
            created += 1

            attempts = self._conn.execute(
                "SELECT * FROM task_attempts WHERE task_id = ? ORDER BY attempt_number ASC",
                (tid,),
            ).fetchall()
            attempt_ev_map: dict[str, ProvenanceEvent] = {}
            for a in attempts:
                did = str(a["dispatch_id"])
                att_ev = self.append_event(
                    entity_type=ProvenanceEntityType.ATTEMPT,
                    entity_id=str(a["attempt_id"]),
                    actor="HISTORICAL_MIGRATOR",
                    task_id=tid,
                    attempt_number=int(a["attempt_number"]),
                    predecessor_event_id=task_ev.event_id,
                    payload={"worker_id": str(a["worker_id"]), "status": str(a["status"]), "migrated_from_legacy": True},
                )
                created += 1
                disp_ev = self.append_event(
                    entity_type=ProvenanceEntityType.DISPATCH,
                    entity_id=did,
                    actor="HISTORICAL_MIGRATOR",
                    task_id=tid,
                    attempt_number=int(a["attempt_number"]),
                    dispatch_id=did,
                    predecessor_event_id=att_ev.event_id,
                    payload={
                        "worker_id": str(a["worker_id"]),
                        "dispatch_digest": str(a["dispatch_digest"] or ""),
                        "migrated_from_legacy": True,
                    },
                )
                created += 1
                attempt_ev_map[did] = disp_ev

            results = self._conn.execute(
                "SELECT * FROM task_results WHERE task_id = ? ORDER BY received_at ASC",
                (tid,),
            ).fetchall()
            for r in results:
                res_id = str(r["result_id"])
                r_att = int(r["attempt_number"])
                r_did = None
                pred_id = task_ev.event_id
                for a in attempts:
                    if int(a["attempt_number"]) == r_att:
                        r_did = str(a["dispatch_id"])
                        if r_did in attempt_ev_map:
                            pred_id = attempt_ev_map[r_did].event_id
                        break
                res_ev = self.append_event(
                    entity_type=ProvenanceEntityType.RESULT,
                    entity_id=res_id,
                    actor="HISTORICAL_MIGRATOR",
                    task_id=tid,
                    attempt_number=r_att,
                    dispatch_id=r_did,
                    predecessor_event_id=pred_id,
                    payload={
                        "validation_status": str(r["validation_status"]),
                        "result_digest": str(r["result_digest"] or ""),
                        "migrated_from_legacy": True,
                    },
                )
                created += 1
                self.append_event(
                    entity_type=ProvenanceEntityType.VERIFICATION,
                    entity_id=f"ver_{res_id}",
                    actor="HISTORICAL_MIGRATOR",
                    task_id=tid,
                    attempt_number=r_att,
                    dispatch_id=r_did,
                    predecessor_event_id=res_ev.event_id,
                    payload={"stage": str(r["verification_stage"]), "migrated_from_legacy": True},
                )
                created += 1
        return created

    @staticmethod
    def _row_to_event(
        row: sqlite3.Row,
        *,
        decoded_payload: Optional[Dict[str, Any]] = None,
    ) -> ProvenanceEvent:
        payload = decoded_payload if decoded_payload is not None else json.loads(row["payload_json"])
        return ProvenanceEvent(
            seq_no=int(row["seq_no"]),
            event_id=str(row["event_id"]),
            entity_type=str(row["entity_type"]),
            entity_id=str(row["entity_id"]),
            task_id=row["task_id"],
            attempt_number=int(row["attempt_number"]) if row["attempt_number"] is not None else None,
            dispatch_id=row["dispatch_id"],
            session_id=row["session_id"],
            predecessor_event_id=row["predecessor_event_id"],
            actor=str(row["actor"]),
            payload=payload,
            prev_digest=str(row["prev_digest"]),
            event_digest=str(row["event_digest"]),
            created_at=str(row["created_at"]),
        )
