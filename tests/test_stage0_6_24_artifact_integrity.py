"""Comprehensive Integration & Adversarial Test Battery for AEO Stage 0.6.24.

Validates:
1. Workstream A: Protocol wire contract, 24-byte header, Castagnoli CRC-32C, sequence arithmetic, and ACK framing.
2. Workstream B: Hardened artifact staging, Windows path sanitization, ADS rejection, DOS reserved device names,
   8.3 aliases, trailing dots/spaces, case collisions, reparse-point / junction detection, and safe non-following cleanup.
3. Workstream C: 10-tuple artifact transfer identity, chunk sequencing, duplicate/conflicting chunk handling,
   missing chunk detection, length bounds, atomic file replacement, and SHA-256 verification.
4. Workstream D: Durable dispatch intent (outbox pattern), multi-boundary crash recovery, nonterminal attempt reconciliation,
   idempotency, and OUTCOME_UNKNOWN tracking.
5. Workstream E: 5-stage verification and completion semantics, and morning reporting disclosures.
6. Workstream F: Isolated Git quarantine import, pure plumbing (hash-object, mktree -z, commit-tree, fsck),
   and canonical repository protection.
7. Workstream G: Heartbeat tracking and task cancellation protocol.
"""

from __future__ import annotations

import _winapi
import hashlib
import json
import os
import sqlite3
import struct
import subprocess
import time
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional

import pytest

from src.bridge.messages import (
    AppMessageType,
    ApplicationProtocolError,
    ArtifactChunkPayload,
    CancellationRequestPayload,
    CancellationResponsePayload,
    HeartbeatPayload,
    create_app_frame,
    parse_app_frame,
)
from src.bridge.protocol import (
    FRAME_MAGIC,
    HEADER_SIZE,
    MAX_PAYLOAD_SIZE,
    PROTOCOL_VERSION,
    AckPayload,
    BridgeFrame,
    BridgeProtocolError,
    Crc32cMismatchError,
    FrameFlags,
    FrameType,
    InvalidMagicError,
    MalformedFrameError,
    PayloadLengthExceededError,
    SequenceAction,
    StreamSequenceTracker,
    UnsupportedVersionError,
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
from src.orchestration.secure_staging import (
    AlternateDataStreamError,
    CaseCollisionError,
    InvalidPathComponentError,
    PathTraversalError,
    ReparsePointDetectedError,
    ReservedDeviceNameError,
    SecureStagingManager,
    StagingEscapeError,
    is_reparse_point,
    sanitize_artifact_path,
)
from src.reporting.morning_report import MorningReportGenerator
from src.tasks.lifecycle import (
    AttemptStatus,
    ControlPlaneTask,
    ControlPlaneTaskStatus,
    InvalidLifecycleTransitionError,
    TaskAttempt,
    TaskLifecycleStore,
)
from src.verification.result_collector import (
    EvidenceLevel,
    ResultCollector,
    ResultValidationStatus,
    StructuredTaskResult,
)
from src.worktree.git_plumbing import (
    InvalidTreeStructureError,
    MalformedObjectError,
    QuarantineFsckError,
    QuarantineGitImporter,
    QuarantineImportResult,
)


# ==============================================================================
# 1. Workstream A: Protocol Wire Contract & Framing Tests
# ==============================================================================

def test_protocol_wire_header_and_crc32c():
    """Validates 24-byte big-endian header structure, CRC-32C Castagnoli, and ACK payload."""
    payload = b"AEO Stage 0.6.24 Wire Payload"
    frame = BridgeFrame(
        frame_type=FrameType.DATA,
        stream_id=42,
        sequence_number=100,
        flags=FrameFlags.NONE,
        payload=payload,
    )
    raw = encode_frame(frame)
    assert len(raw) == HEADER_SIZE + len(payload)

    # Inspect raw header layout
    magic, ver, ftype, flags, res, stream_id, seq, plen, wire_crc = struct.unpack(
        ">IBBBBI I I I", raw[:HEADER_SIZE]
    )
    assert magic == FRAME_MAGIC
    assert ver == PROTOCOL_VERSION
    assert ftype == FrameType.DATA
    assert flags == FrameFlags.NONE
    assert res == 0
    assert stream_id == 42
    assert seq == 100
    assert plen == len(payload)

    # Verify decoded frame
    decoded = decode_frame(raw)
    assert decoded.frame_type == FrameType.DATA
    assert decoded.stream_id == 42
    assert decoded.sequence_number == 100
    assert decoded.payload == payload
    assert decoded.crc32c == wire_crc


def test_protocol_rejects_invalid_magic_version_and_corrupt_crc():
    """Verifies fail-closed rejection of invalid magic, version, or bit flips."""
    frame = BridgeFrame(
        frame_type=FrameType.DATA,
        stream_id=1,
        sequence_number=0,
        payload=b"test",
    )
    raw = bytearray(encode_frame(frame))

    # Test invalid magic
    bad_magic = bytearray(raw)
    bad_magic[:4] = b"NOPE"
    with pytest.raises(InvalidMagicError):
        decode_frame(bytes(bad_magic))

    # Test unsupported version
    bad_ver = bytearray(raw)
    bad_ver[4] = 0x99
    with pytest.raises(UnsupportedVersionError):
        decode_frame(bytes(bad_ver))

    # Test CRC bit flip
    corrupt = bytearray(raw)
    corrupt[HEADER_SIZE] ^= 0x01
    with pytest.raises(Crc32cMismatchError):
        decode_frame(bytes(corrupt))


def test_protocol_oversized_payload_rejection():
    """Validates that oversized payloads are rejected before excessive allocation."""
    huge_len = MAX_PAYLOAD_SIZE + 1024
    # Forged header claiming payload larger than MAX_PAYLOAD_SIZE
    forged_header = struct.pack(
        ">IBBBBI I I I",
        FRAME_MAGIC,
        PROTOCOL_VERSION,
        FrameType.DATA,
        0,
        0,
        1,
        0,
        huge_len,
        0,
    )
    with pytest.raises(PayloadLengthExceededError):
        decode_frame(forged_header)


def test_protocol_ack_payload_codec():
    """Validates ACK frame type 0x02 and 8-byte payload (>IHH)."""
    ack = AckPayload(cumulative_ack_seq=1024, advertised_window=16, reserved=0)
    raw_ack = ack.encode()
    assert len(raw_ack) == 8

    decoded = AckPayload.decode(raw_ack)
    assert decoded.cumulative_ack_seq == 1024
    assert decoded.advertised_window == 16
    assert decoded.reserved == 0

    # Truncated ACK payload
    with pytest.raises(MalformedFrameError):
        AckPayload.decode(b"\x00\x00\x00\x01")


# ==============================================================================
# 2. Workstream B: Hardened Artifact Staging & Adversarial Path Sanitization
# ==============================================================================

def test_staging_path_sanitization_adversarial_matrix():
    """Validates rejection of directory traversal, absolute paths, UNC, and device namespaces."""
    # Traversal attacks
    for bad in ["../foo", "..\\foo", "foo/../../bar", "a/b/../../../etc/passwd"]:
        with pytest.raises(PathTraversalError):
            sanitize_artifact_path(bad)

    # Absolute and drive letter paths
    for bad in ["/etc/passwd", "\\Windows\\System32", "C:\\evil.py", "D:/data.txt"]:
        with pytest.raises(PathTraversalError):
            sanitize_artifact_path(bad)

    # UNC paths
    for bad in ["\\\\server\\share\\evil.txt", "//remote/data"]:
        with pytest.raises(PathTraversalError):
            sanitize_artifact_path(bad)

    # Device namespaces
    for bad in ["\\\\.\\PhysicalDrive0", "\\\\?\\C:\\test", "\\??\\C:\\evil"]:
        with pytest.raises(PathTraversalError):
            sanitize_artifact_path(bad)


def test_staging_path_sanitization_windows_specific_attacks():
    """Validates rejection of NTFS Alternate Data Streams, reserved DOS device names, and 8.3 aliases."""
    # Alternate Data Streams (:)
    for bad in ["file.txt:hidden", "patch.py:stream:$DATA", "sub/dir:stream/file.txt"]:
        with pytest.raises(AlternateDataStreamError):
            sanitize_artifact_path(bad)

    # DOS device names (case-insensitive and with arbitrary extensions)
    for bad in ["CON", "con.txt", "aux.py", "NUL", "COM1.dat", "LPT2.log", "sub/aux/file.txt", "PRN.tar.gz"]:
        with pytest.raises(ReservedDeviceNameError):
            sanitize_artifact_path(bad)

    # 8.3 short filename aliases (~[0-9])
    for bad in ["PROGRA~1/file.txt", "TEST~2.PY", "dir/sub~1/patch.py"]:
        with pytest.raises(InvalidPathComponentError):
            sanitize_artifact_path(bad)

    # Trailing dots and spaces
    for bad in ["file.txt.", "file.txt ", "dir. /foo", "dir /foo", "sub/file "]:
        with pytest.raises(InvalidPathComponentError):
            sanitize_artifact_path(bad)


def test_staging_case_collision_detection(tmp_path):
    """Validates that case collisions within the same attempt are rejected on Windows."""
    manager = SecureStagingManager(tmp_path)
    task_id = "task_case_test"
    attempt_id = 1

    # First path: src/patch.py
    manager.prepare_artifact_paths(task_id, attempt_id, "src/patch.py")

    # Second path: SRC/PATCH.PY (exact case collision on NTFS)
    with pytest.raises(CaseCollisionError):
        manager.prepare_artifact_paths(task_id, attempt_id, "SRC/PATCH.PY")

    # Third path: src/Patch.py (partial case collision)
    with pytest.raises(CaseCollisionError):
        manager.prepare_artifact_paths(task_id, attempt_id, "src/Patch.py")


def test_staging_reparse_point_detection_and_safe_cleanup(tmp_path):
    """Validates detection of directory junctions and verifies safe non-following cleanup."""
    staging_dir = tmp_path / "staging"
    manager = SecureStagingManager(staging_dir)

    target_outside = tmp_path / "outside_directory"
    target_outside.mkdir()
    secret_file = target_outside / "secret.txt"
    secret_file.write_text("SENSITIVE HOST DATA")

    # Create a directory junction inside staging root pointing outside
    junction_path = staging_dir / "evil_junction"
    try:
        _winapi.CreateJunction(str(target_outside), str(junction_path))
        has_junction = True
    except Exception:
        has_junction = False

    if has_junction:
        # Reparse point detection
        assert is_reparse_point(junction_path) is True

        # Attempting to use a junction in staging path hierarchy raises ReparsePointDetectedError
        with pytest.raises(ReparsePointDetectedError):
            manager.get_attempt_dir("evil_junction", 1)

        # Safe non-following cleanup: deleting staging directory MUST NOT delete target_outside/secret.txt!
        SecureStagingManager.safe_non_following_cleanup(staging_dir)

        # Verify junction was removed, but target outside was NEVER traversed or deleted
        assert not junction_path.exists()
        assert target_outside.exists()
        assert secret_file.exists()
        assert secret_file.read_text() == "SENSITIVE HOST DATA"


# ==============================================================================
# 3. Workstream C: Artifact Transfer Integrity & 10-Tuple Binding
# ==============================================================================

def test_artifact_chunk_payload_10_tuple_roundtrip():
    """Validates 10-tuple transfer identity serialization, deserialization, and backward compatibility."""
    chunk = ArtifactChunkPayload(
        task_id="task_123",
        attempt_id=2,
        dispatch_id="disp_abc456",
        artifact_id="art_src_patch",
        relative_path="src/patch.py",
        chunk_index=0,
        total_chunks=3,
        chunk_length=1024,
        artifact_length=3000,
        artifact_sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        chunk_data_b64="AA==",
    )
    d = chunk.to_dict()
    assert d["task_id"] == "task_123"
    assert d["dispatch_id"] == "disp_abc456"
    assert d["relative_path"] == "src/patch.py"
    # Verify legacy keys exist for 0.6.23 compatibility
    assert d["artifact_path"] == "src/patch.py"
    assert d["final_sha256"] == chunk.artifact_sha256

    reconstructed = ArtifactChunkPayload.from_dict(d)
    assert reconstructed == chunk


def test_artifact_staging_atomic_commit_and_hash_verification(tmp_path):
    """Validates atomic staging commit, temporary partial write, and SHA-256 verification."""
    manager = SecureStagingManager(tmp_path)
    task_id = "task_atomic_01"
    attempt_id = 1
    rel_path = "src/solution.py"

    target_path, partial_path = manager.prepare_artifact_paths(task_id, attempt_id, rel_path)
    assert not target_path.exists()
    assert not partial_path.exists()

    content = b"print('AEO Atomic Staging Proof')\n"
    content_sha = hashlib.sha256(content).hexdigest()

    # Write to partial file
    partial_path.write_bytes(content)
    assert partial_path.exists()

    # Commit with matching SHA-256
    manager.commit_artifact(
        partial_path=partial_path,
        target_path=target_path,
        expected_sha256=content_sha,
        expected_size=len(content),
    )

    # Partial file is moved to target atomically
    assert not partial_path.exists()
    assert target_path.exists()
    assert target_path.read_bytes() == content


# ==============================================================================
# 4. Workstream D: Durable Dispatch, Outbox Intent & Multi-Boundary Recovery
# ==============================================================================

def test_durable_dispatch_intent_and_transmission_states():
    """Validates outbox persistence: INTENT_PERSISTED -> TRANSMITTED -> ACKNOWLEDGED -> COMPLETED."""
    conn = sqlite3.connect(":memory:")
    store = TaskLifecycleStore(conn)

    task = store.create_task("Test Outbox Objective")
    task_id = task.task_id
    dispatch_id = "disp_test_outbox_01"

    # 1. Record dispatch intent (before wire transmission)
    att = store.record_dispatch_intent(
        task_id=task_id,
        attempt_number=1,
        worker_id="worker-alpha",
        dispatch_id=dispatch_id,
        stream_id=10,
    )
    assert att.status == AttemptStatus.INTENT_PERSISTED

    # 2. Record wire transmission
    store.record_dispatch_transmitted(dispatch_id)
    att_tx = store.get_active_attempt(task_id)
    assert att_tx is not None
    assert att_tx.status == AttemptStatus.TRANSMITTED

    # 3. Worker acknowledges
    store.record_attempt_acknowledged(dispatch_id)
    att_ack = store.get_active_attempt(task_id)
    assert att_ack is not None
    assert att_ack.status == AttemptStatus.ACKNOWLEDGED


def test_crash_recovery_before_transmission_aborts_intent_safely():
    """Simulates CP crash after intent persistence but before transmission: intent aborted, task re-queued."""
    conn = sqlite3.connect(":memory:")
    store = TaskLifecycleStore(conn)

    task = store.create_task("Objective crashing before wire transmit", max_attempts=3)
    task_id = task.task_id
    store.transition_task(task_id, ControlPlaneTaskStatus.QUEUED)
    store.transition_task(task_id, ControlPlaneTaskStatus.DISPATCHED)

    # Intent recorded, but transmission never happened
    store.record_dispatch_intent(
        task_id=task_id,
        attempt_number=1,
        worker_id="worker-crash",
        dispatch_id="disp_crash_01",
        stream_id=1,
    )

    # Recovery occurs on restart
    records = store.recover_interrupted_tasks(reconcile_to_unknown=True)
    assert len(records) == 1
    assert records[0].new_status == ControlPlaneTaskStatus.QUEUED
    assert records[0].attempt_id is not None

    # Attempt was marked FAILED because worker never received it
    attempts = store.get_attempts_for_task(task_id)
    assert len(attempts) == 1
    assert attempts[0].status == AttemptStatus.FAILED
    assert "aborted before wire transmission" in attempts[0].error_message

    # Task was safely re-queued without false OUTCOME_UNKNOWN
    recovered_task = store.get_task(task_id)
    assert recovered_task is not None
    assert recovered_task.status == ControlPlaneTaskStatus.QUEUED


def test_crash_recovery_after_transmission_marks_outcome_unknown():
    """Simulates CP crash after wire transmission: reconciles attempt and task to OUTCOME_UNKNOWN."""
    conn = sqlite3.connect(":memory:")
    store = TaskLifecycleStore(conn)

    task = store.create_task("Objective crashing after transmission", max_attempts=3)
    task_id = task.task_id
    store.transition_task(task_id, ControlPlaneTaskStatus.QUEUED)
    store.transition_task(task_id, ControlPlaneTaskStatus.DISPATCHED)

    # Intent recorded and transmitted
    store.record_dispatch_intent(
        task_id=task_id,
        attempt_number=1,
        worker_id="worker-crash",
        dispatch_id="disp_crash_02",
        stream_id=2,
    )
    store.record_dispatch_transmitted("disp_crash_02")

    # Recovery with reconcile_to_unknown=True
    records = store.recover_interrupted_tasks(reconcile_to_unknown=True)
    assert len(records) == 1

    # Task and attempt are both marked OUTCOME_UNKNOWN
    attempts = store.get_attempts_for_task(task_id)
    assert len(attempts) == 1
    assert attempts[0].status == AttemptStatus.OUTCOME_UNKNOWN

    recovered_task = store.get_task(task_id)
    assert recovered_task is not None
    assert recovered_task.status == ControlPlaneTaskStatus.OUTCOME_UNKNOWN


# ==============================================================================
# 5. Workstream E: 5-Stage Verification Semantics & Morning Reporting
# ==============================================================================

def test_morning_report_evidence_taxonomy_disclosure():
    """Validates that morning engineering report strictly discloses the superseded-to-6-stage evidence hierarchy.

    Stage 0.6.25 Update Rationale: Stage 0.6.24 previously emitted a 5-stage label
    ('5-Stage Evidence Hierarchy' / 'ARTIFACTS_VERIFIED'). Stage 0.6.25 Workstream G
    superseded that with the explicit 6-Stage Verification & Evidence Hierarchy
    ('ARTIFACT_INTEGRITY_VERIFIED' + 'GIT_OBJECTS_STRUCTURALLY_VALIDATED') so artifact
    integrity and quarantine Git plumbing are never conflated with execution verification.
    """
    conn = sqlite3.connect(":memory:")
    store = TaskLifecycleStore(conn)
    generator = MorningReportGenerator(store)

    report = generator.generate_markdown_report()
    assert "Stage 0.6.25" in report
    assert "6-Stage Verification & Evidence Hierarchy" in report
    assert "RESULT_RECEIVED" in report
    assert "STRUCTURALLY_VALIDATED" in report
    assert "ARTIFACT_INTEGRITY_VERIFIED" in report
    assert "GIT_OBJECTS_STRUCTURALLY_VALIDATED" in report
    assert "ARTIFACTS_VERIFIED" not in report
    assert "EXECUTION_VERIFIED" in report
    assert "ENGINEERING_ACCEPTED" in report
    assert "PROMOTION_NOT_AVAILABLE" in report


# ==============================================================================
# 6. Workstream F: Git Quarantine Import Preparation
# ==============================================================================

def test_quarantine_git_import_pure_plumbing(tmp_path):
    """Validates isolated Git object ingestion via hash-object, mktree -z, commit-tree, and fsck."""
    importer = QuarantineGitImporter(tmp_path / "quarantine")
    task_id = "task_plumbing_test"
    attempt_id = 1

    files = {
        "src/calculator.py": b"def add(a, b):\n    return a + b\n",
        "tests/test_calculator.py": b"from src.calculator import add\ndef test_add(): assert add(2, 2) == 4\n",
        "README.md": b"# Pure Plumbing Quarantine Import\n",
    }

    canonical_before = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    result = importer.ingest_staged_artifacts(
        task_id=task_id,
        attempt_id=attempt_id,
        staged_files=files,
        commit_message="Add calculator module in isolated quarantine",
    )

    assert result.is_valid is True
    assert len(result.tree_sha) == 40
    assert len(result.commit_sha) == 40
    assert len(result.blob_manifest) == 3
    assert "src/calculator.py" in result.blob_manifest
    assert "tests/test_calculator.py" in result.blob_manifest
    assert "README.md" in result.blob_manifest

    # Check git fsck on the quarantine repository
    assert result.fsck_output == f"dangling commit {result.commit_sha}"

    # Verify that the canonical git repository was NOT touched
    canonical_head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    assert canonical_head == canonical_before


# ==============================================================================
# 7. Workstream G: Heartbeat, Watchdog & Cancellation
# ==============================================================================

def test_heartbeat_payload_and_cancellation_codec():
    """Validates serialization and deserialization of keepalive and cancellation payloads."""
    # Heartbeat
    hb = HeartbeatPayload(worker_id="worker-99", timestamp=1234567.89, cpu_percent=12.5)
    d_hb = hb.to_dict()
    assert d_hb["worker_id"] == "worker-99"
    assert HeartbeatPayload.from_dict(d_hb) == hb

    # Cancellation Request
    req = CancellationRequestPayload(
        task_id="task_cancel_01",
        attempt_id=1,
        dispatch_id="disp_cancel_01",
        reason="Operator requested halt",
    )
    d_req = req.to_dict()
    assert d_req["reason"] == "Operator requested halt"
    assert CancellationRequestPayload.from_dict(d_req) == req

    # Cancellation Response
    resp = CancellationResponsePayload(
        worker_id="worker-99",
        task_id="task_cancel_01",
        attempt_id=1,
        dispatch_id="disp_cancel_01",
        cancelled_at=time.time(),
        status="CANCELLED",
    )
    d_resp = resp.to_dict()
    assert d_resp["status"] == "CANCELLED"
    assert CancellationResponsePayload.from_dict(d_resp).status == "CANCELLED"


def test_control_plane_task_cancellation(tmp_path):
    """Validates truthful control plane cancellation when no worker confirms termination.

    Stage 0.6.25 Update Rationale: Stage 0.6.24 previously assumed optimistic cancellation
    immediately upon invoking `cancel_task()` even with no connected worker transport
    (transitioning directly to CANCELLED). Stage 0.6.25 Workstream B eliminated unverified
    cancellation reporting: without live worker IPC confirmation (`TASK_CANCELLED`), a
    dispatched attempt must settle in `CANCEL_OUTCOME_UNKNOWN` while persisting the request
    reason in `cancellation_requests`.
    """
    db_file = str(tmp_path / "cancel.db")
    cp = AEOControlPlane(db_path=db_file, staging_root=str(tmp_path / "staging"))

    task = cp.submit_objective("Objective doomed to be cancelled")
    cp.store.transition_task(task.task_id, ControlPlaneTaskStatus.DISPATCHED)
    cp.store.record_dispatch_intent(
        task_id=task.task_id,
        attempt_number=1,
        worker_id="worker-cancel-test",
        dispatch_id="disp_canc_01",
        stream_id=5,
    )

    # Attempt to cancel task without an active worker connection
    cp.cancel_task(task.task_id, reason="Operator hit abort")

    # Truthful state: cannot claim CANCELLED without worker confirmation
    final_task = cp.store.get_task(task.task_id)
    assert final_task is not None
    assert final_task.status == ControlPlaneTaskStatus.CANCEL_OUTCOME_UNKNOWN

    attempts = cp.store.get_attempts_for_task(task.task_id)
    assert len(attempts) == 1
    assert attempts[0].status == AttemptStatus.CANCEL_OUTCOME_UNKNOWN
    assert "IPC transport unavailable" in (attempts[0].error_message or "")

    cancel_records = cp.store.get_cancellation_requests(task.task_id)
    assert len(cancel_records) == 1
    assert cancel_records[0].reason == "Operator hit abort"
    cp.close()


# ==============================================================================
# 8. Adversarial IPC Chunk & End-to-End Quarantine Pipeline Tests
# ==============================================================================

def test_ipc_duplicate_chunk_idempotent_and_conflicting_rejected(tmp_path):
    """Validates duplicate identical chunk is idempotent while conflicting duplicate raises StagedArtifactCorruptionError."""
    import base64
    from src.runtime.ipc_client import WorkerIpcClient

    db_file = str(tmp_path / "dup_chunk.db")
    cp = AEOControlPlane(db_path=db_file, staging_root=str(tmp_path / "staging"))
    port = cp.start_ipc_server(port=0)

    client = WorkerIpcClient(worker_id="worker-dup-test", port=port)
    client.connect(timeout=5.0)
    client.send_hello()
    cp.wait_for_worker_registration(timeout=5.0)
    hello_ack_type, _ = client.receive_message(timeout=5.0)
    assert hello_ack_type == AppMessageType.HELLO_ACK

    # Part 1: Idempotent duplicate chunk succeeds
    task_ok = cp.submit_objective("Duplicate identical chunk test")

    def fake_worker_idempotent():
        msg_type, sub = client.receive_message(timeout=5.0)
        assert msg_type == AppMessageType.TASK_SUBMIT
        d_id = sub["dispatch_id"]
        att_id = sub["attempt_id"]
        client.send_task_accepted(task_ok.task_id, att_id)
        data = b"chunk0_data" + b"chunk1_data"
        sha = hashlib.sha256(data).hexdigest()
        client.send_artifact_chunk(task_ok.task_id, att_id, "src/ok.txt", 0, 2, b"chunk0_data", len(data), sha, dispatch_id=d_id)
        # Send exact duplicate of chunk 0
        client.send_artifact_chunk(task_ok.task_id, att_id, "src/ok.txt", 0, 2, b"chunk0_data", len(data), sha, dispatch_id=d_id)
        client.send_artifact_chunk(task_ok.task_id, att_id, "src/ok.txt", 1, 2, b"chunk1_data", len(data), sha, dispatch_id=d_id)
        client.send_task_result(task_ok.task_id, att_id, "COMPLETED", {"src/ok.txt": sha}, 0, 0.1, "ok", "")

    import threading
    t1 = threading.Thread(target=fake_worker_idempotent, daemon=True)
    t1.start()
    res = cp.dispatch_task_to_worker_process(task_ok.task_id, timeout_seconds=10.0)
    t1.join(timeout=5.0)
    assert res.is_valid
    assert res.artifacts["src/ok.txt"] == "chunk0_datachunk1_data"

    # Part 2: Conflicting duplicate chunk raises StagedArtifactCorruptionError
    task_bad = cp.submit_objective("Conflicting duplicate chunk test")

    def fake_worker_conflicting():
        msg_type, sub = client.receive_message(timeout=5.0)
        d_id = sub["dispatch_id"]
        att_id = sub["attempt_id"]
        client.send_task_accepted(task_bad.task_id, att_id)
        data = b"chunk0_good"
        sha = hashlib.sha256(data).hexdigest()
        client.send_artifact_chunk(task_bad.task_id, att_id, "src/evil.txt", 0, 1, b"chunk0_good", len(data), sha, dispatch_id=d_id)
        # Conflicting bytes for same chunk index 0!
        client.send_artifact_chunk(task_bad.task_id, att_id, "src/evil.txt", 0, 1, b"chunk0_EVIL", len(data), sha, dispatch_id=d_id)

    t2 = threading.Thread(target=fake_worker_conflicting, daemon=True)
    t2.start()
    try:
        with pytest.raises(StagedArtifactCorruptionError, match="Conflicting duplicate chunk"):
            cp.dispatch_task_to_worker_process(task_bad.task_id, timeout_seconds=10.0)
    finally:
        t2.join(timeout=2.0)
        client.close()
        cp.close_ipc()


def test_ipc_cross_attempt_injection_and_missing_chunk_rejected(tmp_path):
    """Validates cross-dispatch/cross-attempt chunk injection and missing chunk detection raise StagedArtifactCorruptionError."""
    import threading
    from src.runtime.ipc_client import WorkerIpcClient

    db_file = str(tmp_path / "inject_test.db")
    cp = AEOControlPlane(db_path=db_file, staging_root=str(tmp_path / "staging"))
    port = cp.start_ipc_server(port=0)

    client = WorkerIpcClient(worker_id="worker-inject", port=port)
    client.connect(timeout=5.0)
    client.send_hello()
    cp.wait_for_worker_registration(timeout=5.0)
    client.receive_message(timeout=5.0)

    # Case 1: Cross-dispatch injection
    task_inj = cp.submit_objective("Cross dispatch chunk injection")

    def fake_inject():
        _, sub = client.receive_message(timeout=5.0)
        client.send_task_accepted(task_inj.task_id, sub["attempt_id"])
        data = b"payload"
        sha = hashlib.sha256(data).hexdigest()
        client.send_artifact_chunk(
            task_inj.task_id,
            sub["attempt_id"],
            "src/p.py",
            0,
            1,
            data,
            len(data),
            sha,
            dispatch_id="disp_WRONG_DISPATCH",
        )

    t1 = threading.Thread(target=fake_inject, daemon=True)
    t1.start()
    try:
        with pytest.raises(StagedArtifactCorruptionError, match="Cross-dispatch chunk injection"):
            cp.dispatch_task_to_worker_process(task_inj.task_id, timeout_seconds=10.0)
    finally:
        t1.join(timeout=2.0)

    # Case 2: Missing chunk
    task_miss = cp.submit_objective("Missing chunk test")

    def fake_missing():
        _, sub = client.receive_message(timeout=5.0)
        d_id = sub["dispatch_id"]
        att_id = sub["attempt_id"]
        client.send_task_accepted(task_miss.task_id, att_id)
        data = b"part0part1"
        sha = hashlib.sha256(data).hexdigest()
        # Only send chunk 0 of 2
        client.send_artifact_chunk(task_miss.task_id, att_id, "src/m.py", 0, 2, b"part0", len(data), sha, dispatch_id=d_id)
        client.send_task_result(task_miss.task_id, att_id, "COMPLETED", {"src/m.py": sha}, 0, 0.1, "ok", "")

    t2 = threading.Thread(target=fake_missing, daemon=True)
    t2.start()
    try:
        with pytest.raises(StagedArtifactCorruptionError, match="missing chunk 1 of 2"):
            cp.dispatch_task_to_worker_process(task_miss.task_id, timeout_seconds=10.0)
    finally:
        t2.join(timeout=2.0)
        client.close()
        cp.close_ipc()


def test_end_to_end_multiprocess_staging_to_quarantine_git(tmp_path):
    """Tests full pipeline: OS Worker IPC -> Secure Staging -> Quarantine Git Plumbing Import."""
    db_file = str(tmp_path / "e2e_quarantine.db")
    staging_dir = tmp_path / "staging"
    quarantine_dir = tmp_path / "quarantine"

    cp = AEOControlPlane(db_path=db_file, staging_root=str(staging_dir))
    cp.start_ipc_server(port=0)
    proc = cp.spawn_worker_process(worker_id="worker-e2e-git", mode="SUCCESS", oneshot=True)

    try:
        cp.wait_for_worker_registration(timeout=15.0)
        task = cp.submit_objective("End-to-end staging to quarantine commit")
        res = cp.dispatch_task_to_worker_process(task.task_id, timeout_seconds=30.0)
        assert res.is_valid

        # Now import staged files into isolated Git quarantine repo via Control Plane method
        q_res = cp.prepare_git_quarantine(
            task_id=task.task_id,
            attempt_id=1,
            quarantine_root=quarantine_dir,
            commit_message=f"Quarantine candidate for {task.task_id}",
        )
        assert q_res.is_valid
        assert len(q_res.commit_sha) == 40
        assert "src/patch.py" in q_res.blob_manifest
        assert "reports/test_output.json" in q_res.blob_manifest

        # Verify commit exists inside bare quarantine repo and canonical HEAD was undisturbed
        bare_repo = q_res.quarantine_repo_path
        assert bare_repo.exists()
        show_out = subprocess.run(
            ["git", "--git-dir", str(bare_repo), "ls-tree", "-r", q_res.commit_sha],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        assert "src/patch.py" in show_out
        assert "reports/test_output.json" in show_out

        proc.wait(timeout=5.0)
        assert proc.returncode == 0
    finally:
        cp.close_ipc()
        if proc.poll() is None:
            proc.terminate()

