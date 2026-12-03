"""Invariant tests for crash-safe WAL recovery and SSTable key ordering."""

from src.lsm_engine import LSMEngine

def test_crash_recovery_reconstructs_unflushed_mutations():
    engine1 = LSMEngine(max_memtable_size=5)
    engine1.put("crash_k1", "c_val1")
    engine1.put("crash_k2", "c_val2")
    
    # Simulate crash before flush (memtable destroyed, WAL persists)
    engine2 = LSMEngine(max_memtable_size=5)
    engine2.wal.records = list(engine1.wal.records)
    engine2.recover_from_wal()

    assert engine2.get("crash_k1") == "c_val1"
    assert engine2.get("crash_k2") == "c_val2"

def test_sstable_segment_keys_are_strictly_sorted():
    engine = LSMEngine(max_memtable_size=3)
    engine.put("z_key", "z")
    engine.put("a_key", "a")
    engine.put("m_key", "m") # flushes

    assert len(engine.segments) == 1
    seg = engine.segments[0]
    keys = [k for k, _ in seg.data]
    assert keys == sorted(keys)
    assert keys == ["a_key", "m_key", "z_key"]
