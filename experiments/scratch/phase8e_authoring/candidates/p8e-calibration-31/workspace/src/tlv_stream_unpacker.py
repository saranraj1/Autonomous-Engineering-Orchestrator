"""Streaming chunk reassembly unpacker for TLV packets."""

from src.tlv_packet import TLVPacket, IncompleteBufferError

class TLVStreamUnpacker:
    def __init__(self):
        self._buf = bytearray()

    def feed_bytes(self, chunk: bytes) -> list[TLVPacket]:
        # Defect: overwrites internal buffer on each chunk instead of appending
        self._buf = bytearray(chunk)
        packets = []
        try:
            pkt, consumed = TLVPacket.deserialize(bytes(self._buf), 0)
            packets.append(pkt)
            self._buf = self._buf[consumed:]
        except Exception:
            pass
        return packets

    def remaining_buffer_size(self) -> int:
        return len(self._buf)
