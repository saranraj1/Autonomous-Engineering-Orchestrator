"""Stage 1: Record ingestion parser."""
from src.record import StreamRecord

def parse_record(raw: dict) -> StreamRecord:
    rec_id = raw.get("id", "unknown")
    version = raw.get("v", 1)
    # Bug: rejects version 2 records with ValueError
    if version != 1:
        raise ValueError(f"Unsupported schema version: {version}")
    return StreamRecord(record_id=rec_id, version=1, data=raw.get("payload", {}))
