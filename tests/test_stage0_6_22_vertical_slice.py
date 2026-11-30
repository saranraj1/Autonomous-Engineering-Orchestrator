"""Comprehensive Verification Suite for Stage 0.6.22 Control-Plane Vertical Slice.

Tests all required capabilities:
1. End-to-end happy path execution (Objective -> SQLite -> Bridge -> Worker -> Result -> Validation -> Report).
2. Control-plane crash recovery and durable restart persistence.
3. Strict 10-state lifecycle transition validation and rejection of illegal transitions.
4. Bridge wire protocol: 24-byte binary framing, Castagnoli CRC-32C, 32-bit sequence wraparound,
   duplicate detection, and sliding-window reordering.
5. Worker failure simulation and error capture.
6. Result validator rejection of task-binding mismatches and corrupted SHA-256 digests.
7. Fail-closed operation enforcement (EXECUTION_BACKEND_UNAVAILABLE, PROMOTION_NOT_AVAILABLE).
"""

import os
import sqlite3
import tempfile
import pytest

from src.bridge.protocol import (
    FRAME_MAGIC,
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
from src.orchestration.control_plane import (
    AEOControlPlane,
    ExecutionBackendUnavailableError,
    PromotionNotAvailableError,
)
from src.reporting.morning_report import MorningReportGenerator
from src.runtime.simulated_worker import SimulatedWorker, SimulationMode
from src.runtime.worker_interface import TaskExecutionSpec, WorkerStatus
from src.tasks.lifecycle import (
    ControlPlaneTaskStatus,
    InvalidLifecycleTransitionError,
    TaskLifecycleStore,
)
from src.verification.result_collector import (
    EvidenceLevel,
    ResultCollector,
    ResultValidationStatus,
)


# ==============================================================================
# 1. End-to-End Vertical Slice Workflow Tests
# ==============================================================================

def test_vertical_slice_happy_path():
    """Validates complete end-to-end flow from objective to validated completion and report."""
    cp = AEOControlPlane(db_path=":memory:")
    worker = SimulatedWorker(mode=SimulationMode.SUCCESS, worker_id="worker-test-01")

    # 1. Submit objective
    task = cp.submit_objective(
        objective="Implement safe matrix multiplier",
        metadata={"priority": "high", "tier": "backend"},
    )
    assert task.status == ControlPlaneTaskStatus.QUEUED
    assert task.attempt_count == 0

    # 2. Dispatch and execute
    res = cp.dispatch_and_execute(task.task_id, worker)

    # 3. Verify result validation
    assert res.is_valid
    assert res.validation_status == ResultValidationStatus.VALID
    assert res.evidence_level == EvidenceLevel.STRUCTURALLY_VALIDATED
    assert "src/patch.py" in res.artifacts
    assert "reports/test_output.json" in res.artifacts

    # 4. Verify durable task status in SQLite
    final_task = cp.store.get_task(task.task_id)
    assert final_task is not None
    assert final_task.status == ControlPlaneTaskStatus.COMPLETED
    assert final_task.attempt_count == 1
    assert final_task.result_reference == res.result_id

    # 5. Verify immutable lifecycle events
    events = cp.store.get_events_for_task(task.task_id)
    event_statuses = [e.to_status for e in events]
    assert event_statuses == [
        ControlPlaneTaskStatus.CREATED,
        ControlPlaneTaskStatus.QUEUED,
        ControlPlaneTaskStatus.DISPATCHED,
        ControlPlaneTaskStatus.RUNNING,
        ControlPlaneTaskStatus.RESULT_RECEIVED,
        ControlPlaneTaskStatus.VALIDATING,
        ControlPlaneTaskStatus.COMPLETED,
    ]

    # 6. Verify morning status report
    report = cp.generate_morning_report()
    assert "AEO Morning Engineering Status Report" in report
    assert "Completed & Structurally Validated" in report
    assert final_task.task_id in report
    assert "All 5 synthetic unit checks passed successfully." in report or "Passed" in report


# ==============================================================================
# 2. Restart Persistence & Crash Recovery Tests
# ==============================================================================

def test_control_plane_restart_and_crash_recovery():
    """Validates that tasks survive control plane restarts and interrupted tasks are safely recovered."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
        db_path = tf.name

    try:
        # Phase 1: Initialize control plane and create tasks
        cp1 = AEOControlPlane(db_path=db_path)
        t_completed = cp1.submit_objective("Task that completes cleanly")
        worker_ok = SimulatedWorker(SimulationMode.SUCCESS)
        cp1.dispatch_and_execute(t_completed.task_id, worker_ok)

        # Create a task that gets interrupted while RUNNING
        t_interrupted = cp1.submit_objective("Task interrupted by restart")
        cp1.store.transition_task(t_interrupted.task_id, ControlPlaneTaskStatus.DISPATCHED)
        cp1.store.transition_task(t_interrupted.task_id, ControlPlaneTaskStatus.RUNNING)

        # Drop first control plane instance (simulating restart)
        del cp1

        # Phase 2: Start new control plane on the exact same database file
        cp2 = AEOControlPlane(db_path=db_path)
        recovery_records = cp2.startup()

        # Verify crash recovery output
        assert len(recovery_records) == 1
        rec = recovery_records[0]
        assert rec.task_id == t_interrupted.task_id
        assert rec.interrupted_status == ControlPlaneTaskStatus.RUNNING
        assert rec.new_status == ControlPlaneTaskStatus.QUEUED
        assert rec.recovery_count == 1

        # Verify t_interrupted in SQLite
        recovered_task = cp2.store.get_task(t_interrupted.task_id)
        assert recovered_task is not None
        assert recovered_task.status == ControlPlaneTaskStatus.QUEUED
        assert recovered_task.is_recovered is True
        assert recovered_task.recovery_count == 1

        # Verify t_completed was NOT touched
        completed_task = cp2.store.get_task(t_completed.task_id)
        assert completed_task is not None
        assert completed_task.status == ControlPlaneTaskStatus.COMPLETED
        assert completed_task.is_recovered is False

        # Phase 3: Resume execution of recovered task
        res = cp2.dispatch_and_execute(recovered_task.task_id, worker_ok)
        assert res.is_valid

        final_recovered = cp2.store.get_task(t_interrupted.task_id)
        assert final_recovered.status == ControlPlaneTaskStatus.COMPLETED
        assert final_recovered.attempt_count == 2  # 1 before interrupt, 1 after
        assert final_recovered.is_recovered is True

    finally:
        if os.path.exists(db_path):
            try:
                os.remove(db_path)
            except OSError:
                pass


def test_recovery_exceeding_max_attempts():
    """Validates that an interrupted task that already reached max attempts is transitioned to FAILED."""
    conn = sqlite3.connect(":memory:")
    store = TaskLifecycleStore(conn)

    task = store.create_task("Task doomed to exhaust attempts", max_attempts=1)
    store.transition_task(task.task_id, ControlPlaneTaskStatus.QUEUED)
    store.transition_task(task.task_id, ControlPlaneTaskStatus.DISPATCHED)  # attempt_count becomes 1
    store.transition_task(task.task_id, ControlPlaneTaskStatus.RUNNING)

    # Perform crash recovery
    records = store.recover_interrupted_tasks()
    assert len(records) == 1
    assert records[0].new_status == ControlPlaneTaskStatus.FAILED

    t = store.get_task(task.task_id)
    assert t.status == ControlPlaneTaskStatus.FAILED
    assert "exceeded max attempts" in t.error_message


# ==============================================================================
# 3. Lifecycle State Transition Enforcement Tests
# ==============================================================================

def test_invalid_lifecycle_transitions_rejected():
    """Validates that illegal transitions raise InvalidLifecycleTransitionError and preserve state."""
    conn = sqlite3.connect(":memory:")
    store = TaskLifecycleStore(conn)

    task = store.create_task("Sample Objective")
    assert task.status == ControlPlaneTaskStatus.CREATED

    # Cannot jump from CREATED directly to COMPLETED
    with pytest.raises(InvalidLifecycleTransitionError):
        store.transition_task(task.task_id, ControlPlaneTaskStatus.COMPLETED)

    # Cannot jump from CREATED directly to RUNNING
    with pytest.raises(InvalidLifecycleTransitionError):
        store.transition_task(task.task_id, ControlPlaneTaskStatus.RUNNING)

    # Advance to QUEUED
    store.transition_task(task.task_id, ControlPlaneTaskStatus.QUEUED)

    # Cannot jump from QUEUED to RESULT_RECEIVED
    with pytest.raises(InvalidLifecycleTransitionError):
        store.transition_task(task.task_id, ControlPlaneTaskStatus.RESULT_RECEIVED)

    # Advance to DISPATCHED -> RUNNING -> RESULT_RECEIVED -> VALIDATING -> COMPLETED
    store.transition_task(task.task_id, ControlPlaneTaskStatus.DISPATCHED)
    store.transition_task(task.task_id, ControlPlaneTaskStatus.RUNNING)
    store.transition_task(task.task_id, ControlPlaneTaskStatus.RESULT_RECEIVED)
    store.transition_task(task.task_id, ControlPlaneTaskStatus.VALIDATING)
    store.transition_task(task.task_id, ControlPlaneTaskStatus.COMPLETED)

    # COMPLETED is terminal: cannot transition to any state
    with pytest.raises(InvalidLifecycleTransitionError):
        store.transition_task(task.task_id, ControlPlaneTaskStatus.RUNNING)


# ==============================================================================
# 4. Bridge Wire Protocol & CRC-32C Tests
# ==============================================================================

def test_bridge_frame_codec_and_crc32c():
    """Validates standard 24-byte frame header, payload encoding, and Castagnoli CRC-32C."""
    frame = BridgeFrame(
        frame_type=FrameType.DATA,
        stream_id=123,
        sequence_number=7,
        flags=FrameFlags.FIN | FrameFlags.COMPRESSED,
        payload=b"AEO protocol payload bytes",
    )
    wire = encode_frame(frame)
    assert len(wire) == 24 + len(b"AEO protocol payload bytes")

    decoded = decode_frame(wire)
    assert decoded.magic == FRAME_MAGIC
    assert decoded.version == PROTOCOL_VERSION
    assert decoded.frame_type == FrameType.DATA
    assert decoded.stream_id == 123
    assert decoded.sequence_number == 7
    assert decoded.flags == FrameFlags.FIN | FrameFlags.COMPRESSED
    assert decoded.payload == b"AEO protocol payload bytes"


def test_bridge_crc32c_bit_flip_detection():
    """Validates that a 1-bit corruption anywhere in header or payload triggers Crc32cMismatchError."""
    frame = BridgeFrame(
        frame_type=FrameType.DATA,
        stream_id=1,
        sequence_number=0,
        payload=b"Integrity check payload",
    )
    wire = encode_frame(frame)

    # Corrupt a byte in the payload
    corrupted_payload = bytearray(wire)
    corrupted_payload[-1] ^= 0x01
    with pytest.raises(Crc32cMismatchError):
        decode_frame(bytes(corrupted_payload))

    # Corrupt a byte in the header (e.g. sequence number)
    corrupted_header = bytearray(wire)
    corrupted_header[13] ^= 0x01
    with pytest.raises(Crc32cMismatchError):
        decode_frame(bytes(corrupted_header))


def test_bridge_invalid_magic_and_version():
    """Validates that frames with invalid magic or unsupported version are rejected."""
    frame = BridgeFrame(frame_type=FrameType.DATA, stream_id=1, sequence_number=0, payload=b"test")
    wire = bytearray(encode_frame(frame))

    # Corrupt magic
    wire[0] = 0x00
    with pytest.raises(InvalidMagicError):
        decode_frame(bytes(wire))

    # Reset magic, corrupt version
    wire = bytearray(encode_frame(frame))
    wire[4] = 0x99  # Invalid version
    with pytest.raises(UnsupportedVersionError):
        decode_frame(bytes(wire))


def test_bridge_truncated_frame():
    """Validates that truncated frames raise MalformedFrameError."""
    with pytest.raises(MalformedFrameError):
        decode_frame(b"too_short")


def test_bridge_sequence_tracking_and_wraparound():
    """Validates 32-bit sequence serial number arithmetic and wraparound across 0xFFFFFFFF -> 0."""
    tracker = StreamSequenceTracker(stream_id=55, initial_seq=0xFFFFFFFE)

    # Frame 1: 0xFFFFFFFE
    f1 = BridgeFrame(FrameType.DATA, stream_id=55, sequence_number=0xFFFFFFFE, payload=b"f1")
    act1, del1 = tracker.process_incoming_frame(f1)
    assert act1 == SequenceAction.ACCEPTED_IN_ORDER
    assert len(del1) == 1
    assert tracker.expected_seq == 0xFFFFFFFF

    # Frame 2: 0xFFFFFFFF
    f2 = BridgeFrame(FrameType.DATA, stream_id=55, sequence_number=0xFFFFFFFF, payload=b"f2")
    act2, del2 = tracker.process_incoming_frame(f2)
    assert act2 == SequenceAction.ACCEPTED_IN_ORDER
    assert len(del2) == 1
    assert tracker.expected_seq == 0  # Successfully wrapped around!

    # Frame 3: 0
    f3 = BridgeFrame(FrameType.DATA, stream_id=55, sequence_number=0, payload=b"f3")
    act3, del3 = tracker.process_incoming_frame(f3)
    assert act3 == SequenceAction.ACCEPTED_IN_ORDER
    assert len(del3) == 1
    assert tracker.expected_seq == 1


def test_bridge_stale_duplicate_rejection():
    """Validates that previously seen sequence numbers are recognized as duplicates."""
    tracker = StreamSequenceTracker(stream_id=10, initial_seq=5)
    f_current = BridgeFrame(FrameType.DATA, stream_id=10, sequence_number=5, payload=b"current")
    act, _ = tracker.process_incoming_frame(f_current)
    assert act == SequenceAction.ACCEPTED_IN_ORDER
    assert tracker.expected_seq == 6

    # Re-send sequence 5
    act_dup, del_dup = tracker.process_incoming_frame(f_current)
    assert act_dup == SequenceAction.DUPLICATE_STALE
    assert len(del_dup) == 0


def test_bridge_out_of_order_buffering_and_drain():
    """Validates that future frames within the window are buffered and drained upon arrival of missing frame."""
    tracker = StreamSequenceTracker(stream_id=20, initial_seq=0, window_size=4)

    f0 = BridgeFrame(FrameType.DATA, stream_id=20, sequence_number=0, payload=b"p0")
    f1 = BridgeFrame(FrameType.DATA, stream_id=20, sequence_number=1, payload=b"p1")
    f2 = BridgeFrame(FrameType.DATA, stream_id=20, sequence_number=2, payload=b"p2")

    # Deliver f2 first (gap: expects 0)
    act2, del2 = tracker.process_incoming_frame(f2)
    assert act2 == SequenceAction.FUTURE_BUFFERED
    assert len(del2) == 0

    # Deliver f1 second (gap: expects 0)
    act1, del1 = tracker.process_incoming_frame(f1)
    assert act1 == SequenceAction.FUTURE_BUFFERED
    assert len(del1) == 0

    # Deliver f0 (missing head)
    act0, del0 = tracker.process_incoming_frame(f0)
    assert act0 == SequenceAction.ACCEPTED_IN_ORDER
    assert len(del0) == 3
    assert [f.sequence_number for f in del0] == [0, 1, 2]
    assert tracker.expected_seq == 3


def test_bridge_ack_payload():
    """Validates 8-byte ACK payload serialization and deserialization."""
    ack = AckPayload(cumulative_ack_seq=42, advertised_window=16)
    raw = ack.encode()
    assert len(raw) == 8

    decoded = AckPayload.decode(raw)
    assert decoded.cumulative_ack_seq == 42
    assert decoded.advertised_window == 16


# ==============================================================================
# 5. Worker Failure & Timeout Simulation Tests
# ==============================================================================

def test_worker_failure_simulation():
    """Validates control-plane handling of worker simulated test/build failure."""
    cp = AEOControlPlane(db_path=":memory:")
    worker = SimulatedWorker(mode=SimulationMode.WORKER_FAILURE)

    task = cp.submit_objective("Failing Task")
    res = cp.dispatch_and_execute(task.task_id, worker)

    assert not res.is_valid or res.worker_status == WorkerStatus.FAILED.value
    final_task = cp.store.get_task(task.task_id)
    assert final_task.status == ControlPlaneTaskStatus.FAILED
    assert "Expected 200 OK" in final_task.error_message


def test_worker_timeout_simulation():
    """Validates control-plane handling of worker timeout."""
    cp = AEOControlPlane(db_path=":memory:")
    worker = SimulatedWorker(mode=SimulationMode.TIMEOUT)

    task = cp.submit_objective("Timing out Task")
    res = cp.dispatch_and_execute(task.task_id, worker)

    final_task = cp.store.get_task(task.task_id)
    assert final_task.status == ControlPlaneTaskStatus.FAILED
    assert "Timeout" in final_task.error_message or "SIGXCPU" in final_task.error_message


# ==============================================================================
# 6. Result Validation Rejections (Task ID & Hash Mismatches)
# ==============================================================================

def test_result_collector_mismatched_task_id():
    """Validates that a result claiming a different task ID is rejected."""
    cp = AEOControlPlane(db_path=":memory:")
    worker = SimulatedWorker(mode=SimulationMode.MISMATCHED_TASK_ID)

    task = cp.submit_objective("Binding Mismatch Task")
    res = cp.dispatch_and_execute(task.task_id, worker)

    assert res.validation_status == ResultValidationStatus.TASK_BINDING_MISMATCH
    final_task = cp.store.get_task(task.task_id)
    assert final_task.status == ControlPlaneTaskStatus.FAILED
    assert "Task ID binding mismatch" in final_task.error_message


def test_result_collector_corrupted_hash():
    """Validates that a result with forged/corrupted artifact hashes is rejected."""
    cp = AEOControlPlane(db_path=":memory:")
    worker = SimulatedWorker(mode=SimulationMode.MALFORMED_HASH)

    task = cp.submit_objective("Forged Hash Task")
    res = cp.dispatch_and_execute(task.task_id, worker)

    assert res.validation_status == ResultValidationStatus.HASH_INTEGRITY_MISMATCH
    final_task = cp.store.get_task(task.task_id)
    assert final_task.status == ControlPlaneTaskStatus.FAILED
    assert "SHA-256 digest mismatch" in final_task.error_message


# ==============================================================================
# 7. Fail-Closed Operation Enforcement
# ==============================================================================

def test_fail_closed_unauthorized_operations():
    """Validates that unprovisioned production operations fail closed with explicit errors."""
    cp = AEOControlPlane(db_path=":memory:")

    with pytest.raises(ExecutionBackendUnavailableError) as exc_exec:
        cp.request_production_execution("task_123")
    assert "EXECUTION_BACKEND_UNAVAILABLE" in str(exc_exec.value)

    with pytest.raises(PromotionNotAvailableError) as exc_promo:
        cp.request_canonical_promotion("task_123")
    assert "PROMOTION_NOT_AVAILABLE" in str(exc_promo.value)
