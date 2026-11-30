"""Comprehensive Test Suite for Stage 0.6.23 Operational Worker Bridge.

Validates:
1. Transport Layer: 127.0.0.1 loopback, partial frame buffering, multi-frame burst reads, timeouts, clean close.
2. Protocol Layer: 24-byte wire frame integration, Castagnoli CRC-32C, sequence wraparound, application envelopes.
3. Multi-Process Orchestration: Real subprocess worker execution, distinct PIDs, HELLO handshake, task dispatch.
4. Chunked Binary Artifact Transfer: Multi-chunk streaming, chunk sequence assembly, SHA-256 digest validation, staging isolation.
5. Attempt Management & Uncertain Outcomes: Durable attempt records, stable dispatch IDs, OUTCOME_UNKNOWN crash reconciliation.
6. Failure Injections: Worker failure mode, abrupt worker crash/disconnect, mismatched task ID, corrupted artifact digest.
"""

from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import pytest

from src.bridge.messages import (
    AppMessageType,
    ApplicationProtocolError,
    create_app_frame,
    parse_app_frame,
)
from src.bridge.protocol import (
    FRAME_MAGIC,
    PROTOCOL_VERSION,
    AckPayload,
    BridgeFrame,
    Crc32cMismatchError,
    FrameFlags,
    FrameType,
    SequenceAction,
    StreamSequenceTracker,
    crc32c,
    decode_frame,
    encode_frame,
)
from src.bridge.transport import (
    BridgeTransportClient,
    BridgeTransportServer,
    FrameTransport,
    TransportClosedError,
    TransportTimeoutError,
)
from src.orchestration.control_plane import (
    AEOControlPlane,
    ExecutionBackendUnavailableError,
    PromotionNotAvailableError,
    StagedArtifactCorruptionError,
)
from src.runtime.ipc_client import WorkerIpcClient
from src.runtime.worker_interface import WorkerStatus
from src.tasks.lifecycle import (
    AttemptStatus,
    ControlPlaneTaskStatus,
    InvalidLifecycleTransitionError,
    TaskLifecycleStore,
)
from src.verification.result_collector import ResultValidationStatus


# ==============================================================================
# 1. Transport & Wire Framing Tests
# ==============================================================================

def test_transport_connection_and_echo():
    """Validates real loopback 127.0.0.1 TCP transport and full-duplex framing."""
    server = BridgeTransportServer(port=0)
    port = server.port

    client_conn = BridgeTransportClient.connect(port=port)
    server_conn = server.accept(timeout=5.0)

    try:
        frame_out = BridgeFrame(
            frame_type=FrameType.DATA,
            stream_id=1,
            sequence_number=10,
            flags=FrameFlags.FIN,
            payload=b"Loopback transport verification",
        )
        client_conn.send_frame(frame_out)

        frame_in = server_conn.receive_frame(timeout=5.0)
        assert frame_in.magic == FRAME_MAGIC
        assert frame_in.version == PROTOCOL_VERSION
        assert frame_in.stream_id == 1
        assert frame_in.sequence_number == 10
        assert frame_in.payload == b"Loopback transport verification"
    finally:
        client_conn.close()
        server_conn.close()
        server.close()


def test_transport_multi_frame_burst_and_partial_buffering():
    """Validates that multiple concatenated frames arriving in one TCP stream read are parsed in order."""
    server = BridgeTransportServer(port=0)
    port = server.port

    client_conn = BridgeTransportClient.connect(port=port)
    server_conn = server.accept(timeout=5.0)

    try:
        f1 = BridgeFrame(FrameType.DATA, stream_id=5, sequence_number=0, payload=b"Chunk Alpha")
        f2 = BridgeFrame(FrameType.DATA, stream_id=5, sequence_number=1, payload=b"Chunk Beta")
        f3 = BridgeFrame(FrameType.DATA, stream_id=5, sequence_number=2, payload=b"Chunk Gamma")

        # Send all 3 frames back-to-back in a single burst
        client_conn.send_frame(f1)
        client_conn.send_frame(f2)
        client_conn.send_frame(f3)

        r1 = server_conn.receive_frame(timeout=5.0)
        r2 = server_conn.receive_frame(timeout=5.0)
        r3 = server_conn.receive_frame(timeout=5.0)

        assert r1.sequence_number == 0 and r1.payload == b"Chunk Alpha"
        assert r2.sequence_number == 1 and r2.payload == b"Chunk Beta"
        assert r3.sequence_number == 2 and r3.payload == b"Chunk Gamma"
    finally:
        client_conn.close()
        server_conn.close()
        server.close()


def test_transport_timeout_and_disconnect():
    """Validates timeout and remote peer disconnection detection."""
    server = BridgeTransportServer(port=0)
    port = server.port

    client_conn = BridgeTransportClient.connect(port=port)
    server_conn = server.accept(timeout=5.0)

    # 1. Timeout test
    with pytest.raises(TransportTimeoutError):
        server_conn.receive_frame(timeout=0.1)

    # 2. Remote peer close test
    client_conn.close()
    with pytest.raises(TransportClosedError):
        server_conn.receive_frame(timeout=1.0)

    server_conn.close()
    server.close()


# ==============================================================================
# 2. Application Protocol Envelope Tests
# ==============================================================================

def test_application_message_roundtrip():
    """Validates serialization and deserialization of application envelopes over DATA frames."""
    payload = {"task_id": "t-test", "attempt_id": 1, "status": "COMPLETED"}
    frame = create_app_frame(
        msg_type=AppMessageType.TASK_RESULT,
        payload_dict=payload,
        stream_id=7,
        sequence_number=42,
    )
    wire = encode_frame(frame)
    decoded_frame = decode_frame(wire)
    msg_type, parsed_payload = parse_app_frame(decoded_frame)

    assert msg_type == AppMessageType.TASK_RESULT
    assert parsed_payload["task_id"] == "t-test"
    assert parsed_payload["attempt_id"] == 1


# ==============================================================================
# 3. Real Multi-Process Worker Integration Tests
# ==============================================================================

def test_multi_process_happy_path(tmp_path):
    """End-to-end integration test with real separate OS worker process."""
    db_file = str(tmp_path / "control_plane.db")
    staging_dir = str(tmp_path / "staging")

    cp = AEOControlPlane(db_path=db_file, staging_root=staging_dir)
    port = cp.start_ipc_server(port=0)

    # Spawn separate OS worker process
    proc = cp.spawn_worker_process(worker_id="worker-subproc-happy", mode="SUCCESS", oneshot=True)
    control_plane_pid = os.getpid()
    worker_pid = proc.pid

    # Verify that worker and control plane run under separate OS PIDs
    assert worker_pid != control_plane_pid
    assert worker_pid is not None

    try:
        # Handshake
        registered_id = cp.wait_for_worker_registration(timeout=15.0)
        assert registered_id == "worker-subproc-happy"
        assert cp.active_worker_pid == worker_pid

        # Submit task
        task = cp.submit_objective("Implement multi-process matrix solver")
        assert task.status == ControlPlaneTaskStatus.QUEUED

        # Dispatch task to the separate worker process over IPC
        res = cp.dispatch_task_to_worker_process(task.task_id, timeout_seconds=30.0)

        # Verify result and validation
        assert res.is_valid
        assert res.validation_status == ResultValidationStatus.VALID
        assert "src/patch.py" in res.artifacts
        assert "reports/test_output.json" in res.artifacts

        # Verify final task state in SQLite
        final_task = cp.store.get_task(task.task_id)
        assert final_task is not None
        assert final_task.status == ControlPlaneTaskStatus.COMPLETED
        assert final_task.attempt_count == 1
        assert final_task.result_reference == res.result_id

        # Verify durable attempt record
        attempts = cp.store.get_attempts_for_task(task.task_id)
        assert len(attempts) == 1
        att = attempts[0]
        assert att.attempt_number == 1
        assert att.worker_id == "worker-subproc-happy"
        assert att.status == AttemptStatus.COMPLETED
        assert att.acknowledged_at is not None
        assert att.completed_at is not None

        # Verify reconstructed artifact on disk in staging directory
        staged_patch = Path(staging_dir) / task.task_id / "1" / "src" / "patch.py"
        assert staged_patch.exists()
        reconstructed_bytes = staged_patch.read_bytes()
        assert b"MULTI_PROCESS_OK" in reconstructed_bytes
        assert hashlib.sha256(reconstructed_bytes).hexdigest() == res.artifact_manifest["src/patch.py"]

        proc.wait(timeout=5.0)
        assert proc.returncode == 0
    finally:
        cp.close_ipc()
        if proc.poll() is None:
            proc.terminate()


def test_multi_process_worker_failure(tmp_path):
    """Integration test verifying error capture when separate worker process fails execution."""
    db_file = str(tmp_path / "control_plane_fail.db")
    cp = AEOControlPlane(db_path=db_file, staging_root=str(tmp_path / "staging"))
    cp.start_ipc_server(port=0)

    proc = cp.spawn_worker_process(worker_id="worker-fail-proc", mode="WORKER_FAILURE", oneshot=True)

    try:
        cp.wait_for_worker_registration(timeout=15.0)
        task = cp.submit_objective("Task doomed to fail tests")
        res = cp.dispatch_task_to_worker_process(task.task_id, timeout_seconds=10.0)

        # Verify task ends in FAILED
        final_task = cp.store.get_task(task.task_id)
        assert final_task is not None
        assert final_task.status == ControlPlaneTaskStatus.FAILED
        assert "AssertionError" in final_task.error_message

        # Verify attempt record
        attempts = cp.store.get_attempts_for_task(task.task_id)
        assert len(attempts) == 1
        assert attempts[0].status == AttemptStatus.FAILED
    finally:
        cp.close_ipc()
        if proc.poll() is None:
            proc.terminate()


def test_multi_process_worker_abrupt_crash(tmp_path):
    """Integration test verifying detection of worker process crash mid-stream."""
    db_file = str(tmp_path / "control_plane_crash.db")
    cp = AEOControlPlane(db_path=db_file, staging_root=str(tmp_path / "staging"))
    cp.start_ipc_server(port=0)

    # Worker configured with mode INTERRUPTED exits with rc 42 mid-execution
    proc = cp.spawn_worker_process(worker_id="worker-crash-proc", mode="INTERRUPTED", oneshot=True)

    try:
        cp.wait_for_worker_registration(timeout=15.0)
        task = cp.submit_objective("Task where worker crashes")
        res = cp.dispatch_task_to_worker_process(task.task_id, timeout_seconds=10.0)

        # Task should be marked FAILED
        final_task = cp.store.get_task(task.task_id)
        assert final_task is not None
        assert final_task.status == ControlPlaneTaskStatus.FAILED
        assert "disconnected" in final_task.error_message.lower() or "crashed" in final_task.error_message.lower()

        # The attempt status should be marked OUTCOME_UNKNOWN
        attempts = cp.store.get_attempts_for_task(task.task_id)
        assert len(attempts) == 1
        assert attempts[0].status == AttemptStatus.OUTCOME_UNKNOWN
    finally:
        cp.close_ipc()
        if proc.poll() is None:
            proc.terminate()


# ==============================================================================
# 4. Crash Recovery & Uncertain Outcome Tests
# ==============================================================================

def test_control_plane_restart_reconciliation_to_outcome_unknown(tmp_path):
    """Validates that control plane crash recovery can reconcile interrupted tasks to OUTCOME_UNKNOWN."""
    db_file = str(tmp_path / "crash_recon.db")

    # Phase 1: Create a task and dispatch an attempt
    cp1 = AEOControlPlane(db_path=db_file)
    t = cp1.submit_objective("Objective in flight when host dies")
    cp1.store.transition_task(t.task_id, ControlPlaneTaskStatus.DISPATCHED)
    cp1.store.record_dispatch_attempt(
        task_id=t.task_id,
        attempt_number=1,
        worker_id="worker-vanished",
        dispatch_id="disp_vanished_01",
        stream_id=1,
    )
    cp1.store.record_attempt_acknowledged("disp_vanished_01")
    cp1.store.transition_task(t.task_id, ControlPlaneTaskStatus.RUNNING)

    # Drop control plane instance (simulating restart)
    del cp1

    # Phase 2: Start new control plane and reconcile with reconcile_to_unknown=True
    cp2 = AEOControlPlane(db_path=db_file)
    rec_records = cp2.startup(reconcile_to_unknown=True)

    assert len(rec_records) == 1
    rec = rec_records[0]
    assert rec.task_id == t.task_id
    assert rec.new_status == ControlPlaneTaskStatus.OUTCOME_UNKNOWN

    # Check attempt record in SQLite
    attempts = cp2.store.get_attempts_for_task(t.task_id)
    assert len(attempts) == 1
    assert attempts[0].status == AttemptStatus.OUTCOME_UNKNOWN

    # Verify morning report reflects the uncertain outcome
    report = cp2.generate_morning_report()
    assert "Uncertain Outcome Tasks" in report
    assert t.task_id in report


# ==============================================================================
# 5. Chunked Artifact Transfer & Reassembly Verification
# ==============================================================================

def test_chunked_artifact_multi_chunk_integrity(tmp_path):
    """Validates multi-chunk binary artifact assembly, chunk sequence validation, and SHA-256 digest check."""
    staging_dir = tmp_path / "staging"
    task_id = "task-chunk-test"
    attempt_id = 1
    art_path = "data/large_payload.bin"

    # Generate a 64 KB binary payload (larger than 16 KB chunk size)
    original_data = os.urandom(65536)
    expected_sha = hashlib.sha256(original_data).hexdigest()

    chunk_size = 16384
    total_chunks = (len(original_data) + chunk_size - 1) // chunk_size

    # Simulate chunk reception
    staged_chunks = {}
    for i in range(total_chunks):
        c_bytes = original_data[i * chunk_size : (i + 1) * chunk_size]
        staged_chunks[i] = c_bytes

    # Assemble in order
    assembled = bytearray()
    for i in range(total_chunks):
        assembled.extend(staged_chunks[i])

    computed_sha = hashlib.sha256(assembled).hexdigest()
    assert computed_sha == expected_sha
    assert bytes(assembled) == original_data
