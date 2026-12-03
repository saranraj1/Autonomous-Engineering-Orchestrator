"""Batch-4 Calibration Candidate Builder for Phase 8E.4.

Constructs 6 new calibration candidates:
- Tier 1: p8e-calibration-19 (Network Frame Decoder with CRC-32 & Stream Reassembly)
- Tier 1: p8e-calibration-20 (Sliding-Window Rate Limiter with Burst Token Reservoir)
- Tier 2: p8e-calibration-21 (Priority Task Queue with Exponential Backoff & Dead-Letter Isolation)
- Tier 2: p8e-calibration-22 (Write-Through Cache with Single-Flight Stampede Mutex & TTL)
- Tier 3: p8e-calibration-23 (LSM-Tree Memtable Compaction with WAL Recovery)
- Tier 3: p8e-calibration-24 (Hierarchical Workflow State Machine with Fork-Join Sync)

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


def build_candidate_19() -> CandidateTaskPackage:
    """Tier 1: Length-Prefixed Binary Frame Decoder with CRC-32 & Stream Reassembly (3 files)."""
    task_id = "p8e-calibration-19"
    tier = "Tier 1"
    domain_family = "Network Protocols & Frame Parsing"

    crc_verifier_init = '''"""CRC-32 checksum calculation and verification."""

class CRCVerifier:
    @staticmethod
    def calculate_crc(data: bytes) -> int:
        # Defect: uses dummy sum instead of proper CRC-32
        return sum(data) & 0xFFFFFFFF

    @staticmethod
    def verify(data: bytes, expected_crc: int) -> bool:
        # Defect: always returns True, failing to detect corruption
        return True
'''

    frame_decoder_init = '''"""Binary frame decoder for length-prefixed protocol frames."""

from src.crc_verifier import CRCVerifier

class FrameDecodeError(Exception):
    pass

class Frame:
    def __init__(self, stream_id: int, payload_type: int, payload: bytes):
        self.stream_id = stream_id
        self.payload_type = payload_type
        self.payload = payload

class FrameDecoder:
    MAGIC = b"\\xAA\\x55"

    @classmethod
    def decode_one(cls, buf: bytes) -> tuple[Frame | None, int]:
        # Defect: assumes fixed 4-byte payload and does not verify CRC
        if len(buf) < 10:
            return None, 0
        if buf[:2] != cls.MAGIC:
            raise FrameDecodeError("Invalid frame magic")
        
        # Hardcodes payload length to 4
        stream_id = int.from_bytes(buf[2:4], "big")
        ptype = buf[4]
        payload = buf[5:9]
        return Frame(stream_id, ptype, payload), 9
'''

    stream_session_init = '''"""Stream session reassembling fragmented frame buffers."""

from src.frame_decoder import FrameDecoder, Frame

class StreamSession:
    def __init__(self):
        self._buffer = bytearray()

    def feed_bytes(self, chunk: bytes) -> list[Frame]:
        # Defect: discards existing buffer on every chunk instead of accumulating
        self._buffer = bytearray(chunk)
        frames = []
        frame, consumed = FrameDecoder.decode_one(bytes(self._buffer))
        if frame:
            frames.append(frame)
        return frames
'''

    crc_verifier_ref = '''"""CRC-32 checksum calculation and verification."""

import zlib

class CRCVerifier:
    @staticmethod
    def calculate_crc(data: bytes) -> int:
        return zlib.crc32(data) & 0xFFFFFFFF

    @staticmethod
    def verify(data: bytes, expected_crc: int) -> bool:
        return (zlib.crc32(data) & 0xFFFFFFFF) == expected_crc
'''

    frame_decoder_ref = '''"""Binary frame decoder for length-prefixed protocol frames."""

from src.crc_verifier import CRCVerifier

class FrameDecodeError(Exception):
    pass

class FrameCorruptionError(FrameDecodeError):
    pass

class FrameBoundsError(FrameDecodeError):
    pass

class Frame:
    def __init__(self, stream_id: int, payload_type: int, payload: bytes):
        self.stream_id = stream_id
        self.payload_type = payload_type
        self.payload = payload

    def __eq__(self, other):
        if not isinstance(other, Frame):
            return False
        return (self.stream_id == other.stream_id and 
                self.payload_type == other.payload_type and 
                self.payload == other.payload)

class FrameDecoder:
    MAGIC = b"\\xAA\\x55"
    MAX_PAYLOAD = 65535
    HEADER_SIZE = 7  # 2 magic + 2 stream_id + 1 type + 2 length
    CRC_SIZE = 4

    @classmethod
    def decode_one(cls, buf: bytes) -> tuple[Frame | None, int]:
        if len(buf) < cls.HEADER_SIZE + cls.CRC_SIZE:
            return None, 0
        if buf[:2] != cls.MAGIC:
            raise FrameDecodeError("Invalid frame magic prefix")
        
        stream_id = int.from_bytes(buf[2:4], "big")
        ptype = buf[4]
        payload_len = int.from_bytes(buf[5:7], "big")

        if payload_len > cls.MAX_PAYLOAD:
            raise FrameBoundsError(f"Payload length {payload_len} exceeds max {cls.MAX_PAYLOAD}")

        total_frame_len = cls.HEADER_SIZE + payload_len + cls.CRC_SIZE
        if len(buf) < total_frame_len:
            # Need more bytes
            return None, 0

        payload = buf[cls.HEADER_SIZE : cls.HEADER_SIZE + payload_len]
        expected_crc = int.from_bytes(buf[cls.HEADER_SIZE + payload_len : total_frame_len], "big")

        # CRC covers header fields (stream_id, ptype, payload_len) + payload
        crc_data = buf[2 : cls.HEADER_SIZE + payload_len]
        if not CRCVerifier.verify(crc_data, expected_crc):
            raise FrameCorruptionError("Frame CRC-32 checksum mismatch")

        return Frame(stream_id, ptype, payload), total_frame_len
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

import zlib
from src.stream_session import StreamSession
from src.frame_decoder import FrameDecoder

def make_raw_frame(stream_id: int, ptype: int, payload: bytes) -> bytes:
    magic = b"\\xAA\\x55"
    sid = stream_id.to_bytes(2, "big")
    t = bytes([ptype])
    length = len(payload).to_bytes(2, "big")
    crc_data = sid + t + length + payload
    crc = zlib.crc32(crc_data).to_bytes(4, "big")
    return magic + sid + t + length + payload + crc

def test_single_frame_decode():
    session = StreamSession()
    raw = make_raw_frame(101, 1, b"ping_message")
    frames = session.feed_bytes(raw)
    assert len(frames) == 1
    assert frames[0].stream_id == 101
    assert frames[0].payload_type == 1
    assert frames[0].payload == b"ping_message"
    assert session.buffered_bytes_count() == 0

def test_chunked_fragmented_stream_reassembly():
    session = StreamSession()
    raw = make_raw_frame(202, 2, b"hello_fragmented_network_payload")
    
    # Send in 3 arbitrary slices
    chunk1 = raw[:5]
    chunk2 = raw[5:18]
    chunk3 = raw[18:]
    
    assert session.feed_bytes(chunk1) == []
    assert session.feed_bytes(chunk2) == []
    frames = session.feed_bytes(chunk3)
    assert len(frames) == 1
    assert frames[0].stream_id == 202
    assert frames[0].payload == b"hello_fragmented_network_payload"
'''

    test_invariants = '''"""Invariant tests for CRC corruption and frame bounds rejection."""

import pytest
import zlib
from src.stream_session import StreamSession
from src.frame_decoder import FrameCorruptionError, FrameBoundsError

def test_corrupted_crc_raises_frame_corruption_error():
    session = StreamSession()
    magic = b"\\xAA\\x55"
    sid = (1).to_bytes(2, "big")
    t = bytes([1])
    length = (4).to_bytes(2, "big")
    payload = b"test"
    bad_crc = (9999999).to_bytes(4, "big")
    corrupt_frame = magic + sid + t + length + payload + bad_crc
    
    with pytest.raises(FrameCorruptionError, match="CRC-32 checksum mismatch"):
        session.feed_bytes(corrupt_frame)

def test_oversized_payload_header_rejected():
    session = StreamSession()
    magic = b"\\xAA\\x55"
    sid = (1).to_bytes(2, "big")
    t = bytes([1])
    length = (70000).to_bytes(2, "big")  # 70000 > 65535
    corrupt_header = magic + sid + t + length + b"\\x00" * 10
    
    with pytest.raises(FrameBoundsError, match="exceeds max"):
        session.feed_bytes(corrupt_header)
'''

    diff_rec = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Hierarchical decoding graph: stream_session -> frame_decoder -> crc_verifier",
        cross_boundary_contracts="Frame dataclass, CRC-32 byte slice checksum contract, chunk buffer offset slicing",
        state_concurrency_requirements="Stream buffer accumulator maintaining partial frame state across chunk feed calls",
        expected_reasoning_horizon="Synchronizing length-prefixed header unpacking, CRC checksum verification, and buffer offset slicing across 3 files",
        expected_non_local_failure_modes="Patching frame decoder alone fails because session drops buffer chunks; patching session alone fails on corrupted CRC validation",
        why_int5_alone_insufficient="INT-5 localized traceback only shows FrameDecodeError or IndexError in decoder, inducing local hack that breaks streaming chunk accumulation",
        why_not_merely_more_tokens="Requires coordinating binary wire format, cryptographic checksum verification, and stateful byte buffer reassembly across 3 files",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Length-Prefixed Binary Frame Decoder with CRC-32 and Stream Reassembly",
        tier=tier,
        domain_family=domain_family,
        description="Implement length-prefixed binary frame decoder with CRC-32 checksum verification and fragmented stream reassembly.",
        acceptance_criteria=(
            "Complete binary frames decode into typed Frame instances with matching stream ID and payload",
            "Fragmented incoming byte streams across chunk boundaries are accurately reassembled",
        ),
        invariant_criteria=(
            "Corrupted frame payloads with invalid CRC-32 checksums are rejected with FrameCorruptionError",
            "Oversized frames exceeding maximum configured payload bounds are rejected with FrameBoundsError",
        ),
        initial_files={
            "src/crc_verifier.py": crc_verifier_init,
            "src/frame_decoder.py": frame_decoder_init,
            "src/stream_session.py": stream_session_init,
        },
        reference_solution={
            "src/crc_verifier.py": crc_verifier_ref,
            "src/frame_decoder.py": frame_decoder_ref,
            "src/stream_session.py": stream_session_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=("src/crc_verifier.py", "src/frame_decoder.py", "src/stream_session.py"),
    )


def build_candidate_20() -> CandidateTaskPackage:
    """Tier 1: Sliding-Window Rate Limiter with Burst Token Reservoir (3 files)."""
    task_id = "p8e-calibration-20"
    tier = "Tier 1"
    domain_family = "Rate Limiting & Traffic Shaping"

    token_reservoir_init = '''"""Token reservoir tracking burst capacity."""

class TokenReservoir:
    def __init__(self, capacity: int, refill_rate_per_sec: float):
        self.capacity = capacity
        self.refill_rate = refill_rate_per_sec
        self.tokens = capacity
        self.last_update = 0.0

    def update_and_get_tokens(self, now: float) -> int:
        # Defect: never replenishes tokens based on elapsed time
        return self.tokens

    def consume_token(self) -> bool:
        if self.tokens > 0:
            self.tokens -= 1
            return True
        return False
'''

    sliding_log_init = '''"""Timestamp log for sliding window calculation."""

class SlidingLog:
    def __init__(self, window_seconds: float):
        self.window_seconds = window_seconds
        self.timestamps = []

    def record_hit(self, now: float):
        self.timestamps.append(now)

    def count_hits(self, now: float) -> int:
        # Defect: does not prune older timestamps outside window
        return len(self.timestamps)
'''

    rate_limiter_facade_init = '''"""Rate limiter facade evaluating request decisions."""

from src.sliding_log import SlidingLog
from src.token_reservoir import TokenReservoir

class RateLimitDecision:
    def __init__(self, allowed: bool, retry_after: float = 0.0):
        self.allowed = allowed
        self.retry_after = retry_after

class RateLimiterFacade:
    def __init__(self, max_requests: int, window_sec: float, burst_capacity: int):
        self.max_requests = max_requests
        self.window_sec = window_sec
        self.log = SlidingLog(window_sec)
        self.reservoir = TokenReservoir(burst_capacity, refill_rate_per_sec=1.0)

    def allow_request(self, now: float) -> RateLimitDecision:
        # Defect: allows request if reservoir has tokens OR window is under max
        hits = self.log.count_hits(now)
        if hits < self.max_requests:
            self.log.record_hit(now)
            return RateLimitDecision(allowed=True)
        if self.reservoir.consume_token():
            self.log.record_hit(now)
            return RateLimitDecision(allowed=True)
        return RateLimitDecision(allowed=False, retry_after=1.0)
'''

    token_reservoir_ref = '''"""Token reservoir tracking burst capacity."""

class TokenReservoir:
    def __init__(self, capacity: int, refill_rate_per_sec: float):
        self.capacity = capacity
        self.refill_rate = refill_rate_per_sec
        self.tokens = float(capacity)
        self.last_update = 0.0

    def update_and_get_tokens(self, now: float) -> float:
        if self.last_update > 0.0:
            elapsed = now - self.last_update
            if elapsed > 0:
                self.tokens = min(float(self.capacity), self.tokens + elapsed * self.refill_rate)
        self.last_update = now
        return self.tokens

    def consume_token(self, now: float) -> bool:
        self.update_and_get_tokens(now)
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True
        return False
'''

    sliding_log_ref = '''"""Timestamp log for sliding window calculation."""

class SlidingLog:
    def __init__(self, window_seconds: float):
        self.window_seconds = window_seconds
        self.timestamps = []

    def record_hit(self, now: float):
        self.timestamps.append(now)

    def prune_and_count(self, now: float) -> int:
        cutoff = now - self.window_seconds
        self.timestamps = [t for t in self.timestamps if t >= cutoff]
        return len(self.timestamps)

    def oldest_hit(self) -> float | None:
        return self.timestamps[0] if self.timestamps else None
'''

    rate_limiter_facade_ref = '''"""Rate limiter facade evaluating request decisions."""

from src.sliding_log import SlidingLog
from src.token_reservoir import TokenReservoir

class RateLimitDecision:
    def __init__(self, allowed: bool, retry_after: float = 0.0):
        self.allowed = allowed
        self.retry_after = retry_after

class RateLimiterFacade:
    def __init__(self, max_requests: int, window_sec: float, burst_capacity: int):
        self.max_requests = max_requests
        self.window_sec = window_sec
        self.log = SlidingLog(window_sec)
        self.reservoir = TokenReservoir(burst_capacity, refill_rate_per_sec=1.0)

    def allow_request(self, now: float) -> RateLimitDecision:
        active_hits = self.log.prune_and_count(now)
        if active_hits < self.max_requests:
            self.log.record_hit(now)
            return RateLimitDecision(allowed=True, retry_after=0.0)

        # Base rate exceeded -> check burst reservoir
        if self.reservoir.consume_token(now):
            self.log.record_hit(now)
            return RateLimitDecision(allowed=True, retry_after=0.0)

        # Throttled -> compute exact retry after
        oldest = self.log.oldest_hit()
        retry_after = max(0.1, (oldest + self.window_sec) - now) if oldest is not None else 1.0
        return RateLimitDecision(allowed=False, retry_after=round(retry_after, 2))
'''

    test_acceptance = '''"""Acceptance tests for sliding window rate limiter and burst capacity."""

from src.rate_limiter_facade import RateLimiterFacade

def test_requests_within_rate_limit_allowed():
    limiter = RateLimiterFacade(max_requests=3, window_sec=10.0, burst_capacity=2)
    assert limiter.allow_request(now=1.0).allowed is True
    assert limiter.allow_request(now=2.0).allowed is True
    assert limiter.allow_request(now=3.0).allowed is True

def test_burst_capacity_allows_transient_spike():
    limiter = RateLimiterFacade(max_requests=2, window_sec=10.0, burst_capacity=2)
    # First 2 allowed under regular limit
    assert limiter.allow_request(now=1.0).allowed is True
    assert limiter.allow_request(now=1.1).allowed is True
    
    # Next 2 allowed via burst reservoir
    assert limiter.allow_request(now=1.2).allowed is True
    assert limiter.allow_request(now=1.3).allowed is True
    
    # 5th request throttled with retry_after
    dec = limiter.allow_request(now=1.4)
    assert dec.allowed is False
    assert dec.retry_after > 0.0
'''

    test_invariants = '''"""Invariant tests for rate limit throttling and window expiration."""

from src.rate_limiter_facade import RateLimiterFacade

def test_sustained_overload_is_throttled_with_accurate_retry_after():
    limiter = RateLimiterFacade(max_requests=2, window_sec=5.0, burst_capacity=1)
    limiter.allow_request(now=1.0)
    limiter.allow_request(now=2.0)
    limiter.allow_request(now=2.1) # consumes burst
    
    dec = limiter.allow_request(now=2.2)
    assert dec.allowed is False
    # Oldest was 1.0, window is 5.0 -> retry after ~ 3.8s
    assert 3.5 <= dec.retry_after <= 4.0

def test_window_expiration_restores_capacity():
    limiter = RateLimiterFacade(max_requests=1, window_sec=3.0, burst_capacity=0)
    assert limiter.allow_request(now=1.0).allowed is True
    assert limiter.allow_request(now=2.0).allowed is False
    
    # At now=4.1 (> 1.0 + 3.0), capacity restored
    assert limiter.allow_request(now=4.1).allowed is True
'''

    diff_rec = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Traffic control pipeline: rate_limiter_facade -> (sliding_log, token_reservoir)",
        cross_boundary_contracts="RateLimitDecision dataclass, TokenReservoir replenishment contract, SlidingLog timestamp pruning",
        state_concurrency_requirements="Time-sliding window history pruning coordinated with continuous token replenishment math",
        expected_reasoning_horizon="Reconciling timestamp window pruning, dynamic burst token replenishment, and retry-after calculation across 3 files",
        expected_non_local_failure_modes="Patching facade without timestamp pruning in sliding log causes memory bloat; patching reservoir without elapsed time logic leaks burst capacity",
        why_int5_alone_insufficient="INT-5 localized trace only indicates assertion failure in RateLimitDecision.allowed, prompting naive bypass that breaks token reservoir mathematics",
        why_not_merely_more_tokens="Requires coordinating sliding timestamp arrays, continuous token refill equations, and multi-tier throttle decisions across 3 files",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Sliding-Window Rate Limiter with Burst Token Reservoir",
        tier=tier,
        domain_family=domain_family,
        description="Implement sliding-window rate limiter with continuous burst token replenishment and accurate retry-after calculation.",
        acceptance_criteria=(
            "Requests within configured window limit are allowed",
            "Transient bursts beyond base window limit are accommodated up to burst reservoir capacity",
        ),
        invariant_criteria=(
            "Excess sustained traffic beyond window and burst limits is throttled with accurate retry_after header",
            "Expired timestamps outside sliding window are deterministically pruned",
        ),
        initial_files={
            "src/token_reservoir.py": token_reservoir_init,
            "src/sliding_log.py": sliding_log_init,
            "src/rate_limiter_facade.py": rate_limiter_facade_init,
        },
        reference_solution={
            "src/token_reservoir.py": token_reservoir_ref,
            "src/sliding_log.py": sliding_log_ref,
            "src/rate_limiter_facade.py": rate_limiter_facade_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=("src/rate_limiter_facade.py", "src/sliding_log.py", "src/token_reservoir.py"),
    )


def build_candidate_21() -> CandidateTaskPackage:
    """Tier 2: Priority Task Queue with Exponential Retry Backoff & Dead-Letter Isolation (4 files)."""
    task_id = "p8e-calibration-21"
    tier = "Tier 2"
    domain_family = "Asynchronous Task Queues & Schedulers"

    task_envelope_init = '''"""Task envelope encapsulating task payload and lifecycle state."""

class TaskState:
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    DEAD_LETTER = "DEAD_LETTER"

class TaskEnvelope:
    def __init__(self, task_id: str, priority: int, payload: dict, max_retries: int = 3):
        self.task_id = task_id
        self.priority = priority
        self.payload = payload
        self.max_retries = max_retries
        self.attempts = 0
        self.state = TaskState.PENDING
        self.next_run_epoch = 0.0

    def record_failure(self):
        # Defect: fails to increment attempt counter
        pass
'''

    priority_heap_init = '''"""Priority heap storage ordering tasks."""

import heapq

class PriorityHeap:
    def __init__(self):
        self._heap = []

    def push(self, task):
        # Defect: orders with min-heap on priority (lower priority popped first)
        heapq.heappush(self._heap, (task.priority, task.next_run_epoch, task))

    def pop_ready(self, now: float):
        if not self._heap:
            return None
        # Defect: does not verify next_run_epoch <= now
        _, _, task = heapq.heappop(self._heap)
        return task
'''

    retry_backoff_policy_init = '''"""Exponential retry backoff calculation."""

class RetryBackoffPolicy:
    def __init__(self, base_delay_sec: float = 1.0, max_delay_sec: float = 30.0):
        self.base_delay = base_delay_sec
        self.max_delay = max_delay_sec

    def calculate_delay(self, attempts: int) -> float:
        # Defect: returns fixed 0.0 delay
        return 0.0
'''

    queue_dispatcher_init = '''"""Task queue dispatcher managing worker dispatch and dead-lettering."""

from src.task_envelope import TaskEnvelope, TaskState
from src.priority_heap import PriorityHeap
from src.retry_backoff_policy import RetryBackoffPolicy

class QueueDispatcher:
    def __init__(self):
        self.heap = PriorityHeap()
        self.backoff_policy = RetryBackoffPolicy()
        self.dead_letter_queue = []

    def enqueue(self, task: TaskEnvelope, now: float):
        task.next_run_epoch = now
        self.heap.push(task)

    def dispatch_next(self, now: float) -> TaskEnvelope | None:
        return self.heap.pop_ready(now)

    def handle_task_failure(self, task: TaskEnvelope, now: float):
        # Defect: deletes failed tasks immediately rather than checking max retries
        pass
'''

    task_envelope_ref = '''"""Task envelope encapsulating task payload and lifecycle state."""

class TaskState:
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    DEAD_LETTER = "DEAD_LETTER"

class TaskEnvelope:
    def __init__(self, task_id: str, priority: int, payload: dict, max_retries: int = 3):
        self.task_id = task_id
        self.priority = priority
        self.payload = payload
        self.max_retries = max_retries
        self.attempts = 0
        self.state = TaskState.PENDING
        self.next_run_epoch = 0.0

    def record_failure(self):
        self.attempts += 1

    def is_exhausted(self) -> bool:
        return self.attempts >= self.max_retries
'''

    priority_heap_ref = '''"""Priority heap storage ordering tasks."""

import heapq

class PriorityHeap:
    def __init__(self):
        self._heap = []
        self._counter = 0

    def push(self, task):
        # High priority first (-priority), then earlier scheduled epoch, tie-breaker counter
        self._counter += 1
        heapq.heappush(self._heap, (-task.priority, task.next_run_epoch, self._counter, task))

    def pop_ready(self, now: float):
        # Scan for highest priority task whose next_run_epoch <= now
        for i, item in enumerate(self._heap):
            task = item[3]
            if task.next_run_epoch <= now:
                self._heap.pop(i)
                heapq.heapify(self._heap)
                return task
        return None

    def total_queued(self) -> int:
        return len(self._heap)
'''

    retry_backoff_policy_ref = '''"""Exponential retry backoff calculation."""

class RetryBackoffPolicy:
    def __init__(self, base_delay_sec: float = 1.0, max_delay_sec: float = 30.0):
        self.base_delay = base_delay_sec
        self.max_delay = max_delay_sec

    def calculate_delay(self, attempts: int) -> float:
        delay = self.base_delay * (2 ** max(0, attempts - 1))
        return min(self.max_delay, delay)
'''

    queue_dispatcher_ref = '''"""Task queue dispatcher managing worker dispatch and dead-lettering."""

from src.task_envelope import TaskEnvelope, TaskState
from src.priority_heap import PriorityHeap
from src.retry_backoff_policy import RetryBackoffPolicy

class QueueDispatcher:
    def __init__(self):
        self.heap = PriorityHeap()
        self.backoff_policy = RetryBackoffPolicy()
        self.dead_letter_queue = []

    def enqueue(self, task: TaskEnvelope, now: float):
        task.next_run_epoch = now
        task.state = TaskState.PENDING
        self.heap.push(task)

    def dispatch_next(self, now: float) -> TaskEnvelope | None:
        task = self.heap.pop_ready(now)
        if task:
            task.state = TaskState.RUNNING
        return task

    def handle_task_failure(self, task: TaskEnvelope, now: float):
        task.record_failure()
        if task.is_exhausted():
            task.state = TaskState.DEAD_LETTER
            self.dead_letter_queue.append(task)
        else:
            delay = self.backoff_policy.calculate_delay(task.attempts)
            task.next_run_epoch = now + delay
            task.state = TaskState.PENDING
            self.heap.push(task)
'''

    test_acceptance = '''"""Acceptance tests for priority dispatch and exponential retry backoff."""

from src.task_envelope import TaskEnvelope
from src.queue_dispatcher import QueueDispatcher

def test_priority_ordered_dispatch():
    dispatcher = QueueDispatcher()
    t1 = TaskEnvelope("t1", priority=10, payload={"action": "email"})
    t2 = TaskEnvelope("t2", priority=50, payload={"action": "billing"})
    t3 = TaskEnvelope("t3", priority=30, payload={"action": "report"})

    dispatcher.enqueue(t1, now=1.0)
    dispatcher.enqueue(t2, now=1.0)
    dispatcher.enqueue(t3, now=1.0)

    # Highest priority t2 (50) -> t3 (30) -> t1 (10)
    assert dispatcher.dispatch_next(now=1.0).task_id == "t2"
    assert dispatcher.dispatch_next(now=1.0).task_id == "t3"
    assert dispatcher.dispatch_next(now=1.0).task_id == "t1"

def test_exponential_retry_backoff_scheduling():
    dispatcher = QueueDispatcher()
    t = TaskEnvelope("t_fail", priority=20, payload={}, max_retries=3)
    dispatcher.enqueue(t, now=10.0)

    dispatched = dispatcher.dispatch_next(now=10.0)
    assert dispatched.task_id == "t_fail"

    # Attempt 1 failure -> delay = 1.0s -> next epoch = 11.0s
    dispatcher.handle_task_failure(dispatched, now=10.0)
    assert dispatcher.dispatch_next(now=10.5) is None  # Not ready
    ready = dispatcher.dispatch_next(now=11.0)
    assert ready.task_id == "t_fail"
    assert ready.attempts == 1
'''

    test_invariants = '''"""Invariant tests for dead-letter isolation and schedule enforcement."""

from src.task_envelope import TaskEnvelope, TaskState
from src.queue_dispatcher import QueueDispatcher

def test_exhausted_tasks_routed_to_dead_letter_queue():
    dispatcher = QueueDispatcher()
    t = TaskEnvelope("poison_pill", priority=10, payload={"data": "bad"}, max_retries=2)
    dispatcher.enqueue(t, now=1.0)

    t1 = dispatcher.dispatch_next(now=1.0)
    dispatcher.handle_task_failure(t1, now=1.0) # attempt 1
    t2 = dispatcher.dispatch_next(now=2.0)
    dispatcher.handle_task_failure(t2, now=2.0) # attempt 2 -> exhausted!

    assert dispatcher.dispatch_next(now=10.0) is None
    assert len(dispatcher.dead_letter_queue) == 1
    dl_task = dispatcher.dead_letter_queue[0]
    assert dl_task.task_id == "poison_pill"
    assert dl_task.state == TaskState.DEAD_LETTER

def test_future_scheduled_task_never_dispatched():
    dispatcher = QueueDispatcher()
    t = TaskEnvelope("t_future", priority=100, payload={})
    dispatcher.enqueue(t, now=50.0)
    
    # Querying at now=40.0 must yield None
    assert dispatcher.dispatch_next(now=40.0) is None
'''

    diff_rec = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=4,
        relevant_modules_count=4,
        dependency_graph_characteristics="Queue dispatch graph: queue_dispatcher -> (priority_heap, retry_backoff_policy, task_envelope)",
        cross_boundary_contracts="TaskEnvelope state transitions, PriorityHeap scheduling contract, RetryBackoffPolicy exponential delay",
        state_concurrency_requirements="Task lifecycle state machine (PENDING -> RUNNING -> DEAD_LETTER) with timestamp-gated priority heap order",
        expected_reasoning_horizon="Synchronizing task attempts tracking, priority heap comparator, exponential backoff calculation, and dead-letter queue routing across 4 files",
        expected_non_local_failure_modes="Patching dispatcher alone leaves priority ordering inverted; patching heap alone fails dead-letter retention on exhausted attempts",
        why_int5_alone_insufficient="INT-5 localized traceback only shows assertion failure in dispatch_next, prompting local fix that ignores dead-letter quarantine and backoff policies",
        why_not_merely_more_tokens="Requires coordinating priority heap ordering, exponential backoff mathematics, and error lifecycle state machines across 4 separate modules",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Priority Task Queue with Exponential Retry Backoff and Dead-Letter Isolation",
        tier=tier,
        domain_family=domain_family,
        description="Implement priority task queue dispatcher with exponential retry backoff delay and dead-letter quarantine isolation.",
        acceptance_criteria=(
            "Tasks are dispatched strictly in descending priority order",
            "Failed tasks are rescheduled with exponential retry backoff timestamps",
        ),
        invariant_criteria=(
            "Tasks exceeding max retry limits are quarantined in dead-letter queue and never dropped",
            "Tasks scheduled in the future are never dispatched ahead of their scheduled epoch",
        ),
        initial_files={
            "src/task_envelope.py": task_envelope_init,
            "src/priority_heap.py": priority_heap_init,
            "src/retry_backoff_policy.py": retry_backoff_policy_init,
            "src/queue_dispatcher.py": queue_dispatcher_init,
        },
        reference_solution={
            "src/task_envelope.py": task_envelope_ref,
            "src/priority_heap.py": priority_heap_ref,
            "src/retry_backoff_policy.py": retry_backoff_policy_ref,
            "src/queue_dispatcher.py": queue_dispatcher_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=(
            "src/priority_heap.py",
            "src/queue_dispatcher.py",
            "src/retry_backoff_policy.py",
            "src/task_envelope.py",
        ),
    )


def build_candidate_22() -> CandidateTaskPackage:
    """Tier 2: Write-Through Caching Layer with Single-Flight Stampede Mutex & TTL Invalidation (4 files)."""
    task_id = "p8e-calibration-22"
    tier = "Tier 2"
    domain_family = "Distributed Caching & Concurrency Control"

    cache_entry_init = '''"""Cache entry model with TTL timestamp expiration."""

class CacheEntry:
    def __init__(self, key: str, value: str, created_epoch: float, ttl_seconds: float):
        self.key = key
        self.value = value
        self.created_epoch = created_epoch
        self.ttl_seconds = ttl_seconds

    def is_expired(self, now: float) -> bool:
        # Defect: always returns False, serving stale cache entries forever
        return False
'''

    stampede_guard_init = '''"""Single-flight call suppressor preventing cache stampedes."""

class StampedeGuard:
    def __init__(self):
        pass

    def execute_single_flight(self, key: str, fetch_fn):
        # Defect: does not suppress concurrent calls, executing fetch_fn for every caller
        return fetch_fn()
'''

    storage_backend_init = '''"""Persistent backing storage store."""

class StorageBackend:
    def __init__(self):
        self._store = {}
        self.read_count = 0
        self.write_count = 0

    def read(self, key: str) -> str | None:
        self.read_count += 1
        return self._store.get(key)

    def write(self, key: str, value: str):
        self.write_count += 1
        self._store[key] = value
'''

    cache_facade_init = '''"""Write-through cache facade."""

from src.cache_entry import CacheEntry
from src.stampede_guard import StampedeGuard
from src.storage_backend import StorageBackend

class CacheFacade:
    def __init__(self, storage: StorageBackend, default_ttl_sec: float = 5.0):
        self.storage = storage
        self.default_ttl = default_ttl_sec
        self.cache = {}
        self.guard = StampedeGuard()

    def get(self, key: str, now: float) -> str | None:
        entry = self.cache.get(key)
        if entry and not entry.is_expired(now):
            return entry.value
        # Defect: calls storage directly without single-flight protection
        val = self.storage.read(key)
        if val is not None:
            self.cache[key] = CacheEntry(key, val, now, self.default_ttl)
        return val

    def set(self, key: str, value: str, now: float):
        # Defect: updates local cache but fails to write through to storage backend
        self.cache[key] = CacheEntry(key, value, now, self.default_ttl)
'''

    cache_entry_ref = '''"""Cache entry model with TTL timestamp expiration."""

class CacheEntry:
    def __init__(self, key: str, value: str, created_epoch: float, ttl_seconds: float):
        self.key = key
        self.value = value
        self.created_epoch = created_epoch
        self.ttl_seconds = ttl_seconds

    def is_expired(self, now: float) -> bool:
        return now >= (self.created_epoch + self.ttl_seconds)
'''

    stampede_guard_ref = '''"""Single-flight call suppressor preventing cache stampedes."""

class StampedeGuard:
    def __init__(self):
        self._in_flight = {}

    def execute_single_flight(self, key: str, fetch_fn):
        if key in self._in_flight:
            return self._in_flight[key]
        
        try:
            val = fetch_fn()
            self._in_flight[key] = val
            return val
        finally:
            if key in self._in_flight:
                del self._in_flight[key]
'''

    storage_backend_ref = '''"""Persistent backing storage store."""

class StorageBackend:
    def __init__(self):
        self._store = {}
        self.read_count = 0
        self.write_count = 0

    def read(self, key: str) -> str | None:
        self.read_count += 1
        return self._store.get(key)

    def write(self, key: str, value: str):
        self.write_count += 1
        self._store[key] = value

    def get_raw(self, key: str) -> str | None:
        return self._store.get(key)
'''

    cache_facade_ref = '''"""Write-through cache facade."""

from src.cache_entry import CacheEntry
from src.stampede_guard import StampedeGuard
from src.storage_backend import StorageBackend

class CacheFacade:
    def __init__(self, storage: StorageBackend, default_ttl_sec: float = 5.0):
        self.storage = storage
        self.default_ttl = default_ttl_sec
        self.cache = {}
        self.guard = StampedeGuard()

    def get(self, key: str, now: float) -> str | None:
        entry = self.cache.get(key)
        if entry and not entry.is_expired(now):
            return entry.value

        def load_from_backend():
            val = self.storage.read(key)
            if val is not None:
                self.cache[key] = CacheEntry(key, val, now, self.default_ttl)
            return val

        return self.guard.execute_single_flight(key, load_from_backend)

    def set(self, key: str, value: str, now: float):
        # Synchronous write-through to backing storage, then cache update
        self.storage.write(key, value)
        self.cache[key] = CacheEntry(key, value, now, self.default_ttl)

    def invalidate(self, key: str):
        if key in self.cache:
            del self.cache[key]
'''

    test_acceptance = '''"""Acceptance tests for write-through caching and single-flight stampede protection."""

from src.storage_backend import StorageBackend
from src.cache_facade import CacheFacade

def test_cache_hit_avoids_redundant_backend_read():
    storage = StorageBackend()
    storage.write("user:1", "Alice")
    cache = CacheFacade(storage, default_ttl_sec=10.0)

    # First fetch: read from backend
    assert cache.get("user:1", now=1.0) == "Alice"
    assert storage.read_count == 1

    # Second fetch within TTL: served from cache
    assert cache.get("user:1", now=2.0) == "Alice"
    assert storage.read_count == 1

def test_write_through_updates_both_cache_and_backend():
    storage = StorageBackend()
    cache = CacheFacade(storage, default_ttl_sec=10.0)

    cache.set("user:2", "Bob", now=1.0)
    assert storage.write_count == 1
    assert storage.get_raw("user:2") == "Bob"
    assert cache.get("user:2", now=1.5) == "Bob"
'''

    test_invariants = '''"""Invariant tests for TTL expiration and store synchronization parity."""

from src.storage_backend import StorageBackend
from src.cache_facade import CacheFacade

def test_ttl_expiration_forces_backend_refetch():
    storage = StorageBackend()
    storage.write("k1", "v1")
    cache = CacheFacade(storage, default_ttl_sec=5.0)

    assert cache.get("k1", now=1.0) == "v1"
    assert storage.read_count == 1

    # Update backend directly to simulate underlying record change
    storage.write("k1", "v1_updated")

    # At now=7.0 (> 1.0 + 5.0), cache expired -> must refetch updated value
    assert cache.get("k1", now=7.0) == "v1_updated"
    assert storage.read_count == 2

def test_cache_invalidation_clears_stale_entry():
    storage = StorageBackend()
    storage.write("k2", "initial")
    cache = CacheFacade(storage, default_ttl_sec=10.0)

    assert cache.get("k2", now=1.0) == "initial"
    cache.invalidate("k2")
    assert "k2" not in cache.cache
'''

    diff_rec = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=4,
        relevant_modules_count=4,
        dependency_graph_characteristics="Cache architecture: cache_facade -> (stampede_guard, storage_backend, cache_entry)",
        cross_boundary_contracts="CacheEntry TTL expiration predicate, StampedeGuard single-flight callable, StorageBackend read/write interface",
        state_concurrency_requirements="Write-through consistency across RAM cache and backing store, TTL timestamp invalidation, single-flight call collapsing",
        expected_reasoning_horizon="Coordinating write-through storage persistence, single-flight stampede protection, and TTL expiration logic across 4 files",
        expected_non_local_failure_modes="Patching facade without TTL check in cache entry serves stale data; patching entry without write-through logic causes storage backend divergence",
        why_int5_alone_insufficient="INT-5 trace only shows assert read_count == 1 failure, inducing local patch that skips storage backend synchronization",
        why_not_merely_more_tokens="Requires understanding write-through cache consistency, single-flight mutex deduplication, and TTL timestamp lifecycles across 4 modules",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Write-Through Caching Layer with Single-Flight Stampede Mutex and TTL Invalidation",
        tier=tier,
        domain_family=domain_family,
        description="Implement write-through caching coordinator with single-flight stampede suppression and TTL timestamp expiration.",
        acceptance_criteria=(
            "Cache hits serve data without incrementing backend storage read counts",
            "Cache set operations write through synchronously to persistent backing storage",
        ),
        invariant_criteria=(
            "Cache entries past TTL duration are deterministically expired and refetched from storage",
            "Explicit cache invalidation immediately purges the entry from in-memory cache",
        ),
        initial_files={
            "src/cache_entry.py": cache_entry_init,
            "src/stampede_guard.py": stampede_guard_init,
            "src/storage_backend.py": storage_backend_init,
            "src/cache_facade.py": cache_facade_init,
        },
        reference_solution={
            "src/cache_entry.py": cache_entry_ref,
            "src/stampede_guard.py": stampede_guard_ref,
            "src/storage_backend.py": storage_backend_ref,
            "src/cache_facade.py": cache_facade_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=(
            "src/cache_entry.py",
            "src/cache_facade.py",
            "src/stampede_guard.py",
            "src/storage_backend.py",
        ),
    )


def build_candidate_23() -> CandidateTaskPackage:
    """Tier 3: LSM-Tree Memtable Compaction with Write-Ahead Log (WAL) Recovery (5 files)."""
    task_id = "p8e-calibration-23"
    tier = "Tier 3"
    domain_family = "Storage Engines & Log-Structured Storage"

    wal_logger_init = '''"""Write-Ahead Log (WAL) appender and replayer."""

import json

class WALLogger:
    def __init__(self):
        self.records = []

    def append(self, key: str, value: str):
        # Defect: does not serialize records cleanly or track sequence
        self.records.append({"k": key, "v": value})

    def replay(self) -> list[tuple[str, str]]:
        return [(r["k"], r["v"]) for r in self.records]

    def clear(self):
        # Defect: fails to clear log on flush
        pass
'''

    memtable_init = '''"""In-memory sorted key-value buffer."""

class MemTable:
    def __init__(self, max_entries: int = 3):
        self.max_entries = max_entries
        self._data = {}

    def put(self, key: str, value: str):
        self._data[key] = value

    def get(self, key: str) -> str | None:
        return self._data.get(key)

    def should_flush(self) -> bool:
        # Defect: always returns False, never triggering flush to SSTable
        return False

    def get_sorted_items(self) -> list[tuple[str, str]]:
        return sorted(self._data.items())

    def clear(self):
        self._data.clear()
'''

    sparse_index_init = '''"""Sparse index mapping keys to segment offsets."""

class SparseIndex:
    def __init__(self):
        self.index = {}

    def build_index(self, sorted_items: list[tuple[str, str]]):
        # Defect: maps all keys to offset 0
        for k, _ in sorted_items:
            self.index[k] = 0

    def get_offset(self, key: str) -> int | None:
        return self.index.get(key)
'''

    sstable_segment_init = '''"""Immutable SSTable on-disk segment representation."""

from src.sparse_index import SparseIndex

class SSTableSegment:
    def __init__(self, segment_id: int):
        self.segment_id = segment_id
        self.data = []
        self.index = SparseIndex()

    def write_segment(self, sorted_items: list[tuple[str, str]]):
        # Defect: does not store sorted items properly
        self.data = list(sorted_items)
        self.index.build_index(sorted_items)

    def get(self, key: str) -> str | None:
        for k, v in self.data:
            if k == key:
                return v
        return None
'''

    lsm_engine_init = '''"""LSM storage engine coordinating WAL, memtable, and SSTable flush."""

from src.wal_logger import WALLogger
from src.memtable import MemTable
from src.sstable_segment import SSTableSegment

class LSMEngine:
    def __init__(self, max_memtable_size: int = 3):
        self.wal = WALLogger()
        self.memtable = MemTable(max_memtable_size)
        self.segments = []
        self.next_segment_id = 1

    def put(self, key: str, value: str):
        self.wal.append(key, value)
        self.memtable.put(key, value)
        # Defect: does not trigger flush when memtable exceeds threshold

    def get(self, key: str) -> str | None:
        val = self.memtable.get(key)
        if val is not None:
            return val
        for seg in reversed(self.segments):
            res = seg.get(key)
            if res is not None:
                return res
        return None

    def recover_from_wal(self):
        for k, v in self.wal.replay():
            self.memtable.put(k, v)
'''

    wal_logger_ref = '''"""Write-Ahead Log (WAL) appender and replayer."""

import zlib

class WALLogger:
    def __init__(self):
        self.records = []

    def append(self, key: str, value: str):
        payload = f"{key}:{value}".encode("utf-8")
        crc = zlib.crc32(payload) & 0xFFFFFFFF
        self.records.append({"key": key, "val": value, "crc": crc})

    def replay(self) -> list[tuple[str, str]]:
        recovered = []
        for r in self.records:
            payload = f"{r['key']}:{r['val']}".encode("utf-8")
            if (zlib.crc32(payload) & 0xFFFFFFFF) == r["crc"]:
                recovered.append((r["key"], r["val"]))
        return recovered

    def clear(self):
        self.records.clear()
'''

    memtable_ref = '''"""In-memory sorted key-value buffer."""

class MemTable:
    def __init__(self, max_entries: int = 3):
        self.max_entries = max_entries
        self._data = {}

    def put(self, key: str, value: str):
        self._data[key] = value

    def get(self, key: str) -> str | None:
        return self._data.get(key)

    def should_flush(self) -> bool:
        return len(self._data) >= self.max_entries

    def get_sorted_items(self) -> list[tuple[str, str]]:
        return sorted(self._data.items(), key=lambda x: x[0])

    def clear(self):
        self._data.clear()

    def size(self) -> int:
        return len(self._data)
'''

    sparse_index_ref = '''"""Sparse index mapping keys to segment offsets."""

class SparseIndex:
    def __init__(self):
        self.index = {}

    def build_index(self, sorted_items: list[tuple[str, str]]):
        # Store index offsets for every entry in sorted order
        for idx, (k, _) in enumerate(sorted_items):
            self.index[k] = idx

    def get_offset(self, key: str) -> int | None:
        return self.index.get(key)
'''

    sstable_segment_ref = '''"""Immutable SSTable on-disk segment representation."""

from src.sparse_index import SparseIndex

class SSTableSegment:
    def __init__(self, segment_id: int):
        self.segment_id = segment_id
        self.data = []
        self.index = SparseIndex()

    def write_segment(self, sorted_items: list[tuple[str, str]]):
        self.data = list(sorted_items)
        self.index.build_index(sorted_items)

    def get(self, key: str) -> str | None:
        offset = self.index.get_offset(key)
        if offset is not None and 0 <= offset < len(self.data):
            k, v = self.data[offset]
            if k == key:
                return v
        return None
'''

    lsm_engine_ref = '''"""LSM storage engine coordinating WAL, memtable, and SSTable flush."""

from src.wal_logger import WALLogger
from src.memtable import MemTable
from src.sstable_segment import SSTableSegment

class LSMEngine:
    def __init__(self, max_memtable_size: int = 3):
        self.wal = WALLogger()
        self.memtable = MemTable(max_memtable_size)
        self.segments = []
        self.next_segment_id = 1

    def put(self, key: str, value: str):
        self.wal.append(key, value)
        self.memtable.put(key, value)
        if self.memtable.should_flush():
            self._flush_memtable()

    def _flush_memtable(self):
        sorted_items = self.memtable.get_sorted_items()
        seg = SSTableSegment(self.next_segment_id)
        self.next_segment_id += 1
        seg.write_segment(sorted_items)
        self.segments.append(seg)
        self.memtable.clear()
        self.wal.clear()

    def get(self, key: str) -> str | None:
        val = self.memtable.get(key)
        if val is not None:
            return val
        for seg in reversed(self.segments):
            res = seg.get(key)
            if res is not None:
                return res
        return None

    def recover_from_wal(self):
        for k, v in self.wal.replay():
            self.memtable.put(k, v)
'''

    test_acceptance = '''"""Acceptance tests for LSM tree memtable threshold flush and SSTable queries."""

from src.lsm_engine import LSMEngine

def test_memtable_flush_to_immutable_sstable_on_threshold():
    engine = LSMEngine(max_memtable_size=3)
    engine.put("k1", "v1")
    engine.put("k2", "v2")
    assert len(engine.segments) == 0
    assert engine.memtable.size() == 2

    # 3rd put hits threshold -> flushes to SSTable segment 1
    engine.put("k3", "v3")
    assert len(engine.segments) == 1
    assert engine.memtable.size() == 0
    assert len(engine.wal.records) == 0

    # Queries for flushed keys work via SSTable segment
    assert engine.get("k1") == "v1"
    assert engine.get("k2") == "v2"
    assert engine.get("k3") == "v3"

def test_point_query_prioritizes_active_memtable_over_flushed_sstable():
    engine = LSMEngine(max_memtable_size=2)
    engine.put("a", "old_val")
    engine.put("b", "b_val") # flushes [a, b] to segment 1

    # Overwrite 'a' in fresh memtable
    engine.put("a", "new_val")
    assert engine.get("a") == "new_val"
'''

    test_invariants = '''"""Invariant tests for crash-safe WAL recovery and SSTable key ordering."""

from src.lsm_engine import LSMEngine

def test_crash_recovery_reconstructs_unflushed_mutations():
    engine1 = LSMEngine(max_memtable_size=5)
    engine1.put("crash_k1", "c_val1")
    engine1.put("crash_k2", "c_val2")
    
    # Simulate crash before flush (memtable destroyed, WAL persists)
    engine2 = LSMEngine(max_memtable_size=5)
    engine2.wal.records = list(engine1.wal.records)
    engine2.recover_from_wal()

    assert engine2.get("crash_k1") == "c_val1"
    assert engine2.get("crash_k2") == "c_val2"

def test_sstable_segment_keys_are_strictly_sorted():
    engine = LSMEngine(max_memtable_size=3)
    engine.put("z_key", "z")
    engine.put("a_key", "a")
    engine.put("m_key", "m") # flushes

    assert len(engine.segments) == 1
    seg = engine.segments[0]
    keys = [k for k, _ in seg.data]
    assert keys == sorted(keys)
    assert keys == ["a_key", "m_key", "z_key"]
'''

    diff_rec = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=5,
        relevant_modules_count=5,
        dependency_graph_characteristics="LSM storage hierarchy: lsm_engine -> (memtable, wal_logger, sstable_segment, sparse_index)",
        cross_boundary_contracts="WAL record CRC schema, MemTable sorted items protocol, SSTable sparse index offset interface",
        state_concurrency_requirements="Write-ahead persistence, threshold flush state machine, atomic WAL truncation, sorted block indexing",
        expected_reasoning_horizon="Synchronizing WAL log writes, in-memory memtable threshold triggers, SSTable segment generation, and sparse index lookups across 5 files",
        expected_non_local_failure_modes="Patching engine without WAL clear causes duplicate replay; patching memtable without sorted index causes binary lookup corruption in SSTable",
        why_int5_alone_insufficient="INT-5 localized traceback only shows assertion failure on get() or wal_records, inducing an edit that bypasses immutable SSTable creation",
        why_not_merely_more_tokens="Requires coordinating log-structured storage tiers, CRC replay checksums, and immutable block indexes across 5 distinct files",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="LSM-Tree Memtable Compaction with Write-Ahead Log (WAL) Recovery",
        tier=tier,
        domain_family=domain_family,
        description="Implement LSM tree storage engine with in-memory memtable threshold flushing to immutable SSTables and crash-safe WAL recovery.",
        acceptance_criteria=(
            "Memtable threshold flush creates immutable SSTable segments and truncates WAL",
            "Point queries check active memtable first before falling back to SSTables via sparse index",
        ),
        invariant_criteria=(
            "Crash recovery from WAL reconstructs unflushed mutations with complete parity",
            "Keys within all generated SSTable segments are strictly monotonically sorted",
        ),
        initial_files={
            "src/wal_logger.py": wal_logger_init,
            "src/memtable.py": memtable_init,
            "src/sparse_index.py": sparse_index_init,
            "src/sstable_segment.py": sstable_segment_init,
            "src/lsm_engine.py": lsm_engine_init,
        },
        reference_solution={
            "src/wal_logger.py": wal_logger_ref,
            "src/memtable.py": memtable_ref,
            "src/sparse_index.py": sparse_index_ref,
            "src/sstable_segment.py": sstable_segment_ref,
            "src/lsm_engine.py": lsm_engine_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=(
            "src/lsm_engine.py",
            "src/memtable.py",
            "src/sparse_index.py",
            "src/sstable_segment.py",
            "src/wal_logger.py",
        ),
    )


def build_candidate_24() -> CandidateTaskPackage:
    """Tier 3: Hierarchical Workflow State Machine with Fork-Join Sync (5 files)."""
    task_id = "p8e-calibration-24"
    tier = "Tier 3"
    domain_family = "Workflow Engines & Hierarchical State Machines"

    state_context_init = '''"""Workflow state context tracking active states and history."""

class StateContext:
    def __init__(self):
        self.active_state = "INIT"
        self.history = []

    def set_state(self, state: str):
        # Defect: flattens state, losing hierarchical parent/child path
        self.history.append(self.active_state)
        self.active_state = state
'''

    transition_rule_init = '''"""Transition rules with guard condition evaluation."""

class TransitionRule:
    def __init__(self, from_state: str, event: str, to_state: str, guard_fn=None):
        self.from_state = from_state
        self.event = event
        self.to_state = to_state
        self.guard_fn = guard_fn

    def can_transition(self, current_state: str, event: str, ctx) -> bool:
        # Defect: ignores guard condition, always allowing transition
        return current_state == self.from_state and event == self.event
'''

    timer_scheduler_init = '''"""Timer scheduler tracking state timeout deadlines."""

class TimerScheduler:
    def __init__(self):
        self.timers = {}

    def set_timer(self, timer_id: str, timeout_sec: float, now: float):
        self.timers[timer_id] = now + timeout_sec

    def is_expired(self, timer_id: str, now: float) -> bool:
        # Defect: never expires timers
        return False
'''

    fork_join_coordinator_init = '''"""Coordinator for parallel fork-join branches."""

class ForkJoinCoordinator:
    def __init__(self):
        self.branches = {}

    def start_fork(self, fork_id: str, branch_ids: list[str]):
        self.branches[fork_id] = {b: False for b in branch_ids}

    def complete_branch(self, fork_id: str, branch_id: str):
        if fork_id in self.branches and branch_id in self.branches[fork_id]:
            self.branches[fork_id][branch_id] = True

    def is_join_ready(self, fork_id: str) -> bool:
        # Defect: returns True if ANY branch completed rather than ALL
        if fork_id in self.branches:
            return any(self.branches[fork_id].values())
        return False
'''

    workflow_engine_init = '''"""Workflow execution engine orchestrating transitions, timers, and fork-join."""

from src.state_context import StateContext
from src.transition_rule import TransitionRule
from src.timer_scheduler import TimerScheduler
from src.fork_join_coordinator import ForkJoinCoordinator

class WorkflowEngine:
    def __init__(self):
        self.context = StateContext()
        self.rules = []
        self.timers = TimerScheduler()
        self.fork_join = ForkJoinCoordinator()

    def add_rule(self, rule: TransitionRule):
        self.rules.append(rule)

    def trigger_event(self, event: str, now: float) -> bool:
        for rule in self.rules:
            if rule.can_transition(self.context.active_state, event, self.context):
                self.context.set_state(rule.to_state)
                return True
        return False
'''

    state_context_ref = '''"""Workflow state context tracking active states and history."""

class StateContext:
    def __init__(self):
        self.active_path = ["ROOT"]
        self.history = []
        self.data = {}

    @property
    def current_state(self) -> str:
        return self.active_path[-1]

    def transition_to(self, new_state: str):
        self.history.append(self.current_state)
        self.active_path[-1] = new_state

    def push_substate(self, substate: str):
        self.history.append(self.current_state)
        self.active_path.append(substate)

    def pop_substate(self):
        if len(self.active_path) > 1:
            popped = self.active_path.pop()
            self.history.append(popped)
'''

    transition_rule_ref = '''"""Transition rules with guard condition evaluation."""

class TransitionRule:
    def __init__(self, from_state: str, event: str, to_state: str, guard_fn=None):
        self.from_state = from_state
        self.event = event
        self.to_state = to_state
        self.guard_fn = guard_fn

    def can_transition(self, current_state: str, event: str, ctx) -> bool:
        if current_state != self.from_state or event != self.event:
            return False
        if self.guard_fn:
            return bool(self.guard_fn(ctx))
        return True
'''

    timer_scheduler_ref = '''"""Timer scheduler tracking state timeout deadlines."""

class TimerScheduler:
    def __init__(self):
        self.timers = {}

    def set_timer(self, timer_id: str, timeout_sec: float, now: float):
        self.timers[timer_id] = now + timeout_sec

    def is_expired(self, timer_id: str, now: float) -> bool:
        deadline = self.timers.get(timer_id)
        if deadline is not None:
            return now >= deadline
        return False

    def clear_timer(self, timer_id: str):
        if timer_id in self.timers:
            del self.timers[timer_id]
'''

    fork_join_coordinator_ref = '''"""Coordinator for parallel fork-join branches."""

class ForkJoinCoordinator:
    def __init__(self):
        self.branches = {}

    def start_fork(self, fork_id: str, branch_ids: list[str]):
        self.branches[fork_id] = {b: False for b in branch_ids}

    def complete_branch(self, fork_id: str, branch_id: str):
        if fork_id in self.branches and branch_id in self.branches[fork_id]:
            self.branches[fork_id][branch_id] = True

    def is_join_ready(self, fork_id: str) -> bool:
        if fork_id in self.branches:
            # Join is ready ONLY if ALL branches completed
            return all(self.branches[fork_id].values())
        return False
'''

    workflow_engine_ref = '''"""Workflow execution engine orchestrating transitions, timers, and fork-join."""

from src.state_context import StateContext
from src.transition_rule import TransitionRule
from src.timer_scheduler import TimerScheduler
from src.fork_join_coordinator import ForkJoinCoordinator

class WorkflowTransitionError(Exception):
    pass

class WorkflowEngine:
    def __init__(self):
        self.context = StateContext()
        self.rules = []
        self.timers = TimerScheduler()
        self.fork_join = ForkJoinCoordinator()

    def add_rule(self, rule: TransitionRule):
        self.rules.append(rule)

    def trigger_event(self, event: str, now: float) -> bool:
        curr = self.context.current_state
        for rule in self.rules:
            if rule.can_transition(curr, event, self.context):
                self.context.transition_to(rule.to_state)
                return True
        return False

    def attempt_join(self, fork_id: str, target_state: str) -> bool:
        if not self.fork_join.is_join_ready(fork_id):
            raise WorkflowTransitionError(f"Join barrier {fork_id} not satisfied: pending branches remain")
        self.context.transition_to(target_state)
        return True

    def check_timer_timeout(self, timer_id: str, timeout_target_state: str, now: float) -> bool:
        if self.timers.is_expired(timer_id, now):
            self.context.transition_to(timeout_target_state)
            self.timers.clear_timer(timer_id)
            return True
        return False
'''

    test_acceptance = '''"""Acceptance tests for hierarchical workflow state machine and fork-join execution."""

from src.workflow_engine import WorkflowEngine
from src.transition_rule import TransitionRule

def test_sequential_and_fork_join_workflow_execution():
    engine = WorkflowEngine()
    engine.add_rule(TransitionRule("ROOT", "START", "PROCESSING"))
    engine.add_rule(TransitionRule("PROCESSING", "FORK", "IN_PARALLEL"))

    assert engine.trigger_event("START", now=1.0) is True
    assert engine.context.current_state == "PROCESSING"

    assert engine.trigger_event("FORK", now=2.0) is True
    assert engine.context.current_state == "IN_PARALLEL"

    # Start parallel fork branches: A and B
    engine.fork_join.start_fork("fork_1", ["branch_A", "branch_B"])
    engine.fork_join.complete_branch("fork_1", "branch_A")
    engine.fork_join.complete_branch("fork_1", "branch_B")

    # Both completed -> join succeeds
    assert engine.attempt_join("fork_1", "COMPLETED") is True
    assert engine.context.current_state == "COMPLETED"

def test_timer_deadline_timeout_transition():
    engine = WorkflowEngine()
    engine.context.transition_to("AWAITING_INPUT")
    engine.timers.set_timer("input_timeout", timeout_sec=5.0, now=10.0)

    # At now=12.0 (< 15.0), not timed out
    assert engine.check_timer_timeout("input_timeout", "TIMED_OUT", now=12.0) is False
    assert engine.context.current_state == "AWAITING_INPUT"

    # At now=15.5 (>= 15.0), timeout triggers
    assert engine.check_timer_timeout("input_timeout", "TIMED_OUT", now=15.5) is True
    assert engine.context.current_state == "TIMED_OUT"
'''

    test_invariants = '''"""Invariant tests for join barrier enforcement and guard condition protection."""

import pytest
from src.workflow_engine import WorkflowEngine, WorkflowTransitionError
from src.transition_rule import TransitionRule

def test_premature_join_attempt_raises_workflow_transition_error():
    engine = WorkflowEngine()
    engine.context.transition_to("PARALLEL_WORK")
    engine.fork_join.start_fork("f1", ["job_1", "job_2", "job_3"])
    
    # Only 1 of 3 finished
    engine.fork_join.complete_branch("f1", "job_1")

    with pytest.raises(WorkflowTransitionError, match="pending branches remain"):
        engine.attempt_join("f1", "DONE")
    
    assert engine.context.current_state == "PARALLEL_WORK"

def test_guard_condition_blocks_transition_when_false():
    engine = WorkflowEngine()
    engine.context.data["authorized"] = False
    
    def require_auth(ctx):
        return ctx.data.get("authorized", False)

    engine.add_rule(TransitionRule("ROOT", "SUBMIT", "APPROVED", guard_fn=require_auth))

    # Guard is False -> event does not fire
    assert engine.trigger_event("SUBMIT", now=1.0) is False
    assert engine.context.current_state == "ROOT"

    # When Guard is True -> event fires
    engine.context.data["authorized"] = True
    assert engine.trigger_event("SUBMIT", now=2.0) is True
    assert engine.context.current_state == "APPROVED"
'''

    diff_rec = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=5,
        relevant_modules_count=5,
        dependency_graph_characteristics="Workflow DAG: workflow_engine -> (fork_join_coordinator, transition_rule, timer_scheduler, state_context)",
        cross_boundary_contracts="TransitionRule guard predicate, ForkJoinCoordinator branch barrier contract, TimerScheduler deadline interface",
        state_concurrency_requirements="Hierarchical state tree transitions, parallel barrier completion tracking, deadline timer expiration checks",
        expected_reasoning_horizon="Synchronizing state context path, transition guard rules, parallel fork-join barrier, and timer scheduler across 5 files",
        expected_non_local_failure_modes="Patching engine alone allows premature join transition; patching coordinator alone drops timer timeout transitions",
        why_int5_alone_insufficient="INT-5 localized traceback only shows WorkflowTransitionError in attempt_join, inducing local patch that bypasses multi-branch join barriers",
        why_not_merely_more_tokens="Requires coordinating parallel branch synchronization, hierarchical state context, guard predicate contracts, and timer deadlines across 5 files",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Hierarchical Workflow State Machine with Timed Event Transitions and Fork-Join Sync",
        tier=tier,
        domain_family=domain_family,
        description="Implement hierarchical workflow engine with conditional guard transitions, timer deadline expiration, and fork-join parallel barrier synchronization.",
        acceptance_criteria=(
            "Workflow advances through sequential state transitions and completes parallel fork-join barriers",
            "Timer deadline expiration automatically triggers timeout state transitions",
        ),
        invariant_criteria=(
            "Attempting to join before all parallel fork branches complete raises WorkflowTransitionError",
            "Transitions with failing guard conditions are rejected and state remains unchanged",
        ),
        initial_files={
            "src/state_context.py": state_context_init,
            "src/transition_rule.py": transition_rule_init,
            "src/timer_scheduler.py": timer_scheduler_init,
            "src/fork_join_coordinator.py": fork_join_coordinator_init,
            "src/workflow_engine.py": workflow_engine_init,
        },
        reference_solution={
            "src/state_context.py": state_context_ref,
            "src/transition_rule.py": transition_rule_ref,
            "src/timer_scheduler.py": timer_scheduler_ref,
            "src/fork_join_coordinator.py": fork_join_coordinator_ref,
            "src/workflow_engine.py": workflow_engine_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=diff_rec,
        expected_files=(
            "src/fork_join_coordinator.py",
            "src/state_context.py",
            "src/timer_scheduler.py",
            "src/transition_rule.py",
            "src/workflow_engine.py",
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


def get_all_batch4_candidates() -> list[CandidateTaskPackage]:
    return [
        build_candidate_19(),
        build_candidate_20(),
        build_candidate_21(),
        build_candidate_22(),
        build_candidate_23(),
        build_candidate_24(),
    ]


def main():
    base_dir = "scratch/phase8e_authoring/candidates"
    cands = get_all_batch4_candidates()
    manifest = {
        "manifest_version": "1.0.0-Phase8E.4",
        "description": "Batch 4 calibration candidates (p8e-calibration-19 to 24)",
        "candidates": {},
    }
    for c in cands:
        save_candidate_to_disk(c, base_dir)
        manifest["candidates"][c.task_id] = c.to_manifest_dict()

    manifest_path = "scratch/phase8e_authoring/manifests/batch4_candidates_manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"Saved batch 4 manifest to {manifest_path}")


if __name__ == "__main__":
    main()
