"""Invariant tests for CRC-16 corruption rejection and payload boundary limits."""

import pytest
from src.stream_session import StreamSession
from src.frame_decoder import FrameCorruptionError, FrameBoundsError
from src.crc16_verifier import CRC16Verifier

def test_corrupted_crc_raises_frame_corruption_error():
    session = StreamSession()
    magic = b"\xAA\x55"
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
    magic = b"\xAA\x55"
    sid = (1).to_bytes(2, "big")
    t = bytes([1])
    # 2000 is legal in 2 bytes (2000 <= 65535) but exceeds MAX_PAYLOAD (1024)
    length = (2000).to_bytes(2, "big")
    corrupt_header = magic + sid + t + length + b"\x00" * 4

    with pytest.raises(FrameBoundsError, match="exceeds max 1024"):
        session.feed_bytes(corrupt_header)
