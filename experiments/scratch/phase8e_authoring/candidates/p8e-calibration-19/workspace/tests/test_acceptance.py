"""Acceptance tests for binary frame decoding and stream reassembly."""

import zlib
from src.stream_session import StreamSession
from src.frame_decoder import FrameDecoder

def make_raw_frame(stream_id: int, ptype: int, payload: bytes) -> bytes:
    magic = b"\xAA\x55"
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
