"""Watermark event listener and threshold evaluator."""

class WatermarkNotifier:
    def __init__(self, high_watermark_pct: float = 0.8, low_watermark_pct: float = 0.2):
        self.high_watermark_pct = high_watermark_pct
        self.low_watermark_pct = low_watermark_pct
        self.high_alert_fired = False

    def check_and_notify(self, current_fill: int, capacity: int) -> str | None:
        fill_ratio = current_fill / float(capacity)
        if not self.high_alert_fired and fill_ratio >= self.high_watermark_pct:
            self.high_alert_fired = True
            return "HIGH_WATERMARK"
        elif self.high_alert_fired and fill_ratio <= self.low_watermark_pct:
            self.high_alert_fired = False
            return "LOW_WATERMARK"
        return None
