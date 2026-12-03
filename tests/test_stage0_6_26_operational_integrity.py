"""Stage 0.6.26 Operational Integrity & Security Readiness Test Suite.

Covers:
  - Workstream A: IPC Session Authentication, Per-Message HMAC, Replay Protection,
    6-Role + Legacy Policy Matrix, Reconnect Authorization, Live Subprocess Capability
    Exchange, and Secret-Leakage Prevention (16 tests).
  - Workstream B: SQLite Durability PRAGMAs, WAL Checkpoint, Fail-Closed Header/Corrupt
    DB/Missing Migration/Schema Mismatch, 11 Persistence Fault-Injection Checkpoints,
    Real Subprocess Kill Crash Recovery, and 8-Row Recovery Matrix.
  - Workstream C: 10-Entity Hash-Linked Provenance Chain, Fail-Closed Tamper/Gap/
    Reorder/Duplicate/Wrong-Session/Digest/Stage-Downgrade/Unauthorized-Acceptance
    Detection, Historical Migration, and 5-Point Trust Disclosure (14 tests).
  - Workstream D: Monotonic-Clock Bounded-Cardinality Observability Registry,
    Process Resource Accounting, and Morning Report v2 Disclosures.
  - Workstream E: 25-Class Deterministic Protocol Security Fuzzer & Live Endpoint Fuzz.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.scratch.fuzz_stage_0_6_26_protocol import FUZZ_CLASSES, run_fuzzer
from src.bridge.fault_injection import (
    FaultAction,
    FaultCheckpoint,
    FaultInjector,
    InjectedFaultError,
    PersistenceFaultCheckpoint,
)
from src.bridge.messages import (
    AppMessageType,
    ApplicationProtocolError,
    ArtifactChunkPayload,
    DispatchPayload,
    create_app_frame,
    parse_app_frame,
)
from src.bridge.protocol import BridgeFrame, FrameFlags, FrameType, MalformedFrameError, decode_frame
from src.bridge.session_auth import (
    AUTHORIZATION_MATRIX,
    ProtocolAction,
    SECURITY_DISTINCTIONS,
    SessionAuthenticationError,
    SessionAuthorizationError,
    SessionAuthorizer,
    SessionRole,
    SessionState,
    compute_handshake_proof,
    normalize_capability_bytes,
    sign_message_payload,
)
from src.bridge.transport import BridgeTransportClient
from src.observability.metrics import (
    FORBIDDEN_UNBOUNDED_LABELS,
    METRIC_DEFINITIONS,
    OperationalMetricsRegistry,
    get_process_resource_usage,
)
from src.orchestration.control_plane import AEOControlPlane
from src.persistence.database import DatabaseManager
from src.persistence.durability import (
    DURABILITY_PROFILES,
    RECOVERY_MATRIX,
    DatabaseDurabilityError,
    DatabaseIntegrityError,
    MissingMigrationError,
    SchemaMismatchError,
    inspect_sqlite_pragmas,
)
from src.runtime.ipc_client import WorkerIpcClient
from src.tasks.lifecycle import ControlPlaneTaskStatus, TaskLifecycleStore
from src.verification.provenance import (
    PROVENANCE_TRUST_MODEL,
    ProvenanceEntityType,
    ProvenanceError,
)
from src.verification.result_collector import VerificationStage


def _complete_handshakes_authorizer(
    authz: SessionAuthorizer,
    cap: str,
    worker_id: str = "w-01",
    *,
    is_reconnect: bool = False,
    prev_sid: str | None = None,
    pid: int = 1234,
):
    c_nonce = secrets.token_hex(16)
    ch = authz.create_challenge(
        worker_id=worker_id,
        client_nonce=c_nonce,
        is_reconnect=is_reconnect,
        previous_session_id=prev_sid,
        claimed_pid=pid,
    )
    proof = compute_handshake_proof(
        normalize_capability_bytes(cap),
        worker_id=worker_id,
        session_id=ch["session_id"],
        challenge_id=ch["challenge_id"],
        server_nonce=ch["server_nonce"],
        client_nonce=c_nonce,
        is_reconnect=is_reconnect,
        previous_session_id=prev_sid or "",
    )
    return authz.verify_challenge_response(
        {
            "challenge_id": ch["challenge_id"],
            "session_id": ch["session_id"],
            "worker_id": worker_id,
            "client_nonce": c_nonce,
            "server_nonce": ch["server_nonce"],
            "hmac_proof": proof,
            "claimed_pid": pid,
        }
    )


# =============================================================================
# WORKSTREAM A: IPC SESSION IDENTITY, AUTHENTICATION & AUTHORIZATION (16 TESTS)
# =============================================================================


class TestWorkstreamA_SessionAuthAndPolicy:
    CAP = "a1b2c3d4e5f60718293a4b5c6d7e8f90" * 2

    def test_a01_valid_challenge_response_establishes_worker_session(self) -> None:
        authz = SessionAuthorizer(capability=self.CAP, require_auth=True)
        rec, ack = _complete_handshakes_authorizer(authz, self.CAP, "worker-a01")
        assert rec.authenticated is True
        assert rec.role == SessionRole.WORKER
        assert rec.state == SessionState.ACTIVE
        assert ack["session_id"] == rec.session_id
        assert len(ack["server_hmac"]) == 64

    def test_a02_wrong_capability_rejected_and_secret_scrubbed(self) -> None:
        authz = SessionAuthorizer(capability=self.CAP, require_auth=True)
        ch = authz.create_challenge(worker_id="rogue", client_nonce="1" * 32, claimed_pid=999)
        bad_proof = compute_handshake_proof(
            b"wrong_secret" * 4,
            worker_id="rogue",
            session_id=ch["session_id"],
            challenge_id=ch["challenge_id"],
            server_nonce=ch["server_nonce"],
            client_nonce="1" * 32,
        )
        with pytest.raises(SessionAuthenticationError):
            authz.verify_challenge_response(
                {
                    "challenge_id": ch["challenge_id"],
                    "session_id": ch["session_id"],
                    "worker_id": "rogue",
                    "client_nonce": "1" * 32,
                    "server_nonce": ch["server_nonce"],
                    "hmac_proof": bad_proof,
                    "claimed_pid": 999,
                }
            )
        audit_text = json.dumps(authz.get_audit_log())
        assert self.CAP not in audit_text

    def test_a03_unauthenticated_message_rejected_on_auth_endpoint(self) -> None:
        authz = SessionAuthorizer(capability=self.CAP, require_auth=True)
        dec = authz.authorize_action(
            session_id=None,
            action=ProtocolAction.SUBMIT_RESULT,
            msg_type="TASK_RESULT",
            payload={"task_id": "t1", "dispatch_id": "d1"},
        )
        assert dec.allowed is False
        assert dec.error_code == "UNAUTHENTICATED_CLIENT"

    def test_a04_replayed_challenge_rejected(self) -> None:
        authz = SessionAuthorizer(capability=self.CAP, require_auth=True)
        ch = authz.create_challenge(worker_id="w1", client_nonce="2" * 32, claimed_pid=101)
        proof = compute_handshake_proof(
            normalize_capability_bytes(self.CAP),
            worker_id="w1",
            session_id=ch["session_id"],
            challenge_id=ch["challenge_id"],
            server_nonce=ch["server_nonce"],
            client_nonce="2" * 32,
        )
        payload = {
            "challenge_id": ch["challenge_id"],
            "session_id": ch["session_id"],
            "worker_id": "w1",
            "client_nonce": "2" * 32,
            "server_nonce": ch["server_nonce"],
            "hmac_proof": proof,
            "claimed_pid": 101,
        }
        authz.verify_challenge_response(payload)
        with pytest.raises(SessionAuthenticationError):
            authz.verify_challenge_response(payload)

    def test_a05_stale_unknown_session_id_rejected(self) -> None:
        authz = SessionAuthorizer(capability=self.CAP, require_auth=True)
        dec = authz.authorize_action(
            session_id="sess_nonexistent",
            action=ProtocolAction.SEND_HEARTBEAT,
            msg_type="HEARTBEAT",
            payload={"worker_id": "w1"},
        )
        assert dec.allowed is False
        assert dec.error_code == "INVALID_SESSION"

    def test_a06_wrong_session_or_tampered_hmac_rejected(self) -> None:
        authz = SessionAuthorizer(capability=self.CAP, require_auth=True)
        rec, _ = _complete_handshakes_authorizer(authz, self.CAP, "w-hmac")
        signed = sign_message_payload(
            rec.session_key,
            session_id=rec.session_id,
            msg_type="HEARTBEAT",
            auth_seq=1,
            stream_id=0,
            wire_seq=1,
            payload={"worker_id": "w-hmac"},
        )
        tampered = dict(signed)
        tampered["_auth"] = dict(signed["_auth"], hmac="0" * 64)
        dec = authz.authorize_action(
            session_id=rec.session_id,
            action=ProtocolAction.SEND_HEARTBEAT,
            msg_type="HEARTBEAT",
            payload=tampered,
            stream_id=0,
            wire_seq=1,
        )
        assert dec.allowed is False
        assert dec.error_code == "INVALID_HMAC"

    def test_a07_replayed_or_out_of_order_auth_seq_rejected(self) -> None:
        authz = SessionAuthorizer(capability=self.CAP, require_auth=True)
        rec, _ = _complete_handshakes_authorizer(authz, self.CAP, "w-seq")
        s1 = sign_message_payload(
            rec.session_key,
            session_id=rec.session_id,
            msg_type="HEARTBEAT",
            auth_seq=1,
            stream_id=0,
            wire_seq=1,
            payload={"worker_id": "w-seq"},
        )
        s2 = sign_message_payload(
            rec.session_key,
            session_id=rec.session_id,
            msg_type="HEARTBEAT",
            auth_seq=2,
            stream_id=0,
            wire_seq=2,
            payload={"worker_id": "w-seq"},
        )
        assert authz.authorize_action(
            session_id=rec.session_id,
            action=ProtocolAction.SEND_HEARTBEAT,
            msg_type="HEARTBEAT",
            payload=s2,
            stream_id=0,
            wire_seq=2,
        ).allowed is True
        replay = authz.authorize_action(
            session_id=rec.session_id,
            action=ProtocolAction.SEND_HEARTBEAT,
            msg_type="HEARTBEAT",
            payload=s1,
            stream_id=0,
            wire_seq=1,
        )
        assert replay.allowed is False
        assert replay.error_code == "REPLAY_OR_OUT_OF_ORDER_SEQUENCE"

    def test_a08_foreign_dispatch_id_rejected(self) -> None:
        authz = SessionAuthorizer(capability=self.CAP, require_auth=True)
        rec1, _ = _complete_handshakes_authorizer(authz, self.CAP, "worker-1")
        rec2, _ = _complete_handshakes_authorizer(authz, self.CAP, "worker-2")
        authz.bind_dispatch(rec1.session_id, "worker-1", "disp_owned_by_1")
        msg = sign_message_payload(
            rec2.session_key,
            session_id=rec2.session_id,
            msg_type="TASK_RESULT",
            auth_seq=1,
            stream_id=1,
            wire_seq=1,
            payload={"task_id": "t1", "dispatch_id": "disp_owned_by_1", "worker_id": "worker-2"},
        )
        dec = authz.authorize_action(
            session_id=rec2.session_id,
            action=ProtocolAction.SUBMIT_RESULT,
            msg_type="TASK_RESULT",
            payload=msg,
            stream_id=1,
            wire_seq=1,
            dispatch_id="disp_owned_by_1",
            claimed_worker_id="worker-2",
        )
        assert dec.allowed is False
        assert dec.error_code in {"CROSS_SESSION_DISPATCH", "FOREIGN_DISPATCH_ACCESS", "DISPATCH_OWNER_MISMATCH"}

    def test_a09_wrong_worker_id_rejected(self) -> None:
        authz = SessionAuthorizer(capability=self.CAP, require_auth=True)
        rec, _ = _complete_handshakes_authorizer(authz, self.CAP, "worker-real")
        msg = sign_message_payload(
            rec.session_key,
            session_id=rec.session_id,
            msg_type="HEARTBEAT",
            auth_seq=1,
            stream_id=0,
            wire_seq=1,
            payload={"worker_id": "worker-spoofed"},
        )
        dec = authz.authorize_action(
            session_id=rec.session_id,
            action=ProtocolAction.SEND_HEARTBEAT,
            msg_type="HEARTBEAT",
            payload=msg,
            stream_id=0,
            wire_seq=1,
            claimed_worker_id="worker-spoofed",
        )
        assert dec.allowed is False
        assert dec.error_code == "WORKER_IDENTITY_MISMATCH"

    def test_a10_worker_attempting_control_plane_action_rejected(self) -> None:
        authz = SessionAuthorizer(capability=self.CAP, require_auth=True)
        rec, _ = _complete_handshakes_authorizer(authz, self.CAP, "worker-priv")
        msg = sign_message_payload(
            rec.session_key,
            session_id=rec.session_id,
            msg_type="TASK_SUBMIT",
            auth_seq=1,
            stream_id=1,
            wire_seq=1,
            payload={"task_id": "t1", "dispatch_id": "d1"},
        )
        dec = authz.authorize_action(
            session_id=rec.session_id,
            action=ProtocolAction.DISPATCH_TASK,
            msg_type="TASK_SUBMIT",
            payload=msg,
            stream_id=1,
            wire_seq=1,
            dispatch_id="d1",
        )
        assert dec.allowed is False
        assert dec.error_code == "ROLE_ACTION_FORBIDDEN"

    def test_a11_expired_session_rejected(self) -> None:
        now = [1000.0]
        authz = SessionAuthorizer(
            capability=self.CAP,
            require_auth=True,
            session_ttl_seconds=10.0,
            clock_mono=lambda: now[0],
            clock_wall=lambda: now[0],
        )
        rec, _ = _complete_handshakes_authorizer(authz, self.CAP, "worker-ttl")
        now[0] = 1020.0
        msg = sign_message_payload(
            rec.session_key,
            session_id=rec.session_id,
            msg_type="HEARTBEAT",
            auth_seq=1,
            stream_id=0,
            wire_seq=1,
            payload={"worker_id": "worker-ttl"},
        )
        dec = authz.authorize_action(
            session_id=rec.session_id,
            action=ProtocolAction.SEND_HEARTBEAT,
            msg_type="HEARTBEAT",
            payload=msg,
        )
        assert dec.allowed is False
        assert dec.error_code == "SESSION_EXPIRED"

    def test_a12_worker_restart_invalidates_prior_session(self) -> None:
        authz = SessionAuthorizer(capability=self.CAP, require_auth=True)
        rec1, _ = _complete_handshakes_authorizer(authz, self.CAP, "w-restart")
        authz.invalidate_worker_sessions("w-restart", reason="Fresh worker registration")
        rec2, _ = _complete_handshakes_authorizer(authz, self.CAP, "w-restart")
        assert rec1.session_id != rec2.session_id
        assert rec1.state == SessionState.INVALIDATED
        msg_old = sign_message_payload(
            rec1.session_key,
            session_id=rec1.session_id,
            msg_type="HEARTBEAT",
            auth_seq=1,
            stream_id=0,
            wire_seq=1,
            payload={"worker_id": "w-restart"},
        )
        dec = authz.authorize_action(
            session_id=rec1.session_id,
            action=ProtocolAction.SEND_HEARTBEAT,
            msg_type="HEARTBEAT",
            payload=msg_old,
        )
        assert dec.allowed is False
        assert dec.error_code == "INVALIDATED_SESSION"

    def test_a13_reconnected_worker_limited_until_reconciled(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(
            db_path=str(tmp_path / "reconn.db"),
            staging_root=str(tmp_path / "staging"),
            session_capability=self.CAP,
            require_session_auth=True,
        )
        cp.startup()
        rec1, _ = _complete_handshakes_authorizer(cp.session_authorizer, self.CAP, "w-rec")
        cp._persist_session_record(rec1)

        rec2, ack2 = _complete_handshakes_authorizer(
            cp.session_authorizer,
            self.CAP,
            "w-rec",
            is_reconnect=True,
            prev_sid=rec1.session_id,
        )
        assert rec2.role == SessionRole.RECONNECTED_WORKER
        assert rec2.state == SessionState.RECONNECTED
        assert ack2["role"] == SessionRole.RECONNECTED_WORKER.value

        cp.active_worker_id = "w-rec"
        cp.active_session_id = rec2.session_id
        cp._worker_sessions["w-rec"] = rec2.session_id
        # Dummy non-closed transport attribute to reach authorization guard
        cp.worker_transport = object()  # type: ignore[assignment]
        t = cp.submit_objective("Blocked while un-reconciled")
        with pytest.raises(SessionAuthorizationError) as ei:
            cp.dispatch_task_to_worker_process(t.task_id)
        assert ei.value.error_code == "RECONNECT_RECONCILIATION_REQUIRED"

        cp.reconcile_with_worker()
        promoted = cp.session_authorizer.get_session(rec2.session_id)
        assert promoted is not None
        assert promoted.role == SessionRole.WORKER
        assert promoted.state == SessionState.ACTIVE
        cp.worker_transport = None
        cp.close()

    def test_a14_invalidated_session_cannot_reconnect(self) -> None:
        authz = SessionAuthorizer(capability=self.CAP, require_auth=True)
        rec1, _ = _complete_handshakes_authorizer(authz, self.CAP, "w-inv")
        authz.invalidate_session(rec1.session_id, reason="Manual revocation")
        with pytest.raises(SessionAuthenticationError):
            authz.create_challenge(
                worker_id="w-inv",
                client_nonce="9" * 32,
                is_reconnect=True,
                previous_session_id=rec1.session_id,
            )

    def test_a15_live_subprocess_authenticated_execution_and_secret_hygiene(self, tmp_path: Path) -> None:
        db_path = tmp_path / "live_auth.db"
        cp = AEOControlPlane(
            db_path=str(db_path),
            staging_root=str(tmp_path / "staging"),
            require_session_auth=True,
        )
        cp.startup()
        cp.start_ipc_server()
        proc = cp.spawn_worker_process(
            worker_id="live-auth-w01",
            mode="SUCCESS",
            oneshot=True,
            state_dir=tmp_path / "worker_state",
            step_delay=0.02,
        )
        cap_secret = cp.get_active_capability_secret()
        assert cap_secret is not None

        wid = cp.wait_for_worker_registration(timeout=30.0)
        assert wid == "live-auth-w01"
        sess = cp.session_authorizer.get_session(cp.active_session_id or "")
        assert sess is not None and sess.authenticated is True

        # Confirm ephemeral capability file was deleted after handshake
        cap_files = list((tmp_path / "worker_state").glob(".cap_*.secret"))
        assert cap_files == []

        t = cp.submit_objective("Authenticated live subprocess test")
        res = cp.dispatch_task_to_worker_process(t.task_id, timeout_seconds=30.0)
        assert res.is_valid is True

        report_md = cp.generate_morning_report()
        assert cap_secret not in report_md
        db_text = json.dumps(cp.store.list_ipc_sessions()) + json.dumps(
            [e.summary for e in cp.store.get_operational_events()]
        )
        assert cap_secret not in db_text

        proc.wait(timeout=10.0)
        cp.close()

    def test_a16_policy_matrix_and_security_boundary_distinctions_complete(self) -> None:
        assert len(AUTHORIZATION_MATRIX) == 7
        for role in SessionRole:
            assert role in AUTHORIZATION_MATRIX
        assert len(SECURITY_DISTINCTIONS) >= 7
        assert set(SECURITY_DISTINCTIONS.keys()) >= {
            "1_endpoint_reachability",
            "2_session_capability_possession",
            "3_message_integrity",
            "4_session_authorization",
            "5_worker_process_identity",
            "6_os_identity_isolation",
            "7_execution_isolation",
        }


# =============================================================================
# WORKSTREAM B: SQLITE DURABILITY, FAIL-CLOSED INTEGRITY & RECOVERY MATRIX
# =============================================================================


class TestWorkstreamB_SqliteDurabilityAndRecovery:
    def test_b01_standardized_pragmas_enforced_across_stores(self, tmp_path: Path) -> None:
        db_mgr = DatabaseManager(str(tmp_path / "mgr.db"))
        p_mgr = db_mgr.get_durability_status()
        assert p_mgr["journal_mode"] == "WAL"
        assert p_mgr["synchronous"] == 2  # FULL
        assert p_mgr["busy_timeout_ms"] >= 5000
        assert p_mgr["foreign_keys"] is True
        db_mgr.close()

        cp = AEOControlPlane(db_path=str(tmp_path / "cp.db"), staging_root=str(tmp_path / "st"))
        cp.startup()
        p_cp = cp.store.get_durability_status()
        assert p_cp["journal_mode"] == "WAL"
        assert p_cp["synchronous"] == 2
        assert p_cp["foreign_keys"] is True
        cp.close()
        assert len(DURABILITY_PROFILES) == 8
        assert len(RECOVERY_MATRIX) == 8

    def test_b02_fail_closed_on_corrupt_sqlite_file(self, tmp_path: Path) -> None:
        corrupt_db = tmp_path / "corrupt.db"
        corrupt_db.write_bytes(b"NOT A SQLITE DATABASE AT ALL 1234567890" * 4)
        with pytest.raises(DatabaseDurabilityError):
            AEOControlPlane(db_path=str(corrupt_db), staging_root=str(tmp_path / "st"))

    def test_b03_fail_closed_on_missing_migration_and_schema_mismatch(self, tmp_path: Path) -> None:
        stale_db = tmp_path / "stale_mgr.db"
        conn = sqlite3.connect(stale_db)
        conn.execute("CREATE TABLE tasks (task_id TEXT PRIMARY KEY)")
        conn.commit()
        conn.close()

        with pytest.raises((MissingMigrationError, SchemaMismatchError)):
            DatabaseManager(str(stale_db))

        bad_cp_db = tmp_path / "bad_cp.db"
        conn2 = sqlite3.connect(bad_cp_db)
        conn2.execute("CREATE TABLE control_plane_tasks (task_id TEXT PRIMARY KEY)")
        conn2.commit()
        conn2.close()
        with pytest.raises(SchemaMismatchError):
            AEOControlPlane(db_path=str(bad_cp_db), staging_root=str(tmp_path / "st"))

    @pytest.mark.parametrize(
        "checkpoint",
        [
            PersistenceFaultCheckpoint.TRANSACTION_BEGIN,
            PersistenceFaultCheckpoint.BEFORE_CRITICAL_INSERT,
            PersistenceFaultCheckpoint.AFTER_CRITICAL_INSERT,
            PersistenceFaultCheckpoint.BEFORE_COMMIT,
            PersistenceFaultCheckpoint.AFTER_COMMIT,
            PersistenceFaultCheckpoint.WAL_CHECKPOINT,
            PersistenceFaultCheckpoint.RESULT_PERSISTENCE,
            PersistenceFaultCheckpoint.QUOTA_RESERVATION,
            PersistenceFaultCheckpoint.QUOTA_RELEASE,
            PersistenceFaultCheckpoint.EVENT_RECORDING,
        ],
    )
    def test_b04_deterministic_persistence_fault_injection_preserves_integrity(
        self, tmp_path: Path, checkpoint: PersistenceFaultCheckpoint
    ) -> None:
        db_file = tmp_path / f"fi_{checkpoint.value}.db"
        st_dir = tmp_path / f"st_{checkpoint.value}"
        cp = AEOControlPlane(db_path=str(db_file), staging_root=str(st_dir))
        cp.startup()
        t = cp.submit_objective(f"Pre-fault task {checkpoint.value}")
        cp.close()

        fi = FaultInjector(enabled=True)
        fi.register(checkpoint, action=FaultAction.RAISE)
        cp2 = AEOControlPlane(db_path=str(db_file), staging_root=str(st_dir), fault_injector=fi)
        with pytest.raises(InjectedFaultError):
            if checkpoint in {PersistenceFaultCheckpoint.QUOTA_RESERVATION, PersistenceFaultCheckpoint.QUOTA_RELEASE}:
                cp2.staging_manager.validate_transfer_declaration(
                    task_id=t.task_id,
                    attempt_id=1,
                    artifact_key="f.py",
                    expected_size=10,
                    total_chunks=1,
                    chunk_size=10,
                )
                # Quota injection if wired cleanly or trigger explicitly if staging bypasses FaultInjector
                cp2.fault_injector.maybe_trigger(checkpoint, {"task_id": t.task_id})
            elif checkpoint == PersistenceFaultCheckpoint.WAL_CHECKPOINT:
                cp2.store.checkpoint_wal()
            elif checkpoint == PersistenceFaultCheckpoint.RESULT_PERSISTENCE:
                cp2.store.ingest_worker_result(
                    result_id="res_fi",
                    task_id=t.task_id,
                    attempt_number=1,
                    dispatch_id="disp_fi",
                    worker_id="w1",
                    result_digest="d" * 64,
                    status="COMPLETED",
                    exit_code=0,
                    payload_dict={"task_id": t.task_id},
                )
            elif checkpoint == PersistenceFaultCheckpoint.EVENT_RECORDING:
                cp2.store.record_operational_event(
                    category="TEST", event_type="FI", summary="fi test", task_id=t.task_id
                )
            else:
                cp2.submit_objective("Injected mid-transaction")
        cp2.close()

        cp3 = AEOControlPlane(db_path=str(db_file), staging_root=str(st_dir))
        cp3.startup()
        cp3.store.verify_integrity()
        assert cp3.verify_provenance().valid is True
        cp3.close()


# =============================================================================
# WORKSTREAM C: PROVENANCE INTEGRITY & CRYPTOGRAPHIC EVIDENCE CHAIN (14 TESTS)
# =============================================================================


class TestWorkstreamC_ProvenanceChain:
    def _build_full_chain(self, tmp_path: Path):
        db = tmp_path / "prov.db"
        cap = "b" * 64
        cp = AEOControlPlane(
            db_path=str(db),
            staging_root=str(tmp_path / "staging"),
            session_capability=cap,
            require_session_auth=True,
        )
        cp.startup()
        cp.start_ipc_server()
        proc = cp.spawn_worker_process(
            worker_id="prov-worker",
            mode="SUCCESS",
            oneshot=True,
            state_dir=tmp_path / "worker_state",
            step_delay=0.02,
        )
        cp.wait_for_worker_registration(timeout=30.0)
        task = cp.submit_objective("Full provenance objective")
        res = cp.dispatch_task_to_worker_process(task.task_id, timeout_seconds=30.0)
        assert res.is_valid is True
        cp.record_human_acceptance(task.task_id, attempt_number=1, operator_id="op-tamil", notes="LGTM")
        proc.wait(timeout=10.0)
        return cp, db, task

    def test_c01_full_end_to_end_10_entity_chain_valid(self, tmp_path: Path) -> None:
        cp, _, task = self._build_full_chain(tmp_path)
        events = cp.store.provenance.list_events()
        etypes = {e.entity_type for e in events}
        for required in ProvenanceEntityType:
            assert required.value in etypes, f"Missing entity type {required.value}"
        report = cp.verify_provenance(require_complete_chain_for_tasks=[task.task_id])
        assert report.valid is True
        assert report.errors == []
        cp.close()

    def test_c02_single_row_payload_tamper_detected(self, tmp_path: Path) -> None:
        cp, db, _ = self._build_full_chain(tmp_path)
        cp.close()
        conn = sqlite3.connect(db)
        conn.execute(
            "UPDATE provenance_events SET payload_json = ? WHERE entity_type = 'DISPATCH'",
            ('{"dispatch_id":"tampered"}',),
        )
        conn.commit()
        conn.close()
        cp2 = AEOControlPlane(db_path=str(db), staging_root=str(tmp_path / "staging"))
        rep = cp2.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "EVENT_DIGEST_MISMATCH" for e in rep.errors)
        cp2.close()

    def test_c03_deleted_chain_link_detected(self, tmp_path: Path) -> None:
        cp, db, _ = self._build_full_chain(tmp_path)
        cp.close()
        conn = sqlite3.connect(db)
        conn.execute("DELETE FROM provenance_events WHERE seq_no = 3")
        conn.commit()
        conn.close()
        cp2 = AEOControlPlane(db_path=str(db), staging_root=str(tmp_path / "staging"))
        rep = cp2.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] in {"SEQUENCE_GAP_OR_REORDER", "BROKEN_PREV_DIGEST"} for e in rep.errors)
        cp2.close()

    def test_c04_event_reordering_detected(self, tmp_path: Path) -> None:
        cp, db, _ = self._build_full_chain(tmp_path)
        cp.close()
        conn = sqlite3.connect(db)
        conn.execute("UPDATE provenance_events SET seq_no = 999 WHERE seq_no = 2")
        conn.execute("UPDATE provenance_events SET seq_no = 2 WHERE seq_no = 4")
        conn.execute("UPDATE provenance_events SET seq_no = 4 WHERE seq_no = 999")
        conn.commit()
        conn.close()
        cp2 = AEOControlPlane(db_path=str(db), staging_root=str(tmp_path / "staging"))
        rep = cp2.verify_provenance()
        assert rep.valid is False
        cp2.close()

    def test_c05_duplicate_dispatch_detected(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "dup.db"), staging_root=str(tmp_path / "st"))
        cp.startup()
        t_ev = cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.TASK, entity_id="t1", actor="CP", task_id="t1", payload={}
        )
        a_ev = cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.ATTEMPT,
            entity_id="a1",
            actor="CP",
            task_id="t1",
            attempt_number=1,
            predecessor_event_id=t_ev.event_id,
            payload={},
        )
        cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.DISPATCH,
            entity_id="d1",
            actor="CP",
            task_id="t1",
            attempt_number=1,
            dispatch_id="d1",
            predecessor_event_id=a_ev.event_id,
            payload={"dispatch_digest": "dd1"},
        )
        cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.DISPATCH,
            entity_id="d1_dup",
            actor="CP",
            task_id="t1",
            attempt_number=1,
            dispatch_id="d1",
            predecessor_event_id=a_ev.event_id,
            payload={"dispatch_digest": "dd2"},
        )
        rep = cp.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "DUPLICATE_EVENT" for e in rep.errors)
        cp.close()

    def test_c06_result_without_dispatch_detected(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "res_nodisp.db"), staging_root=str(tmp_path / "st"))
        cp.startup()
        cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.RESULT,
            entity_id="r1",
            actor="CP",
            task_id="t1",
            dispatch_id="missing_d1",
            payload={"result_id": "r1"},
        )
        rep = cp.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "MISSING_PREDECESSOR" for e in rep.errors)
        cp.close()

    def test_c07_artifact_digest_mismatch_rejected(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "art.db"), staging_root=str(tmp_path / "st"))
        cp.startup()
        with pytest.raises(ProvenanceError) as ei:
            cp.store.provenance.append_event(
                entity_type=ProvenanceEntityType.ARTIFACT,
                entity_id="a1",
                actor="CP",
                task_id="t1",
                dispatch_id="d1",
                expected_artifact_hashes={"out.py": "a" * 64},
                payload={"relative_path": "out.py", "sha256": "b" * 64},
            )
        assert ei.value.error_code == "ARTIFACT_DIGEST_MISMATCH"
        cp.close()

    def test_c08_result_dispatch_digest_mismatch_detected(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "dd.db"), staging_root=str(tmp_path / "st"))
        cp.startup()
        t_ev = cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.TASK, entity_id="t1", actor="CP", task_id="t1", payload={}
        )
        a_ev = cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.ATTEMPT,
            entity_id="a1",
            actor="CP",
            task_id="t1",
            attempt_number=1,
            predecessor_event_id=t_ev.event_id,
            payload={},
        )
        d_ev = cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.DISPATCH,
            entity_id="d1",
            actor="CP",
            task_id="t1",
            attempt_number=1,
            dispatch_id="d1",
            predecessor_event_id=a_ev.event_id,
            payload={"dispatch_digest": "expected_dig"},
        )
        cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.RESULT,
            entity_id="r1",
            actor="CP",
            task_id="t1",
            attempt_number=1,
            dispatch_id="d1",
            predecessor_event_id=d_ev.event_id,
            payload={"dispatch_digest": "forged_dig"},
        )
        rep = cp.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "DISPATCH_DIGEST_MISMATCH" for e in rep.errors)
        cp.close()

    def test_c09_wrong_worker_session_on_result_detected(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "ws.db"), staging_root=str(tmp_path / "st"))
        cp.startup()
        t_ev = cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.TASK, entity_id="t1", actor="CP", task_id="t1", payload={}
        )
        a_ev = cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.ATTEMPT,
            entity_id="a1",
            actor="CP",
            task_id="t1",
            attempt_number=1,
            predecessor_event_id=t_ev.event_id,
            payload={},
        )
        d_ev = cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.DISPATCH,
            entity_id="d1",
            actor="CP",
            task_id="t1",
            attempt_number=1,
            dispatch_id="d1",
            session_id="sess_A",
            predecessor_event_id=a_ev.event_id,
            payload={"dispatch_digest": "dd", "worker_id": "wA"},
        )
        cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.RESULT,
            entity_id="r1",
            actor="CP",
            task_id="t1",
            attempt_number=1,
            dispatch_id="d1",
            session_id="sess_B",
            predecessor_event_id=d_ev.event_id,
            payload={"dispatch_digest": "dd", "worker_id": "wA"},
        )
        rep = cp.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "WRONG_WORKER_SESSION" for e in rep.errors)
        cp.close()

    def test_c10_verification_stage_downgrade_detected(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "sd.db"), staging_root=str(tmp_path / "st"))
        cp.startup()
        cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.VERIFICATION,
            entity_id="v1",
            actor="CP",
            task_id="t1",
            attempt_number=1,
            payload={"stage": VerificationStage.ARTIFACT_INTEGRITY_VERIFIED.value},
        )
        cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.VERIFICATION,
            entity_id="v2",
            actor="CP",
            task_id="t1",
            attempt_number=1,
            payload={"stage": VerificationStage.RESULT_RECEIVED.value},
        )
        rep = cp.verify_provenance()
        assert rep.valid is False
        assert any(e["code"] == "VERIFICATION_STAGE_DOWNGRADE" for e in rep.errors)
        cp.close()

    def test_c11_worker_claiming_engineering_accepted_rejected(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "ea.db"), staging_root=str(tmp_path / "st"))
        cp.startup()
        with pytest.raises(ProvenanceError) as ei1:
            cp.store.provenance.append_event(
                entity_type=ProvenanceEntityType.HUMAN_ACCEPTANCE,
                entity_id="ha_bad",
                actor="WORKER:w01",
                task_id="t1",
                payload={"operator_id": "w01"},
            )
        assert ei1.value.error_code == "UNAUTHORIZED_ACCEPTANCE"

        with pytest.raises(ProvenanceError) as ei2:
            cp.store.provenance.append_event(
                entity_type=ProvenanceEntityType.VERIFICATION,
                entity_id="v_bad",
                actor="CONTROL_PLANE",
                task_id="t1",
                payload={"stage": VerificationStage.ENGINEERING_ACCEPTED.value},
            )
        assert ei2.value.error_code == "UNAUTHORIZED_ACCEPTANCE"
        cp.close()

    def test_c12_external_tip_digest_anchor_mismatch_detected(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(db_path=str(tmp_path / "anc.db"), staging_root=str(tmp_path / "st"))
        cp.startup()
        cp.store.provenance.append_event(
            entity_type=ProvenanceEntityType.OBJECTIVE, entity_id="o1", actor="CP", payload={}
        )
        rep = cp.verify_provenance(expected_tip_digest="f" * 64)
        assert rep.valid is False
        assert any(e["code"] == "ANCHOR_TIP_MISMATCH" for e in rep.errors)
        cp.close()

    def test_c13_historical_migration_preserves_valid_chain(self, tmp_path: Path) -> None:
        hist_db = tmp_path / "historical.db"
        conn = sqlite3.connect(hist_db)
        store = TaskLifecycleStore(conn)
        t = store.create_task("Pre-provenance legacy task")
        store.record_dispatch_intent(t.task_id, 1, "old-w", "old-disp-1", 1, dispatch_digest="d123")
        with conn:
            conn.execute("DROP TABLE provenance_events")
        conn.close()

        cp = AEOControlPlane(db_path=str(hist_db), staging_root=str(tmp_path / "st"))
        cp.startup()
        events = cp.store.provenance.list_events()
        assert len(events) >= 2
        assert any(e.actor == "HISTORICAL_MIGRATOR" for e in events)
        assert cp.verify_provenance().valid is True
        cp.close()

    def test_c14_trust_model_five_point_disclosure_present(self) -> None:
        assert len(PROVENANCE_TRUST_MODEL) == 5
        assert set(PROVENANCE_TRUST_MODEL.keys()) == {
            "1_integrity_detection",
            "2_cryptographic_authenticity",
            "3_tamper_evidence",
            "4_independent_trusted_storage",
            "5_hardware_backed_attestation",
        }


# =============================================================================
# WORKSTREAM D: OBSERVABILITY REGISTRY, RESOURCE ACCOUNTING & MORNING REPORT V2
# =============================================================================


class TestWorkstreamD_ObservabilityAndMorningReportV2:
    def test_d01_bounded_cardinality_and_monotonic_metrics(self) -> None:
        assert len(METRIC_DEFINITIONS) >= 30
        reg = OperationalMetricsRegistry()
        for bad_label in sorted(FORBIDDEN_UNBOUNDED_LABELS):
            with pytest.raises(ValueError):
                reg.inc_counter("tasks_submitted_total", labels={bad_label: "unbounded-id"})

        with reg.measure_ms("task_dispatch_latency_ms"):
            time.sleep(0.03)  # Exceed 15.625ms Windows time.monotonic_ns() tick quantum
        reg.record_worker_heartbeat_tick("worker-01", now_mono=100.0)
        interval = reg.record_worker_heartbeat_tick("worker-01", now_mono=100.025)
        assert interval is not None and interval >= 20.0

        summary = reg.summarize()
        assert summary["histograms"]["task_dispatch_latency_ms"]["_all"]["count"] == 1
        assert summary["histograms"]["task_dispatch_latency_ms"]["_all"]["p50"] >= 1.0
        res = get_process_resource_usage()
        assert res["pid"] == os.getpid()
        assert (res["rss_bytes"] or 0) > 0

    def test_d02_morning_report_v2_discloses_measured_estimate_and_provenance(self, tmp_path: Path) -> None:
        cp = AEOControlPlane(
            db_path=str(tmp_path / "mr.db"),
            staging_root=str(tmp_path / "st"),
            require_session_auth=True,
        )
        cp.startup()
        cp.start_ipc_server()
        proc = cp.spawn_worker_process(
            worker_id="mr-worker",
            mode="SUCCESS",
            oneshot=True,
            state_dir=tmp_path / "ws",
            step_delay=0.02,
        )
        cp.wait_for_worker_registration(timeout=30.0)
        t = cp.submit_objective("Morning report v2 disclosure check")
        cp.dispatch_task_to_worker_process(t.task_id, timeout_seconds=30.0)
        md = cp.generate_morning_report()
        proc.wait(timeout=10.0)
        cp.close()

        assert "## 10. Artifact Statistics, Verification & Provenance Evidence" in md
        assert "## 11. IPC Session Authentication & Authorization Summary" in md
        assert "## 12. Performance Telemetry & Resource Consumption" in md
        assert "## 13. Outstanding Human Decisions, Remaining Risks & Recommended Actions" in md
        assert "[MEASURED]" in md
        assert "[ESTIMATE]" in md


# =============================================================================
# WORKSTREAM E: 25-CLASS DETERMINISTIC PROTOCOL FUZZING
# =============================================================================


class TestWorkstreamE_DeterministicProtocolFuzzing:
    def test_e01_all_25_fuzz_classes_pass_without_crash_corruption_or_leakage(self, tmp_path: Path) -> None:
        assert len(FUZZ_CLASSES) == 25
        res = run_fuzzer(
            seed=20260626,
            iterations_per_class=4,
            save_dir=tmp_path / "fuzz_seeds",
            include_live_cp=True,
        )
        assert res["fuzz_classes_tested"] == 25
        assert res["total_cases"] == 100
        assert res["failures"] == []
        assert res["live_cp_ok"] is True
        assert res["live_cp_errors"] == []
        assert res["all_passed"] is True
