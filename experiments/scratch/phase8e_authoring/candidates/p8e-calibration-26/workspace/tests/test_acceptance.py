"""Acceptance tests for circular ring buffer capacity and FIFO ordering."""

from src.channel_flow_controller import ChannelFlowController

def test_circular_fifo_offer_and_poll():
    controller = ChannelFlowController(capacity=3)
    assert controller.offer("a") is True
    assert controller.offer("b") is True
    assert controller.poll() == "a"
    assert controller.offer("c") is True
    assert controller.poll() == "b"
    assert controller.poll() == "c"
    assert controller.poll() is None

def test_watermark_alert_notification():
    controller = ChannelFlowController(capacity=10)
    # Fill up to 8 items (80% -> triggers HIGH_WATERMARK)
    for i in range(8):
        controller.offer(f"item_{i}")
    assert controller.last_alert == "HIGH_WATERMARK"

    # Drain down to 2 items (20% -> triggers LOW_WATERMARK)
    for _ in range(6):
        controller.poll()
    assert controller.last_alert == "LOW_WATERMARK"
