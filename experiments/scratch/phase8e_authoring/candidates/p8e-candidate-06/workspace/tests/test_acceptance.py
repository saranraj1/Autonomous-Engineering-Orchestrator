import pytest
from src.stage_parser import parse_record
from src.stage_transform import transform_record
from src.quarantine import QuarantineManager
from src.stage_sink import StreamSink

def test_mixed_v1_v2_stream_processing():
    q = QuarantineManager()
    sink = StreamSink(q)
    stream = [
        {"id": "r1", "v": 1, "payload": {"amount": 25.5, "email": "alice@corp.com"}},
        {"id": "r2", "v": 2, "payload": {"user": {"email": "bob@domain.org"}, "transaction": {"amount": 100.0}}},
    ]
    sink.process_stream(stream, parse_record, transform_record)
    assert len(sink.committed) == 2
    assert sink.committed[0].data["amount_cents"] == 2550
    assert sink.committed[1].data["amount_cents"] == 10000
    assert len(q.quarantined) == 0

def test_malformed_record_quarantined():
    q = QuarantineManager()
    sink = StreamSink(q)
    stream = [
        {"id": "good", "v": 1, "payload": {"amount": 10.0, "email": "test@test.com"}},
        {"id": "bad_v", "v": 99, "payload": {}},  # Unsupported version
    ]
    sink.process_stream(stream, parse_record, transform_record)
    assert len(sink.committed) == 1
    assert len(q.quarantined) == 1
    assert q.quarantined[0]["stage"] == "parser"
