"""Invariant tests for CRC corruption and frame bounds rejection."""

import pytest
import zlib
from src.stream_session import StreamSession
from src.frame_decoder import FrameCorruptionError, FrameBoundsError

def test_corrupted_crc_raises_frame_corruption_error():
    session = StreamSession()
    magic = b"\xAA\x55"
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
    magic = b"\xAA\x55"
    sid = (1).to_bytes(2, "big")
    t = bytes([1])
    length = (70000).to_bytes(2, "big")  # 70000 > 65535
    corrupt_header = magic + sid + t + length + b"\x00" * 10
    
    with pytest.raises(FrameBoundsError, match="exceeds max"):
        session.feed_bytes(corrupt_header)
