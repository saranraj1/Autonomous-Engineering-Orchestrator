"""CRC-16-CCITT checksum calculation and verification."""

class CRC16Verifier:
    POLYNOMIAL = 0x1021

    @classmethod
    def calculate_crc(cls, data: bytes) -> int:
        crc = 0xFFFF
        for b in data:
            crc ^= (b << 8)
            for _ in range(8):
                if crc & 0x8000:
                    crc = ((crc << 1) ^ cls.POLYNOMIAL) & 0xFFFF
                else:
                    crc = (crc << 1) & 0xFFFF
        return crc

    @classmethod
    def verify(cls, data: bytes, expected_crc: int) -> bool:
        return cls.calculate_crc(data) == expected_crc
