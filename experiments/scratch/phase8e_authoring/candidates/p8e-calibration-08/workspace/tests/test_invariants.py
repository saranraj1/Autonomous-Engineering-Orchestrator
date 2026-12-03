"""Invariant tests for metric telemetry aggregation."""
from src.metric_types import MetricPoint
from src.telemetry_collector import TelemetryCollector

def test_late_arrival_points_beyond_grace_period_dropped():
    collector = TelemetryCollector(window_size=10.0, late_grace_period=5.0)
    collector.record(MetricPoint("req", 1.0, 100.0))
    # Point arriving with timestamp 90.0 is late by 10s (> 5.0 grace period)
    collector.record(MetricPoint("req", 1.0, 90.0))

    assert collector.dropped_late_points == 1
    res = collector.flush()
    assert len(res) == 1
    assert res[0].count == 1

def test_empty_flush_produces_zero_aggregations():
    collector = TelemetryCollector(window_size=10.0)
    res = collector.flush()
    assert res == []
