"""Acceptance tests for metric telemetry aggregation."""
from src.metric_types import MetricPoint
from src.telemetry_collector import TelemetryCollector

def test_percentile_and_summary_statistics():
    collector = TelemetryCollector(window_size=10.0)
    for i in range(1, 101):
        collector.record(MetricPoint("cpu_util", float(i), 5.0, tags={"host": "srv1"}))

    res = collector.flush()
    assert len(res) == 1
    agg = res[0]
    assert agg.name == "cpu_util"
    assert agg.count == 100
    assert agg.min_val == 1.0
    assert agg.max_val == 100.0
    assert agg.p95 == 95.0
    assert agg.tags == {"host": "srv1"}

def test_multidimensional_tag_isolation():
    collector = TelemetryCollector(window_size=10.0)
    collector.record(MetricPoint("latency", 10.0, 2.0, tags={"env": "prod"}))
    collector.record(MetricPoint("latency", 50.0, 3.0, tags={"env": "dev"}))

    res = collector.flush()
    assert len(res) == 2
    envs = {r.tags["env"]: r.sum_val for r in res}
    assert envs["prod"] == 10.0
    assert envs["dev"] == 50.0
