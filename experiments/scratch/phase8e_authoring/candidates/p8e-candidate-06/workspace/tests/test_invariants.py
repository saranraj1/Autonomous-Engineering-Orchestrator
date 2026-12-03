import pytest
from src.stage_parser import parse_record
from src.stage_transform import transform_record
from src.quarantine import QuarantineManager
from src.stage_sink import StreamSink

def test_v1_legacy_compatibility_unbroken():
    rec = parse_record({"id": "v1_pure", "v": 1, "payload": {"amount": 12.0, "email": "legacy@old.org"}})
    res = transform_record(rec)
    assert res.data["amount_cents"] == 1200
    assert res.data["masked_email"] == "l***@old.org"

def test_no_record_loss_invariant():
    q = QuarantineManager()
    sink = StreamSink(q)
    stream = [
        {"id": "ok1", "v": 1, "payload": {"amount": 5.0, "email": "a@b.com"}},
        {"id": "err1", "v": 999, "payload": {}},
        {"id": "ok2", "v": 2, "payload": {"user": {"email": "c@d.com"}, "transaction": {"amount": 15.0}}},
        {"id": "err2", "v": 404, "payload": {}},
    ]
    sink.process_stream(stream, parse_record, transform_record)
    assert len(sink.committed) + len(q.quarantined) == len(stream)
    assert len(sink.committed) == 2
    assert len(q.quarantined) == 2
