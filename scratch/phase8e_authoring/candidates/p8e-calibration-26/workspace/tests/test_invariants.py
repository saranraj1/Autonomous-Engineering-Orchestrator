"""Invariant tests for backpressure rejection and strict capacity boundaries."""

import pytest
from src.channel_flow_controller import ChannelFlowController, BackpressureExceededError

def test_buffer_full_raises_backpressure_exceeded_error():
    controller = ChannelFlowController(capacity=2)
    assert controller.offer("m1") is True
    assert controller.offer("m2") is True
    
    # 3rd offer on capacity 2 must raise BackpressureExceededError
    with pytest.raises(BackpressureExceededError, match="Buffer reached capacity 2"):
        controller.offer("overflow_item")

def test_backpressure_does_not_corrupt_existing_elements():
    controller = ChannelFlowController(capacity=2)
    controller.offer("first")
    controller.offer("second")

    try:
        controller.offer("bad")
    except BackpressureExceededError:
        pass

    assert controller.current_depth() == 2
    assert controller.poll() == "first"
    assert controller.poll() == "second"
