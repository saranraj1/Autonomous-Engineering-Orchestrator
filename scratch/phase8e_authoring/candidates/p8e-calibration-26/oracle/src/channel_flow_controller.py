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
        if self.buffer.is_full():
            raise BackpressureExceededError(f"Buffer reached capacity {self.capacity}")
        success = self.buffer.push(item)
        if success:
            alert = self.watermark.check_and_notify(self.buffer.size(), self.capacity)
            if alert:
                self.last_alert = alert
        return success

    def poll(self):
        val = self.buffer.pop()
        if val is not None:
            alert = self.watermark.check_and_notify(self.buffer.size(), self.capacity)
            if alert:
                self.last_alert = alert
        return val

    def current_depth(self) -> int:
        return self.buffer.size()
