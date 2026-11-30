"""Acceptance tests for binary frame decoding and stream reassembly."""

from src.crc16_verifier import CRC16Verifier
from src.stream_session import StreamSession

def make_frame(stream_id: int, ftype: int, payload: bytes) -> bytes:
    magic = b"\xAA\x55"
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
