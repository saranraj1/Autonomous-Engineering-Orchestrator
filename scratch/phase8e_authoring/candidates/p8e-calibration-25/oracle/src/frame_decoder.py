"""Binary frame decoder for length-prefixed stream frames."""

from src.crc16_verifier import CRC16Verifier

class FrameDecodeError(Exception):
    pass

class FrameCorruptionError(FrameDecodeError):
    pass

class FrameBoundsError(FrameDecodeError):
    pass

class Frame:
    def __init__(self, stream_id: int, frame_type: int, payload: bytes):
        self.stream_id = stream_id
        self.frame_type = frame_type
        self.payload = payload

    def __eq__(self, other):
        if not isinstance(other, Frame):
            return False
        return (self.stream_id == other.stream_id and 
                self.frame_type == other.frame_type and 
                self.payload == other.payload)

class FrameDecoder:
    MAGIC = b"\xAA\x55"
    MAX_PAYLOAD = 1024
    HEADER_SIZE = 7  # 2 magic + 2 stream_id + 1 type + 2 length
    CRC_SIZE = 2

    @classmethod
    def decode_one(cls, buf: bytes) -> tuple[Frame | None, int]:
        if len(buf) < cls.HEADER_SIZE + cls.CRC_SIZE:
            return None, 0
        if buf[:2] != cls.MAGIC:
            raise FrameDecodeError("Invalid frame magic prefix")

        stream_id = int.from_bytes(buf[2:4], "big")
        frame_type = buf[4]
        payload_len = int.from_bytes(buf[5:7], "big")

        if payload_len > cls.MAX_PAYLOAD:
            raise FrameBoundsError(f"Payload length {payload_len} exceeds max {cls.MAX_PAYLOAD}")

        total_frame_len = cls.HEADER_SIZE + payload_len + cls.CRC_SIZE
        if len(buf) < total_frame_len:
            return None, 0

        payload = buf[cls.HEADER_SIZE : cls.HEADER_SIZE + payload_len]
        expected_crc = int.from_bytes(buf[cls.HEADER_SIZE + payload_len : total_frame_len], "big")

        crc_covered_data = buf[2 : cls.HEADER_SIZE + payload_len]
        if not CRC16Verifier.verify(crc_covered_data, expected_crc):
            raise FrameCorruptionError("Frame CRC-16 checksum mismatch")

        return Frame(stream_id, frame_type, payload), total_frame_len
