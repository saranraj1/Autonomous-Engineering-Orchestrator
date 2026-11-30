"""Streaming chunk reassembly unpacker for TLV packets."""

from src.tlv_packet import TLVPacket, IncompleteBufferError

class TLVStreamUnpacker:
    def __init__(self):
        self._buf = bytearray()

    def feed_bytes(self, chunk: bytes) -> list[TLVPacket]:
        self._buf.extend(chunk)
        packets = []
        offset = 0
        buf_len = len(self._buf)

        while offset < buf_len:
            try:
                pkt, consumed = TLVPacket.deserialize(bytes(self._buf), offset)
                packets.append(pkt)
                offset += consumed
            except IncompleteBufferError:
                # Not enough bytes for a full packet; wait for next chunk
                break

        if offset > 0:
            self._buf = self._buf[offset:]
        return packets

    def remaining_buffer_size(self) -> int:
        return len(self._buf)
