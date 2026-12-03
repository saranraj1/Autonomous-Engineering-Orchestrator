"""Candidate task builder for Phase 8E Stage 2 Calibration Batch 2.

Constructs 9 NEW candidate engineering tasks:
- Tier 1: p8e-calibration-07 (Event Subscription Filter Routing)
- Tier 1: p8e-calibration-08 (Metric Telemetry Aggregator with Rolling Windows)
- Tier 1: p8e-calibration-09 (Distributed Cache Eviction with LRU Multi-Index)
- Tier 2: p8e-calibration-10 (Job Workflow Engine with Step Compensation)
- Tier 2: p8e-calibration-11 (Multi-Resource Lock Arbiter with Deadlock Detection)
- Tier 2: p8e-calibration-12 (Async Connection Pool with Drain & Circuit Breaker)
- Tier 3: p8e-calibration-13 (Versioned Schema Migration with Bi-Directional Dual-Writing)
- Tier 3: p8e-calibration-14 (Event Sourcing Aggregator with Snapshot Checkpointing)
- Tier 3: p8e-calibration-15 (Plugin Extension System with Sandboxing & Leak Guard)
"""

import json
import os
import sys

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.abspath("."))

from experiments.scratch.phase8e_authoring.qualification.models import (
    CandidateTaskPackage,
    StructuredDifficultyRecord,
)


# ==============================================================================
# TIER 1: CANDIDATE 07 (Event Subscription Filter Routing)
# ==============================================================================
def build_candidate_07() -> CandidateTaskPackage:
    diff_rec = StructuredDifficultyRecord(
        task_id="p8e-calibration-07",
        tier="Tier 1",
        domain_family="Event Broker & Subscription Routing",
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Hierarchical event pipeline: subscription_router -> filter_engine -> event_schema",
        cross_boundary_contracts="Event object attributes dictionary, predicate evaluation rules, priority-ordered subscriber queues",
        state_concurrency_requirements="Synchronous event routing with priority dispatch ordering and clean subscription unregistration",
        expected_reasoning_horizon="Simultaneous update across Event model, predicate evaluation engine, and router dispatch sorting",
        expected_non_local_failure_modes="Patching router without updating event schema causes AttributeError on event.attributes; updating schema without filter engine drops predicate matches",
        why_int5_alone_insufficient="INT-5 localized traceback only shows missing attribute in router, prompting local default dict insertion that fails downstream predicate filter engine assertions",
        why_not_merely_more_tokens="Structural multi-module contract evolution across schema, filter, and router; token count is small but requires simultaneous coordination",
    )

    init_schema = '''"""Event data structure."""
from dataclasses import dataclass, field

@dataclass
class Event:
    event_id: str
    topic: str
    payload: dict
    # Defect: missing attributes dictionary and priority integer
'''

    init_filter = '''"""Predicate evaluation engine."""
class FilterEngine:
    def matches(self, event, rules: dict) -> bool:
        # Defect: only checks topic equality, lacks attribute operators (eq, in, gte)
        if "topic" in rules and rules["topic"] != event.topic:
            return False
        return True
'''

    init_router = '''"""Event subscription router."""
from src.filter_engine import FilterEngine

class SubscriptionRouter:
    def __init__(self):
        self.subscribers = {}  # sub_id -> (rules, callback)
        self.filter_engine = FilterEngine()

    def subscribe(self, sub_id: str, rules: dict, callback, priority: int = 0):
        # Defect: ignores priority parameter in registration
        self.subscribers[sub_id] = (rules, callback)

    def unsubscribe(self, sub_id: str):
        self.subscribers.pop(sub_id, None)

    def route(self, event) -> list:
        delivered = []
        for sub_id, (rules, callback) in self.subscribers.items():
            if self.filter_engine.matches(event, rules):
                callback(event)
                delivered.append(sub_id)
        return delivered
'''

    ref_schema = '''"""Event data structure with attributes and priority."""
from dataclasses import dataclass, field

@dataclass
class Event:
    event_id: str
    topic: str
    payload: dict
    attributes: dict = field(default_factory=dict)
    priority: int = 0
'''

    ref_filter = '''"""Predicate evaluation engine with attribute operators."""
class FilterEngine:
    def matches(self, event, rules: dict) -> bool:
        if not rules:
            return True
        if "topic" in rules and rules["topic"] != event.topic:
            return False
        
        attr_rules = rules.get("attributes", {})
        event_attrs = getattr(event, "attributes", {})
        
        for k, cond in attr_rules.items():
            if k not in event_attrs:
                return False
            val = event_attrs[k]
            if isinstance(cond, dict):
                if "eq" in cond and val != cond["eq"]:
                    return False
                if "in" in cond and val not in cond["in"]:
                    return False
                if "gte" in cond and val < cond["gte"]:
                    return False
            else:
                if val != cond:
                    return False
        return True
'''

    ref_router = '''"""Event subscription router with priority-ordered dispatch."""
from src.filter_engine import FilterEngine

class SubscriptionRouter:
    def __init__(self):
        self.subscribers = {}  # sub_id -> (priority, rules, callback)
        self.filter_engine = FilterEngine()

    def subscribe(self, sub_id: str, rules: dict, callback, priority: int = 0):
        self.subscribers[sub_id] = (priority, rules, callback)

    def unsubscribe(self, sub_id: str):
        self.subscribers.pop(sub_id, None)

    def route(self, event) -> list:
        delivered = []
        # Sort subscribers descending by priority
        sorted_subs = sorted(self.subscribers.items(), key=lambda item: item[1][0], reverse=True)
        for sub_id, (_, rules, callback) in sorted_subs:
            if self.filter_engine.matches(event, rules):
                callback(event)
                delivered.append(sub_id)
        return delivered
'''

    test_acc = '''"""Acceptance tests for event subscription filter routing."""
from src.event_schema import Event
from src.subscription_router import SubscriptionRouter

def test_attribute_filter_matching():
    router = SubscriptionRouter()
    received_a = []
    received_b = []
    
    router.subscribe("sub_gold", {"attributes": {"tier": {"eq": "gold"}, "score": {"gte": 50}}}, lambda e: received_a.append(e.event_id))
    router.subscribe("sub_silver", {"attributes": {"tier": {"in": ["silver", "gold"]}}}, lambda e: received_b.append(e.event_id))
    
    e1 = Event("e1", "orders", {"amount": 100}, attributes={"tier": "gold", "score": 80})
    e2 = Event("e2", "orders", {"amount": 50}, attributes={"tier": "silver", "score": 40})
    
    res1 = router.route(e1)
    res2 = router.route(e2)
    
    assert "sub_gold" in res1 and "sub_silver" in res1
    assert "sub_gold" not in res2 and "sub_silver" in res2

def test_priority_ordered_dispatch():
    router = SubscriptionRouter()
    order = []
    
    router.subscribe("low_priority", {}, lambda e: order.append("low"), priority=10)
    router.subscribe("high_priority", {}, lambda e: order.append("high"), priority=100)
    router.subscribe("mid_priority", {}, lambda e: order.append("mid"), priority=50)
    
    e = Event("e1", "alerts", {}, attributes={}, priority=1)
    router.route(e)
    assert order == ["high", "mid", "low"]
'''

    test_inv = '''"""Invariant tests for event subscription filter routing."""
from src.event_schema import Event
from src.subscription_router import SubscriptionRouter

def test_empty_attributes_backward_compatibility():
    router = SubscriptionRouter()
    delivered = []
    router.subscribe("sub_all", {}, lambda e: delivered.append(e.event_id))
    
    e_legacy = Event("e_leg", "telemetry", {"v": 1})
    res = router.route(e_legacy)
    assert "sub_all" in res

def test_unregistered_subscriber_receives_zero_events():
    router = SubscriptionRouter()
    calls = []
    router.subscribe("sub_temp", {}, lambda e: calls.append(e))
    router.unsubscribe("sub_temp")
    
    e = Event("e1", "test", {})
    res = router.route(e)
    assert len(res) == 0
    assert len(calls) == 0
'''

    return CandidateTaskPackage(
        task_id="p8e-calibration-07",
        title="Event Subscription Filter Routing with Priority Dispatch",
        tier="Tier 1",
        domain_family="Event Broker & Subscription Routing",
        description="Evolve the legacy event subscription engine to support structured attribute predicates (eq, in, gte) and priority-ordered subscriber delivery.",
        acceptance_criteria=(
            "Attribute rules with eq, in, and gte operators filter events accurately",
            "Subscribers are invoked in descending order of registered priority",
        ),
        invariant_criteria=(
            "Events created without explicit attributes retain backward compatibility",
            "Unregistered subscribers never receive events and are cleanly evicted",
        ),
        initial_files={
            "src/event_schema.py": init_schema,
            "src/filter_engine.py": init_filter,
            "src/subscription_router.py": init_router,
        },
        reference_solution={
            "src/event_schema.py": ref_schema,
            "src/filter_engine.py": ref_filter,
            "src/subscription_router.py": ref_router,
        },
        test_acceptance_code=test_acc,
        test_invariants_code=test_inv,
        difficulty_record=diff_rec,
        expected_files=("src/event_schema.py", "src/filter_engine.py", "src/subscription_router.py"),
    )


# ==============================================================================
# TIER 1: CANDIDATE 08 (Metric Telemetry Aggregator with Rolling Windows)
# ==============================================================================
def build_candidate_08() -> CandidateTaskPackage:
    diff_rec = StructuredDifficultyRecord(
        task_id="p8e-calibration-08",
        tier="Tier 1",
        domain_family="Observability & Streaming Metrics",
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Stream aggregation graph: telemetry_collector -> window_bucket -> metric_types",
        cross_boundary_contracts="MetricPoint and AggregatedMetric dataclass schemas, fixed window division, quantile and tag calculation",
        state_concurrency_requirements="Sequential time series sample insertion with window boundary closure and late-arrival filtering",
        expected_reasoning_horizon="Reconciling summary dataclass fields, bucket sample retention, and collector tag grouping",
        expected_non_local_failure_modes="Collector tags aggregation fails if AggregatedMetric is not updated with tag metadata; percentiles fail if window bucket does not retain sample values",
        why_int5_alone_insufficient="INT-5 localized traceback highlights missing p95 field in AggregatedMetric, prompting a fake static field without implementing sample sorting in window_bucket",
        why_not_merely_more_tokens="Tightly coupled stream aggregation contract requiring coordinated updates across data models, bucketing algorithms, and collection orchestrator",
    )

    init_types = '''"""Metric data structures."""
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
'''

    init_bucket = '''"""Window bucket storing running stats."""
class WindowBucket:
    def __init__(self, window_start: float, window_end: float):
        self.window_start = window_start
        self.window_end = window_end
        self.count = 0
        self.sum_val = 0.0

    def add(self, value: float):
        self.count += 1
        self.sum_val += value
        # Defect: does not store values for quantile/p95, does not compute min/max
'''

    init_collector = '''"""Telemetry stream collector."""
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
'''

    ref_types = '''"""Metric data structures with complete summary statistics."""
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
'''

    ref_bucket = '''"""Window bucket calculating min, max, and p95 quantile."""
class WindowBucket:
    def __init__(self, window_start: float, window_end: float):
        self.window_start = window_start
        self.window_end = window_end
        self.samples = []
        self.count = 0
        self.sum_val = 0.0

    def add(self, value: float):
        self.samples.append(value)
        self.count += 1
        self.sum_val += value

    def compute_summary(self) -> tuple:
        if not self.samples:
            return 0.0, 0.0, 0.0
        sorted_samples = sorted(self.samples)
        min_v = sorted_samples[0]
        max_v = sorted_samples[-1]
        # P95 nearest-rank
        idx = int(round(0.95 * len(sorted_samples) - 0.5))
        idx = max(0, min(idx, len(sorted_samples) - 1))
        p95_v = sorted_samples[idx]
        return min_v, max_v, p95_v
'''

    ref_collector = '''"""Telemetry stream collector supporting tag dimensions and percentiles."""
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
'''

    test_acc = '''"""Acceptance tests for metric telemetry aggregation."""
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
'''

    test_inv = '''"""Invariant tests for metric telemetry aggregation."""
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
'''

    return CandidateTaskPackage(
        task_id="p8e-calibration-08",
        title="Streaming Telemetry Aggregator with Quantiles and Tag Dimensions",
        tier="Tier 1",
        domain_family="Observability & Streaming Metrics",
        description="Extend metric aggregation pipeline to compute p95, min, and max across independent tag dimensions with late-arrival bounds.",
        acceptance_criteria=(
            "Aggregated metrics compute min, max, count, sum, and p95 correctly",
            "Tag dimensions group metrics into isolated time-window buckets",
        ),
        invariant_criteria=(
            "Metrics arriving beyond late-arrival grace period are safely dropped",
            "Flushing empty or newly initialized collector produces zero aggregations",
        ),
        initial_files={
            "src/metric_types.py": init_types,
            "src/window_bucket.py": init_bucket,
            "src/telemetry_collector.py": init_collector,
        },
        reference_solution={
            "src/metric_types.py": ref_types,
            "src/window_bucket.py": ref_bucket,
            "src/telemetry_collector.py": ref_collector,
        },
        test_acceptance_code=test_acc,
        test_invariants_code=test_inv,
        difficulty_record=diff_rec,
        expected_files=("src/metric_types.py", "src/window_bucket.py", "src/telemetry_collector.py"),
    )


# ==============================================================================
# TIER 1: CANDIDATE 09 (Distributed Cache Eviction Coordinator)
# ==============================================================================
def build_candidate_09() -> CandidateTaskPackage:
    diff_rec = StructuredDifficultyRecord(
        task_id="p8e-calibration-09",
        tier="Tier 1",
        domain_family="Distributed Caching & Indexing",
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Coordinated cache layers: cache_coordinator -> lru_index -> cache_entry",
        cross_boundary_contracts="CacheEntry metadata schema with cost and TTL, double-linked LRU ordering, capacity-constrained coordinator",
        state_concurrency_requirements="Order-preserving cache eviction under cumulative byte-cost thresholds and active TTL validation",
        expected_reasoning_horizon="Synchronizing TTL eviction triggers in coordinator with cost-aware doubly-linked eviction index",
        expected_non_local_failure_modes="Updating coordinator without cost fields in CacheEntry fails; patching index without coordinator TTL checking evicts valid entries instead of expired ones",
        why_int5_alone_insufficient="INT-5 localized traceback only shows memory limit exceeded in coordinator, leading to an edit that purges all keys without updating the LRU index recency state",
        why_not_merely_more_tokens="Requires simultaneous contract updates across entry metadata, weighted LRU index, and coordinator eviction policies",
    )

    init_entry = '''"""Cache entry data structure."""
class CacheEntry:
    def __init__(self, key: str, value: str):
        self.key = key
        self.value = value
        # Defect: missing cost_bytes, created_at, and ttl_seconds
'''

    init_index = '''"""LRU recency index."""
class LRUIndex:
    def __init__(self):
        self.keys = []

    def record_access(self, key: str):
        if key in self.keys:
            self.keys.remove(key)
        self.keys.append(key)

    def get_eviction_candidate(self) -> str | None:
        if self.keys:
            return self.keys[0]
        return None

    def remove(self, key: str):
        if key in self.keys:
            self.keys.remove(key)
'''

    init_coord = '''"""Cache coordinator enforcing capacity."""
from src.cache_entry import CacheEntry
from src.lru_index import LRUIndex

class CacheCoordinator:
    def __init__(self, max_cost_bytes: int = 1000):
        self.max_cost_bytes = max_cost_bytes
        self.store = {}
        self.index = LRUIndex()

    def set(self, key: str, value: str, cost_bytes: int = 1, ttl_seconds: float = 60.0):
        # Defect: does not track cumulative cost, does not pass cost to entry
        entry = CacheEntry(key, value)
        self.store[key] = entry
        self.index.record_access(key)

    def get(self, key: str, now: float = 0.0) -> str | None:
        # Defect: does not check TTL expiration
        if key in self.store:
            self.index.record_access(key)
            return self.store[key].value
        return None
'''

    ref_entry = '''"""Cache entry with byte cost and TTL expiration."""
class CacheEntry:
    def __init__(self, key: str, value: str, cost_bytes: int, created_at: float, ttl_seconds: float):
        self.key = key
        self.value = value
        self.cost_bytes = cost_bytes
        self.created_at = created_at
        self.ttl_seconds = ttl_seconds

    def is_expired(self, now: float) -> bool:
        return (now - self.created_at) >= self.ttl_seconds
'''

    ref_index = '''"""LRU index maintaining recency and eviction tracking."""
from collections import OrderedDict

class LRUIndex:
    def __init__(self):
        self._map = OrderedDict()

    def record_access(self, key: str):
        if key in self._map:
            self._map.move_to_end(key)
        else:
            self._map[key] = True

    def get_eviction_candidate(self) -> str | None:
        if self._map:
            return next(iter(self._map))
        return None

    def remove(self, key: str):
        self._map.pop(key, None)
'''

    ref_coord = '''"""Cache coordinator enforcing cumulative cost limits and TTL invalidation."""
from src.cache_entry import CacheEntry
from src.lru_index import LRUIndex

class CacheCoordinator:
    def __init__(self, max_cost_bytes: int = 1000):
        self.max_cost_bytes = max_cost_bytes
        self.current_cost_bytes = 0
        self.store = {}
        self.index = LRUIndex()

    def _evict_one(self):
        cand = self.index.get_eviction_candidate()
        if cand and cand in self.store:
            entry = self.store.pop(cand)
            self.index.remove(cand)
            self.current_cost_bytes -= entry.cost_bytes

    def set(self, key: str, value: str, cost_bytes: int, now: float, ttl_seconds: float = 60.0):
        if key in self.store:
            old = self.store.pop(key)
            self.index.remove(key)
            self.current_cost_bytes -= old.cost_bytes

        while self.current_cost_bytes + cost_bytes > self.max_cost_bytes and self.store:
            self._evict_one()

        if cost_bytes <= self.max_cost_bytes:
            entry = CacheEntry(key, value, cost_bytes, now, ttl_seconds)
            self.store[key] = entry
            self.index.record_access(key)
            self.current_cost_bytes += cost_bytes

    def get(self, key: str, now: float) -> str | None:
        if key not in self.store:
            return None
        entry = self.store[key]
        if entry.is_expired(now):
            self.store.pop(key)
            self.index.remove(key)
            self.current_cost_bytes -= entry.cost_bytes
            return None

        self.index.record_access(key)
        return entry.value
'''

    test_acc = '''"""Acceptance tests for distributed cache eviction coordinator."""
from src.cache_coordinator import CacheCoordinator

def test_cost_weighted_lru_eviction():
    # Cache limit 100 bytes
    cache = CacheCoordinator(max_cost_bytes=100)
    cache.set("k1", "v1", cost_bytes=40, now=10.0)
    cache.set("k2", "v2", cost_bytes=40, now=11.0)
    
    # Touch k1 to make k2 the least recently used
    assert cache.get("k1", now=12.0) == "v1"
    
    # Insert k3 requiring 40 bytes (total 120 > 100), must evict k2
    cache.set("k3", "v3", cost_bytes=40, now=13.0)
    
    assert cache.get("k1", now=14.0) == "v1"
    assert cache.get("k2", now=14.0) is None
    assert cache.get("k3", now=14.0) == "v3"
    assert cache.current_cost_bytes == 80

def test_ttl_invalidation_frees_capacity():
    cache = CacheCoordinator(max_cost_bytes=100)
    cache.set("temp", "data", cost_bytes=60, now=100.0, ttl_seconds=5.0)
    
    # Before TTL
    assert cache.get("temp", now=102.0) == "data"
    # Past TTL
    assert cache.get("temp", now=106.0) is None
    assert cache.current_cost_bytes == 0
'''

    test_inv = '''"""Invariant tests for distributed cache eviction coordinator."""
from src.cache_coordinator import CacheCoordinator

def test_current_cost_never_exceeds_max_cost():
    cache = CacheCoordinator(max_cost_bytes=50)
    for i in range(20):
        cache.set(f"key_{i}", f"val_{i}", cost_bytes=15, now=float(i))
        assert cache.current_cost_bytes <= cache.max_cost_bytes

def test_item_larger_than_capacity_is_rejected_without_evicting_all():
    cache = CacheCoordinator(max_cost_bytes=50)
    cache.set("valid", "v", cost_bytes=30, now=1.0)
    
    # Attempting to store item with cost 60 (> 50)
    cache.set("huge", "h", cost_bytes=60, now=2.0)
    
    assert cache.get("huge", now=3.0) is None
    assert cache.get("valid", now=3.0) == "v"
    assert cache.current_cost_bytes == 30
'''

    return CandidateTaskPackage(
        task_id="p8e-calibration-09",
        title="Cost-Weighted Cache Coordinator with LRU Multi-Index",
        tier="Tier 1",
        domain_family="Distributed Caching & Indexing",
        description="Implement cost-weighted capacity tracking, LRU access re-ordering, and TTL invalidation across cache coordinator and index.",
        acceptance_criteria=(
            "Cache enforces max_cost_bytes limit by evicting least recently used entries",
            "Entries past ttl_seconds are invalidated on read and release byte capacity",
        ),
        invariant_criteria=(
            "Cache current_cost_bytes never exceeds max_cost_bytes under any insertion pattern",
            "Items exceeding total cache capacity are rejected without wiping existing entries",
        ),
        initial_files={
            "src/cache_entry.py": init_entry,
            "src/lru_index.py": init_index,
            "src/cache_coordinator.py": init_coord,
        },
        reference_solution={
            "src/cache_entry.py": ref_entry,
            "src/lru_index.py": ref_index,
            "src/cache_coordinator.py": ref_coord,
        },
        test_acceptance_code=test_acc,
        test_invariants_code=test_inv,
        difficulty_record=diff_rec,
        expected_files=("src/cache_entry.py", "src/lru_index.py", "src/cache_coordinator.py"),
    )


# ==============================================================================
# TIER 2: CANDIDATE 10 (Job Workflow Engine with Step Compensation)
# ==============================================================================
def build_candidate_10() -> CandidateTaskPackage:
    diff_rec = StructuredDifficultyRecord(
        task_id="p8e-calibration-10",
        tier="Tier 2",
        domain_family="Distributed Transactions & Sagas",
        affected_files_count=4,
        relevant_modules_count=4,
        dependency_graph_characteristics="Saga orchestration graph: job_orchestrator -> compensation_journal -> task_worker -> job_state",
        cross_boundary_contracts="Job and Step states (COMPENSATING, COMPENSATED), Journal inverse compensation registry, topological rollback",
        state_concurrency_requirements="Sequential multi-step workflow execution with failover to reverse-order compensation and idempotent retries",
        expected_reasoning_horizon="Coordinating failure detection in orchestrator with inverse action persistence in journal and state tracking",
        expected_non_local_failure_modes="Failure in task worker leaves upstream step effects active if journal does not record compensations; orchestrator crashes if compensation state transitions are not defined",
        why_int5_alone_insufficient="INT-5 localized traceback only shows the step 3 execution exception, leading to a try-except in the worker that suppresses the failure without triggering rollback of steps 1 and 2",
        why_not_merely_more_tokens="Requires implementing a four-component distributed saga pattern with topological compensation semantics",
    )

    init_state = '''"""Job and step execution states."""
from enum import Enum

class StepState(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    # Defect: missing COMPENSATED

class JobState(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    # Defect: missing COMPENSATING and COMPENSATED
'''

    init_journal = '''"""Compensation journal."""
class CompensationJournal:
    def __init__(self):
        self.entries = []

    def record_success(self, step_name: str, undo_fn, undo_args):
        # Defect: stores step_name but ignores undo_fn and args
        self.entries.append(step_name)

    def get_compensations_reverse(self) -> list:
        # Defect: returns names instead of executable compensation tuples
        return list(reversed(self.entries))
'''

    init_worker = '''"""Task worker executing actions."""
class TaskWorker:
    def __init__(self, name: str, action_fn, undo_fn):
        self.name = name
        self.action_fn = action_fn
        self.undo_fn = undo_fn

    def run(self, context: dict):
        return self.action_fn(context)
'''

    init_orch = '''"""Job workflow orchestrator."""
from src.job_state import JobState, StepState
from src.compensation_journal import CompensationJournal

class JobOrchestrator:
    def __init__(self):
        self.journal = CompensationJournal()
        self.state = JobState.PENDING

    def execute_workflow(self, workers: list, context: dict) -> JobState:
        self.state = JobState.RUNNING
        for worker in workers:
            try:
                worker.run(context)
                self.journal.record_success(worker.name, worker.undo_fn, context)
            except Exception:
                # Defect: simply marks FAILED without running compensations
                self.state = JobState.FAILED
                return self.state
        self.state = JobState.COMPLETED
        return self.state
'''

    ref_state = '''"""Job and step execution states with compensation lifecycle."""
from enum import Enum

class StepState(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    COMPENSATED = "COMPENSATED"

class JobState(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    COMPENSATING = "COMPENSATING"
    COMPENSATED = "COMPENSATED"
    COMPENSATION_FAILED = "COMPENSATION_FAILED"
'''

    ref_journal = '''"""Compensation journal tracking inverse actions for rollback."""
class CompensationJournal:
    def __init__(self):
        self.entries = []  # list of (step_name, undo_fn, undo_args)

    def record_success(self, step_name: str, undo_fn, undo_args):
        self.entries.append((step_name, undo_fn, dict(undo_args) if isinstance(undo_args, dict) else undo_args))

    def get_compensations_reverse(self) -> list:
        return list(reversed(self.entries))
'''

    ref_worker = '''"""Task worker executing actions and exposing undo contracts."""
class TaskWorker:
    def __init__(self, name: str, action_fn, undo_fn):
        self.name = name
        self.action_fn = action_fn
        self.undo_fn = undo_fn

    def run(self, context: dict):
        return self.action_fn(context)

    def compensate(self, context: dict):
        if self.undo_fn:
            return self.undo_fn(context)
'''

    ref_orch = '''"""Job workflow orchestrator executing reverse compensation on step failure."""
from src.job_state import JobState, StepState
from src.compensation_journal import CompensationJournal

class JobOrchestrator:
    def __init__(self):
        self.journal = CompensationJournal()
        self.state = JobState.PENDING
        self.executed_compensations = []

    def execute_workflow(self, workers: list, context: dict) -> JobState:
        self.state = JobState.RUNNING
        for worker in workers:
            try:
                worker.run(context)
                self.journal.record_success(worker.name, worker.undo_fn, context)
            except Exception as e:
                self.state = JobState.COMPENSATING
                self._run_compensations(context)
                return self.state

        self.state = JobState.COMPLETED
        return self.state

    def _run_compensations(self, context: dict):
        try:
            for step_name, undo_fn, undo_args in self.journal.get_compensations_reverse():
                if undo_fn:
                    undo_fn(undo_args)
                    self.executed_compensations.append(step_name)
            self.state = JobState.COMPENSATED
        except Exception:
            self.state = JobState.COMPENSATION_FAILED
'''

    test_acc = '''"""Acceptance tests for job workflow step compensation."""
from src.job_state import JobState
from src.task_worker import TaskWorker
from src.job_orchestrator import JobOrchestrator

def test_failed_step_triggers_reverse_compensation():
    audit_trail = []
    
    def step1_action(ctx): audit_trail.append("step1_do")
    def step1_undo(ctx): audit_trail.append("step1_undo")
    
    def step2_action(ctx): audit_trail.append("step2_do")
    def step2_undo(ctx): audit_trail.append("step2_undo")
    
    def step3_action(ctx): raise RuntimeError("step3 crash")
    def step3_undo(ctx): audit_trail.append("step3_undo")
    
    w1 = TaskWorker("w1", step1_action, step1_undo)
    w2 = TaskWorker("w2", step2_action, step2_undo)
    w3 = TaskWorker("w3", step3_action, step3_undo)
    
    orch = JobOrchestrator()
    final_state = orch.execute_workflow([w1, w2, w3], {})
    
    assert final_state == JobState.COMPENSATED
    assert audit_trail == ["step1_do", "step2_do", "step2_undo", "step1_undo"]
    assert orch.executed_compensations == ["w2", "w1"]

def test_successful_workflow_completes_without_compensation():
    audit_trail = []
    w1 = TaskWorker("w1", lambda c: audit_trail.append("1"), lambda c: audit_trail.append("u1"))
    w2 = TaskWorker("w2", lambda c: audit_trail.append("2"), lambda c: audit_trail.append("u2"))
    
    orch = JobOrchestrator()
    state = orch.execute_workflow([w1, w2], {})
    assert state == JobState.COMPLETED
    assert audit_trail == ["1", "2"]
    assert len(orch.executed_compensations) == 0
'''

    test_inv = '''"""Invariant tests for job workflow step compensation."""
from src.job_state import JobState
from src.task_worker import TaskWorker
from src.job_orchestrator import JobOrchestrator

def test_compensation_failure_marks_state_compensation_failed():
    def bad_undo(ctx): raise ValueError("undo exploded")
    w1 = TaskWorker("w1", lambda c: None, bad_undo)
    w2 = TaskWorker("w2", lambda c: (_ for _ in ()).throw(RuntimeError("fail")), None)
    
    orch = JobOrchestrator()
    state = orch.execute_workflow([w1, w2], {})
    assert state == JobState.COMPENSATION_FAILED

def test_empty_workflow_completes_cleanly():
    orch = JobOrchestrator()
    state = orch.execute_workflow([], {})
    assert state == JobState.COMPLETED
'''

    return CandidateTaskPackage(
        task_id="p8e-calibration-10",
        title="Two-Phase Saga Orchestrator with Topological Compensation",
        tier="Tier 2",
        domain_family="Distributed Transactions & Sagas",
        description="Implement reverse-order step compensation and failure lifecycle state machine across workflow orchestrator, journal, and workers.",
        acceptance_criteria=(
            "Failed workflow triggers compensation of previous completed steps in exact reverse order",
            "Successful workflow marks COMPLETED without invoking undo routines",
        ),
        invariant_criteria=(
            "An unhandled error inside a compensation step sets job state to COMPENSATION_FAILED",
            "An empty worker list completes immediately with valid COMPLETED state",
        ),
        initial_files={
            "src/job_state.py": init_state,
            "src/compensation_journal.py": init_journal,
            "src/task_worker.py": init_worker,
            "src/job_orchestrator.py": init_orch,
        },
        reference_solution={
            "src/job_state.py": ref_state,
            "src/compensation_journal.py": ref_journal,
            "src/task_worker.py": ref_worker,
            "src/job_orchestrator.py": ref_orch,
        },
        test_acceptance_code=test_acc,
        test_invariants_code=test_inv,
        difficulty_record=diff_rec,
        expected_files=("src/job_state.py", "src/compensation_journal.py", "src/task_worker.py", "src/job_orchestrator.py"),
    )


# ==============================================================================
# TIER 2: CANDIDATE 11 (Multi-Resource Lock Arbiter with Deadlock Detection)
# ==============================================================================
def build_candidate_11() -> CandidateTaskPackage:
    diff_rec = StructuredDifficultyRecord(
        task_id="p8e-calibration-11",
        tier="Tier 2",
        domain_family="Concurrency Control & Deadlock Prevention",
        affected_files_count=4,
        relevant_modules_count=4,
        dependency_graph_characteristics="Lock arbitration graph: arbiter -> wait_for_detector -> lock_grant -> resource_graph",
        cross_boundary_contracts="SHARED and EXCLUSIVE lock grant semantics, wait-for cycle graph detection, victim transaction abort",
        state_concurrency_requirements="Concurrent multi-transaction lock acquisition, non-blocking shared reads, mutual exclusion on writes, and cycle abort",
        expected_reasoning_horizon="Integrating shared/exclusive lock compatibility with dependency graph cycle detection in the arbiter",
        expected_non_local_failure_modes="Granting lock without checking wait-for graph causes deadlock; patching arbiter without shared lock support in lock_grant causes read-read concurrency blocks",
        why_int5_alone_insufficient="INT-5 localized traceback shows deadlock timeout; patching arbiter to simply grant all locks violates mutual exclusion invariants on shared/exclusive modes",
        why_not_merely_more_tokens="Requires formal multi-resource concurrency coordinator with Tarjan/DFS cycle detection and grant mode tables",
    )

    init_res = '''"""Resource registry."""
class ResourceGraph:
    def __init__(self):
        self.resources = set()

    def register(self, res_id: str):
        self.resources.add(res_id)
'''

    init_grant = '''"""Lock grant representation."""
class LockGrant:
    def __init__(self, tx_id: str, res_id: str):
        self.tx_id = tx_id
        self.res_id = res_id
        # Defect: lacks mode (SHARED vs EXCLUSIVE)
'''

    init_detector = '''"""Wait-for graph deadlock detector."""
class WaitForDetector:
    def __init__(self):
        self.wait_edges = {}  # tx_waiting -> set(tx_holding)

    def add_wait(self, tx_waiting: str, tx_holding: str):
        self.wait_edges.setdefault(tx_waiting, set()).add(tx_holding)

    def remove_wait(self, tx_waiting: str, tx_holding: str):
        if tx_waiting in self.wait_edges:
            self.wait_edges[tx_waiting].discard(tx_holding)

    def find_cycle(self) -> list:
        # Defect: stubbed, never detects cycles
        return []
'''

    init_arbiter = '''"""Lock arbiter coordinating resource access."""
from src.lock_grant import LockGrant
from src.wait_for_detector import WaitForDetector

class LockArbiter:
    def __init__(self):
        self.grants = {}  # res_id -> LockGrant
        self.detector = WaitForDetector()

    def acquire(self, tx_id: str, res_id: str, mode: str = "EXCLUSIVE") -> bool:
        # Defect: ignores mode, does not detect deadlocks
        if res_id in self.grants:
            return False
        self.grants[res_id] = LockGrant(tx_id, res_id)
        return True

    def release(self, tx_id: str, res_id: str):
        if res_id in self.grants and self.grants[res_id].tx_id == tx_id:
            del self.grants[res_id]
'''

    ref_res = '''"""Resource registry with hierarchy validation."""
class ResourceGraph:
    def __init__(self):
        self.resources = set()

    def register(self, res_id: str):
        self.resources.add(res_id)

    def exists(self, res_id: str) -> bool:
        return res_id in self.resources
'''

    ref_grant = '''"""Lock grant with SHARED and EXCLUSIVE compatibility."""
class LockGrant:
    SHARED = "SHARED"
    EXCLUSIVE = "EXCLUSIVE"

    def __init__(self, tx_id: str, res_id: str, mode: str):
        self.tx_id = tx_id
        self.res_id = res_id
        self.mode = mode

    @staticmethod
    def are_compatible(existing_grants: list, requested_mode: str) -> bool:
        if not existing_grants:
            return True
        if requested_mode == LockGrant.EXCLUSIVE:
            return False
        # If requested is SHARED, all existing must be SHARED
        return all(g.mode == LockGrant.SHARED for g in existing_grants)
'''

    ref_detector = '''"""Wait-for graph detecting circular wait dependencies."""
class WaitForDetector:
    def __init__(self):
        self.wait_edges = {}  # tx_waiting -> set(tx_holding)

    def add_wait(self, tx_waiting: str, tx_holding: str):
        if tx_waiting != tx_holding:
            self.wait_edges.setdefault(tx_waiting, set()).add(tx_holding)

    def remove_tx(self, tx_id: str):
        self.wait_edges.pop(tx_id, None)
        for holdings in self.wait_edges.values():
            holdings.discard(tx_id)

    def find_cycle(self) -> list:
        visited = set()
        rec_stack = set()
        cycle = []

        def dfs(node, path):
            visited.add(node)
            rec_stack.add(node)
            path.append(node)

            for neighbor in self.wait_edges.get(node, set()):
                if neighbor not in visited:
                    if dfs(neighbor, path):
                        return True
                elif neighbor in rec_stack:
                    # Found cycle
                    idx = path.index(neighbor)
                    cycle.extend(path[idx:])
                    return True

            path.pop()
            rec_stack.remove(node)
            return False

        for node in list(self.wait_edges.keys()):
            if node not in visited:
                if dfs(node, []):
                    return cycle
        return []
'''

    ref_arbiter = '''"""Lock arbiter coordinating shared/exclusive locks and resolving deadlocks."""
from src.lock_grant import LockGrant
from src.wait_for_detector import WaitForDetector

class DeadlockException(Exception):
    def __init__(self, victim_tx: str, cycle: list):
        super().__init__(f"Deadlock detected involving cycle {cycle}. Aborted victim '{victim_tx}'.")
        self.victim_tx = victim_tx
        self.cycle = cycle

class LockArbiter:
    def __init__(self):
        self.grants = {}  # res_id -> list[LockGrant]
        self.held_by_tx = {}  # tx_id -> set(res_id)
        self.detector = WaitForDetector()

    def acquire(self, tx_id: str, res_id: str, mode: str = LockGrant.EXCLUSIVE) -> bool:
        existing = self.grants.get(res_id, [])
        if LockGrant.are_compatible(existing, mode):
            grant = LockGrant(tx_id, res_id, mode)
            self.grants.setdefault(res_id, []).append(grant)
            self.held_by_tx.setdefault(tx_id, set()).add(res_id)
            return True

        # Conflict: register wait-for edges
        for g in existing:
            self.detector.add_wait(tx_id, g.tx_id)

        cycle = self.detector.find_cycle()
        if cycle:
            # Abort the requesting tx as victim
            self.abort_tx(tx_id)
            raise DeadlockException(victim_tx=tx_id, cycle=cycle)

        return False

    def release(self, tx_id: str, res_id: str):
        if res_id in self.grants:
            self.grants[res_id] = [g for g in self.grants[res_id] if g.tx_id != tx_id]
            if not self.grants[res_id]:
                del self.grants[res_id]
        if tx_id in self.held_by_tx:
            self.held_by_tx[tx_id].discard(res_id)

    def abort_tx(self, tx_id: str):
        held = list(self.held_by_tx.get(tx_id, set()))
        for res_id in held:
            self.release(tx_id, res_id)
        self.held_by_tx.pop(tx_id, None)
        self.detector.remove_tx(tx_id)
'''

    test_acc = '''"""Acceptance tests for multi-resource lock arbiter."""
import pytest
from src.lock_grant import LockGrant
from src.arbiter import LockArbiter, DeadlockException

def test_concurrent_shared_reads_allowed():
    arb = LockArbiter()
    assert arb.acquire("tx1", "doc1", LockGrant.SHARED) is True
    assert arb.acquire("tx2", "doc1", LockGrant.SHARED) is True
    # Exclusive request must be rejected
    assert arb.acquire("tx3", "doc1", LockGrant.EXCLUSIVE) is False

def test_circular_deadlock_detection_and_victim_abort():
    arb = LockArbiter()
    # tx1 holds r1, tx2 holds r2
    assert arb.acquire("tx1", "r1", LockGrant.EXCLUSIVE) is True
    assert arb.acquire("tx2", "r2", LockGrant.EXCLUSIVE) is True
    
    # tx1 waits for r2 (tx2)
    assert arb.acquire("tx1", "r2", LockGrant.EXCLUSIVE) is False
    
    # tx2 requests r1 (tx1) -> creates cycle tx1 -> tx2 -> tx1
    with pytest.raises(DeadlockException) as exc_info:
        arb.acquire("tx2", "r1", LockGrant.EXCLUSIVE)
    
    assert exc_info.value.victim_tx == "tx2"
    # Verify tx2 resources were freed upon abort
    assert "r2" not in arb.grants
'''

    test_inv = '''"""Invariant tests for multi-resource lock arbiter."""
from src.lock_grant import LockGrant
from src.arbiter import LockArbiter

def test_exclusive_lock_mutual_exclusion():
    arb = LockArbiter()
    assert arb.acquire("tx1", "table_orders", LockGrant.EXCLUSIVE) is True
    assert arb.acquire("tx2", "table_orders", LockGrant.SHARED) is False
    assert arb.acquire("tx3", "table_orders", LockGrant.EXCLUSIVE) is False

def test_clean_release_allows_subsequent_exclusive_acquisition():
    arb = LockArbiter()
    arb.acquire("tx1", "res_a", LockGrant.SHARED)
    arb.acquire("tx2", "res_a", LockGrant.SHARED)
    
    arb.release("tx1", "res_a")
    arb.release("tx2", "res_a")
    
    assert arb.acquire("tx3", "res_a", LockGrant.EXCLUSIVE) is True
'''

    return CandidateTaskPackage(
        task_id="p8e-calibration-11",
        title="Hierarchical Lock Arbiter with Cycle-Based Deadlock Detection",
        tier="Tier 2",
        domain_family="Concurrency Control & Deadlock Prevention",
        description="Implement shared/exclusive lock compatibility modes and DFS cycle detection in wait-for graph with automatic victim abort.",
        acceptance_criteria=(
            "Shared read locks can be concurrently acquired while exclusive locks enforce mutual exclusion",
            "Circular dependencies in wait-for graph trigger DeadlockException and abort victim transaction",
        ),
        invariant_criteria=(
            "An exclusive lock denies both shared and exclusive concurrent acquisition attempts",
            "Releasing all active locks on a resource restores immediate availability for new acquisitions",
        ),
        initial_files={
            "src/resource_graph.py": init_res,
            "src/lock_grant.py": init_grant,
            "src/wait_for_detector.py": init_detector,
            "src/arbiter.py": init_arbiter,
        },
        reference_solution={
            "src/resource_graph.py": ref_res,
            "src/lock_grant.py": ref_grant,
            "src/wait_for_detector.py": ref_detector,
            "src/arbiter.py": ref_arbiter,
        },
        test_acceptance_code=test_acc,
        test_invariants_code=test_inv,
        difficulty_record=diff_rec,
        expected_files=("src/resource_graph.py", "src/lock_grant.py", "src/wait_for_detector.py", "src/arbiter.py"),
    )


# ==============================================================================
# TIER 2: CANDIDATE 12 (Async Connection Pool with Drain & Circuit Breaker)
# ==============================================================================
def build_candidate_12() -> CandidateTaskPackage:
    diff_rec = StructuredDifficultyRecord(
        task_id="p8e-calibration-12",
        tier="Tier 2",
        domain_family="Resilient Connection Management & Fault Tolerance",
        affected_files_count=4,
        relevant_modules_count=4,
        dependency_graph_characteristics="Stateful pool architecture: connection_pool -> health_monitor -> circuit_breaker -> connection_state",
        cross_boundary_contracts="ConnectionState lifecycle enum, CircuitBreaker state transitions (CLOSED, OPEN, HALF_OPEN), graceful drain timeout",
        state_concurrency_requirements="Lease borrowing/return, failover to HALF_OPEN canary trial on reset timeout, and non-destructive pool drain",
        expected_reasoning_horizon="Reconciling connection state transitions with circuit breaker trip triggers and graceful drain queuing",
        expected_non_local_failure_modes="Failing to handle HALF_OPEN in circuit breaker permanently locks pool; pool shutdown aborts active leases if drain state is missing in connection_state",
        why_int5_alone_insufficient="INT-5 localized traceback only shows CircuitBreakerOpenError, leading to an edit that bypasses circuit checking entirely, violating isolation invariants",
        why_not_merely_more_tokens="Requires synchronized coordination of a 4-state lifecycle machine, trip/reset timers, and async drain protocols",
    )

    init_state = '''"""Connection lifecycle states."""
from enum import Enum

class ConnectionState(str, Enum):
    IDLE = "IDLE"
    IN_USE = "IN_USE"
    CLOSED = "CLOSED"
    # Defect: missing DRAINING and FAULTY
'''

    init_breaker = '''"""Circuit breaker."""
class CircuitBreaker:
    def __init__(self, failure_threshold: int = 3, reset_timeout: float = 30.0):
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout
        self.state = "CLOSED"
        self.consecutive_failures = 0

    def record_failure(self, now: float = 0.0):
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.failure_threshold:
            self.state = "OPEN"

    def record_success(self):
        self.consecutive_failures = 0
        self.state = "CLOSED"

    def can_attempt(self, now: float = 0.0) -> bool:
        # Defect: never enters HALF_OPEN after reset_timeout
        return self.state == "CLOSED"
'''

    init_monitor = '''"""Health check pinger."""
class HealthMonitor:
    def __init__(self, circuit_breaker):
        self.circuit_breaker = circuit_breaker

    def check_health(self, conn, is_alive: bool, now: float = 0.0):
        if not is_alive:
            self.circuit_breaker.record_failure(now)
        else:
            self.circuit_breaker.record_success()
'''

    init_pool = '''"""Connection pool manager."""
from src.connection_state import ConnectionState
from src.circuit_breaker import CircuitBreaker
from src.health_monitor import HealthMonitor

class ConnectionPool:
    def __init__(self, max_size: int = 5):
        self.max_size = max_size
        self.breaker = CircuitBreaker()
        self.monitor = HealthMonitor(self.breaker)
        self.connections = []

    def acquire(self, now: float = 0.0):
        # Defect: does not verify circuit breaker, ignores drain state
        conn = {"id": len(self.connections) + 1, "state": ConnectionState.IN_USE}
        self.connections.append(conn)
        return conn

    def release(self, conn):
        conn["state"] = ConnectionState.IDLE

    def close(self):
        for c in self.connections:
            c["state"] = ConnectionState.CLOSED
'''

    ref_state = '''"""Connection lifecycle states including draining and fault tracking."""
from enum import Enum

class ConnectionState(str, Enum):
    IDLE = "IDLE"
    IN_USE = "IN_USE"
    DRAINING = "DRAINING"
    CLOSED = "CLOSED"
    FAULTY = "FAULTY"
'''

    ref_breaker = '''"""Three-state circuit breaker with HALF_OPEN canary trial."""
class CircuitBreaker:
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"

    def __init__(self, failure_threshold: int = 3, reset_timeout: float = 30.0):
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout
        self.state = self.CLOSED
        self.consecutive_failures = 0
        self.last_state_change = 0.0

    def record_failure(self, now: float):
        self.consecutive_failures += 1
        if self.state in (self.CLOSED, self.HALF_OPEN) and self.consecutive_failures >= self.failure_threshold:
            self.state = self.OPEN
            self.last_state_change = now

    def record_success(self):
        self.consecutive_failures = 0
        self.state = self.CLOSED

    def can_attempt(self, now: float) -> bool:
        if self.state == self.CLOSED:
            return True
        if self.state == self.OPEN:
            if (now - self.last_state_change) >= self.reset_timeout:
                self.state = self.HALF_OPEN
                self.last_state_change = now
                return True
            return False
        if self.state == self.HALF_OPEN:
            return True
        return False
'''

    ref_monitor = '''"""Health check monitor notifying breaker and isolating faulty connections."""
from src.connection_state import ConnectionState

class HealthMonitor:
    def __init__(self, circuit_breaker):
        self.circuit_breaker = circuit_breaker

    def check_health(self, conn: dict, is_alive: bool, now: float):
        if not is_alive:
            conn["state"] = ConnectionState.FAULTY
            self.circuit_breaker.record_failure(now)
        else:
            if conn.get("state") == ConnectionState.FAULTY:
                conn["state"] = ConnectionState.IDLE
            self.circuit_breaker.record_success()
'''

    ref_pool = '''"""Connection pool with circuit breaker protection and graceful drain."""
from src.connection_state import ConnectionState
from src.circuit_breaker import CircuitBreaker
from src.health_monitor import HealthMonitor

class CircuitOpenError(RuntimeError):
    pass

class PoolClosedError(RuntimeError):
    pass

class ConnectionPool:
    def __init__(self, max_size: int = 5, reset_timeout: float = 30.0):
        self.max_size = max_size
        self.breaker = CircuitBreaker(failure_threshold=3, reset_timeout=reset_timeout)
        self.monitor = HealthMonitor(self.breaker)
        self.connections = []
        self.is_draining = False

    def acquire(self, now: float = 0.0) -> dict:
        if self.is_draining:
            raise PoolClosedError("Pool is currently draining and cannot accept new leases.")
        if not self.breaker.can_attempt(now):
            raise CircuitOpenError(f"Circuit breaker is {self.breaker.state}; requests denied.")

        # Re-use IDLE connection
        for c in self.connections:
            if c["state"] == ConnectionState.IDLE:
                c["state"] = ConnectionState.IN_USE
                return c

        if len(self.connections) < self.max_size:
            conn = {"id": len(self.connections) + 1, "state": ConnectionState.IN_USE}
            self.connections.append(conn)
            return conn

        raise RuntimeError("Pool capacity exhausted.")

    def release(self, conn: dict):
        if conn["state"] == ConnectionState.IN_USE:
            conn["state"] = ConnectionState.DRAINING if self.is_draining else ConnectionState.IDLE
        elif conn["state"] == ConnectionState.DRAINING:
            conn["state"] = ConnectionState.CLOSED

    def drain(self):
        self.is_draining = True
        for c in self.connections:
            if c["state"] == ConnectionState.IDLE:
                c["state"] = ConnectionState.CLOSED
            elif c["state"] == ConnectionState.IN_USE:
                c["state"] = ConnectionState.DRAINING

    def active_leases_count(self) -> int:
        return sum(1 for c in self.connections if c["state"] in (ConnectionState.IN_USE, ConnectionState.DRAINING))
'''

    test_acc = '''"""Acceptance tests for async connection pool with circuit breaker and drain."""
import pytest
from src.connection_state import ConnectionState
from src.connection_pool import ConnectionPool, CircuitOpenError, PoolClosedError

def test_circuit_breaker_trips_to_open_and_resets_to_half_open():
    pool = ConnectionPool(max_size=3, reset_timeout=10.0)
    c1 = pool.acquire(now=0.0)
    
    # 3 health check failures trip the breaker
    pool.monitor.check_health(c1, is_alive=False, now=1.0)
    pool.monitor.check_health(c1, is_alive=False, now=2.0)
    pool.monitor.check_health(c1, is_alive=False, now=3.0)
    
    assert pool.breaker.state == "OPEN"
    # Immediately subsequent acquire must fail
    with pytest.raises(CircuitOpenError):
        pool.acquire(now=4.0)
        
    # After reset timeout (10s), canary trial in HALF_OPEN is allowed
    c2 = pool.acquire(now=14.0)
    assert pool.breaker.state == "HALF_OPEN"
    
    # Successful health check closes breaker
    pool.monitor.check_health(c2, is_alive=True, now=15.0)
    assert pool.breaker.state == "CLOSED"

def test_graceful_drain_waits_for_in_use_connections():
    pool = ConnectionPool(max_size=2)
    c1 = pool.acquire(now=0.0)
    c2 = pool.acquire(now=0.0)
    
    pool.drain()
    assert pool.is_draining is True
    assert pool.active_leases_count() == 2
    
    # New acquire denied while draining
    with pytest.raises(PoolClosedError):
        pool.acquire(now=1.0)
        
    # Release c1 transitions it to CLOSED
    pool.release(c1)
    assert c1["state"] == ConnectionState.CLOSED
    assert pool.active_leases_count() == 1
    
    pool.release(c2)
    assert c2["state"] == ConnectionState.CLOSED
    assert pool.active_leases_count() == 0
'''

    test_inv = '''"""Invariant tests for async connection pool."""
import pytest
from src.connection_pool import ConnectionPool

def test_pool_size_never_exceeds_max_limit():
    pool = ConnectionPool(max_size=2)
    c1 = pool.acquire(now=0.0)
    c2 = pool.acquire(now=0.0)
    with pytest.raises(RuntimeError) as exc_info:
        pool.acquire(now=0.0)
    assert "exhausted" in str(exc_info.value)

def test_faulty_connections_isolated_from_subsequent_leases():
    pool = ConnectionPool(max_size=2)
    c1 = pool.acquire(now=0.0)
    pool.monitor.check_health(c1, is_alive=False, now=1.0)
    assert c1["state"] == "FAULTY"
'''

    return CandidateTaskPackage(
        task_id="p8e-calibration-12",
        title="Resilient Connection Pool with Circuit Breaker and Graceful Drain",
        tier="Tier 2",
        domain_family="Resilient Connection Management & Fault Tolerance",
        description="Implement three-state circuit breaker (CLOSED/OPEN/HALF_OPEN), faulty connection isolation, and graceful pool drain.",
        acceptance_criteria=(
            "Consecutive health failures trip circuit breaker to OPEN, rejecting new acquires until HALF_OPEN reset",
            "Pool drain marks in-flight leases as DRAINING and blocks new acquires until clean closure",
        ),
        invariant_criteria=(
            "Pool never allocates more connections than configured max_size limit",
            "Connections flagged as FAULTY are isolated from normal lease rotation",
        ),
        initial_files={
            "src/connection_state.py": init_state,
            "src/circuit_breaker.py": init_breaker,
            "src/health_monitor.py": init_monitor,
            "src/connection_pool.py": init_pool,
        },
        reference_solution={
            "src/connection_state.py": ref_state,
            "src/circuit_breaker.py": ref_breaker,
            "src/health_monitor.py": ref_monitor,
            "src/connection_pool.py": ref_pool,
        },
        test_acceptance_code=test_acc,
        test_invariants_code=test_inv,
        difficulty_record=diff_rec,
        expected_files=("src/connection_state.py", "src/circuit_breaker.py", "src/health_monitor.py", "src/connection_pool.py"),
    )


# ==============================================================================
# TIER 3: CANDIDATE 13 (Versioned Schema Migration with Dual-Writing)
# ==============================================================================
def build_candidate_13() -> CandidateTaskPackage:
    diff_rec = StructuredDifficultyRecord(
        task_id="p8e-calibration-13",
        tier="Tier 3",
        domain_family="Schema Evolution & Dual-Write Systems",
        affected_files_count=5,
        relevant_modules_count=5,
        dependency_graph_characteristics="Dual-write facade pattern: schema_facade -> dual_writer -> migration_adapter -> (v1_schema, v2_schema)",
        cross_boundary_contracts="Bi-directional V1/V2 schema conversion contracts, dual-write divergence detection, unified query facade",
        state_concurrency_requirements="Dual-write consistency across shadow storage, divergence logging, and transparent cross-version queries",
        expected_reasoning_horizon="Reconciling multi-module schema mapping with dual-store divergence detection and unified client facades",
        expected_non_local_failure_modes="V1->V2 transform without bi-directional V2->V1 breaks dual-writing; patching facade alone leaves data store inconsistent",
        why_int5_alone_insufficient="INT-5 localized traceback only shows missing last_name in V2 adapter; patching V2 alone fails when dual_writer attempts V2->V1 backward synchronization",
        why_not_merely_more_tokens="Requires synchronized coordination of 5 distinct modules supporting loss-less bi-directional schema evolution",
    )

    init_v1 = '''"""Legacy V1 schema."""
from dataclasses import dataclass

@dataclass
class UserV1:
    user_id: str
    name: str
    email: str
    address_str: str
'''

    init_v2 = '''"""Modern V2 schema."""
from dataclasses import dataclass

@dataclass
class UserV2:
    id: str
    first_name: str
    last_name: str
    email: str
    street: str
    city: str
'''

    init_adapt = '''"""Schema translation adapter."""
from src.v1_schema import UserV1
from src.v2_schema import UserV2

class MigrationAdapter:
    def v1_to_v2(self, u1: UserV1) -> UserV2:
        parts = u1.name.split(" ", 1)
        first = parts[0]
        last = parts[1] if len(parts) > 1 else ""
        return UserV2(id=u1.user_id, first_name=first, last_name=last, email=u1.email, street=u1.address_str, city="")

    def v2_to_v1(self, u2: UserV2) -> UserV1:
        # Defect: completely unimplemented
        raise NotImplementedError("v2_to_v1 is not implemented")
'''

    init_writer = '''"""Dual-writing coordinator."""
class DualWriter:
    def __init__(self, store_v1, store_v2, adapter):
        self.store_v1 = store_v1
        self.store_v2 = store_v2
        self.adapter = adapter
        self.divergences = []

    def write_v1(self, u1):
        self.store_v1[u1.user_id] = u1
        # Defect: does not write shadow v2

    def write_v2(self, u2):
        self.store_v2[u2.id] = u2
        # Defect: does not write shadow v1
'''

    init_facade = '''"""Unified repository facade."""
class SchemaFacade:
    def __init__(self, dual_writer):
        self.dual_writer = dual_writer

    def get_user_v1(self, user_id: str):
        return self.dual_writer.store_v1.get(user_id)

    def get_user_v2(self, user_id: str):
        # Defect: unimplemented
        raise NotImplementedError("get_user_v2 not implemented")
'''

    ref_v1 = '''"""Legacy V1 schema with validation."""
from dataclasses import dataclass

@dataclass
class UserV1:
    user_id: str
    name: str
    email: str
    address_str: str
'''

    ref_v2 = '''"""Modern V2 schema with structured address."""
from dataclasses import dataclass

@dataclass
class UserV2:
    id: str
    first_name: str
    last_name: str
    email: str
    street: str
    city: str
'''

    ref_adapt = '''"""Bi-directional loss-less schema translation adapter."""
from src.v1_schema import UserV1
from src.v2_schema import UserV2

class MigrationAdapter:
    def v1_to_v2(self, u1: UserV1) -> UserV2:
        parts = u1.name.strip().split(" ", 1)
        first = parts[0]
        last = parts[1] if len(parts) > 1 else ""
        
        addr_parts = [p.strip() for p in u1.address_str.split(",", 1)]
        street = addr_parts[0] if addr_parts else ""
        city = addr_parts[1] if len(addr_parts) > 1 else ""
        
        return UserV2(
            id=u1.user_id,
            first_name=first,
            last_name=last,
            email=u1.email,
            street=street,
            city=city,
        )

    def v2_to_v1(self, u2: UserV2) -> UserV1:
        full_name = f"{u2.first_name} {u2.last_name}".strip()
        addr_parts = [u2.street]
        if u2.city:
            addr_parts.append(u2.city)
        address_str = ", ".join(addr_parts)
        
        return UserV1(
            user_id=u2.id,
            name=full_name,
            email=u2.email,
            address_str=address_str,
        )
'''

    ref_writer = '''"""Dual-writing coordinator with shadow synchronization and divergence audit."""
class DualWriter:
    def __init__(self, store_v1: dict, store_v2: dict, adapter):
        self.store_v1 = store_v1
        self.store_v2 = store_v2
        self.adapter = adapter
        self.divergences = []

    def write_v1(self, u1):
        self.store_v1[u1.user_id] = u1
        # Shadow write to V2
        try:
            u2 = self.adapter.v1_to_v2(u1)
            self.store_v2[u2.id] = u2
        except Exception as e:
            self.divergences.append({"id": u1.user_id, "direction": "v1->v2", "error": str(e)})

    def write_v2(self, u2):
        self.store_v2[u2.id] = u2
        # Shadow write to V1
        try:
            u1 = self.adapter.v2_to_v1(u2)
            self.store_v1[u1.user_id] = u1
        except Exception as e:
            self.divergences.append({"id": u2.id, "direction": "v2->v1", "error": str(e)})
'''

    ref_facade = '''"""Unified repository facade providing cross-version query capabilities."""
from src.v1_schema import UserV1
from src.v2_schema import UserV2

class SchemaFacade:
    def __init__(self, dual_writer):
        self.dual_writer = dual_writer
        self.adapter = dual_writer.adapter

    def save_v1(self, u1: UserV1):
        self.dual_writer.write_v1(u1)

    def save_v2(self, u2: UserV2):
        self.dual_writer.write_v2(u2)

    def get_user_v1(self, user_id: str) -> UserV1 | None:
        if user_id in self.dual_writer.store_v1:
            return self.dual_writer.store_v1[user_id]
        if user_id in self.dual_writer.store_v2:
            u2 = self.dual_writer.store_v2[user_id]
            return self.adapter.v2_to_v1(u2)
        return None

    def get_user_v2(self, user_id: str) -> UserV2 | None:
        if user_id in self.dual_writer.store_v2:
            return self.dual_writer.store_v2[user_id]
        if user_id in self.dual_writer.store_v1:
            u1 = self.dual_writer.store_v1[user_id]
            return self.adapter.v1_to_v2(u1)
        return None
'''

    test_acc = '''"""Acceptance tests for versioned schema migration and dual-writing."""
from src.v1_schema import UserV1
from src.v2_schema import UserV2
from src.migration_adapter import MigrationAdapter
from src.dual_writer import DualWriter
from src.schema_facade import SchemaFacade

def test_dual_write_and_bi_directional_query():
    s1, s2 = {}, {}
    adapt = MigrationAdapter()
    writer = DualWriter(s1, s2, adapt)
    facade = SchemaFacade(writer)
    
    # 1. Write legacy V1 record
    u1 = UserV1("u1", "Grace Hopper", "grace@navy.mil", "100 Main St, Arlington")
    facade.save_v1(u1)
    
    # Query modern V2
    u2_res = facade.get_user_v2("u1")
    assert u2_res is not None
    assert u2_res.first_name == "Grace"
    assert u2_res.last_name == "Hopper"
    assert u2_res.city == "Arlington"
    
    # 2. Write modern V2 record
    u2 = UserV2("u2", "Alan", "Turing", "alan@bletchley.uk", "42 Code Ln", "Milton Keynes")
    facade.save_v2(u2)
    
    # Query legacy V1
    u1_res = facade.get_user_v1("u2")
    assert u1_res is not None
    assert u1_res.name == "Alan Turing"
    assert "Milton Keynes" in u1_res.address_str
    assert len(writer.divergences) == 0
'''

    test_inv = '''"""Invariant tests for versioned schema migration and dual-writing."""
from src.v1_schema import UserV1
from src.v2_schema import UserV2
from src.migration_adapter import MigrationAdapter

def test_single_word_name_handling_without_crash():
    adapt = MigrationAdapter()
    u1 = UserV1("u_mono", "Cher", "cher@music.com", "Beverly Hills")
    u2 = adapt.v1_to_v2(u1)
    assert u2.first_name == "Cher"
    assert u2.last_name == ""
    
    u1_back = adapt.v2_to_v1(u2)
    assert u1_back.name == "Cher"

def test_missing_address_components_handled_gracefully():
    adapt = MigrationAdapter()
    u2 = UserV2("u3", "John", "Doe", "jd@corp.com", "PO Box 123", "")
    u1 = adapt.v2_to_v1(u2)
    assert u1.address_str == "PO Box 123"
'''

    return CandidateTaskPackage(
        task_id="p8e-calibration-13",
        title="Bi-Directional Schema Evolution with Dual-Writing and Divergence Guard",
        tier="Tier 3",
        domain_family="Schema Evolution & Dual-Write Systems",
        description="Implement loss-less bi-directional schema migration adapter, dual-write synchronization with divergence tracking, and unified query facade.",
        acceptance_criteria=(
            "Writes to legacy V1 schema automatically populate modern V2 schema and vice-versa",
            "Clients querying V1 or V2 retrieve accurate synthesized representations across both stores",
        ),
        invariant_criteria=(
            "Single-word names and partial addresses are handled without indexing exceptions",
            "Dual-writer maintains zero divergence during valid cross-version mutations",
        ),
        initial_files={
            "src/v1_schema.py": init_v1,
            "src/v2_schema.py": init_v2,
            "src/migration_adapter.py": init_adapt,
            "src/dual_writer.py": init_writer,
            "src/schema_facade.py": init_facade,
        },
        reference_solution={
            "src/v1_schema.py": ref_v1,
            "src/v2_schema.py": ref_v2,
            "src/migration_adapter.py": ref_adapt,
            "src/dual_writer.py": ref_writer,
            "src/schema_facade.py": ref_facade,
        },
        test_acceptance_code=test_acc,
        test_invariants_code=test_inv,
        difficulty_record=diff_rec,
        expected_files=("src/v1_schema.py", "src/v2_schema.py", "src/migration_adapter.py", "src/dual_writer.py", "src/schema_facade.py"),
    )


# ==============================================================================
# TIER 3: CANDIDATE 14 (Event Sourcing Aggregator with Snapshot Checkpointing)
# ==============================================================================
def build_candidate_14() -> CandidateTaskPackage:
    diff_rec = StructuredDifficultyRecord(
        task_id="p8e-calibration-14",
        tier="Tier 3",
        domain_family="Event Sourcing & CQRS Projections",
        affected_files_count=5,
        relevant_modules_count=5,
        dependency_graph_characteristics="CQRS pipeline: aggregate_root -> projection_engine -> snapshot_manager -> event_store -> event_envelope",
        cross_boundary_contracts="Versioned EventEnvelope schema, optimistic concurrency sequence checking, snapshot checkpoints, state reconstitution",
        state_concurrency_requirements="Strict monotonically increasing sequence numbers, conflict rejection, and snapshot-bounded event replay",
        expected_reasoning_horizon="Reconciling sequence validation across event store, snapshot persistence, and domain aggregate business logic",
        expected_non_local_failure_modes="Snapshot manager missing sequence check causes duplicate event replay; event store missing sequence lock allows conflicting writes",
        why_int5_alone_insufficient="INT-5 localized traceback highlights balance mismatch during replay, tempting an in-place mutation in the aggregate without fixing replay boundary in projection_engine",
        why_not_merely_more_tokens="Requires multi-component consistency across event envelope, store concurrency, snapshot manager, projection engine, and domain aggregate",
    )

    init_env = '''"""Event envelope data structure."""
from dataclasses import dataclass

@dataclass
class EventEnvelope:
    aggregate_id: str
    sequence: int
    event_type: str
    data: dict
'''

    init_store = '''"""Append-only event store."""
class EventStore:
    def __init__(self):
        self.events = {}  # aggregate_id -> list[EventEnvelope]

    def append(self, event):
        # Defect: does not verify sequence monotonicity or detect conflicts
        self.events.setdefault(event.aggregate_id, []).append(event)

    def load_events(self, aggregate_id: str, after_sequence: int = 0) -> list:
        all_ev = self.events.get(aggregate_id, [])
        return [e for e in all_ev if e.sequence > after_sequence]
'''

    init_snap = '''"""Snapshot manager."""
class SnapshotManager:
    def __init__(self):
        self.snapshots = {}  # aggregate_id -> (sequence, state)

    def save_snapshot(self, aggregate_id: str, sequence: int, state: dict):
        self.snapshots[aggregate_id] = (sequence, state)

    def get_snapshot(self, aggregate_id: str) -> tuple | None:
        # Defect: returns None always
        return None
'''

    init_proj = '''"""Projection engine reconstituting aggregates."""
class ProjectionEngine:
    def __init__(self, event_store, snapshot_manager):
        self.event_store = event_store
        self.snapshot_manager = snapshot_manager

    def reconstitute(self, aggregate):
        # Defect: ignores snapshots, replays all events from sequence 0
        events = self.event_store.load_events(aggregate.id, after_sequence=0)
        for e in events:
            aggregate.apply(e)
'''

    init_agg = '''"""Domain aggregate root."""
from src.event_envelope import EventEnvelope

class BankAccountAggregate:
    def __init__(self, account_id: str):
        self.id = account_id
        self.balance = 0.0
        self.sequence = 0
        self.is_frozen = False

    def deposit(self, amount: float):
        self.sequence += 1
        return EventEnvelope(self.id, self.sequence, "DEPOSITED", {"amount": amount})

    def withdraw(self, amount: float):
        # Defect: does not check is_frozen or balance
        self.sequence += 1
        return EventEnvelope(self.id, self.sequence, "WITHDRAWN", {"amount": amount})

    def freeze(self):
        self.sequence += 1
        return EventEnvelope(self.id, self.sequence, "FROZEN", {})

    def apply(self, event):
        if event.event_type == "DEPOSITED":
            self.balance += event.data["amount"]
        elif event.event_type == "WITHDRAWN":
            self.balance -= event.data["amount"]
        # Defect: ignores FROZEN event
        self.sequence = event.sequence
'''

    ref_env = '''"""Event envelope data structure with timestamp."""
from dataclasses import dataclass
import time

@dataclass
class EventEnvelope:
    aggregate_id: str
    sequence: int
    event_type: str
    data: dict
    timestamp: float = 0.0
'''

    ref_store = '''"""Append-only event store enforcing optimistic concurrency."""
class ConcurrencyConflictError(RuntimeError):
    pass

class EventStore:
    def __init__(self):
        self.events = {}  # aggregate_id -> list[EventEnvelope]

    def append(self, event):
        stream = self.events.setdefault(event.aggregate_id, [])
        expected_seq = stream[-1].sequence + 1 if stream else 1
        if event.sequence != expected_seq:
            raise ConcurrencyConflictError(
                f"Concurrency conflict for '{event.aggregate_id}': expected seq {expected_seq}, got {event.sequence}."
            )
        stream.append(event)

    def load_events(self, aggregate_id: str, after_sequence: int = 0) -> list:
        stream = self.events.get(aggregate_id, [])
        return [e for e in stream if e.sequence > after_sequence]
'''

    ref_snap = '''"""Snapshot manager persisting aggregate state checkpoints."""
class SnapshotManager:
    def __init__(self):
        self.snapshots = {}  # aggregate_id -> (sequence, state_dict)

    def save_snapshot(self, aggregate_id: str, sequence: int, state: dict):
        self.snapshots[aggregate_id] = (sequence, dict(state))

    def get_snapshot(self, aggregate_id: str) -> tuple | None:
        return self.snapshots.get(aggregate_id)
'''

    ref_proj = '''"""Projection engine leveraging snapshots and replaying remaining events."""
class ProjectionEngine:
    def __init__(self, event_store, snapshot_manager):
        self.event_store = event_store
        self.snapshot_manager = snapshot_manager

    def reconstitute(self, aggregate):
        snap = self.snapshot_manager.get_snapshot(aggregate.id)
        start_seq = 0
        if snap:
            seq, state = snap
            aggregate.restore_from_snapshot(seq, state)
            start_seq = seq

        events = self.event_store.load_events(aggregate.id, after_sequence=start_seq)
        for e in events:
            aggregate.apply(e)
'''

    ref_agg = '''"""Domain aggregate root enforcing business invariants."""
from src.event_envelope import EventEnvelope

class InsufficientFundsError(RuntimeError):
    pass

class AccountFrozenError(RuntimeError):
    pass

class BankAccountAggregate:
    def __init__(self, account_id: str):
        self.id = account_id
        self.balance = 0.0
        self.sequence = 0
        self.is_frozen = False

    def deposit(self, amount: float) -> EventEnvelope:
        if self.is_frozen:
            raise AccountFrozenError("Cannot deposit to frozen account.")
        if amount <= 0:
            raise ValueError("Deposit must be positive.")
        self.sequence += 1
        return EventEnvelope(self.id, self.sequence, "DEPOSITED", {"amount": amount})

    def withdraw(self, amount: float) -> EventEnvelope:
        if self.is_frozen:
            raise AccountFrozenError("Cannot withdraw from frozen account.")
        if amount > self.balance:
            raise InsufficientFundsError("Insufficient funds.")
        self.sequence += 1
        return EventEnvelope(self.id, self.sequence, "WITHDRAWN", {"amount": amount})

    def freeze(self) -> EventEnvelope:
        self.sequence += 1
        return EventEnvelope(self.id, self.sequence, "FROZEN", {})

    def apply(self, event: EventEnvelope):
        if event.event_type == "DEPOSITED":
            self.balance += event.data["amount"]
        elif event.event_type == "WITHDRAWN":
            self.balance -= event.data["amount"]
        elif event.event_type == "FROZEN":
            self.is_frozen = True
        self.sequence = event.sequence

    def to_snapshot(self) -> dict:
        return {"balance": self.balance, "is_frozen": self.is_frozen}

    def restore_from_snapshot(self, sequence: int, state: dict):
        self.sequence = sequence
        self.balance = state["balance"]
        self.is_frozen = state["is_frozen"]
'''

    test_acc = '''"""Acceptance tests for event sourcing with snapshot checkpointing."""
import pytest
from src.event_store import EventStore, ConcurrencyConflictError
from src.snapshot_manager import SnapshotManager
from src.projection_engine import ProjectionEngine
from src.aggregate_root import BankAccountAggregate, AccountFrozenError, InsufficientFundsError

def test_snapshot_checkpointing_and_reconstitution():
    store = EventStore()
    snaps = SnapshotManager()
    proj = ProjectionEngine(store, snaps)
    
    # 1. Execute transactions on aggregate
    acct = BankAccountAggregate("acc_100")
    for i in range(10):
        ev = acct.deposit(10.0)
        acct.apply(ev)
        store.append(ev)
        
    # Checkpoint snapshot at seq 10
    snaps.save_snapshot(acct.id, acct.sequence, acct.to_snapshot())
    
    # Execute 2 more transactions after snapshot
    ev11 = acct.withdraw(25.0)
    acct.apply(ev11)
    store.append(ev11)
    
    ev12 = acct.freeze()
    acct.apply(ev12)
    store.append(ev12)
    
    # 2. Reconstitute new instance from projection engine
    reconstituted = BankAccountAggregate("acc_100")
    proj.reconstitute(reconstituted)
    
    assert reconstituted.sequence == 12
    assert reconstituted.balance == 75.0
    assert reconstituted.is_frozen is True
    
    # Frozen account rejects mutations
    with pytest.raises(AccountFrozenError):
        reconstituted.withdraw(5.0)

def test_optimistic_concurrency_conflict_detection():
    store = EventStore()
    acct = BankAccountAggregate("acc_200")
    ev1 = acct.deposit(50.0)
    store.append(ev1)
    
    # Conflicting event with duplicate sequence 1
    ev_bad = acct.deposit(10.0)
    ev_bad.sequence = 1
    with pytest.raises(ConcurrencyConflictError):
        store.append(ev_bad)
'''

    test_inv = '''"""Invariant tests for event sourcing aggregate."""
import pytest
from src.aggregate_root import BankAccountAggregate, InsufficientFundsError

def test_insufficient_funds_raises_error_without_incrementing_sequence():
    acct = BankAccountAggregate("acc_inv")
    ev = acct.deposit(20.0)
    acct.apply(ev)
    assert acct.sequence == 1
    
    with pytest.raises(InsufficientFundsError):
        acct.withdraw(50.0)
        
    assert acct.sequence == 1
    assert acct.balance == 20.0
'''

    return CandidateTaskPackage(
        task_id="p8e-calibration-14",
        title="Event Sourcing Aggregate with Snapshot Checkpointing and Concurrency Guard",
        tier="Tier 3",
        domain_family="Event Sourcing & CQRS Projections",
        description="Implement optimistic concurrency sequence enforcement, snapshot state checkpoints, and aggregate business rule invariants.",
        acceptance_criteria=(
            "Aggregates can be reconstituted from snapshot checkpoints plus forward-replayed events",
            "Event store raises ConcurrencyConflictError when appending events with out-of-order sequence numbers",
        ),
        invariant_criteria=(
            "Business rule violations (insufficient funds, frozen account) abort without corrupting sequence numbers",
            "Reconstituted aggregate state precisely matches uninterrupted active execution state",
        ),
        initial_files={
            "src/event_envelope.py": init_env,
            "src/event_store.py": init_store,
            "src/snapshot_manager.py": init_snap,
            "src/projection_engine.py": init_proj,
            "src/aggregate_root.py": init_agg,
        },
        reference_solution={
            "src/event_envelope.py": ref_env,
            "src/event_store.py": ref_store,
            "src/snapshot_manager.py": ref_snap,
            "src/projection_engine.py": ref_proj,
            "src/aggregate_root.py": ref_agg,
        },
        test_acceptance_code=test_acc,
        test_invariants_code=test_inv,
        difficulty_record=diff_rec,
        expected_files=("src/event_envelope.py", "src/event_store.py", "src/snapshot_manager.py", "src/projection_engine.py", "src/aggregate_root.py"),
    )


# ==============================================================================
# TIER 3: CANDIDATE 15 (Plugin Extension System with Sandboxing & Leak Guard)
# ==============================================================================
def build_candidate_15() -> CandidateTaskPackage:
    diff_rec = StructuredDifficultyRecord(
        task_id="p8e-calibration-15",
        tier="Tier 3",
        domain_family="Plugin Architecture & Capability Sandboxing",
        affected_files_count=5,
        relevant_modules_count=5,
        dependency_graph_characteristics="Modular runtime system: extension_manager -> plugin_runtime -> resource_tracker -> sandbox_policy -> plugin_contract",
        cross_boundary_contracts="IPlugin capability declaration, sandbox permission verification, resource leak detection, topological dependency order",
        state_concurrency_requirements="Sandboxed plugin execution with handle tracking, leak audit upon unload, and clean lifecycle teardown",
        expected_reasoning_horizon="Coordinating capability verification with resource handle tracking and dependency resolution across 5 modules",
        expected_non_local_failure_modes="Plugin executes without capability check if sandbox_policy is bypassed; unclosed handles cause leak audit failure if resource_tracker is uncoordinated",
        why_int5_alone_insufficient="INT-5 localized traceback highlights a capability error in runtime, prompting local permission bypass that causes subsequent resource leak detection and lifecycle tests to fail",
        why_not_merely_more_tokens="Requires simultaneous architecture coordination across plugin interfaces, sandbox policies, resource trackers, and extension lifecycles",
    )

    init_contract = '''"""Plugin contract interface."""
class IPlugin:
    def __init__(self, name: str):
        self.name = name
        # Defect: missing dependencies and declared_capabilities

    def initialize(self, context: dict):
        pass

    def execute(self, payload: dict) -> dict:
        return payload

    def teardown(self):
        # Defect: empty pass
        pass
'''

    init_policy = '''"""Capability sandbox policy."""
class SandboxPolicy:
    def __init__(self, allowed_capabilities: set):
        self.allowed_capabilities = allowed_capabilities

    def check_capability(self, plugin, capability: str) -> bool:
        # Defect: blindly returns True without checking plugin declared capabilities
        return True
'''

    init_tracker = '''"""Resource handle tracker."""
class ResourceTracker:
    def __init__(self):
        self.open_handles = {}

    def track_open(self, plugin_name: str, handle_id: str):
        # Defect: stubbed
        pass

    def track_close(self, plugin_name: str, handle_id: str):
        pass

    def get_leaked_handles(self, plugin_name: str) -> list:
        # Defect: always returns empty list
        return []
'''

    init_runtime = '''"""Plugin invocation runtime."""
class PluginRuntime:
    def __init__(self, policy, tracker):
        self.policy = policy
        self.tracker = tracker

    def invoke(self, plugin, payload: dict) -> dict:
        # Defect: invokes directly without checking policy or tracking
        return plugin.execute(payload)
'''

    init_manager = '''"""Extension lifecycle manager."""
class ExtensionManager:
    def __init__(self, runtime):
        self.runtime = runtime
        self.plugins = {}

    def register(self, plugin):
        # Defect: does not resolve dependencies or verify capabilities
        self.plugins[plugin.name] = plugin
        plugin.initialize({})

    def unload(self, plugin_name: str):
        # Defect: does not call teardown or verify resource leaks
        self.plugins.pop(plugin_name, None)
'''

    ref_contract = '''"""Plugin contract interface with capabilities and dependencies."""
class IPlugin:
    def __init__(self, name: str, capabilities: set = None, dependencies: list = None):
        self.name = name
        self.capabilities = capabilities or set()
        self.dependencies = dependencies or []

    def initialize(self, context: dict):
        pass

    def execute(self, payload: dict, tracker=None) -> dict:
        return payload

    def teardown(self):
        pass
'''

    ref_policy = '''"""Capability sandbox policy enforcing least-privilege checks."""
class CapabilityDeniedError(PermissionError):
    pass

class SandboxPolicy:
    def __init__(self, system_allowed: set):
        self.system_allowed = system_allowed

    def verify_capability(self, plugin, requested_cap: str):
        if requested_cap not in plugin.capabilities:
            raise CapabilityDeniedError(f"Plugin '{plugin.name}' did not declare capability '{requested_cap}'.")
        if requested_cap not in self.system_allowed:
            raise CapabilityDeniedError(f"System policy denies capability '{requested_cap}' for '{plugin.name}'.")
'''

    ref_tracker = '''"""Resource tracker detecting unclosed handles upon plugin unload."""
class ResourceLeakError(RuntimeError):
    pass

class ResourceTracker:
    def __init__(self):
        self.open_handles = {}  # plugin_name -> set(handle_id)

    def track_open(self, plugin_name: str, handle_id: str):
        self.open_handles.setdefault(plugin_name, set()).add(handle_id)

    def track_close(self, plugin_name: str, handle_id: str):
        if plugin_name in self.open_handles:
            self.open_handles[plugin_name].discard(handle_id)

    def get_leaked_handles(self, plugin_name: str) -> list:
        return sorted(list(self.open_handles.get(plugin_name, set())))

    def clear(self, plugin_name: str):
        self.open_handles.pop(plugin_name, None)
'''

    ref_runtime = '''"""Plugin invocation runtime enforcing sandbox policies and tracking resources."""
class PluginRuntime:
    def __init__(self, policy, tracker):
        self.policy = policy
        self.tracker = tracker

    def invoke(self, plugin, payload: dict, required_cap: str = None) -> dict:
        if required_cap:
            self.policy.verify_capability(plugin, required_cap)
        return plugin.execute(payload, tracker=self.tracker)
'''

    ref_manager = '''"""Extension lifecycle manager enforcing dependency order and leak guards."""
from src.resource_tracker import ResourceLeakError

class CyclicDependencyError(RuntimeError):
    pass

class MissingDependencyError(RuntimeError):
    pass

class ExtensionManager:
    def __init__(self, runtime):
        self.runtime = runtime
        self.plugins = {}  # name -> plugin
        self.init_order = []

    def register(self, plugin):
        for dep in plugin.dependencies:
            if dep not in self.plugins:
                raise MissingDependencyError(f"Plugin '{plugin.name}' requires unregistered dependency '{dep}'.")
        
        self.plugins[plugin.name] = plugin
        plugin.initialize({})
        self.init_order.append(plugin.name)

    def unload(self, plugin_name: str):
        if plugin_name not in self.plugins:
            return
        plugin = self.plugins.pop(plugin_name)
        if plugin_name in self.init_order:
            self.init_order.remove(plugin_name)

        plugin.teardown()
        leaks = self.runtime.tracker.get_leaked_handles(plugin_name)
        self.runtime.tracker.clear(plugin_name)
        if leaks:
            raise ResourceLeakError(f"Plugin '{plugin_name}' leaked open handles: {leaks}")
'''

    test_acc = '''"""Acceptance tests for plugin extension system with capability sandboxing."""
import pytest
from src.plugin_contract import IPlugin
from src.sandbox_policy import SandboxPolicy, CapabilityDeniedError
from src.resource_tracker import ResourceTracker, ResourceLeakError
from src.plugin_runtime import PluginRuntime
from src.extension_manager import ExtensionManager, MissingDependencyError

class CustomPlugin(IPlugin):
    def __init__(self, name, caps=None, deps=None):
        super().__init__(name, caps, deps)
        self.opened_file = None

    def execute(self, payload, tracker=None):
        if tracker:
            self.opened_file = "file_handle_42"
            tracker.track_open(self.name, self.opened_file)
        return {"processed": True}

    def teardown(self):
        pass  # Intentionally don't close file to test leak detection

class CleanPlugin(IPlugin):
    def execute(self, payload, tracker=None):
        if tracker:
            tracker.track_open(self.name, "h1")
            tracker.track_close(self.name, "h1")
        return {"clean": True}

def test_undeclared_capability_rejected_by_sandbox():
    policy = SandboxPolicy(system_allowed={"STORAGE", "NETWORK"})
    tracker = ResourceTracker()
    runtime = PluginRuntime(policy, tracker)
    
    p = CustomPlugin("unauthorized", caps={"STORAGE"})
    # Requesting NETWORK which plugin did not declare
    with pytest.raises(CapabilityDeniedError) as exc_info:
        runtime.invoke(p, {}, required_cap="NETWORK")
    assert "did not declare capability" in str(exc_info.value)

def test_resource_leak_detected_on_unload():
    policy = SandboxPolicy(system_allowed={"STORAGE"})
    tracker = ResourceTracker()
    runtime = PluginRuntime(policy, tracker)
    mgr = ExtensionManager(runtime)
    
    leaky = CustomPlugin("leaky", caps={"STORAGE"})
    mgr.register(leaky)
    runtime.invoke(leaky, {})
    
    with pytest.raises(ResourceLeakError) as exc_info:
        mgr.unload("leaky")
    assert "leaked open handles" in str(exc_info.value)
'''

    test_inv = '''"""Invariant tests for plugin extension system."""
import pytest
from src.plugin_contract import IPlugin
from src.sandbox_policy import SandboxPolicy
from src.resource_tracker import ResourceTracker
from src.plugin_runtime import PluginRuntime
from src.extension_manager import ExtensionManager, MissingDependencyError

def test_missing_dependencies_block_registration():
    policy = SandboxPolicy(system_allowed={"STORAGE"})
    tracker = ResourceTracker()
    runtime = PluginRuntime(policy, tracker)
    mgr = ExtensionManager(runtime)
    
    p = IPlugin("dependent_plugin", dependencies=["non_existent_core"])
    with pytest.raises(MissingDependencyError) as exc_info:
        mgr.register(p)
    assert "requires unregistered dependency" in str(exc_info.value)

def test_clean_plugin_unloads_without_resource_leak_error():
    policy = SandboxPolicy(system_allowed={"STORAGE"})
    tracker = ResourceTracker()
    runtime = PluginRuntime(policy, tracker)
    mgr = ExtensionManager(runtime)
    
    p = IPlugin("clean_p")
    mgr.register(p)
    mgr.unload("clean_p")  # Should not raise
'''

    return CandidateTaskPackage(
        task_id="p8e-calibration-15",
        title="Plugin Extension System with Least-Privilege Sandboxing and Leak Guard",
        tier="Tier 3",
        domain_family="Plugin Architecture & Capability Sandboxing",
        description="Implement capability verification against system policies, handle leak tracking on plugin teardown, and dependency validation.",
        acceptance_criteria=(
            "Plugins requesting undeclared or system-denied capabilities raise CapabilityDeniedError",
            "Plugins leaving unclosed resource handles trigger ResourceLeakError on unload",
        ),
        invariant_criteria=(
            "Plugins with unmet dependencies are blocked from registration with MissingDependencyError",
            "Plugins performing clean handle closure unload without raising errors",
        ),
        initial_files={
            "src/plugin_contract.py": init_contract,
            "src/sandbox_policy.py": init_policy,
            "src/resource_tracker.py": init_tracker,
            "src/plugin_runtime.py": init_runtime,
            "src/extension_manager.py": init_manager,
        },
        reference_solution={
            "src/plugin_contract.py": ref_contract,
            "src/sandbox_policy.py": ref_policy,
            "src/resource_tracker.py": ref_tracker,
            "src/plugin_runtime.py": ref_runtime,
            "src/extension_manager.py": ref_manager,
        },
        test_acceptance_code=test_acc,
        test_invariants_code=test_inv,
        difficulty_record=diff_rec,
        expected_files=("src/plugin_contract.py", "src/sandbox_policy.py", "src/resource_tracker.py", "src/plugin_runtime.py", "src/extension_manager.py"),
    )


# ==============================================================================
# BATCH 2 GENERATOR FUNCTION
# ==============================================================================
def get_all_batch2_candidates() -> list[CandidateTaskPackage]:
    return [
        build_candidate_07(),
        build_candidate_08(),
        build_candidate_09(),
        build_candidate_10(),
        build_candidate_11(),
        build_candidate_12(),
        build_candidate_13(),
        build_candidate_14(),
        build_candidate_15(),
    ]


def write_batch2_candidates_to_disk(base_dir: str = "scratch/phase8e_authoring"):
    candidates = get_all_batch2_candidates()
    candidates_dir = os.path.join(base_dir, "candidates")
    manifests_dir = os.path.join(base_dir, "manifests")
    os.makedirs(candidates_dir, exist_ok=True)
    os.makedirs(manifests_dir, exist_ok=True)

    batch2_manifest = []

    for pkg in candidates:
        pkg_dir = os.path.join(candidates_dir, pkg.task_id)
        ws_dir = os.path.join(pkg_dir, "workspace")
        oracle_dir = os.path.join(pkg_dir, "oracle")
        os.makedirs(ws_dir, exist_ok=True)
        os.makedirs(oracle_dir, exist_ok=True)

        spec_dict = pkg.to_manifest_dict()
        with open(os.path.join(pkg_dir, "task_spec.json"), "w", encoding="utf-8") as f:
            json.dump(spec_dict, f, indent=2)

        with open(os.path.join(pkg_dir, "difficulty_record.json"), "w", encoding="utf-8") as f:
            json.dump(pkg.difficulty_record.to_dict(), f, indent=2)

        for rel_path, content in pkg.initial_files.items():
            dest = os.path.join(ws_dir, rel_path)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w", encoding="utf-8") as f:
                f.write(content)

        ws_tests = os.path.join(ws_dir, "tests")
        os.makedirs(ws_tests, exist_ok=True)
        with open(os.path.join(ws_tests, "test_acceptance.py"), "w", encoding="utf-8") as f:
            f.write(pkg.test_acceptance_code)
        with open(os.path.join(ws_tests, "test_invariants.py"), "w", encoding="utf-8") as f:
            f.write(pkg.test_invariants_code)

        for rel_path, content in pkg.reference_solution.items():
            dest = os.path.join(oracle_dir, rel_path)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w", encoding="utf-8") as f:
                f.write(content)

        batch2_manifest.append(spec_dict)

    manifest_path = os.path.join(manifests_dir, "batch2_candidates_manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(batch2_manifest, f, indent=2)

    print(f"Successfully generated {len(candidates)} Batch-2 candidate task packages in {candidates_dir}")
    print(f"Wrote Batch-2 manifest to {manifest_path}")


if __name__ == "__main__":
    write_batch2_candidates_to_disk()
