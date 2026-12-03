"""Invariant tests for buffer boundaries, index safety, and PRNG integrity."""

import pytest
from src.sampler.reservoir_buffer import ReservoirBuffer
from src.sampler.probability_engine import ProbabilityEngine


def test_buffer_boundary_invariants():
    buf = ReservoirBuffer(capacity=2)
    assert buf.is_full() is False
    buf.append("a")
    assert buf.is_full() is False
    buf.append("b")
    assert buf.is_full() is True
    with pytest.raises(OverflowError):
        buf.append("c")
    # Replace at valid index
    buf.replace_at(1, "b_updated")
    assert buf.get_items() == ["a", "b_updated"]
    # Replace out of bounds raises IndexError
    with pytest.raises(IndexError):
        buf.replace_at(2, "bad")
    with pytest.raises(IndexError):
        buf.replace_at(-1, "bad")


def test_probability_engine_algorithm_r_bounds():
    engine = ProbabilityEngine(seed=42)
    # When n <= k, probability is 1.0 (though engine is only called when n > k)
    # Verify slot selection is always within [0, k-1]
    k = 5
    for n in range(6, 100):
        replace, slot = engine.should_replace(k, n)
        if replace:
            assert 0 <= slot < k
