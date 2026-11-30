"""Binary frame decoder for length-prefixed stream frames."""

from src.crc16_verifier import CRC16Verifier

class FrameDecodeError(Exception):
    pass

class Frame:
    def __init__(self, stream_id: int, frame_type: int, payload: bytes):
        self.stream_id = stream_id
        self.frame_type = frame_type
        self.payload = payload

class FrameDecoder:
    MAGIC = b"\xAA\x55"

    @classmethod
    def decode_one(cls, buf: bytes) -> tuple[Frame | None, int]:
        # Defect: assumes fixed 4-byte payload and ignores CRC
        if len(buf) < 9:
            return None, 0
        if buf[:2] != cls.MAGIC:
            raise FrameDecodeError("Invalid frame magic prefix")
        stream_id = int.from_bytes(buf[2:4], "big")
        frame_type = buf[4]
        payload = buf[5:9]
        return Frame(stream_id, frame_type, payload), 9
