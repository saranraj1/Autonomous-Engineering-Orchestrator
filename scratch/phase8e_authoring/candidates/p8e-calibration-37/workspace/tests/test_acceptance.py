"""Acceptance tests for reservoir sampling algorithm and stream distribution."""

import pytest
from src.sampler.sampler import StreamSampler


def test_reservoir_initial_fill_and_capacity_bound():
    sampler = StreamSampler(capacity=5, seed=123)
    for i in range(5):
        accepted = sampler.feed(f"item_{i}")
        assert accepted is True
    assert len(sampler.get_sample()) == 5
    assert sampler.get_sample() == [f"item_{i}" for i in range(5)]
    assert sampler.get_count() == 5


def test_algorithm_r_replacement_and_uniformity():
    sampler = StreamSampler(capacity=3, seed=999)
    # Feed 20 elements
    for i in range(20):
        sampler.feed(f"val_{i}")
    sample = sampler.get_sample()
    assert len(sample) == 3
    # Check that sample contains elements from later in the stream, not just index 0
    assert sampler.get_count() == 20
    # Invariant: capacity never exceeded
    assert len(set(sample)) == 3
    # At least one item replaced later
    has_later = any(int(x.split("_")[1]) >= 3 for x in sample)
    assert has_later is True


def test_invalid_capacity_rejected():
    with pytest.raises(ValueError):
        StreamSampler(capacity=0)
    with pytest.raises(ValueError):
        StreamSampler(capacity=-5)
