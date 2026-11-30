"""Invariant boundary test suite for Varint TLV Codec."""

import pytest
import zlib
from src.varint_codec import VarintCodec, VarintError, VarintOverflowError, IncompleteBufferError
from src.tlv_packet import TLVPacket, TLVChecksumError, MalformedTagError

def test_negative_varint_rejected():
    with pytest.raises(VarintError):
        VarintCodec.encode(-1)

def test_truncated_varint_stream_raises_incomplete():
    # 0x80 indicates continuation, but buffer ends immediately
    with pytest.raises(IncompleteBufferError):
        VarintCodec.decode(b"\x80")

def test_malformed_negative_tag_rejected():
    with pytest.raises(MalformedTagError):
        TLVPacket(tag=-5, payload=b"data")

def test_checksum_corruption_detected():
    packet = TLVPacket(tag=1, payload=b"critical secret message")
    raw = bytearray(packet.serialize())
    # Corrupt payload byte
    raw[len(raw) - 6] ^= 0xFF
    with pytest.raises(TLVChecksumError):
        TLVPacket.deserialize(bytes(raw))
