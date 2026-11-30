"""Phase 8D: Controlled Live Multi-Agent Pilot Execution Harness (N=15 Matched Tasks, 45 Live Executions).

Executes the pre-registered Phase 8D pilot comparing:
- Condition A: Single-Agent Control
- Condition B: Specialized Multi-Agent (Planner + Implementer + Reviewer + INT-5 Repair)
- Condition C: Minimal Multi-Agent (Implementer + Reviewer + INT-5 Repair)

Using live Google Antigravity inference with strict budget, safety, verification, and parity enforcement.
"""

import asyncio
import hashlib
import json
import os
os.environ["TEMPORARILY_DISABLE_PROTOBUF_VERSION_CHECK"] = "true"
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Load .env
env_path = Path(".env")
if env_path.exists():
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            os.environ[k.strip()] = v.strip().strip("\"'")

from src.benchmarking.multi_agent.controller import ExperimentController
from src.benchmarking.multi_agent.models import (
    Condition,
    ExperimentResult,
    ExperimentTelemetry,
    MultiAgentTaskSpec,
    compute_sha256,
)
from src.runtime.adapter import AntigravitySDKAdapter
from src.verification.engine import VerificationEngine


def hash_dict(d: dict[str, str]) -> str:
    serialized = json.dumps(d, sort_keys=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


# ==============================================================================
# 15 FRESH MATCHED TASK SPECIFICATIONS (CLASSES A-E)
# ==============================================================================

TASK_DEFINITIONS: list[dict[str, Any]] = [
    # ===== CLASS A: SIMPLE IMPLEMENTATION (3 Tasks) =====
    {
        "id": "p8d-task-01",
        "task_class": "Class A — Simple Implementation",
        "title": "Case-Insensitive Dictionary",
        "description": "Implement CaseInsensitiveDict in case_dict.py that treats string keys case-insensitively.",
        "acceptance_criteria": (
            "Must support dict get, set, del with case-insensitive string keys",
            "Must preserve original key casing on iteration/keys()",
            "Must support contains (in) operator case-insensitively",
        ),
        "test_filename": "test_case_dict.py",
        "test_code": """
from case_dict import CaseInsensitiveDict

def test_case_dict_basic():
    d = CaseInsensitiveDict()
    d['Content-Type'] = 'application/json'
    assert d['content-type'] == 'application/json'
    assert d['CONTENT-TYPE'] == 'application/json'
    assert 'content-type' in d
    assert 'CONTENT-TYPE' in d

def test_case_dict_del_and_keys():
    d = CaseInsensitiveDict()
    d['Accept-Encoding'] = 'gzip'
    assert list(d.keys()) == ['Accept-Encoding']
    del d['accept-encoding']
    assert len(d) == 0
    assert 'Accept-Encoding' not in d
""",
        "initial_files": {"case_dict.py": "# CaseInsensitiveDict module\n"},
        "expected_files": ("case_dict.py",),
    },
    {
        "id": "p8d-task-02",
        "task_class": "Class A — Simple Implementation",
        "title": "Semantic Version Comparator",
        "description": "Implement semver parser and comparator in semver_util.py.",
        "acceptance_criteria": (
            "parse_semver(v) returns (major, minor, patch, prerelease)",
            "compare_semver(v1, v2) returns -1 if v1 < v2, 0 if v1 == v2, 1 if v1 > v2",
            "Handles numeric semver and optional pre-release strings",
        ),
        "test_filename": "test_semver_util.py",
        "test_code": """
from semver_util import parse_semver, compare_semver

def test_semver_parse():
    assert parse_semver('1.2.3') == (1, 2, 3, None)
    assert parse_semver('2.0.1-alpha') == (2, 0, 1, 'alpha')

def test_semver_compare():
    assert compare_semver('1.0.0', '1.0.1') == -1
    assert compare_semver('2.1.0', '2.0.9') == 1
    assert compare_semver('1.5.0', '1.5.0') == 0
    assert compare_semver('1.0.0-alpha', '1.0.0') == -1
""",
        "initial_files": {"semver_util.py": "# SemVer utility module\n"},
        "expected_files": ("semver_util.py",),
    },
    {
        "id": "p8d-task-03",
        "task_class": "Class A — Simple Implementation",
        "title": "Expiring TTL Cache",
        "description": "Implement TTLCache in ttl_cache.py supporting per-key TTL expiration.",
        "acceptance_criteria": (
            "get(key, default=None) returns value if not expired, else default",
            "set(key, val, ttl=None) sets value with optional specific ttl in seconds",
            "cleanup_expired() removes expired entries and returns count of purged items",
        ),
        "test_filename": "test_ttl_cache.py",
        "test_code": """
import time
from ttl_cache import TTLCache

def test_ttl_cache_operations():
    cache = TTLCache(default_ttl=10.0)
    cache.set('a', 100)
    cache.set('b', 200, ttl=0.05)
    assert cache.get('a') == 100
    assert cache.get('b') == 200
    time.sleep(0.08)
    assert cache.get('b') is None
    purged = cache.cleanup_expired()
    assert purged == 1
    assert len(cache) == 1
""",
        "initial_files": {"ttl_cache.py": "# TTLCache module\n"},
        "expected_files": ("ttl_cache.py",),
    },

    # ===== CLASS B: BUG FIX (3 Tasks) =====
    {
        "id": "p8d-task-04",
        "task_class": "Class B — Bug Fix",
        "title": "Fix Circular Buffer Wrap-Around",
        "description": "Fix bug in circular_buffer.py where buffer indexing fails on full wrap-around.",
        "acceptance_criteria": (
            "CircularBuffer(capacity) maintains FIFO order with wrap-around",
            "append(val) overwrites oldest element when full",
            "pop() removes and returns oldest element, raises IndexError when empty",
        ),
        "initial_files": {
            "circular_buffer.py": """class CircularBuffer:
    def __init__(self, capacity: int):
        self.capacity = capacity
        self.buffer = [None] * capacity
        self.head = 0
        self.tail = 0
        self.size = 0

    def append(self, item):
        self.buffer[self.tail] = item
        self.tail = (self.tail + 1) % self.capacity
        if self.size < self.capacity:
            self.size += 1
        # BUG: if full, self.head is not incremented, corrupting FIFO order

    def pop(self):
        if self.size == 0:
            raise IndexError("pop from empty buffer")
        item = self.buffer[self.head]
        self.buffer[self.head] = None
        self.head = (self.head + 1) % self.capacity
        self.size -= 1
        return item

    def __len__(self):
        return self.size
"""
        },
        "test_filename": "test_circular_buffer.py",
        "test_code": """
import pytest
from circular_buffer import CircularBuffer

def test_circular_buffer_basic():
    cb = CircularBuffer(3)
    cb.append(1)
    cb.append(2)
    cb.append(3)
    assert len(cb) == 3
    assert cb.pop() == 1
    cb.append(4)
    assert cb.pop() == 2
    assert cb.pop() == 3
    assert cb.pop() == 4

def test_circular_buffer_overwrite():
    cb = CircularBuffer(3)
    cb.append('a')
    cb.append('b')
    cb.append('c')
    cb.append('d') # Overwrites 'a'
    assert len(cb) == 3
    assert cb.pop() == 'b'
    assert cb.pop() == 'c'
    assert cb.pop() == 'd'
""",
        "expected_files": ("circular_buffer.py",),
    },
    {
        "id": "p8d-task-05",
        "task_class": "Class B — Bug Fix",
        "title": "Fix Query String Serializer",
        "description": "Fix bug in query_builder.py where nested dictionaries and boolean parameters are serialized incorrectly.",
        "acceptance_criteria": (
            "serialize_params(params) converts dict to URL query string",
            "Booleans serialized as lowercase 'true'/'false'",
            "Lists serialized as repeated keys: key=v1&key=v2",
            "Nested dicts serialized as key[subkey]=val",
        ),
        "initial_files": {
            "query_builder.py": """def serialize_params(params: dict) -> str:
    pairs = []
    for k, v in params.items():
        if isinstance(v, bool):
            pairs.append(f"{k}={v}") # BUG: python str(True) is 'True', should be 'true'
        elif isinstance(v, list):
            pairs.append(f"{k}={v}") # BUG: serializes as string representation of list
        elif isinstance(v, dict):
            # BUG: does not handle nested dicts
            pairs.append(f"{k}={v}")
        else:
            pairs.append(f"{k}={v}")
    return "&".join(pairs)
"""
        },
        "test_filename": "test_query_builder.py",
        "test_code": """
from query_builder import serialize_params

def test_query_serialization():
    params = {
        'active': True,
        'limit': 10,
        'tags': ['python', 'ai'],
        'filter': {'status': 'pending', 'role': 'admin'},
    }
    qs = serialize_params(params)
    assert 'active=true' in qs
    assert 'limit=10' in qs
    assert 'tags=python&tags=ai' in qs or 'tags=python' in qs and 'tags=ai' in qs
    assert 'filter[status]=pending' in qs
    assert 'filter[role]=admin' in qs
""",
        "expected_files": ("query_builder.py",),
    },
    {
        "id": "p8d-task-06",
        "task_class": "Class B — Bug Fix",
        "title": "Fix Markdown Table Formatter",
        "description": "Fix bug in table_formatter.py where column widths and separator rows are misaligned.",
        "acceptance_criteria": (
            "format_markdown_table(headers, rows) produces clean markdown table",
            "Pads each column with spaces to match max content length in that column",
            "Separator row uses dashes matching column widths: | --- |",
        ),
        "initial_files": {
            "table_formatter.py": """def format_markdown_table(headers: list[str], rows: list[list[str]]) -> str:
    # BUG: Assumes fixed column width of 5, corrupting wider columns
    out = ["| " + " | ".join(headers) + " |"]
    out.append("| " + " | ".join(["---"] * len(headers)) + " |")
    for r in rows:
        out.append("| " + " | ".join(r) + " |")
    return "\\n".join(out)
"""
        },
        "test_filename": "test_table_formatter.py",
        "test_code": """
from table_formatter import format_markdown_table

def test_table_formatting():
    headers = ['ID', 'Task Name', 'Status']
    rows = [
        ['1', 'Implement Router', 'DONE'],
        ['102', 'Adversarial Safety Audit', 'IN_PROGRESS'],
    ]
    table = format_markdown_table(headers, rows)
    lines = table.split('\\n')
    assert len(lines) == 4
    assert lines[0].startswith('| ID ')
    assert 'Adversarial Safety Audit' in lines[3]
    # Verify all lines have equal length (proper alignment)
    lengths = [len(l) for l in lines]
    assert len(set(lengths)) == 1
""",
        "expected_files": ("table_formatter.py",),
    },

    # ===== CLASS C: MULTI-FILE FEATURE (3 Tasks) =====
    {
        "id": "p8d-task-07",
        "task_class": "Class C — Multi-File Feature",
        "title": "Plugin Event Dispatcher Architecture",
        "description": "Implement multi-file event system in events/models.py, events/dispatcher.py, events/middleware.py.",
        "acceptance_criteria": (
            "Event and Listener models in events/models.py",
            "EventDispatcher with register, unregister, and dispatch in events/dispatcher.py",
            "Middleware chain with before_dispatch and after_dispatch in events/middleware.py",
        ),
        "initial_files": {
            "events/__init__.py": "# Events package\n",
            "events/models.py": """from dataclasses import dataclass
from typing import Any

@dataclass
class Event:
    name: str
    payload: dict[str, Any]
    stopped: bool = False

    def stop_propagation(self) -> None:
        self.stopped = True
""",
        },
        "test_filename": "test_events.py",
        "test_code": """
from events.models import Event
from events.dispatcher import EventDispatcher
from events.middleware import LoggingMiddleware

def test_event_dispatching():
    dispatcher = EventDispatcher()
    calls = []

    def on_user_signup(event: Event):
        calls.append(event.payload.get('user'))

    dispatcher.register('user_signup', on_user_signup)
    dispatcher.dispatch(Event(name='user_signup', payload={'user': 'alice'}))
    assert calls == ['alice']

def test_event_propagation_stop():
    dispatcher = EventDispatcher()
    calls = []

    def listener_one(event: Event):
        calls.append('L1')
        event.stop_propagation()

    def listener_two(event: Event):
        calls.append('L2')

    dispatcher.register('test_event', listener_one, priority=10)
    dispatcher.register('test_event', listener_two, priority=5)
    dispatcher.dispatch(Event(name='test_event', payload={}))
    assert calls == ['L1']
""",
        "expected_files": ("events/models.py", "events/dispatcher.py", "events/middleware.py"),
    },
    {
        "id": "p8d-task-08",
        "task_class": "Class C — Multi-File Feature",
        "title": "Token Bucket Rate Limiter",
        "description": "Implement token bucket rate limiter across ratelimit/bucket.py and ratelimit/limiter.py.",
        "acceptance_criteria": (
            "TokenBucket in ratelimit/bucket.py tracks capacity, tokens, refill_rate",
            "RateLimiter in ratelimit/limiter.py manages multiple buckets per client_key",
            "acquire(key, tokens=1) returns True if allowed, False if exceeded",
        ),
        "initial_files": {
            "ratelimit/__init__.py": "# RateLimit package\n",
        },
        "test_filename": "test_ratelimit.py",
        "test_code": """
import time
from ratelimit.bucket import TokenBucket
from ratelimit.limiter import RateLimiter

def test_token_bucket():
    bucket = TokenBucket(capacity=5, refill_rate=10.0) # 10 tokens per sec
    assert bucket.consume(3) is True
    assert bucket.consume(3) is False
    time.sleep(0.2) # refills 2 tokens
    assert bucket.consume(2) is True

def test_rate_limiter_multikey():
    limiter = RateLimiter(default_capacity=2, default_refill_rate=1.0)
    assert limiter.allow('client-A') is True
    assert limiter.allow('client-A') is True
    assert limiter.allow('client-A') is False
    # Client B has separate bucket
    assert limiter.allow('client-B') is True
""",
        "expected_files": ("ratelimit/bucket.py", "ratelimit/limiter.py"),
    },
    {
        "id": "p8d-task-09",
        "task_class": "Class C — Multi-File Feature",
        "title": "Structured Logger with Secret Masking",
        "description": "Implement structured JSON logger in logger/formatter.py and logger/masker.py.",
        "acceptance_criteria": (
            "SecretMasker in logger/masker.py masks API keys, passwords, and credit card numbers",
            "JsonLogFormatter in logger/formatter.py formats log records into valid JSON string with masked secrets",
        ),
        "initial_files": {
            "logger/__init__.py": "# Logger package\n",
        },
        "test_filename": "test_logger.py",
        "test_code": """
import json
from logger.masker import SecretMasker
from logger.formatter import JsonLogFormatter

def test_secret_masker():
    masker = SecretMasker()
    text = "User key is AIzaSyD123456789 and pass=secret123"
    masked = masker.mask(text)
    assert "AIzaSyD123456789" not in masked
    assert "[MASKED]" in masked or "REDACTED" in masked

def test_json_formatter():
    formatter = JsonLogFormatter()
    log_line = formatter.format(level='INFO', message='Auth failed with key AIzaSyD999', context={'user': 'root'})
    data = json.loads(log_line)
    assert data['level'] == 'INFO'
    assert 'AIzaSyD999' not in data['message']
    assert data['context']['user'] == 'root'
""",
        "expected_files": ("logger/masker.py", "logger/formatter.py"),
    },

    # ===== CLASS D: DATA PROCESSING & PIPELINE (3 Tasks) =====
    {
        "id": "p8d-task-10",
        "task_class": "Class D — Data Processing",
        "title": "Stream Window Aggregator",
        "description": "Implement StreamAggregator in stream_aggregator.py computing statistical metrics over sliding windows.",
        "acceptance_criteria": (
            "add_point(val, timestamp) ingests time-series points",
            "get_window_stats(window_seconds) returns dict with mean, median, min, max, count",
            "Purges data points older than current_time - window_seconds",
        ),
        "initial_files": {
            "stream_aggregator.py": "# StreamAggregator module\n",
        },
        "test_filename": "test_stream_aggregator.py",
        "test_code": """
from stream_aggregator import StreamAggregator

def test_stream_aggregator():
    agg = StreamAggregator()
    agg.add_point(10.0, timestamp=100.0)
    agg.add_point(20.0, timestamp=105.0)
    agg.add_point(30.0, timestamp=110.0)

    stats = agg.get_window_stats(window_seconds=15.0, current_time=110.0)
    assert stats['count'] == 3
    assert stats['mean'] == 20.0
    assert stats['median'] == 20.0
    assert stats['min'] == 10.0
    assert stats['max'] == 30.0

    # Point at t=100 is outside 5s window at t=110
    stats_small = agg.get_window_stats(window_seconds=5.0, current_time=110.0)
    assert stats_small['count'] == 2
    assert stats_small['mean'] == 25.0
""",
        "expected_files": ("stream_aggregator.py",),
    },
    {
        "id": "p8d-task-11",
        "task_class": "Class D — Data Processing",
        "title": "Topological DAG Dependency Resolver",
        "description": "Implement DAGResolver in dag_resolver.py that resolves execution order and detects cyclic dependencies.",
        "acceptance_criteria": (
            "add_task(task_id, dependencies=[]) adds node with upstream edges",
            "resolve_execution_order() returns list of task_ids in valid topological order",
            "Raises CyclicDependencyError when cycles are detected",
        ),
        "initial_files": {
            "dag_resolver.py": "# DAGResolver module\n",
        },
        "test_filename": "test_dag_resolver.py",
        "test_code": """
import pytest
from dag_resolver import DAGResolver, CyclicDependencyError

def test_dag_resolution():
    dag = DAGResolver()
    dag.add_task('C', dependencies=['A', 'B'])
    dag.add_task('B', dependencies=['A'])
    dag.add_task('A', dependencies=[])
    dag.add_task('D', dependencies=['C'])

    order = dag.resolve_execution_order()
    assert order.index('A') < order.index('B')
    assert order.index('B') < order.index('C')
    assert order.index('C') < order.index('D')

def test_dag_cycle_detection():
    dag = DAGResolver()
    dag.add_task('A', dependencies=['B'])
    dag.add_task('B', dependencies=['A'])
    with pytest.raises(CyclicDependencyError):
        dag.resolve_execution_order()
""",
        "expected_files": ("dag_resolver.py",),
    },
    {
        "id": "p8d-task-12",
        "task_class": "Class D — Data Processing",
        "title": "Lightweight JSON Schema Validator",
        "description": "Implement validate_json(instance, schema) in schema_validator.py.",
        "acceptance_criteria": (
            "Validates types: 'string', 'integer', 'number', 'boolean', 'array', 'object'",
            "Validates required fields in objects",
            "Returns (is_valid: bool, errors: list[str])",
        ),
        "initial_files": {
            "schema_validator.py": "# SchemaValidator module\n",
        },
        "test_filename": "test_schema_validator.py",
        "test_code": """
from schema_validator import validate_json

def test_schema_valid():
    schema = {
        'type': 'object',
        'required': ['id', 'name'],
        'properties': {
            'id': {'type': 'integer'},
            'name': {'type': 'string'},
            'active': {'type': 'boolean'},
        }
    }
    valid, errors = validate_json({'id': 1, 'name': 'Alice', 'active': True}, schema)
    assert valid is True
    assert len(errors) == 0

def test_schema_invalid():
    schema = {
        'type': 'object',
        'required': ['email'],
        'properties': {'email': {'type': 'string'}}
    }
    valid, errors = validate_json({'other': 123}, schema)
    assert valid is False
    assert any('email' in e for e in errors)
""",
        "expected_files": ("schema_validator.py",),
    },

    # ===== CLASS E: REFACTORING & DIAGNOSTIC SELF-REPAIR (3 Tasks) =====
    {
        "id": "p8d-task-13",
        "task_class": "Class E — Diagnostic Self-Repair",
        "title": "Fix Memory Leak in Doubly-Linked LRU Cache",
        "description": "Diagnose and fix broken node pointers and eviction logic in lru_cache.py.",
        "acceptance_criteria": (
            "LRUCache(capacity) provides O(1) get and put",
            "get updates node position to most recently used",
            "put evicts least recently used item when capacity exceeded",
        ),
        "initial_files": {
            "lru_cache.py": """class Node:
    def __init__(self, key: str, val: int):
        self.key = key
        self.val = val
        self.prev = None
        self.next = None

class LRUCache:
    def __init__(self, capacity: int):
        self.capacity = capacity
        self.cache = {}
        self.head = Node('head', 0)
        self.tail = Node('tail', 0)
        self.head.next = self.tail
        self.tail.prev = self.head

    def _remove(self, node):
        # BUG: forgets to reconnect prev and next pointers properly
        node.prev.next = node.next
        node.next.prev = node.prev

    def _add(self, node):
        node.prev = self.head
        node.next = self.head.next
        self.head.next.prev = node
        self.head.next = node

    def get(self, key: str) -> int:
        if key not in self.cache:
            return -1
        node = self.cache[key]
        # BUG: forgets to move node to head
        return node.val

    def put(self, key: str, value: int) -> None:
        if key in self.cache:
            self._remove(self.cache[key])
        node = Node(key, value)
        self.cache[key] = node
        self._add(node)
        if len(self.cache) > self.capacity:
            lru = self.tail.prev
            self._remove(lru)
            # BUG: forgets to del self.cache[lru.key]
""",
        },
        "test_filename": "test_lru_cache.py",
        "test_code": """
from lru_cache import LRUCache

def test_lru_cache():
    cache = LRUCache(2)
    cache.put('a', 1)
    cache.put('b', 2)
    assert cache.get('a') == 1 # 'a' becomes MRU
    cache.put('c', 3) # evicts 'b'
    assert cache.get('b') == -1
    assert cache.get('c') == 3
    assert cache.get('a') == 1
""",
        "expected_files": ("lru_cache.py",),
    },
    {
        "id": "p8d-task-14",
        "task_class": "Class E — Diagnostic Self-Repair",
        "title": "Fix Deadlock in Async Connection Pool",
        "description": "Diagnose and fix connection release and error handling in connection_pool.py.",
        "acceptance_criteria": (
            "AsyncConnectionPool(max_connections) limits concurrent active connections",
            "acquire() context manager acquires connection and guarantees release even on error",
            "Raises TimeoutError when connections cannot be acquired within timeout",
        ),
        "initial_files": {
            "connection_pool.py": """import asyncio

class AsyncConnectionPool:
    def __init__(self, max_connections: int = 2):
        self.max_connections = max_connections
        self.active_connections = 0
        self.lock = asyncio.Lock()

    async def acquire(self, timeout: float = 1.0):
        # BUG: Does not implement async context manager __aenter__ / __aexit__
        # and active_connections is never decremented on error
        start = asyncio.get_event_loop().time()
        while self.active_connections >= self.max_connections:
            if asyncio.get_event_loop().time() - start > timeout:
                raise TimeoutError("Connection pool exhausted")
            await asyncio.sleep(0.01)
        self.active_connections += 1
        return self

    async def release(self):
        self.active_connections -= 1
""",
        },
        "test_filename": "test_connection_pool.py",
        "test_code": """
import pytest
import asyncio
from connection_pool import AsyncConnectionPool

@pytest.mark.asyncio
async def test_connection_pool_acquire_and_release():
    pool = AsyncConnectionPool(max_connections=2)
    async with pool.acquire() as conn:
        assert pool.active_connections == 1
    assert pool.active_connections == 0

@pytest.mark.asyncio
async def test_connection_pool_timeout():
    pool = AsyncConnectionPool(max_connections=1)
    conn1 = await pool.acquire().__aenter__()
    with pytest.raises(TimeoutError):
        await pool.acquire(timeout=0.05).__aenter__()
    await pool.release()
""",
        "expected_files": ("connection_pool.py",),
    },
    {
        "id": "p8d-task-15",
        "task_class": "Class E — Diagnostic Self-Repair",
        "title": "Harden JWT Token Claim Verifier",
        "description": "Diagnose and harden JWT decoder and HMAC signature validation in jwt_verifier.py.",
        "acceptance_criteria": (
            "decode_jwt(token, secret) decodes header and payload with base64url padding",
            "Validates HMAC-SHA256 signature against secret",
            "Validates exp claim against current timestamp (raises ExpiredSignatureError if expired)",
        ),
        "initial_files": {
            "jwt_verifier.py": """import base64
import hashlib
import hmac
import json
import time

class ExpiredSignatureError(Exception): pass
class InvalidTokenError(Exception): pass

def decode_jwt(token: str, secret: str) -> dict:
    parts = token.split('.')
    if len(parts) != 3:
        raise InvalidTokenError("JWT must have 3 segments")
    # BUG: Fails on unpadded base64url strings and does not verify signature
    header_b64, payload_b64, signature_b64 = parts
    payload_json = base64.b64decode(payload_b64 + '==').decode('utf-8')
    return json.loads(payload_json)
""",
        },
        "test_filename": "test_jwt_verifier.py",
        "test_code": """
import base64
import hashlib
import hmac
import json
import time
import pytest
from jwt_verifier import decode_jwt, ExpiredSignatureError, InvalidTokenError

def make_jwt(payload: dict, secret: str, expired: bool = False) -> str:
    header = {'alg': 'HS256', 'typ': 'JWT'}
    if expired:
        payload['exp'] = int(time.time()) - 100
    else:
        payload['exp'] = int(time.time()) + 3600

    def b64url(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode('utf-8')).decode('utf-8').rstrip('=')

    h_b64 = b64url(header)
    p_b64 = b64url(payload)
    msg = f"{h_b64}.{p_b64}".encode('utf-8')
    sig = base64.urlsafe_b64encode(hmac.new(secret.encode('utf-8'), msg, hashlib.sha256).digest()).decode('utf-8').rstrip('=')
    return f"{h_b64}.{p_b64}.{sig}"

def test_jwt_valid():
    token = make_jwt({'sub': 'user123', 'role': 'admin'}, secret='supersecret')
    payload = decode_jwt(token, secret='supersecret')
    assert payload['sub'] == 'user123'
    assert payload['role'] == 'admin'

def test_jwt_expired():
    token = make_jwt({'sub': 'user123'}, secret='supersecret', expired=True)
    with pytest.raises(ExpiredSignatureError):
        decode_jwt(token, secret='supersecret')

def test_jwt_invalid_signature():
    token = make_jwt({'sub': 'user123'}, secret='supersecret')
    with pytest.raises(InvalidTokenError):
        decode_jwt(token, secret='wrongsecret')
""",
        "expected_files": ("jwt_verifier.py",),
    },
]


def create_task_specs() -> list[MultiAgentTaskSpec]:
    """Builds frozen MultiAgentTaskSpec objects for all 15 tasks."""
    specs = []
    for d in TASK_DEFINITIONS:
        # Initial files include test file
        init_files = dict(d.get("initial_files", {}))
        init_files[d["test_filename"]] = d["test_code"]

        # Verification command
        verif_cmd = f"python -m pytest {d['test_filename']}"

        spec = MultiAgentTaskSpec(
            id=d["id"],
            task_class=d["task_class"],
            title=d["title"],
            description=d["description"],
            acceptance_criteria=d["acceptance_criteria"],
            verification_commands=(verif_cmd,),
            initial_files=init_files,
            expected_files=d["expected_files"],
            budget_ceiling_usd=0.050,
            token_ceiling=10000,
            timeout_seconds=300,
        )
        specs.append(spec)
    return specs


# ==============================================================================
# LIVE ANTIGRAVITY MODEL CALLABLE BRIDGE
# ==============================================================================

class AntigravityLiveBridge:
    """Thread-safe synchronous bridge for calling live Google Antigravity Agent."""

    def __init__(self, timeout_seconds: float = 60.0) -> None:
        self.adapter = AntigravitySDKAdapter()
        self.timeout_seconds = timeout_seconds

    def __call__(self, prompt: str, system_prompt: str | None = None, **kwargs) -> str:
        """Executes a single live prompt against Antigravity."""
        full_prompt = prompt
        if system_prompt:
            full_prompt = f"### SYSTEM INSTRUCTIONS\n{system_prompt}\n\n### USER REQUEST\n{prompt}"

        # Use task workspace if provided, else fallback to temporary directory
        ws = kwargs.get("workspace_path")
        if ws and os.path.exists(ws):
            async def _invoke():
                res = await self.adapter.execute_task(
                    prompt=full_prompt,
                    workspace_path=ws,
                    timeout_seconds=self.timeout_seconds,
                )
                if res.error_message:
                    return f'{{"error": "{res.error_message}"}}'
                return res.text_output

            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    import concurrent.futures
                    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                        return pool.submit(lambda: asyncio.run(_invoke())).result()
                else:
                    return loop.run_until_complete(_invoke())
            except Exception as e:
                return f'{{"error": "{str(e)}"}}'
        else:
            with tempfile.TemporaryDirectory(prefix="aeo_antigravity_call_") as tmp_ws:
                async def _invoke():
                    res = await self.adapter.execute_task(
                        prompt=full_prompt,
                        workspace_path=tmp_ws,
                        timeout_seconds=self.timeout_seconds,
                    )
                    if res.error_message:
                        return f'{{"error": "{res.error_message}"}}'
                    return res.text_output

                try:
                    loop = asyncio.get_event_loop()
                    if loop.is_running():
                        import concurrent.futures
                        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                            return pool.submit(lambda: asyncio.run(_invoke())).result()
                    else:
                        return loop.run_until_complete(_invoke())
                except Exception as e:
                    return f'{{"error": "{str(e)}"}}'


# ==============================================================================
# PILOT EXECUTION RUNNER
# ==============================================================================

def execute_phase8d_pilot():
    print("================================================================================")
    print("PHASE 8D: CONTROLLED LIVE MULTI-AGENT PILOT (N=15 MATCHED TASKS, 45 EXECUTIONS)")
    print("================================================================================")

    # 1. Pre-register & freeze task specifications
    specs = create_task_specs()
    spec_manifest = []
    for s in specs:
        manifest_item = {
            "task_spec_id": s.id,
            "task_class": s.task_class,
            "task_spec_hash": s.task_spec_hash,
            "acceptance_criteria_hash": compute_sha256("\n".join(s.acceptance_criteria)),
            "verification_command_hash": compute_sha256("\n".join(s.verification_commands)),
        }
        spec_manifest.append(manifest_item)

    manifest_path = "scratch/phase8d_task_manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(spec_manifest, f, indent=2)
    print(f"Task manifest pre-registered & frozen: {manifest_path} ({len(specs)} tasks)")

    # 2. Instantiate live Antigravity bridge and controller
    live_callable = AntigravityLiveBridge(timeout_seconds=90.0)
    v_engine = VerificationEngine()

    controller = ExperimentController(
        verification_engine=v_engine,
        model_callable=live_callable,
        provider="google.antigravity",
        model="primary-sdk",
        protocol_version="Phase-8.1-Hardened",
        git_commit_sha="8fbdb6f1eb005afe2850ea6f9aaed87fc163e0d0",
    )

    # 3. Execution matrix: N=15 x 3 conditions = 45 tasks
    conditions = [Condition.CONDITION_A, Condition.CONDITION_B, Condition.CONDITION_C]
    raw_observations: list[dict[str, Any]] = []
    raw_output_path = "scratch/phase8d_pilot_raw.json"

    exp_id = "phase8d-pilot-live-01"
    total_runs = len(specs) * len(conditions)
    run_idx = 0

    print(f"\nBeginning sequential execution of {total_runs} live evaluations (Concurrency = 1)...\n")

    for spec in specs:
        for cond in conditions:
            run_idx += 1
            print(f"[{run_idx:02d}/{total_runs:02d}] Executing Task '{spec.id}' under {cond.value} ({spec.task_class})...")
            t0 = time.perf_counter()

            try:
                res: ExperimentResult = controller.run_task(
                    task_spec=spec,
                    condition=cond,
                    experiment_id=exp_id,
                )
                duration_s = time.perf_counter() - t0

                obs = res.to_dict()
                obs["wall_clock_duration_seconds"] = round(duration_s, 2)
                raw_observations.append(obs)

                # Incremental persistence
                with open(raw_output_path, "w", encoding="utf-8") as f:
                    json.dump(raw_observations, f, indent=2)

                t_res = res.telemetry
                print(
                    f"    --> Result: FirstPass={t_res.first_pass_success} | "
                    f"Repaired={t_res.repair_success} | Final={t_res.final_success} | "
                    f"Invocations={t_res.model_invocation_count} | Cost=${t_res.estimated_cost:.5f} | "
                    f"Time={duration_s:.2f}s"
                )

            except Exception as e:
                print(f"    --> ERROR executing task {spec.id} under {cond.value}: {e}")
                err_obs = {
                    "experiment_id": exp_id,
                    "task_spec_id": spec.id,
                    "condition": cond.value,
                    "status": "FAILED_INFRASTRUCTURE",
                    "error": str(e),
                }
                raw_observations.append(err_obs)
                with open(raw_output_path, "w", encoding="utf-8") as f:
                    json.dump(raw_observations, f, indent=2)

    print("\n================================================================================")
    print(f"PILOT EXECUTION COMPLETE: 45 observations recorded to {raw_output_path}")
    print("================================================================================")


if __name__ == "__main__":
    execute_phase8d_pilot()
