"""Acceptance test suite for Varint TLV Codec and Stream Unpacker."""

import pytest
from src.varint_codec import VarintCodec
from src.tlv_packet import TLVPacket
from src.tlv_stream_unpacker import TLVStreamUnpacker

def test_varint_encode_decode_roundtrip():
    values = [0, 1, 127, 128, 300, 16384, 2097151, 2147483647, 9223372036854775807]
    for val in values:
        encoded = VarintCodec.encode(val)
        decoded, consumed = VarintCodec.decode(encoded)
        assert decoded == val
        assert consumed == len(encoded)

def test_tlv_packet_serialize_deserialize_roundtrip():
    packet = TLVPacket(tag=42, payload=b"hello binary world")
    raw = packet.serialize()
    deserialized, consumed = TLVPacket.deserialize(raw)
    assert deserialized.tag == 42
    assert deserialized.payload == b"hello binary world"
    assert consumed == len(raw)

def test_stream_unpacker_chunk_reassembly():
    unpacker = TLVStreamUnpacker()
    p1 = TLVPacket(tag=101, payload=b"chunk_one_payload")
    p2 = TLVPacket(tag=102, payload=b"chunk_two_payload")
    raw = p1.serialize() + p2.serialize()

    # Feed in arbitrary 5-byte chunks to test fragmentation
    collected = []
    chunk_size = 5
    for i in range(0, len(raw), chunk_size):
        chunk = raw[i:i + chunk_size]
        res = unpacker.feed_bytes(chunk)
        collected.extend(res)

    assert len(collected) == 2
    assert collected[0].tag == 101
    assert collected[0].payload == b"chunk_one_payload"
    assert collected[1].tag == 102
    assert collected[1].payload == b"chunk_two_payload"
    assert unpacker.remaining_buffer_size() == 0
