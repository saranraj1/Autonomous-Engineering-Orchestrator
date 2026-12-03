"""Acceptance tests for LSM tree memtable threshold flush and SSTable queries."""

from src.lsm_engine import LSMEngine

def test_memtable_flush_to_immutable_sstable_on_threshold():
    engine = LSMEngine(max_memtable_size=3)
    engine.put("k1", "v1")
    engine.put("k2", "v2")
    assert len(engine.segments) == 0
    assert engine.memtable.size() == 2

    # 3rd put hits threshold -> flushes to SSTable segment 1
    engine.put("k3", "v3")
    assert len(engine.segments) == 1
    assert engine.memtable.size() == 0
    assert len(engine.wal.records) == 0

    # Queries for flushed keys work via SSTable segment
    assert engine.get("k1") == "v1"
    assert engine.get("k2") == "v2"
    assert engine.get("k3") == "v3"

def test_point_query_prioritizes_active_memtable_over_flushed_sstable():
    engine = LSMEngine(max_memtable_size=2)
    engine.put("a", "old_val")
    engine.put("b", "b_val") # flushes [a, b] to segment 1

    # Overwrite 'a' in fresh memtable
    engine.put("a", "new_val")
    assert engine.get("a") == "new_val"
