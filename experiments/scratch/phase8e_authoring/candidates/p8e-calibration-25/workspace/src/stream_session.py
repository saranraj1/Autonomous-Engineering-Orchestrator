"""Stream session reassembling fragmented frame buffers."""

from src.frame_decoder import FrameDecoder, Frame

class StreamSession:
    def __init__(self):
        self._buffer = bytearray()

    def feed_bytes(self, chunk: bytes) -> list[Frame]:
        # Defect: overwrites buffer on each chunk instead of accumulating
        self._buffer = bytearray(chunk)
        frames = []
        frame, consumed = FrameDecoder.decode_one(bytes(self._buffer))
        if frame:
            frames.append(frame)
        return frames

    def buffered_bytes_count(self) -> int:
        return len(self._buffer)
