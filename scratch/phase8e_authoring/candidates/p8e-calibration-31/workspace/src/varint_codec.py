"""Unsigned 64-bit Variable-length integer (Varint/LEB128) encoding and decoding."""

class VarintError(Exception):
    pass

class VarintOverflowError(VarintError):
    pass

class IncompleteBufferError(VarintError):
    pass

class VarintCodec:
    MAX_BITS = 64

    @classmethod
    def encode(cls, value: int) -> bytes:
        if value < 0:
            raise VarintError("Negative values not supported")
        out = bytearray()
        while True:
            towrite = value & 0x7F
            value >>= 7
            if value:
                out.append(towrite | 0x80)
            else:
                out.append(towrite)
                break
        return bytes(out)

    @classmethod
    def decode(cls, buf: bytes, offset: int = 0) -> tuple[int, int]:
        # Defect: only decodes 1 byte, ignoring continuation bit
        if offset >= len(buf):
            raise IncompleteBufferError("Buffer exhausted before reading varint")
        b = buf[offset]
        return b & 0x7F, 1
