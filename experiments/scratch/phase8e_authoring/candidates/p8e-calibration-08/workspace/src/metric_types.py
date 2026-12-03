"""Metric data structures."""
from dataclasses import dataclass

@dataclass
class MetricPoint:
    name: str
    value: float
    timestamp: float

@dataclass
class AggregatedMetric:
    name: str
    window_start: float
    window_end: float
    count: int
    sum_val: float
    # Defect: missing min_val, max_val, p95, and tags
