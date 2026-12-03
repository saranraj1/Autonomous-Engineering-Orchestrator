"""Telemetry stream collector."""
from src.metric_types import MetricPoint, AggregatedMetric
from src.window_bucket import WindowBucket

class TelemetryCollector:
    def __init__(self, window_size: float = 10.0):
        self.window_size = window_size
        self.buckets = {}  # window_start -> WindowBucket

    def record(self, point: MetricPoint):
        start = int(point.timestamp // self.window_size) * self.window_size
        if start not in self.buckets:
            self.buckets[start] = WindowBucket(start, start + self.window_size)
        self.buckets[start].add(point.value)

    def flush(self) -> list:
        # Defect: emits AggregatedMetric without min, max, p95, or tags
        results = []
        for start, b in sorted(self.buckets.items()):
            results.append(AggregatedMetric(
                name="metric",
                window_start=b.window_start,
                window_end=b.window_end,
                count=b.count,
                sum_val=b.sum_val,
            ))
        self.buckets.clear()
        return results
