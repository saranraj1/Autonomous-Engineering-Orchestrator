"""CRC-32 checksum calculation and verification."""

import zlib

class CRCVerifier:
    @staticmethod
    def calculate_crc(data: bytes) -> int:
        return zlib.crc32(data) & 0xFFFFFFFF

    @staticmethod
    def verify(data: bytes, expected_crc: int) -> bool:
        return (zlib.crc32(data) & 0xFFFFFFFF) == expected_crc
