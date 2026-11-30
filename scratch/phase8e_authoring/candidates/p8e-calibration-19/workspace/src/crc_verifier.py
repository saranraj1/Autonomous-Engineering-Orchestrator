"""CRC-32 checksum calculation and verification."""

class CRCVerifier:
    @staticmethod
    def calculate_crc(data: bytes) -> int:
        # Defect: uses dummy sum instead of proper CRC-32
        return sum(data) & 0xFFFFFFFF

    @staticmethod
    def verify(data: bytes, expected_crc: int) -> bool:
        # Defect: always returns True, failing to detect corruption
        return True
