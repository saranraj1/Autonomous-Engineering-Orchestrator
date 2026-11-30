"""Tag-Length-Value (TLV) packet representation with Adler-32 checksum guard."""

import zlib
from src.varint_codec import VarintCodec, IncompleteBufferError

class TLVError(Exception):
    pass

class TLVPayloadLengthError(TLVError):
    pass

class TLVChecksumError(TLVError):
    pass

class MalformedTagError(TLVError):
    pass

class TLVPacket:
    def __init__(self, tag: int, payload: bytes):
        if tag < 0:
            raise MalformedTagError("Tag must be non-negative")
        self.tag = tag
        self.payload = payload

    def serialize(self) -> bytes:
        # Defect: outputs dummy 0 checksum and uses fixed length byte
        tag_bytes = VarintCodec.encode(self.tag)
        len_bytes = VarintCodec.encode(len(self.payload))
        return tag_bytes + len_bytes + self.payload + b"\x00\x00\x00\x00"

    @classmethod
    def deserialize(cls, data: bytes, offset: int = 0) -> tuple["TLVPacket", int]:
        # Defect: ignores checksum validation and payload length check
        tag, tag_len = VarintCodec.decode(data, offset)
        curr = offset + tag_len
        payload_len, len_len = VarintCodec.decode(data, curr)
        curr += len_len
        payload = data[curr:curr + payload_len]
        return cls(tag, payload), (curr + payload_len + 4) - offset
