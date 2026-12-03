"""Telemetry stream collector supporting tag dimensions and percentiles."""
from src.metric_types import MetricPoint, AggregatedMetric
from src.window_bucket import WindowBucket

class TelemetryCollector:
    def __init__(self, window_size: float = 10.0, late_grace_period: float = 5.0):
        self.window_size = window_size
        self.late_grace_period = late_grace_period
        self.buckets = {}  # (name, frozen_tags, window_start) -> WindowBucket
        self.latest_timestamp = 0.0
        self.dropped_late_points = 0

    def record(self, point: MetricPoint):
        if point.timestamp > self.latest_timestamp:
            self.latest_timestamp = point.timestamp
        elif point.timestamp < (self.latest_timestamp - self.late_grace_period):
            self.dropped_late_points += 1
            return

        start = int(point.timestamp // self.window_size) * self.window_size
        frozen_tags = tuple(sorted(point.tags.items()))
        key = (point.name, frozen_tags, start)

        if key not in self.buckets:
            self.buckets[key] = WindowBucket(start, start + self.window_size)
        self.buckets[key].add(point.value)

    def flush(self) -> list:
        results = []
        for (name, frozen_tags, start), b in sorted(self.buckets.items(), key=lambda x: (x[0][0], x[0][2])):
            min_v, max_v, p95_v = b.compute_summary()
            results.append(AggregatedMetric(
                name=name,
                window_start=b.window_start,
                window_end=b.window_end,
                count=b.count,
                sum_val=b.sum_val,
                min_val=min_v,
                max_val=max_v,
                p95=p95_v,
                tags=dict(frozen_tags),
            ))
        self.buckets.clear()
        return results
