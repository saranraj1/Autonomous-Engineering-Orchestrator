"""Record serialization and transformation codec."""

class RecordCodec:
    @staticmethod
    def transform_value(source_val: str) -> str:
        # Transformation: lowercase and strip whitespace (normalization migration)
        return source_val.strip().lower()

    @staticmethod
    def encode_row(row_dict: dict) -> dict:
        return dict(row_dict)

    @staticmethod
    def decode_row(stored_dict: dict) -> dict:
        return dict(stored_dict)
