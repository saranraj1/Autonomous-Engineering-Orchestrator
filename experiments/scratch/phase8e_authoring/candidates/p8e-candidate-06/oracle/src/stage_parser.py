"""Stage 1: Record ingestion parser supporting v1 and v2."""
from src.record import StreamRecord

def parse_record(raw: dict) -> StreamRecord:
    rec_id = raw.get("id", "unknown")
    version = raw.get("v", 1)
    if version not in (1, 2):
        raise ValueError(f"Unsupported schema version: {version}")
    return StreamRecord(record_id=rec_id, version=version, data=raw.get("payload", {}))
