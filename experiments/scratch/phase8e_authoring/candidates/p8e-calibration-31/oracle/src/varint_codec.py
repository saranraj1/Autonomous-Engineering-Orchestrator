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
        if value >= (1 << cls.MAX_BITS):
            raise VarintOverflowError("Value exceeds 64-bit unsigned maximum")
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
        if offset >= len(buf):
            raise IncompleteBufferError("Buffer exhausted before reading varint")
        res = 0
        shift = 0
        curr = offset
        while True:
            if curr >= len(buf):
                raise IncompleteBufferError("Incomplete varint stream: truncated continuation byte")
            b = buf[curr]
            curr += 1
            res |= (b & 0x7F) << shift
            if (b & 0x80) == 0:
                break
            shift += 7
            if shift >= cls.MAX_BITS:
                raise VarintOverflowError("Varint exceeds 64-bit unsigned limit")
        return res, curr - offset
