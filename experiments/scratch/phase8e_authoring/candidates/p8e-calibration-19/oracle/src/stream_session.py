"""Stream session reassembling fragmented frame buffers."""

from src.frame_decoder import FrameDecoder, Frame

class StreamSession:
    def __init__(self):
        self._buffer = bytearray()

    def feed_bytes(self, chunk: bytes) -> list[Frame]:
        self._buffer.extend(chunk)
        frames = []
        offset = 0
        buf_len = len(self._buffer)

        while offset < buf_len:
            frame, consumed = FrameDecoder.decode_one(bytes(self._buffer[offset:]))
            if frame is None or consumed == 0:
                break
            frames.append(frame)
            offset += consumed

        if offset > 0:
            self._buffer = self._buffer[offset:]

        return frames

    def buffered_bytes_count(self) -> int:
        return len(self._buffer)
