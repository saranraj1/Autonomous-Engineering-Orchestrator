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
        self.payload = bytes(payload)

    def serialize(self) -> bytes:
        tag_bytes = VarintCodec.encode(self.tag)
        len_bytes = VarintCodec.encode(len(self.payload))
        data_to_checksum = tag_bytes + len_bytes + self.payload
        checksum = zlib.adler32(data_to_checksum) & 0xFFFFFFFF
        checksum_bytes = checksum.to_bytes(4, "big")
        return data_to_checksum + checksum_bytes

    @classmethod
    def deserialize(cls, data: bytes, offset: int = 0) -> tuple["TLVPacket", int]:
        start = offset
        tag, tag_consumed = VarintCodec.decode(data, offset)
        offset += tag_consumed

        payload_len, len_consumed = VarintCodec.decode(data, offset)
        offset += len_consumed

        if len(data) < offset + payload_len + 4:
            raise IncompleteBufferError("Insufficient bytes for payload and checksum")

        payload = data[offset:offset + payload_len]
        offset += payload_len

        expected_checksum = int.from_bytes(data[offset:offset + 4], "big")
        offset += 4

        actual_checksum = zlib.adler32(data[start:offset - 4]) & 0xFFFFFFFF
        if actual_checksum != expected_checksum:
            raise TLVChecksumError(
                f"Checksum mismatch: expected {expected_checksum:#010x}, got {actual_checksum:#010x}"
            )

        return cls(tag, payload), offset - start
