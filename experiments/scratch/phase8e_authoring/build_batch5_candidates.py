"""Batch-5 Calibration Candidate Builder for Phase 8E.5.

Constructs 6 new calibration candidates:
- Tier 1: p8e-calibration-25 (Binary Wire Framing with CRC-16 and Stream Chunking)
- Tier 1: p8e-calibration-26 (Bounded Circular Ring-Buffer with Watermarks & Backpressure)
- Tier 1: p8e-calibration-27 (Cascading Multi-Source Configuration Resolver with Immutability Freezing)
- Tier 1: p8e-calibration-28 (Lease-Based Resource Pool with Ownership Tokens & Orphan Reaper)
- Tier 2: p8e-calibration-29 (Partitioned Store with Version Vector Concurrency & Conflict Rollback)
- Tier 2: p8e-calibration-30 (Hierarchical Topic Tree with Wildcard Matching & Dead-Letter Spillover)

All candidates use 12-field Structured Difficulty Records and enforce multi-file coupling.
"""

import os
import sys
import json

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.abspath("."))

from experiments.scratch.phase8e_authoring.qualification.models import (
    CandidateTaskPackage,
    StructuredDifficultyRecord,
    compute_sha256,
)


def build_candidate_25() -> CandidateTaskPackage:
    """Tier 1: Length-Prefixed Binary Frame Decoder with CRC-16 and Stream Chunk Reassembly (3 files)."""
    task_id = "p8e-calibration-25"
    tier = "Tier 1"
    domain_family = "Network Protocols & Frame Parsing"

    crc16_init = '''"""CRC-16-CCITT checksum calculation and verification."""

class CRC16Verifier:
    @staticmethod
    def calculate_crc(data: bytes) -> int:
        # Defect: dummy sum fails to compute valid CRC-16
        return sum(data) & 0xFFFF

    @staticmethod
    def verify(data: bytes, expected_crc: int) -> bool:
        # Defect: always returns True, missing corruption
        return True
'''

    frame_decoder_init = '''"""Binary frame decoder for length-prefixed stream frames."""

from src.crc16_verifier import CRC16Verifier

class FrameDecodeError(Exception):
    pass

class Frame:
    def __init__(self, stream_id: int, frame_type: int, payload: bytes):
        self.stream_id = stream_id
        self.frame_type = frame_type
        self.payload = payload

class FrameDecoder:
    MAGIC = b"\\xAA\\x55"

    @classmethod
    def decode_one(cls, buf: bytes) -> tuple[Frame | None, int]:
        # Defect: assumes fixed 4-byte payload and ignores CRC
        if len(buf) < 9:
            return None, 0
        if buf[:2] != cls.MAGIC:
            raise FrameDecodeError("Invalid frame magic prefix")
        stream_id = int.from_bytes(buf[2:4], "big")
        frame_type = buf[4]
        payload = buf[5:9]
        return Frame(stream_id, frame_type, payload), 9
'''

    stream_session_init = '''"""Stream session reassembling fragmented frame buffers."""

from src.frame_decoder import FrameDecoder, Frame

class StreamSession:
    def __init__(self):
        self._buffer = bytearray()

    def feed_bytes(self, chunk: bytes) -> list[Frame]:
        # Defect: overwrites buffer on each chunk instead of accumulating
        self._buffer = bytearray(chunk)
        frames = []
        frame, consumed = FrameDecoder.decode_one(bytes(self._buffer))
        if frame:
            frames.append(frame)
        return frames

    def buffered_bytes_count(self) -> int:
        return len(self._buffer)
'''

    crc16_ref = '''"""CRC-16-CCITT checksum calculation and verification."""

class CRC16Verifier:
    POLYNOMIAL = 0x1021

    @classmethod
    def calculate_crc(cls, data: bytes) -> int:
        crc = 0xFFFF
        for b in data:
            crc ^= (b << 8)
            for _ in range(8):
                if crc & 0x8000:
                    crc = ((crc << 1) ^ cls.POLYNOMIAL) & 0xFFFF
                else:
                    crc = (crc << 1) & 0xFFFF
        return crc

    @classmethod
    def verify(cls, data: bytes, expected_crc: int) -> bool:
        return cls.calculate_crc(data) == expected_crc
'''

    frame_decoder_ref = '''"""Binary frame decoder for length-prefixed stream frames."""

from src.crc16_verifier import CRC16Verifier

class FrameDecodeError(Exception):
    pass

class FrameCorruptionError(FrameDecodeError):
    pass

class FrameBoundsError(FrameDecodeError):
    pass

class Frame:
    def __init__(self, stream_id: int, frame_type: int, payload: bytes):
        self.stream_id = stream_id
        self.frame_type = frame_type
        self.payload = payload

    def __eq__(self, other):
        if not isinstance(other, Frame):
            return False
        return (self.stream_id == other.stream_id and 
                self.frame_type == other.frame_type and 
                self.payload == other.payload)

class FrameDecoder:
    MAGIC = b"\\xAA\\x55"
    MAX_PAYLOAD = 1024
    HEADER_SIZE = 7  # 2 magic + 2 stream_id + 1 type + 2 length
    CRC_SIZE = 2

    @classmethod
    def decode_one(cls, buf: bytes) -> tuple[Frame | None, int]:
        if len(buf) < cls.HEADER_SIZE + cls.CRC_SIZE:
            return None, 0
        if buf[:2] != cls.MAGIC:
            raise FrameDecodeError("Invalid frame magic prefix")

        stream_id = int.from_bytes(buf[2:4], "big")
        frame_type = buf[4]
        payload_len = int.from_bytes(buf[5:7], "big")

        if payload_len > cls.MAX_PAYLOAD:
            raise FrameBoundsError(f"Payload length {payload_len} exceeds max {cls.MAX_PAYLOAD}")

        total_frame_len = cls.HEADER_SIZE + payload_len + cls.CRC_SIZE
        if len(buf) < total_frame_len:
            return None, 0

        payload = buf[cls.HEADER_SIZE : cls.HEADER_SIZE + payload_len]
        expected_crc = int.from_bytes(buf[cls.HEADER_SIZE + payload_len : total_frame_len], "big")

        crc_covered_data = buf[2 : cls.HEADER_SIZE + payload_len]
        if not CRC16Verifier.verify(crc_covered_data, expected_crc):
            raise FrameCorruptionError("Frame CRC-16 checksum mismatch")

        return Frame(stream_id, frame_type, payload), total_frame_len
'''

    stream_session_ref = '''"""Stream session reassembling fragmented frame buffers."""

from src.frame_decoder import FrameDecoder, Frame

class StreamSession:
    def __init__(self):
        self._buffer = bytearray()

    def feed_bytes(self, chunk: bytes) -> list[Frame]:
        self._buffer.extend(chunk)
        frames = []
        offset = 0
        buf_len = len(self._buffer)

        while offset < buf_len:
            frame, consumed = FrameDecoder.decode_one(bytes(self._buffer[offset:]))
            if frame is None or consumed == 0:
                break
            frames.append(frame)
            offset += consumed

        if offset > 0:
            self._buffer = self._buffer[offset:]

        return frames

    def buffered_bytes_count(self) -> int:
        return len(self._buffer)
'''

    test_acceptance = '''"""Acceptance tests for binary frame decoding and stream reassembly."""

from src.crc16_verifier import CRC16Verifier
from src.stream_session import StreamSession

def make_frame(stream_id: int, ftype: int, payload: bytes) -> bytes:
    magic = b"\\xAA\\x55"
    sid = stream_id.to_bytes(2, "big")
    t = bytes([ftype])
    length = len(payload).to_bytes(2, "big")
    crc_data = sid + t + length + payload
    crc = CRC16Verifier.calculate_crc(crc_data).to_bytes(2, "big")
    return magic + sid + t + length + payload + crc

def test_single_frame_decode():
    session = StreamSession()
    raw = make_frame(101, 1, b"ping_payload")
    frames = session.feed_bytes(raw)
    assert len(frames) == 1
    assert frames[0].stream_id == 101
    assert frames[0].frame_type == 1
    assert frames[0].payload == b"ping_payload"
    assert session.buffered_bytes_count() == 0

def test_chunked_fragmented_stream_reassembly():
    session = StreamSession()
    raw = make_frame(202, 2, b"stream_fragment_payload_data")
    
    # Slice across 3 arbitrary boundaries
    c1, c2, c3 = raw[:6], raw[6:16], raw[16:]
    assert session.feed_bytes(c1) == []
    assert session.feed_bytes(c2) == []
    frames = session.feed_bytes(c3)
    assert len(frames) == 1
    assert frames[0].stream_id == 202
    assert frames[0].payload == b"stream_fragment_payload_data"
    assert session.buffered_bytes_count() == 0
'''

    test_invariants = '''"""Invariant tests for CRC-16 corruption rejection and payload boundary limits."""

import pytest
from src.stream_session import StreamSession
from src.frame_decoder import FrameCorruptionError, FrameBoundsError
from src.crc16_verifier import CRC16Verifier

def test_corrupted_crc_raises_frame_corruption_error():
    session = StreamSession()
    magic = b"\\xAA\\x55"
    sid = (1).to_bytes(2, "big")
    t = bytes([1])
    payload = b"secure_data"
    length = len(payload).to_bytes(2, "big")
    bad_crc = (0x1234).to_bytes(2, "big")
    corrupt_frame = magic + sid + t + length + payload + bad_crc

    with pytest.raises(FrameCorruptionError, match="CRC-16 checksum mismatch"):
        session.feed_bytes(corrupt_frame)

def test_oversized_payload_header_rejected():
    session = StreamSession()
    magic = b"\\xAA\\x55"
    sid = (1).to_bytes(2, "big")
    t = bytes([1])
    # 2000 is legal in 2 bytes (2000 <= 65535) but exceeds MAX_PAYLOAD (1024)
    length = (2000).to_bytes(2, "big")
    corrupt_header = magic + sid + t + length + b"\\x00" * 4

    with pytest.raises(FrameBoundsError, match="exceeds max 1024"):
        session.feed_bytes(corrupt_header)
'''

    diff_rec = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Hierarchical decoding pipeline: stream_session -> frame_decoder -> crc16_verifier",
        cross_boundary_contracts="Frame dataclass contract, CRC-16 byte slice verification contract, buffer offset consumption slice",
        state_concurrency_requirements="Stream buffer accumulator maintaining partial frame state across chunk feed boundaries",
        expected_reasoning_horizon="Synchronizing length-prefixed header unpacking, CRC-16 checksum verification, and buffer offset slicing across 3 files",
        expected_non_local_failure_modes="Patching frame decoder alone fails because session drops buffer chunks; patching session alone fails on corrupted CRC validation",
        why_int5_alone_insufficient="INT-5 localized traceback only shows FrameDecodeError or IndexError in decoder, inducing local hack that breaks streaming chunk accumulation",
        why_not_merely_more_tokens="Requires coordinating binary wire format, CRC-16 CCITT arithmetic, and stateful byte buffer reassembly across 3 separate files",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Length-Prefixed Binary Frame Decoder with CRC-16 and Stream Chunk Reassembly",
        tier=tier,
        domain_family=domain_family,
        description="Implement length-prefixed binary frame decoder with CRC-16 checksum verification and fragmented stream buffer reassembly.",
        acceptance_criteria=(
            "Complete binary frames decode into typed Frame instances with matching stream ID and payload",
            "Fragmented incoming byte streams across arbitrary chunk boundaries are accurately reassembled",
        ),
        invariant_criteria=(
            "Corrupted frame payloads with invalid CRC-16 checksums are rejected with FrameCorruptionError",
            "Oversized frames exceeding maximum configured payload bounds (1024 bytes) are rejected with FrameBoundsError",
        ),
        initial_files={
            "src/crc16_verifier.py": crc16_init,
            "src/frame_decoder.py": frame_decoder_init,
            "src/stream_session.py": stream_session_init,
        },
        reference_solution={
            "src/crc16_verifier.py": crc16_ref,
            "src/frame_decoder.py": frame_decoder_ref,
            "src/stream_session.py": stream_session_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=("src/crc16_verifier.py", "src/frame_decoder.py", "src/stream_session.py"),
    )


def build_candidate_26() -> CandidateTaskPackage:
    """Tier 1: Bounded Circular Ring-Buffer with Watermark Event Notifications and Backpressure Signaling (3 files)."""
    task_id = "p8e-calibration-26"
    tier = "Tier 1"
    domain_family = "Producer-Consumer Buffering & Flow Control"

    watermark_init = '''"""Watermark event listener and threshold evaluator."""

class WatermarkNotifier:
    def __init__(self, high_watermark_pct: float = 0.8, low_watermark_pct: float = 0.2):
        self.high_watermark_pct = high_watermark_pct
        self.low_watermark_pct = low_watermark_pct
        self.high_alert_fired = False

    def check_and_notify(self, current_fill: int, capacity: int) -> str | None:
        # Defect: never notifies or tracks alert state
        return None
'''

    ring_buffer_init = '''"""Circular ring buffer with pointer tracking."""

class RingBufferCore:
    def __init__(self, capacity: int):
        self.capacity = capacity
        self.items = []

    def push(self, item) -> bool:
        # Defect: appends indefinitely, ignoring capacity bound
        self.items.append(item)
        return True

    def pop(self):
        if not self.items:
            return None
        return self.items.pop(0)

    def size(self) -> int:
        return len(self.items)

    def is_full(self) -> bool:
        return False
'''

    flow_controller_init = '''"""Channel flow controller enforcing backpressure and watermark alerts."""

from src.watermark_notifier import WatermarkNotifier
from src.ring_buffer_core import RingBufferCore

class BackpressureExceededError(Exception):
    pass

class ChannelFlowController:
    def __init__(self, capacity: int):
        self.capacity = capacity
        self.buffer = RingBufferCore(capacity)
        self.watermark = WatermarkNotifier()
        self.last_alert = None

    def offer(self, item) -> bool:
        # Defect: ignores buffer overflow and fails to raise BackpressureExceededError
        self.buffer.push(item)
        return True

    def poll(self):
        return self.buffer.pop()
'''

    watermark_ref = '''"""Watermark event listener and threshold evaluator."""

class WatermarkNotifier:
    def __init__(self, high_watermark_pct: float = 0.8, low_watermark_pct: float = 0.2):
        self.high_watermark_pct = high_watermark_pct
        self.low_watermark_pct = low_watermark_pct
        self.high_alert_fired = False

    def check_and_notify(self, current_fill: int, capacity: int) -> str | None:
        fill_ratio = current_fill / float(capacity)
        if not self.high_alert_fired and fill_ratio >= self.high_watermark_pct:
            self.high_alert_fired = True
            return "HIGH_WATERMARK"
        elif self.high_alert_fired and fill_ratio <= self.low_watermark_pct:
            self.high_alert_fired = False
            return "LOW_WATERMARK"
        return None
'''

    ring_buffer_ref = '''"""Circular ring buffer with pointer tracking."""

class RingBufferCore:
    def __init__(self, capacity: int):
        self.capacity = capacity
        self.slots = [None] * capacity
        self.head = 0
        self.tail = 0
        self.count = 0

    def push(self, item) -> bool:
        if self.count >= self.capacity:
            return False
        self.slots[self.tail] = item
        self.tail = (self.tail + 1) % self.capacity
        self.count += 1
        return True

    def pop(self):
        if self.count == 0:
            return None
        val = self.slots[self.head]
        self.slots[self.head] = None
        self.head = (self.head + 1) % self.capacity
        self.count -= 1
        return val

    def size(self) -> int:
        return self.count

    def is_full(self) -> bool:
        return self.count >= self.capacity
'''

    flow_controller_ref = '''"""Channel flow controller enforcing backpressure and watermark alerts."""

from src.watermark_notifier import WatermarkNotifier
from src.ring_buffer_core import RingBufferCore

class BackpressureExceededError(Exception):
    pass

class ChannelFlowController:
    def __init__(self, capacity: int):
        self.capacity = capacity
        self.buffer = RingBufferCore(capacity)
        self.watermark = WatermarkNotifier()
        self.last_alert = None

    def offer(self, item) -> bool:
        if self.buffer.is_full():
            raise BackpressureExceededError(f"Buffer reached capacity {self.capacity}")
        success = self.buffer.push(item)
        if success:
            alert = self.watermark.check_and_notify(self.buffer.size(), self.capacity)
            if alert:
                self.last_alert = alert
        return success

    def poll(self):
        val = self.buffer.pop()
        if val is not None:
            alert = self.watermark.check_and_notify(self.buffer.size(), self.capacity)
            if alert:
                self.last_alert = alert
        return val

    def current_depth(self) -> int:
        return self.buffer.size()
'''

    test_acceptance = '''"""Acceptance tests for circular ring buffer capacity and FIFO ordering."""

from src.channel_flow_controller import ChannelFlowController

def test_circular_fifo_offer_and_poll():
    controller = ChannelFlowController(capacity=3)
    assert controller.offer("a") is True
    assert controller.offer("b") is True
    assert controller.poll() == "a"
    assert controller.offer("c") is True
    assert controller.poll() == "b"
    assert controller.poll() == "c"
    assert controller.poll() is None

def test_watermark_alert_notification():
    controller = ChannelFlowController(capacity=10)
    # Fill up to 8 items (80% -> triggers HIGH_WATERMARK)
    for i in range(8):
        controller.offer(f"item_{i}")
    assert controller.last_alert == "HIGH_WATERMARK"

    # Drain down to 2 items (20% -> triggers LOW_WATERMARK)
    for _ in range(6):
        controller.poll()
    assert controller.last_alert == "LOW_WATERMARK"
'''

    test_invariants = '''"""Invariant tests for backpressure rejection and strict capacity boundaries."""

import pytest
from src.channel_flow_controller import ChannelFlowController, BackpressureExceededError

def test_buffer_full_raises_backpressure_exceeded_error():
    controller = ChannelFlowController(capacity=2)
    assert controller.offer("m1") is True
    assert controller.offer("m2") is True
    
    # 3rd offer on capacity 2 must raise BackpressureExceededError
    with pytest.raises(BackpressureExceededError, match="Buffer reached capacity 2"):
        controller.offer("overflow_item")

def test_backpressure_does_not_corrupt_existing_elements():
    controller = ChannelFlowController(capacity=2)
    controller.offer("first")
    controller.offer("second")

    try:
        controller.offer("bad")
    except BackpressureExceededError:
        pass

    assert controller.current_depth() == 2
    assert controller.poll() == "first"
    assert controller.poll() == "second"
'''

    diff_rec = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Producer-consumer pipeline: channel_flow_controller -> (ring_buffer_core, watermark_notifier)",
        cross_boundary_contracts="BackpressureExceededError contract, WatermarkNotifier alert states, RingBuffer pointer arithmetic",
        state_concurrency_requirements="Head/tail circular array indexing coordinated with watermark hysteresis threshold tracking",
        expected_reasoning_horizon="Synchronizing circular buffer head/tail wrap, backpressure overflow protection, and watermark alert transitions across 3 files",
        expected_non_local_failure_modes="Patching controller without circular pointer wrap causes buffer leakage; patching buffer without watermark evaluation drops flow control signals",
        why_int5_alone_insufficient="INT-5 localized trace only catches buffer full index error, inducing local array resizing that destroys circular capacity and backpressure contracts",
        why_not_merely_more_tokens="Requires understanding circular array arithmetic, backpressure flow semantics, and hysteresis threshold event tracking across 3 modules",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Bounded Circular Ring-Buffer with Watermark Event Notifications and Backpressure Signaling",
        tier=tier,
        domain_family=domain_family,
        description="Implement bounded circular ring buffer with head/tail index wrapping, watermark hysteresis event alerts, and backpressure error signaling.",
        acceptance_criteria=(
            "Elements pushed to circular buffer are retrieved in strict FIFO ordering",
            "Crossing high and low fill thresholds triggers HIGH_WATERMARK and LOW_WATERMARK event notifications",
        ),
        invariant_criteria=(
            "Offering items beyond buffer capacity raises BackpressureExceededError without corrupting buffer state",
            "Failed overflow offers leave existing elements intact and queue depth unchanged",
        ),
        initial_files={
            "src/watermark_notifier.py": watermark_init,
            "src/ring_buffer_core.py": ring_buffer_init,
            "src/channel_flow_controller.py": flow_controller_init,
        },
        reference_solution={
            "src/watermark_notifier.py": watermark_ref,
            "src/ring_buffer_core.py": ring_buffer_ref,
            "src/channel_flow_controller.py": flow_controller_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=("src/channel_flow_controller.py", "src/ring_buffer_core.py", "src/watermark_notifier.py"),
    )


def build_candidate_27() -> CandidateTaskPackage:
    """Tier 1: Cascading Configuration Resolver with Multi-Source Layering and Immutability Freezing (3 files)."""
    task_id = "p8e-calibration-27"
    tier = "Tier 1"
    domain_family = "Configuration Systems & Layered Inheritance"

    config_layer_init = '''"""Typed configuration layer dictionary with priority weighting."""

class ConfigLayer:
    def __init__(self, name: str, priority: int, entries: dict):
        self.name = name
        self.priority = priority
        self.entries = entries

    def get_typed(self, key: str, expected_type):
        # Defect: returns raw entry without type validation or coercion
        return self.entries.get(key)
'''

    inheritance_resolver_init = '''"""Merge engine resolving configuration layer cascades."""

class InheritanceResolver:
    @staticmethod
    def resolve_cascade(layers: list) -> dict:
        # Defect: applies lower priority layers on top of higher priority layers (reversed precedence)
        merged = {}
        for layer in sorted(layers, key=lambda l: -l.priority):
            merged.update(layer.entries)
        return merged
'''

    frozen_facade_init = '''"""Immutable configuration facade with dot notation lookup."""

from src.inheritance_resolver import InheritanceResolver

class ConfigFrozenError(Exception):
    pass

class FrozenConfigFacade:
    def __init__(self, layers: list):
        self._data = InheritanceResolver.resolve_cascade(layers)

    def get(self, key: str, default=None):
        return self._data.get(key, default)

    def set(self, key: str, value):
        # Defect: allows in-place mutation, violating immutability contract
        self._data[key] = value
'''

    config_layer_ref = '''"""Typed configuration layer dictionary with priority weighting."""

class ConfigLayer:
    def __init__(self, name: str, priority: int, entries: dict):
        self.name = name
        self.priority = priority
        self.entries = dict(entries)

    def get_typed(self, key: str, expected_type):
        val = self.entries.get(key)
        if val is None:
            return None
        if expected_type is int and isinstance(val, str):
            return int(val)
        if expected_type is bool and isinstance(val, str):
            return val.lower() in ("true", "1", "yes")
        if not isinstance(val, expected_type):
            raise TypeError(f"Key {key} expected type {expected_type.__name__}, got {type(val).__name__}")
        return val
'''

    inheritance_resolver_ref = '''"""Merge engine resolving configuration layer cascades."""

class InheritanceResolver:
    @staticmethod
    def resolve_cascade(layers: list) -> dict:
        # High priority layers override lower priority layers
        merged = {}
        for layer in sorted(layers, key=lambda l: l.priority):
            merged.update(layer.entries)
        return merged
'''

    frozen_facade_ref = '''"""Immutable configuration facade with dot notation lookup."""

from src.inheritance_resolver import InheritanceResolver

class ConfigFrozenError(Exception):
    pass

class FrozenConfigFacade:
    def __init__(self, layers: list):
        self._data = dict(InheritanceResolver.resolve_cascade(layers))
        self._frozen = True

    def get(self, key: str, default=None):
        return self._data.get(key, default)

    def get_int(self, key: str, default: int = 0) -> int:
        val = self._data.get(key, default)
        return int(val)

    def set(self, key: str, value):
        raise ConfigFrozenError(f"Cannot mutate key '{key}': configuration is frozen")

    def __getitem__(self, key: str):
        return self._data[key]
'''

    test_acceptance = '''"""Acceptance tests for layered configuration precedence and retrieval."""

from src.config_layer import ConfigLayer
from src.frozen_config_facade import FrozenConfigFacade

def test_multi_layer_precedence_resolution():
    layer_defaults = ConfigLayer("default", priority=10, entries={"timeout": 30, "debug": False, "host": "localhost"})
    layer_env = ConfigLayer("env", priority=50, entries={"timeout": 60, "host": "10.0.0.1"})
    layer_override = ConfigLayer("cli", priority=100, entries={"timeout": 90})

    config = FrozenConfigFacade([layer_defaults, layer_env, layer_override])
    
    # Priority: cli (100) > env (50) > default (10)
    assert config.get("timeout") == 90
    assert config.get("host") == "10.0.0.1"
    assert config.get("debug") is False
    assert config.get("missing", "fallback") == "fallback"

def test_typed_int_accessor_coercion():
    layer = ConfigLayer("raw", priority=1, entries={"port": "8080"})
    config = FrozenConfigFacade([layer])
    assert config.get_int("port") == 8080
'''

    test_invariants = '''"""Invariant tests for configuration immutability and frozen state protection."""

import pytest
from src.config_layer import ConfigLayer
from src.frozen_config_facade import FrozenConfigFacade, ConfigFrozenError

def test_set_mutation_raises_config_frozen_error():
    layer = ConfigLayer("base", priority=10, entries={"secret_key": "abc"})
    config = FrozenConfigFacade([layer])

    with pytest.raises(ConfigFrozenError, match="configuration is frozen"):
        config.set("secret_key", "compromised")

def test_immutable_isolation_protects_internal_data():
    layer = ConfigLayer("base", priority=10, entries={"flag": True})
    config = FrozenConfigFacade([layer])

    with pytest.raises(ConfigFrozenError):
        config.set("new_prop", 123)

    assert config.get("new_prop") is None
'''

    diff_rec = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Layered config DAG: frozen_facade -> inheritance_resolver -> config_layer",
        cross_boundary_contracts="ConfigFrozenError contract, layer priority weighting protocol, typed coercion schema",
        state_concurrency_requirements="Multi-layer priority resolution with post-resolution immutable state freezing",
        expected_reasoning_horizon="Reconciling layer precedence weights, type parsing, and immutable facade access across 3 files",
        expected_non_local_failure_modes="Patching facade alone leaves precedence reversed; patching resolver alone leaves configuration mutable",
        why_int5_alone_insufficient="INT-5 trace shows wrong value assertion on timeout, inducing hardcoded override in facade that violates multi-source inheritance",
        why_not_merely_more_tokens="Requires coordinating priority layering, type coercion contracts, and frozen container immutability across 3 files",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Cascading Configuration Resolver with Multi-Source Layering and Immutability Freezing",
        tier=tier,
        domain_family=domain_family,
        description="Implement cascading configuration resolver with layer priority precedence, type coercion, and frozen immutable access.",
        acceptance_criteria=(
            "Configurations resolve hierarchically with higher priority layers overriding lower priority defaults",
            "Typed integer accessors coerce string representations accurately",
        ),
        invariant_criteria=(
            "Attempting to mutate resolved configuration raises ConfigFrozenError",
            "Resolved configuration dictionaries are deeply isolated from subsequent caller mutations",
        ),
        initial_files={
            "src/config_layer.py": config_layer_init,
            "src/inheritance_resolver.py": inheritance_resolver_init,
            "src/frozen_config_facade.py": frozen_facade_init,
        },
        reference_solution={
            "src/config_layer.py": config_layer_ref,
            "src/inheritance_resolver.py": inheritance_resolver_ref,
            "src/frozen_config_facade.py": frozen_facade_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=("src/config_layer.py", "src/frozen_config_facade.py", "src/inheritance_resolver.py"),
    )


def build_candidate_28() -> CandidateTaskPackage:
    """Tier 1: Lease-Based Resource Pool with Ownership Token Tracking and Orphan Reaper (3 files)."""
    task_id = "p8e-calibration-28"
    tier = "Tier 1"
    domain_family = "Resource Management & Lifecycle Ownership"

    ownership_token_init = '''"""Ownership token model with expiration tracking."""

class OwnershipToken:
    def __init__(self, token_id: str, owner_id: str, expires_epoch: float):
        self.token_id = token_id
        self.owner_id = owner_id
        self.expires_epoch = expires_epoch

    def is_expired(self, now: float) -> bool:
        # Defect: always returns False, preventing lease expiration
        return False
'''

    orphan_reaper_init = '''"""Orphaned handle scanner and reclaimer."""

class OrphanReaper:
    def __init__(self):
        pass

    def scan_and_reclaim(self, active_leases: dict, now: float) -> list[str]:
        # Defect: returns empty list, never reclaiming expired leases
        return []
'''

    leased_resource_pool_init = '''"""Leased resource pool coordinator."""

from src.ownership_token import OwnershipToken
from src.orphan_reaper import OrphanReaper

class UnauthorizedReleaseError(Exception):
    pass

class LeasedResourcePool:
    def __init__(self, resource_ids: list[str]):
        self.available = list(resource_ids)
        self.active_leases = {}
        self.reaper = OrphanReaper()

    def acquire(self, resource_id: str, owner_id: str, ttl_sec: float, now: float) -> OwnershipToken | None:
        if resource_id not in self.available:
            return None
        self.available.remove(resource_id)
        token = OwnershipToken(f"tok_{resource_id}", owner_id, now + ttl_sec)
        self.active_leases[resource_id] = token
        return token

    def release(self, resource_id: str, token: OwnershipToken):
        # Defect: releases resource without validating token ownership or validity
        if resource_id in self.active_leases:
            del self.active_leases[resource_id]
            self.available.append(resource_id)

    def trigger_reap(self, now: float) -> int:
        return 0
'''

    ownership_token_ref = '''"""Ownership token model with expiration tracking."""

class OwnershipToken:
    def __init__(self, token_id: str, owner_id: str, expires_epoch: float):
        self.token_id = token_id
        self.owner_id = owner_id
        self.expires_epoch = expires_epoch

    def is_expired(self, now: float) -> bool:
        return now >= self.expires_epoch

    def matches(self, other_token) -> bool:
        if not isinstance(other_token, OwnershipToken):
            return False
        return self.token_id == other_token.token_id and self.owner_id == other_token.owner_id
'''

    orphan_reaper_ref = '''"""Orphaned handle scanner and reclaimer."""

class OrphanReaper:
    def __init__(self):
        pass

    def scan_and_reclaim(self, active_leases: dict, now: float) -> list[str]:
        expired_resources = []
        for rid, token in list(active_leases.items()):
            if token.is_expired(now):
                expired_resources.append(rid)
        return expired_resources
'''

    leased_resource_pool_ref = '''"""Leased resource pool coordinator."""

from src.ownership_token import OwnershipToken
from src.orphan_reaper import OrphanReaper

class UnauthorizedReleaseError(Exception):
    pass

class LeasedResourcePool:
    def __init__(self, resource_ids: list[str]):
        self.available = list(resource_ids)
        self.active_leases = {}
        self.reaper = OrphanReaper()

    def acquire(self, resource_id: str, owner_id: str, ttl_sec: float, now: float) -> OwnershipToken | None:
        if resource_id not in self.available:
            return None
        self.available.remove(resource_id)
        token = OwnershipToken(f"tok_{resource_id}_{owner_id}", owner_id, now + ttl_sec)
        self.active_leases[resource_id] = token
        return token

    def release(self, resource_id: str, token: OwnershipToken):
        current_token = self.active_leases.get(resource_id)
        if current_token is None or not current_token.matches(token):
            raise UnauthorizedReleaseError(f"Caller does not hold valid lease for resource '{resource_id}'")
        del self.active_leases[resource_id]
        self.available.append(resource_id)

    def trigger_reap(self, now: float) -> int:
        expired = self.reaper.scan_and_reclaim(self.active_leases, now)
        for rid in expired:
            del self.active_leases[rid]
            self.available.append(rid)
        return len(expired)

    def is_available(self, resource_id: str) -> bool:
        return resource_id in self.available
'''

    test_acceptance = '''"""Acceptance tests for resource lease acquisition, release, and reuse."""

from src.leased_resource_pool import LeasedResourcePool

def test_acquire_and_authorized_release():
    pool = LeasedResourcePool(["db_conn_1", "db_conn_2"])
    token = pool.acquire("db_conn_1", owner_id="worker_A", ttl_sec=10.0, now=1.0)
    assert token is not None
    assert pool.is_available("db_conn_1") is False

    # Authorized release restores resource
    pool.release("db_conn_1", token)
    assert pool.is_available("db_conn_1") is True

def test_orphan_reaper_reclaims_expired_leases():
    pool = LeasedResourcePool(["worker_slot_1"])
    pool.acquire("worker_slot_1", owner_id="worker_B", ttl_sec=5.0, now=10.0)
    assert pool.is_available("worker_slot_1") is False

    # At now=12.0 (< 15.0), not expired
    assert pool.trigger_reap(now=12.0) == 0
    assert pool.is_available("worker_slot_1") is False

    # At now=16.0 (>= 15.0), reaped!
    assert pool.trigger_reap(now=16.0) == 1
    assert pool.is_available("worker_slot_1") is True
'''

    test_invariants = '''"""Invariant tests for lease ownership security and unauthorized release rejection."""

import pytest
from src.ownership_token import OwnershipToken
from src.leased_resource_pool import LeasedResourcePool, UnauthorizedReleaseError

def test_unauthorized_token_release_rejected():
    pool = LeasedResourcePool(["gpu_1"])
    legit_token = pool.acquire("gpu_1", owner_id="tenant_1", ttl_sec=10.0, now=1.0)
    
    # Rogue caller presents foreign token
    fake_token = OwnershipToken("fake_tok", owner_id="rogue", expires_epoch=11.0)
    with pytest.raises(UnauthorizedReleaseError, match="Caller does not hold valid lease"):
        pool.release("gpu_1", fake_token)
    
    # Resource remains held by tenant_1
    assert pool.is_available("gpu_1") is False

def test_releasing_unacquired_resource_rejected():
    pool = LeasedResourcePool(["free_resource"])
    token = OwnershipToken("tok_free", "user_1", expires_epoch=5.0)
    with pytest.raises(UnauthorizedReleaseError):
        pool.release("free_resource", token)
'''

    diff_rec = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Resource management topology: leased_resource_pool -> (orphan_reaper, ownership_token)",
        cross_boundary_contracts="UnauthorizedReleaseError contract, OwnershipToken identity validation, OrphanReaper sweep protocol",
        state_concurrency_requirements="Lease ownership state tracking coordinated with temporal expiration reaper reclamation",
        expected_reasoning_horizon="Synchronizing lease ownership tokens, expiration check logic, and reaper sweep cleanup across 3 files",
        expected_non_local_failure_modes="Patching pool without token verification allows unauthorized handle releases; patching reaper alone leaves pool state inconsistent",
        why_int5_alone_insufficient="INT-5 localized trace only indicates UnauthorizedReleaseError assertion failure, inducing local bypass in pool that drops ownership token security",
        why_not_merely_more_tokens="Requires coordinating cryptographic ownership tokens, temporal lease expiration math, and orphan handle reaping across 3 files",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Lease-Based Resource Pool with Ownership Token Tracking and Orphan Reaper",
        tier=tier,
        domain_family=domain_family,
        description="Implement lease-based resource pool coordinator with cryptographic ownership tokens, unauthorized release protection, and orphan handle reaper.",
        acceptance_criteria=(
            "Resources are allocated under cryptographic ownership tokens and restored upon authorized release",
            "Expired unreleased leases are automatically reclaimed by periodic orphan reaper sweeps",
        ),
        invariant_criteria=(
            "Attempting to release a resource with an invalid or foreign token raises UnauthorizedReleaseError",
            "Resources with active leases cannot be stolen or released by unauthorized callers",
        ),
        initial_files={
            "src/ownership_token.py": ownership_token_init,
            "src/orphan_reaper.py": orphan_reaper_init,
            "src/leased_resource_pool.py": leased_resource_pool_init,
        },
        reference_solution={
            "src/ownership_token.py": ownership_token_ref,
            "src/orphan_reaper.py": orphan_reaper_ref,
            "src/leased_resource_pool.py": leased_resource_pool_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=("src/leased_resource_pool.py", "src/orphan_reaper.py", "src/ownership_token.py"),
    )


def build_candidate_29() -> CandidateTaskPackage:
    """Tier 2: Partitioned Store with Version Vector Concurrency & Conflict Rollback (4 files)."""
    task_id = "p8e-calibration-29"
    tier = "Tier 2"
    domain_family = "Distributed Concurrency & Version Vector Coordination"

    version_vector_init = '''"""Version vector causality tracker."""

class VersionVector:
    def __init__(self, clocks: dict[str, int] = None):
        self.clocks = dict(clocks or {})

    def increment(self, node_id: str):
        self.clocks[node_id] = self.clocks.get(node_id, 0) + 1

    def dominates(self, other) -> bool:
        # Defect: always returns True, failing to detect concurrent write conflicts
        return True

    def clone(self):
        return VersionVector(self.clocks)
'''

    partition_shard_init = '''"""Partition storage shard managing staged and committed entries."""

from src.version_vector import VersionVector

class PartitionShard:
    def __init__(self, shard_id: str):
        self.shard_id = shard_id
        self.committed = {}
        self.staged = {}

    def stage_write(self, tx_id: str, key: str, value: str, vector: VersionVector):
        # Defect: applies write directly to committed store instead of staging
        self.committed[key] = (value, vector)

    def commit_stage(self, tx_id: str):
        pass

    def rollback_stage(self, tx_id: str):
        pass

    def get(self, key: str):
        entry = self.committed.get(key)
        return entry[0] if entry else None
'''

    conflict_detector_init = '''"""Conflict detector checking version vector causality."""

from src.version_vector import VersionVector

class ConflictDetector:
    @staticmethod
    def detect_conflict(existing_vector: VersionVector, incoming_vector: VersionVector) -> bool:
        # Defect: never detects conflict
        return False
'''

    tx_coordinator_init = '''"""Transaction coordinator managing atomic write transactions across shards."""

from src.version_vector import VersionVector
from src.partition_shard import PartitionShard
from src.conflict_detector import ConflictDetector

class WriteConflictError(Exception):
    pass

class TransactionCoordinator:
    def __init__(self, shards: dict[str, PartitionShard]):
        self.shards = shards
        self.detector = ConflictDetector()

    def execute_transaction(self, tx_id: str, writes: list[tuple[str, str, str, VersionVector]]):
        # writes: list of (shard_id, key, value, incoming_vector)
        # Defect: does not validate conflicts or coordinate rollback on failure
        for shard_id, key, val, vec in writes:
            shard = self.shards[shard_id]
            shard.stage_write(tx_id, key, val, vec)
        return True
'''

    version_vector_ref = '''"""Version vector causality tracker."""

class VersionVector:
    def __init__(self, clocks: dict[str, int] = None):
        self.clocks = dict(clocks or {})

    def increment(self, node_id: str):
        self.clocks[node_id] = self.clocks.get(node_id, 0) + 1

    def dominates(self, other) -> bool:
        if not isinstance(other, VersionVector):
            return False
        greater_or_equal = True
        strictly_greater = False
        all_nodes = set(self.clocks.keys()) | set(other.clocks.keys())
        for n in all_nodes:
            c1 = self.clocks.get(n, 0)
            c2 = other.clocks.get(n, 0)
            if c1 < c2:
                greater_or_equal = False
            elif c1 > c2:
                strictly_greater = True
        return greater_or_equal and strictly_greater

    def concurrent_with(self, other) -> bool:
        return not self.dominates(other) and not other.dominates(self) and self.clocks != other.clocks

    def clone(self):
        return VersionVector(self.clocks)
'''

    partition_shard_ref = '''"""Partition storage shard managing staged and committed entries."""

from src.version_vector import VersionVector

class PartitionShard:
    def __init__(self, shard_id: str):
        self.shard_id = shard_id
        self.committed = {}
        self.staged = {}

    def stage_write(self, tx_id: str, key: str, value: str, vector: VersionVector):
        if tx_id not in self.staged:
            self.staged[tx_id] = []
        self.staged[tx_id].append((key, value, vector))

    def commit_stage(self, tx_id: str):
        if tx_id in self.staged:
            for key, value, vector in self.staged[tx_id]:
                self.committed[key] = (value, vector)
            del self.staged[tx_id]

    def rollback_stage(self, tx_id: str):
        if tx_id in self.staged:
            del self.staged[tx_id]

    def get(self, key: str):
        entry = self.committed.get(key)
        return entry[0] if entry else None

    def get_vector(self, key: str) -> VersionVector | None:
        entry = self.committed.get(key)
        return entry[1] if entry else None
'''

    conflict_detector_ref = '''"""Conflict detector checking version vector causality."""

from src.version_vector import VersionVector

class ConflictDetector:
    @staticmethod
    def detect_conflict(existing_vector: VersionVector | None, incoming_vector: VersionVector) -> bool:
        if existing_vector is None:
            return False
        # Conflict exists if existing does not dominate incoming AND incoming does not dominate existing
        return existing_vector.concurrent_with(incoming_vector) or existing_vector.dominates(incoming_vector)
'''

    tx_coordinator_ref = '''"""Transaction coordinator managing atomic write transactions across shards."""

from src.version_vector import VersionVector
from src.partition_shard import PartitionShard
from src.conflict_detector import ConflictDetector

class WriteConflictError(Exception):
    pass

class TransactionCoordinator:
    def __init__(self, shards: dict[str, PartitionShard]):
        self.shards = shards
        self.detector = ConflictDetector()

    def execute_transaction(self, tx_id: str, writes: list[tuple[str, str, str, VersionVector]]) -> bool:
        # Phase 1: Validate conflicts across all targets
        for shard_id, key, val, vec in writes:
            shard = self.shards[shard_id]
            curr_vec = shard.get_vector(key)
            if self.detector.detect_conflict(curr_vec, vec):
                raise WriteConflictError(f"Causality conflict on shard {shard_id}, key '{key}'")

        # Phase 2: Stage writes
        for shard_id, key, val, vec in writes:
            self.shards[shard_id].stage_write(tx_id, key, val, vec)

        # Phase 3: Commit all shards
        for shard_id, _, _, _ in writes:
            self.shards[shard_id].commit_stage(tx_id)

        return True

    def rollback_transaction(self, tx_id: str, shards_involved: list[str]):
        for sid in shards_involved:
            if sid in self.shards:
                self.shards[sid].rollback_stage(tx_id)
'''

    test_acceptance = '''"""Acceptance tests for multi-partition atomic write transaction commit."""

from src.version_vector import VersionVector
from src.partition_shard import PartitionShard
from src.transaction_coordinator import TransactionCoordinator

def test_atomic_multi_shard_transaction_commit():
    s1 = PartitionShard("s1")
    s2 = PartitionShard("s2")
    coord = TransactionCoordinator({"s1": s1, "s2": s2})

    v1 = VersionVector({"node_1": 1})
    v2 = VersionVector({"node_1": 1})

    # Uncommitted staged writes must be isolated and not visible via get()
    s1.stage_write("tx_staged", "pending_key", "secret", v1)
    assert s1.get("pending_key") is None

    writes = [
        ("s1", "account:1", "100", v1),
        ("s2", "account:2", "200", v2),
    ]

    assert coord.execute_transaction("tx_1", writes) is True
    assert s1.get("account:1") == "100"
    assert s2.get("account:2") == "200"

def test_sequential_vector_advancement():
    s = PartitionShard("s1")
    coord = TransactionCoordinator({"s1": s})

    v_init = VersionVector({"node_1": 1})
    coord.execute_transaction("tx_init", [("s1", "counter", "1", v_init)])

    # Monotonic update with incremented vector
    v_next = VersionVector({"node_1": 2})
    coord.execute_transaction("tx_update", [("s1", "counter", "2", v_next)])
    assert s.get("counter") == "2"
    assert s.get_vector("counter").clocks == {"node_1": 2}
'''

    test_invariants = '''"""Invariant tests for concurrency conflict detection and uncommitted rollback isolation."""

import pytest
from src.version_vector import VersionVector
from src.partition_shard import PartitionShard
from src.transaction_coordinator import TransactionCoordinator, WriteConflictError

def test_concurrent_divergent_writes_raise_write_conflict_error():
    s1 = PartitionShard("s1")
    coord = TransactionCoordinator({"s1": s1})

    v_base = VersionVector({"node_A": 1, "node_B": 1})
    coord.execute_transaction("tx_base", [("s1", "doc:1", "base_val", v_base)])

    # Concurrent write 1 from node A
    v_branch_a = VersionVector({"node_A": 2, "node_B": 1})
    coord.execute_transaction("tx_a", [("s1", "doc:1", "val_A", v_branch_a)])

    # Conflicting concurrent write from node B (does not dominate branch A)
    v_branch_b = VersionVector({"node_A": 1, "node_B": 2})
    with pytest.raises(WriteConflictError, match="Causality conflict"):
        coord.execute_transaction("tx_b", [("s1", "doc:1", "val_B", v_branch_b)])

    # State remains branch A value
    assert s1.get("doc:1") == "val_A"

def test_uncommitted_staged_writes_do_not_leak_on_rollback():
    s = PartitionShard("s1")
    v = VersionVector({"node_1": 1})
    s.stage_write("tx_aborted", "temp_key", "secret", v)
    s.rollback_stage("tx_aborted")
    
    assert s.get("temp_key") is None
    assert len(s.staged) == 0
'''

    diff_rec = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=4,
        relevant_modules_count=4,
        dependency_graph_characteristics="Coordinator star graph: transaction_coordinator -> (conflict_detector, partition_shard, version_vector)",
        cross_boundary_contracts="VersionVector causality comparison protocol, WriteConflictError schema, Shard staging lifecycle",
        state_concurrency_requirements="Multi-partition staged write buffers with version vector causality conflict detection and atomic rollback",
        expected_reasoning_horizon="Synchronizing vector clock dominance checks, partition write staging, atomic multi-shard commit, and conflict abort across 4 files",
        expected_non_local_failure_modes="Patching coordinator without staging applies partial dirty writes; patching shard without vector dominance checks accepts conflicting updates",
        why_int5_alone_insufficient="INT-5 localized traceback only shows WriteConflictError assertion failure, inducing local patch that skips vector causality validation",
        why_not_merely_more_tokens="Requires coordinating version vector causality mathematics, multi-partition atomic staging, and rollback isolation across 4 distinct modules",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Partitioned Key-Value Store with Multi-Version Vector Concurrency Control and Write-Conflict Rollback",
        tier=tier,
        domain_family=domain_family,
        description="Implement partitioned store coordinator with version vector clock causality, conflict detection, staged writes, and atomic commit/rollback.",
        acceptance_criteria=(
            "Transactions modifying multiple partition shards commit atomically across all targets",
            "Sequential updates with dominating version vectors advance state deterministically",
        ),
        invariant_criteria=(
            "Concurrent conflicting writes with non-dominating vectors are rejected with WriteConflictError",
            "Aborted or rolled-back transactions leave committed partition storage completely unmodified",
        ),
        initial_files={
            "src/version_vector.py": version_vector_init,
            "src/partition_shard.py": partition_shard_init,
            "src/conflict_detector.py": conflict_detector_init,
            "src/transaction_coordinator.py": tx_coordinator_init,
        },
        reference_solution={
            "src/version_vector.py": version_vector_ref,
            "src/partition_shard.py": partition_shard_ref,
            "src/conflict_detector.py": conflict_detector_ref,
            "src/transaction_coordinator.py": tx_coordinator_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=(
            "src/conflict_detector.py",
            "src/partition_shard.py",
            "src/transaction_coordinator.py",
            "src/version_vector.py",
        ),
    )


def build_candidate_30() -> CandidateTaskPackage:
    """Tier 2: Hierarchical Topic Subscription Tree with Wildcard Matching & Dead-Letter Spillover (4 files)."""
    task_id = "p8e-calibration-30"
    tier = "Tier 2"
    domain_family = "Pub-Sub Messaging & Hierarchical Topic Trees"

    topic_path_init = '''"""Topic path parser and segment validator."""

class TopicPath:
    @staticmethod
    def split_path(path: str) -> list[str]:
        return path.strip("/").split("/")

    @staticmethod
    def matches(pattern: str, published_topic: str) -> bool:
        # Defect: only checks exact equality, ignoring wildcards
        return pattern == published_topic
'''

    topic_tree_init = '''"""Trie node router for topic patterns."""

from src.topic_path import TopicPath

class TopicTree:
    def __init__(self):
        self.subscribers = {}

    def subscribe(self, pattern: str, sub_id: str):
        if pattern not in self.subscribers:
            self.subscribers[pattern] = []
        self.subscribers[pattern].append(sub_id)

    def find_subscribers(self, published_topic: str) -> list[str]:
        # Defect: flat exact-match dictionary lookup
        return self.subscribers.get(published_topic, [])
'''

    dead_letter_spillover_init = '''"""Dead-letter spillover buffer for unroutable messages."""

class DeadLetterSpillover:
    def __init__(self):
        self.dropped_count = 0
        self.dead_letters = []

    def record_dead_letter(self, topic: str, payload: dict, reason: str):
        # Defect: drops message without retaining payload
        self.dropped_count += 1
'''

    pubsub_dispatcher_init = '''"""Message dispatcher routing topic events."""

from src.topic_tree import TopicTree
from src.dead_letter_spillover import DeadLetterSpillover

class PubSubDispatcher:
    def __init__(self):
        self.tree = TopicTree()
        self.dlq = DeadLetterSpillover()
        self.deliveries = {}

    def subscribe(self, pattern: str, sub_id: str):
        self.tree.subscribe(pattern, sub_id)
        if sub_id not in self.deliveries:
            self.deliveries[sub_id] = []

    def publish(self, topic: str, payload: dict) -> int:
        subs = self.tree.find_subscribers(topic)
        # Defect: does not route to DLQ when no subscribers matched
        for s in subs:
            self.deliveries[s].append((topic, payload))
        return len(subs)
'''

    topic_path_ref = '''"""Topic path parser and segment validator."""

class TopicPath:
    @staticmethod
    def split_path(path: str) -> list[str]:
        return [s for s in path.strip("/").split("/") if s]

    @classmethod
    def matches(cls, pattern: str, published_topic: str) -> bool:
        pat_parts = cls.split_path(pattern)
        top_parts = cls.split_path(published_topic)

        p_idx = 0
        t_idx = 0
        p_len = len(pat_parts)
        t_len = len(top_parts)

        while p_idx < p_len and t_idx < t_len:
            curr_p = pat_parts[p_idx]
            if curr_p == "#":
                # Multi-level wildcard matches everything to end
                return True
            if curr_p == "+" or curr_p == top_parts[t_idx]:
                p_idx += 1
                t_idx += 1
            else:
                return False

        if p_idx < p_len and pat_parts[p_idx] == "#":
            return True

        return p_idx == p_len and t_idx == t_len
'''

    topic_tree_ref = '''"""Trie node router for topic patterns."""

from src.topic_path import TopicPath

class TopicTree:
    def __init__(self):
        self.patterns = {}

    def subscribe(self, pattern: str, sub_id: str):
        if pattern not in self.patterns:
            self.patterns[pattern] = []
        if sub_id not in self.patterns[pattern]:
            self.patterns[pattern].append(sub_id)

    def find_subscribers(self, published_topic: str) -> list[str]:
        matched = []
        for pattern, subs in self.patterns.items():
            if TopicPath.matches(pattern, published_topic):
                for s in subs:
                    if s not in matched:
                        matched.append(s)
        return matched
'''

    dead_letter_spillover_ref = '''"""Dead-letter spillover buffer for unroutable messages."""

class DeadLetterSpillover:
    def __init__(self):
        self.dead_letters = []

    def record_dead_letter(self, topic: str, payload: dict, reason: str):
        self.dead_letters.append({
            "topic": topic,
            "payload": payload,
            "reason": reason,
        })

    def total_count(self) -> int:
        return len(self.dead_letters)
'''

    pubsub_dispatcher_ref = '''"""Message dispatcher routing topic events."""

from src.topic_tree import TopicTree
from src.dead_letter_spillover import DeadLetterSpillover

class PubSubDispatcher:
    def __init__(self):
        self.tree = TopicTree()
        self.dlq = DeadLetterSpillover()
        self.deliveries = {}

    def subscribe(self, pattern: str, sub_id: str):
        self.tree.subscribe(pattern, sub_id)
        if sub_id not in self.deliveries:
            self.deliveries[sub_id] = []

    def publish(self, topic: str, payload: dict) -> int:
        subs = self.tree.find_subscribers(topic)
        if not subs:
            self.dlq.record_dead_letter(topic, payload, "NO_MATCHING_SUBSCRIBERS")
            return 0

        for s in subs:
            self.deliveries[s].append((topic, payload))
        return len(subs)

    def get_messages(self, sub_id: str) -> list:
        return self.deliveries.get(sub_id, [])
'''

    test_acceptance = '''"""Acceptance tests for hierarchical topic wildcard matching and delivery."""

from src.pubsub_dispatcher import PubSubDispatcher

def test_multi_level_wildcard_matching():
    dispatcher = PubSubDispatcher()
    dispatcher.subscribe("sensors/#", "sub_all_sensors")
    dispatcher.subscribe("sensors/us/+", "sub_us_devices")

    p1 = {"temp": 72.5}
    p2 = {"temp": 80.0}

    assert dispatcher.publish("sensors/us/temp_1", p1) == 2
    assert dispatcher.publish("sensors/eu/frankfurt/pressure", p2) == 1

    all_msgs = dispatcher.get_messages("sub_all_sensors")
    assert len(all_msgs) == 2
    assert all_msgs[0][1] == p1
    assert all_msgs[1][1] == p2

    us_msgs = dispatcher.get_messages("sub_us_devices")
    assert len(us_msgs) == 1
    assert us_msgs[0][1] == p1

def test_single_level_wildcard_exact_depth():
    dispatcher = PubSubDispatcher()
    dispatcher.subscribe("logs/+/error", "err_sub")

    # logs/app/error matches (depth 3)
    assert dispatcher.publish("logs/app/error", {"msg": "crash"}) == 1
    
    # logs/app/db/error does NOT match + (depth 4)
    assert dispatcher.publish("logs/app/db/error", {"msg": "timeout"}) == 0
'''

    test_invariants = '''"""Invariant tests for unroutable message dead-letter quarantine isolation."""

from src.pubsub_dispatcher import PubSubDispatcher

def test_unroutable_messages_routed_to_dead_letter_queue():
    dispatcher = PubSubDispatcher()
    dispatcher.subscribe("telemetry/metrics", "sub1")

    # Publish to unrouted topic
    orphan_payload = {"alert": "cpu_high"}
    count = dispatcher.publish("unregistered/path/alert", orphan_payload)
    assert count == 0

    assert dispatcher.dlq.total_count() == 1
    record = dispatcher.dlq.dead_letters[0]
    assert record["topic"] == "unregistered/path/alert"
    assert record["payload"] == orphan_payload
    assert record["reason"] == "NO_MATCHING_SUBSCRIBERS"

def test_clean_subscriber_isolation():
    dispatcher = PubSubDispatcher()
    dispatcher.subscribe("orders/+", "orders_sub")
    dispatcher.publish("billing/invoice", {"amount": 50})

    assert len(dispatcher.get_messages("orders_sub")) == 0
    assert dispatcher.dlq.total_count() == 1
'''

    diff_rec = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=4,
        relevant_modules_count=4,
        dependency_graph_characteristics="Hierarchical routing topology: pubsub_dispatcher -> (topic_tree -> topic_path, dead_letter_spillover)",
        cross_boundary_contracts="Wildcard pattern matching schema, DeadLetterSpillover record contract, Delivery registry interface",
        state_concurrency_requirements="Subscription trie indexing with single-level/multi-level pattern matching and dead-letter queue isolation",
        expected_reasoning_horizon="Synchronizing topic path segment tokens, trie pattern traversal, delivery multiplexing, and dead-letter quarantine across 4 files",
        expected_non_local_failure_modes="Patching dispatcher alone drops wildcard subscribers; patching topic path alone drops dead-letter retention on unmatched topics",
        why_int5_alone_insufficient="INT-5 localized traceback only shows assertion failure on message count, prompting a naive wildcard bypass that fails hierarchical path segmentation",
        why_not_merely_more_tokens="Requires coordinating wildcard path parsing, trie pattern subscription lookup, and unroutable message spillover across 4 files",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Hierarchical Topic Subscription Tree with Wildcard Matching and Dead-Letter Queue Spillover",
        tier=tier,
        domain_family=domain_family,
        description="Implement hierarchical topic subscription router with single/multi-level wildcard matching and dead-letter spillover isolation.",
        acceptance_criteria=(
            "Messages published to hierarchical topic paths are delivered to matching exact and wildcard subscribers",
            "Multi-level wildcards (#) and single-level wildcards (+) match respective path segment depths accurately",
        ),
        invariant_criteria=(
            "Messages published to unroutable topic paths with no matching subscribers are quarantined in the dead-letter queue",
            "Subscribers are strictly isolated from messages published to non-matching topic hierarchies",
        ),
        initial_files={
            "src/topic_path.py": topic_path_init,
            "src/topic_tree.py": topic_tree_init,
            "src/dead_letter_spillover.py": dead_letter_spillover_init,
            "src/pubsub_dispatcher.py": pubsub_dispatcher_init,
        },
        reference_solution={
            "src/topic_path.py": topic_path_ref,
            "src/topic_tree.py": topic_tree_ref,
            "src/dead_letter_spillover.py": dead_letter_spillover_ref,
            "src/pubsub_dispatcher.py": pubsub_dispatcher_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=(
            "src/dead_letter_spillover.py",
            "src/pubsub_dispatcher.py",
            "src/topic_path.py",
            "src/topic_tree.py",
        ),
    )


def save_candidate_to_disk(package: CandidateTaskPackage, base_dir: str):
    cand_dir = os.path.join(base_dir, package.task_id)
    ws_dir = os.path.join(cand_dir, "workspace")
    oracle_dir = os.path.join(cand_dir, "oracle")

    os.makedirs(cand_dir, exist_ok=True)
    os.makedirs(ws_dir, exist_ok=True)
    os.makedirs(oracle_dir, exist_ok=True)

    spec_dict = package.to_manifest_dict()
    with open(os.path.join(cand_dir, "task_spec.json"), "w", encoding="utf-8") as f:
        json.dump(spec_dict, f, indent=2)

    with open(os.path.join(cand_dir, "difficulty_record.json"), "w", encoding="utf-8") as f:
        json.dump(package.difficulty_record.to_dict(), f, indent=2)

    for rel_path, content in package.initial_files.items():
        dest = os.path.join(ws_dir, rel_path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(content)

    tests_dir = os.path.join(ws_dir, "tests")
    os.makedirs(tests_dir, exist_ok=True)
    with open(os.path.join(tests_dir, "test_acceptance.py"), "w", encoding="utf-8") as f:
        f.write(package.test_acceptance_code)
    with open(os.path.join(tests_dir, "test_invariants.py"), "w", encoding="utf-8") as f:
        f.write(package.test_invariants_code)

    for rel_path, content in package.reference_solution.items():
        dest = os.path.join(oracle_dir, rel_path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(content)

    print(f"Saved candidate {package.task_id} to {cand_dir}")


def get_all_batch5_candidates() -> list[CandidateTaskPackage]:
    return [
        build_candidate_25(),
        build_candidate_26(),
        build_candidate_27(),
        build_candidate_28(),
        build_candidate_29(),
        build_candidate_30(),
    ]


def main():
    base_dir = "scratch/phase8e_authoring/candidates"
    cands = get_all_batch5_candidates()
    manifest = {
        "manifest_version": "1.0.0-Phase8E.5",
        "description": "Batch 5 calibration candidates (p8e-calibration-25 to 30)",
        "candidates": {},
    }
    for c in cands:
        save_candidate_to_disk(c, base_dir)
        manifest["candidates"][c.task_id] = c.to_manifest_dict()

    manifest_path = "scratch/phase8e_authoring/manifests/batch5_candidates_manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"Saved batch 5 manifest to {manifest_path}")


if __name__ == "__main__":
    main()
