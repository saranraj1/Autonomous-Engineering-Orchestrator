"""AEO Bridge Wire Protocol & Framing Implementation (Stage 0.6.22).

Implements the strict 24-byte big-endian binary frame:
  0..3:   Magic (0x41454F42, 'AEOB')
  4:      Version (0x01)
  5:      Frame Type (0x01 DATA, 0x02 ACK, 0x03 PING, 0x04 PONG, 0x05 RESET, 0x06 CLOSE)
  6:      Flags (Bit 0: FIN, Bit 1: COMPRESSED, Bit 2: RETRANSMIT)
  7:      Reserved (0x00)
  8..11:  Stream ID (uint32 BE)
  12..15: Sequence Number (uint32 BE)
  16..19: Payload Length (uint32 BE)
  20..23: CRC-32C Checksum (Castagnoli 0x82F63B78 over bytes 0..19 + payload)

Includes:
- Castagnoli CRC-32C error-detection (transmission integrity only; NOT cryptographic authentication).
- Unambiguous 32-bit sequence number serial arithmetic with wraparound support.
- ACK framing (8 bytes: Cumulative Ack Sequence, Advertised Window, Reserved).
- Sliding-window frame ordering and duplicate/stale frame detection.
"""

from __future__ import annotations

import enum
import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

FRAME_MAGIC: int = 0x41454F42  # b"AEOB"
PROTOCOL_VERSION: int = 0x01
HEADER_SIZE: int = 24
MAX_PAYLOAD_SIZE: int = 4 * 1024 * 1024  # 4 MB
DEFAULT_WINDOW_SIZE: int = 16


# --- Castagnoli CRC-32C Lookup Table & Calculator ---
def _generate_crc32c_table() -> list[int]:
    """Generates the 256-entry lookup table for Castagnoli polynomial 0x82F63B78."""
    table = []
    for byte in range(256):
        crc = byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0x82F63B78
            else:
                crc >>= 1
        table.append(crc)
    return table


_CRC32C_TABLE = _generate_crc32c_table()


def crc32c(data: bytes, initial: int = 0) -> int:
    """Computes standard Castagnoli CRC-32C checksum over data.

    Note: This is strictly a transmission error-detection mechanism (protecting
    against bit-flips and line noise). It provides ZERO cryptographic authentication.
    """
    crc = initial ^ 0xFFFFFFFF
    for b in data:
        crc = _CRC32C_TABLE[(crc ^ b) & 0xFF] ^ (crc >> 8)
    return crc ^ 0xFFFFFFFF


class FrameType(enum.IntEnum):
    """Bridge protocol frame types."""
    DATA = 0x01
    ACK = 0x02
    PING = 0x03
    PONG = 0x04
    RESET = 0x05
    CLOSE = 0x06


class FrameFlags(enum.IntFlag):
    """Bridge protocol frame header flags."""
    NONE = 0x00
    FIN = 0x01          # End of stream
    COMPRESSED = 0x02   # Compressed payload
    RETRANSMIT = 0x04   # Retransmitted frame


class BridgeProtocolError(Exception):
    """Base error for bridge protocol violations."""


class InvalidMagicError(BridgeProtocolError):
    """Raised when magic bytes do not equal 0x41454F42."""


class UnsupportedVersionError(BridgeProtocolError):
    """Raised when frame version is not supported."""


class Crc32cMismatchError(BridgeProtocolError):
    """Raised when calculated CRC-32C does not match header checksum."""


class PayloadLengthExceededError(BridgeProtocolError):
    """Raised when frame payload exceeds maximum allowed size."""


class MalformedFrameError(BridgeProtocolError):
    """Raised when frame is truncated or structurally invalid."""


class SequenceError(BridgeProtocolError):
    """Raised when an unrecoverable sequence anomaly occurs."""


@dataclass
class BridgeFrame:
    """Represents a decoded or to-be-encoded wire protocol frame."""
    frame_type: FrameType
    stream_id: int
    sequence_number: int
    flags: FrameFlags = FrameFlags.NONE
    payload: bytes = b""
    version: int = PROTOCOL_VERSION
    magic: int = FRAME_MAGIC
    crc32c: int = 0


@dataclass
class AckPayload:
    """8-byte payload carried inside a FrameType.ACK frame."""
    cumulative_ack_seq: int  # Highest sequential frame successfully processed
    advertised_window: int   # Available buffer slots (1..DEFAULT_WINDOW_SIZE)
    reserved: int = 0

    def encode(self) -> bytes:
        """Packs into 8 big-endian bytes."""
        return struct.pack(">IHH", self.cumulative_ack_seq, self.advertised_window, self.reserved)

    @classmethod
    def decode(cls, data: bytes) -> AckPayload:
        """Unpacks from 8 big-endian bytes."""
        if len(data) < 8:
            raise MalformedFrameError(f"ACK payload must be at least 8 bytes, got {len(data)}")
        cum_ack, window, res = struct.unpack(">IHH", data[:8])
        return cls(cumulative_ack_seq=cum_ack, advertised_window=window, reserved=res)


def encode_frame(frame: BridgeFrame) -> bytes:
    """Encodes a BridgeFrame into 24-byte header + payload on the wire."""
    if len(frame.payload) > MAX_PAYLOAD_SIZE:
        raise PayloadLengthExceededError(
            f"Payload size {len(frame.payload)} exceeds max {MAX_PAYLOAD_SIZE}"
        )

    # First 20 bytes of header: Magic (4), Version (1), FrameType (1), Flags (1), Reserved (1),
    # StreamID (4), SequenceNumber (4), PayloadLength (4)
    header_prefix = struct.pack(
        ">IBBBBI I I",
        frame.magic,
        frame.version,
        int(frame.frame_type),
        int(frame.flags),
        0x00,  # Reserved
        frame.stream_id & 0xFFFFFFFF,
        frame.sequence_number & 0xFFFFFFFF,
        len(frame.payload),
    )

    # Compute CRC-32C over prefix (20 bytes) + payload
    calculated_crc = crc32c(header_prefix + frame.payload)

    # Pack full 24-byte header
    full_header = header_prefix + struct.pack(">I", calculated_crc)
    return full_header + frame.payload


def decode_frame(raw_bytes: bytes) -> BridgeFrame:
    """Decodes a byte string into a BridgeFrame with strict validation."""
    if not isinstance(raw_bytes, (bytes, bytearray, memoryview)):
        raise MalformedFrameError(f"Expected bytes-like frame buffer, got {type(raw_bytes).__name__}")

    if len(raw_bytes) < HEADER_SIZE:
        raise MalformedFrameError(
            f"Frame data shorter than {HEADER_SIZE}-byte header (got {len(raw_bytes)})"
        )

    magic, version, ftype_raw, flags_raw, reserved, stream_id, seq_num, payload_len, wire_crc = (
        struct.unpack(">IBBBBI I I I", raw_bytes[:HEADER_SIZE])
    )

    if magic != FRAME_MAGIC:
        raise InvalidMagicError(f"Invalid frame magic: 0x{magic:08X} (expected 0x{FRAME_MAGIC:08X})")

    if version != PROTOCOL_VERSION:
        raise UnsupportedVersionError(f"Unsupported protocol version: {version}")

    try:
        frame_type = FrameType(ftype_raw)
    except ValueError:
        raise MalformedFrameError(f"Unknown frame type: 0x{ftype_raw:02X}")

    known_flags_mask = int(FrameFlags.FIN | FrameFlags.COMPRESSED | FrameFlags.RETRANSMIT)
    if flags_raw & ~known_flags_mask:
        raise MalformedFrameError(f"Unknown frame flags bitmask: 0x{flags_raw:02X}")
    flags = FrameFlags(flags_raw)

    if reserved != 0:
        raise MalformedFrameError(f"Non-zero reserved header byte: 0x{reserved:02X}")

    if payload_len > MAX_PAYLOAD_SIZE:
        raise PayloadLengthExceededError(f"Payload length {payload_len} exceeds max {MAX_PAYLOAD_SIZE}")

    expected_total_len = HEADER_SIZE + payload_len
    if len(raw_bytes) < expected_total_len:
        raise MalformedFrameError(
            f"Incomplete frame payload: expected {expected_total_len} bytes, got {len(raw_bytes)}"
        )

    payload = raw_bytes[HEADER_SIZE:expected_total_len]

    # Verify CRC-32C over the first 20 header bytes + payload
    header_prefix = raw_bytes[:20]
    computed_crc = crc32c(header_prefix + payload)
    if computed_crc != wire_crc:
        raise Crc32cMismatchError(
            f"CRC-32C mismatch: computed 0x{computed_crc:08X}, wire header has 0x{wire_crc:08X}"
        )

    return BridgeFrame(
        frame_type=frame_type,
        stream_id=stream_id,
        sequence_number=seq_num,
        flags=flags,
        payload=payload,
        version=version,
        magic=magic,
        crc32c=wire_crc,
    )


class SequenceAction(enum.Enum):
    """Result of sequence validation on an incoming frame."""
    ACCEPTED_IN_ORDER = "ACCEPTED_IN_ORDER"
    DUPLICATE_STALE = "DUPLICATE_STALE"
    FUTURE_BUFFERED = "FUTURE_BUFFERED"
    FUTURE_WINDOW_EXCEEDED = "FUTURE_WINDOW_EXCEEDED"


class StreamSequenceTracker:
    """Manages sequence ordering, sliding window, and ACK tracking for a single stream.

    Adheres to the Stage 0.6.21-R4.1 explicit serial number arithmetic rules:
    - Sequence numbers are 32-bit unsigned integers.
    - Equality check: s_incoming == s_expected is accepted once.
    - Serial difference: diff = (s_incoming - s_expected) mod 2^32
      - diff == 0: In-order frame (processed and expected_seq advanced).
      - 0 < diff < 2^31: Future frame (gap detected; buffered if within window, else dropped).
      - diff >= 2^31: Stale frame / duplicate (dropped; cumulative ACK re-sent).
    """

    def __init__(self, stream_id: int, window_size: int = DEFAULT_WINDOW_SIZE, initial_seq: int = 0):
        self.stream_id = stream_id
        self.window_size = window_size
        self.expected_seq = initial_seq & 0xFFFFFFFF
        self.buffered_frames: dict[int, BridgeFrame] = {}
        self.processed_count: int = 0
        self.duplicate_count: int = 0
        self.gap_count: int = 0

    def process_incoming_frame(
        self, frame: BridgeFrame
    ) -> tuple[SequenceAction, list[BridgeFrame]]:
        """Processes an incoming frame and returns the action and any in-order delivered frames."""
        if frame.stream_id != self.stream_id:
            raise SequenceError(
                f"Stream ID mismatch: tracker expects {self.stream_id}, frame has {frame.stream_id}"
            )

        seq = frame.sequence_number & 0xFFFFFFFF

        # Case 1: Exact in-order match
        if seq == self.expected_seq:
            delivered = [frame]
            self.expected_seq = (self.expected_seq + 1) & 0xFFFFFFFF
            self.processed_count += 1

            # Drain contiguous frames from buffer if available
            while self.expected_seq in self.buffered_frames:
                buffered = self.buffered_frames.pop(self.expected_seq)
                delivered.append(buffered)
                self.expected_seq = (self.expected_seq + 1) & 0xFFFFFFFF
                self.processed_count += 1

            return SequenceAction.ACCEPTED_IN_ORDER, delivered

        # Serial number arithmetic difference
        diff = (seq - self.expected_seq) & 0xFFFFFFFF

        # Case 2: Stale / duplicate frame (diff >= 2^31)
        if diff >= 0x80000000:
            self.duplicate_count += 1
            return SequenceAction.DUPLICATE_STALE, []

        # Case 3: Future frame (0 < diff < 2^31)
        self.gap_count += 1
        if diff < self.window_size:
            # Within sliding window, buffer it
            self.buffered_frames[seq] = frame
            return SequenceAction.FUTURE_BUFFERED, []
        else:
            # Exceeds advertised sliding window
            return SequenceAction.FUTURE_WINDOW_EXCEEDED, []

    def generate_ack_frame(self) -> BridgeFrame:
        """Constructs an ACK frame containing cumulative ACK sequence and available window."""
        cum_ack = (self.expected_seq - 1) & 0xFFFFFFFF
        avail_window = max(0, self.window_size - len(self.buffered_frames))
        payload = AckPayload(cumulative_ack_seq=cum_ack, advertised_window=avail_window).encode()
        return BridgeFrame(
            frame_type=FrameType.ACK,
            stream_id=self.stream_id,
            sequence_number=self.expected_seq,
            flags=FrameFlags.NONE,
            payload=payload,
        )
