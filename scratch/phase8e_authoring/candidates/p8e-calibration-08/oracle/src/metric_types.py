"""Metric data structures with complete summary statistics."""
from dataclasses import dataclass, field

@dataclass
class MetricPoint:
    name: str
    value: float
    timestamp: float
    tags: dict = field(default_factory=dict)

@dataclass
class AggregatedMetric:
    name: str
    window_start: float
    window_end: float
    count: int
    sum_val: float
    min_val: float
    max_val: float
    p95: float
    tags: dict = field(default_factory=dict)
