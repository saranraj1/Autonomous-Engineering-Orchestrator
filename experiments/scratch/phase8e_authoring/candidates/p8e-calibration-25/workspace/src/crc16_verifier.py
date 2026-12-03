"""CRC-16-CCITT checksum calculation and verification."""

class CRC16Verifier:
    @staticmethod
    def calculate_crc(data: bytes) -> int:
        # Defect: dummy sum fails to compute valid CRC-16
        return sum(data) & 0xFFFF

    @staticmethod
    def verify(data: bytes, expected_crc: int) -> bool:
        # Defect: always returns True, missing corruption
        return True
