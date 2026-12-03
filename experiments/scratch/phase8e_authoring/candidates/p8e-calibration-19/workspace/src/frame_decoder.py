"""Binary frame decoder for length-prefixed protocol frames."""

from src.crc_verifier import CRCVerifier

class FrameDecodeError(Exception):
    pass

class Frame:
    def __init__(self, stream_id: int, payload_type: int, payload: bytes):
        self.stream_id = stream_id
        self.payload_type = payload_type
        self.payload = payload

class FrameDecoder:
    MAGIC = b"\xAA\x55"

    @classmethod
    def decode_one(cls, buf: bytes) -> tuple[Frame | None, int]:
        # Defect: assumes fixed 4-byte payload and does not verify CRC
        if len(buf) < 10:
            return None, 0
        if buf[:2] != cls.MAGIC:
            raise FrameDecodeError("Invalid frame magic")
        
        # Hardcodes payload length to 4
        stream_id = int.from_bytes(buf[2:4], "big")
        ptype = buf[4]
        payload = buf[5:9]
        return Frame(stream_id, ptype, payload), 9
