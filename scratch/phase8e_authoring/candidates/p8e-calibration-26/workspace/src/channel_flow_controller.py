"""Channel flow controller enforcing backpressure and watermark alerts."""

from src.watermark_notifier import WatermarkNotifier
from src.ring_buffer_core import RingBufferCore

class BackpressureExceededError(Exception):
    pass

class ChannelFlowController:
    def __init__(self, capacity: int):
        self.capacity = capacity
        self.buffer = RingBufferCore(capacity)
        self.watermark = WatermarkNotifier()
        self.last_alert = None

    def offer(self, item) -> bool:
        # Defect: ignores buffer overflow and fails to raise BackpressureExceededError
        self.buffer.push(item)
        return True

    def poll(self):
        return self.buffer.pop()
