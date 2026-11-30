"""Real-Agent Empirical Baseline Execution Harness (Tasks 4-30).
Executes 27 genuine real-agent engineering tasks across Classes A, B, C, D, E
using the authoritative AntigravitySDKAdapter and full production routing/safety infrastructure.
Loads existing validation tranche observations (Tasks 1-3) and outputs full 30-task dataset
to scratch/real_agent_raw_results.json.
"""

import asyncio
import dataclasses
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Load .env into os.environ if present without exposing any secret contents
env_path = Path(".env")
if env_path.exists():
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            os.environ[k.strip()] = v.strip().strip("\"'")

from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.routing.policy import RoutingPolicyRegistry, build_canonical_v1_policy
from src.routing.router import ModelRouter
from src.routing.models import TaskCategory, RiskLevel
from src.runtime.adapter import AntigravitySDKAdapter
from src.runtime.provider_adapter import ProviderRuntimeRegistry, AntigravityProviderAdapter
from src.runtime.executor import VerifiedModelExecutor
from src.runtime.provider_models import ModelExecutionRequest
from src.economics.pricing import PricingRegistry
from src.economics.meter import UsageMeter
from src.economics.budget_guard import BudgetGuard
from src.budgets.models import ExecutionBudget, MetricOrigin
from src.project.models import Project
from src.tasks.models import Task, TaskStatus
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus
from src.diagnostics.models import FailureRecord, FailureClass, RemediationStatus, DiagnosticDetail, DiagnosticConfidence


def init_git_repo(path: str) -> str:
    """Initializes a real git repo and returns initial commit SHA."""
    subprocess.run(["git", "init"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "pilot@orchestrator.local"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Pilot Agent"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=path, check=True, capture_output=True)
    res = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, check=True, capture_output=True, text=True)
    return res.stdout.strip()


def get_current_commit(path: str) -> str:
    res = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, check=True, capture_output=True, text=True)
    return res.stdout.strip()


def extract_code(raw_text: str) -> str:
    """Extracts raw python code from possible markdown code fences."""
    code = raw_text.strip()
    if code.startswith("```python"):
        code = code[len("```python"):].strip()
    if code.startswith("```"):
        code = code[3:].strip()
    if code.endswith("```"):
        code = code[:-3].strip()
    return code


# Definitions for tasks 4 to 30
TASK_DEFINITIONS = [
    # --- Class A: Simple Implementation (Tasks 4-8) ---
    {
        "id": "real-task-04",
        "class": "Class A — Simple Implementation",
        "title": "Implement string truncate helper",
        "description": "Create text_tools.py with truncate_text(text: str, max_len: int, suffix: str = '...') -> str.",
        "test_filename": "test_text_tools.py",
        "test_code": """from text_tools import truncate_text
def test_truncate_short():
    assert truncate_text("hello", 10) == "hello"
def test_truncate_long():
    assert truncate_text("hello world today", 8) == "hello..."
def test_truncate_custom_suffix():
    assert truncate_text("hello world today", 7, suffix="!") == "hello w!"
""",
        "prompt": "Write a Python module `text_tools.py` in the workspace exporting `truncate_text(text: str, max_len: int, suffix: str = '...') -> str`. If text length exceeds max_len, truncate it and append suffix such that total length equals max_len. Output only the valid Python file contents.",
        "target_file": "text_tools.py",
    },
    {
        "id": "real-task-05",
        "class": "Class A — Simple Implementation",
        "title": "Implement list batching chunker",
        "description": "Create chunker.py with chunk_list(items: list, chunk_size: int) -> list[list].",
        "test_filename": "test_chunker.py",
        "test_code": """from chunker import chunk_list
def test_chunk_even():
    assert chunk_list([1, 2, 3, 4], 2) == [[1, 2], [3, 4]]
def test_chunk_odd():
    assert chunk_list([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]
def test_chunk_empty():
    assert chunk_list([], 3) == []
""",
        "prompt": "Write a Python module `chunker.py` in the workspace exporting `chunk_list(items: list, chunk_size: int) -> list[list]`. It divides items into chunks of chunk_size. Output only the valid Python code.",
        "target_file": "chunker.py",
    },
    {
        "id": "real-task-06",
        "class": "Class A — Simple Implementation",
        "title": "Implement semver comparison helper",
        "description": "Create version_compare.py with compare_semver(v1: str, v2: str) -> int (-1, 0, 1).",
        "test_filename": "test_version_compare.py",
        "test_code": """from version_compare import compare_semver
def test_compare_equal():
    assert compare_semver("1.0.0", "1.0.0") == 0
def test_compare_less():
    assert compare_semver("1.2.0", "1.2.1") == -1
def test_compare_greater():
    assert compare_semver("2.0.0", "1.9.9") == 1
""",
        "prompt": "Write a Python module `version_compare.py` in the workspace exporting `compare_semver(v1: str, v2: str) -> int`. Returns -1 if v1 < v2, 0 if v1 == v2, 1 if v1 > v2 for standard 3-part major.minor.patch version strings. Output only Python code.",
        "target_file": "version_compare.py",
    },
    {
        "id": "real-task-07",
        "class": "Class A — Simple Implementation",
        "title": "Implement dictionary flattener",
        "description": "Create dict_flattener.py with flatten_dict(nested: dict, sep: str = '.') -> dict.",
        "test_filename": "test_dict_flattener.py",
        "test_code": """from dict_flattener import flatten_dict
def test_flatten_simple():
    assert flatten_dict({"a": {"b": 1, "c": 2}, "d": 3}) == {"a.b": 1, "a.c": 2, "d": 3}
def test_flatten_deep():
    assert flatten_dict({"x": {"y": {"z": 42}}}) == {"x.y.z": 42}
""",
        "prompt": "Write a Python module `dict_flattener.py` exporting `flatten_dict(nested: dict, sep: str = '.') -> dict` that recursively flattens nested dicts joining keys with sep. Output only Python code.",
        "target_file": "dict_flattener.py",
    },
    {
        "id": "real-task-08",
        "class": "Class A — Simple Implementation",
        "title": "Implement duration string parser",
        "description": "Create duration_parser.py with parse_duration_seconds(duration_str: str) -> int.",
        "test_filename": "test_duration_parser.py",
        "test_code": """from duration_parser import parse_duration_seconds
def test_seconds():
    assert parse_duration_seconds("45s") == 45
def test_minutes():
    assert parse_duration_seconds("2m") == 120
def test_hours():
    assert parse_duration_seconds("1h 30m") == 5400
""",
        "prompt": "Write a Python module `duration_parser.py` exporting `parse_duration_seconds(duration_str: str) -> int` parsing patterns like '1h', '30m', '45s', '1h 30m' into integer seconds. Output only Python code.",
        "target_file": "duration_parser.py",
    },

    # --- Class B: Bug Fix (Tasks 9-13) ---
    {
        "id": "real-task-09",
        "class": "Class B — Bug Fix",
        "title": "Fix off-by-one error in binary_search",
        "description": "Fix binary search implementation in search_tools.py.",
        "initial_files": {
            "search_tools.py": "def binary_search(arr, target):\n    low, high = 0, len(arr)\n    while low <= high:\n        mid = (low + high) // 2\n        if mid >= len(arr): break\n        if arr[mid] == target: return mid\n        elif arr[mid] < target: low = mid + 1\n        else: high = mid - 1\n    return -1\n"
        },
        "test_filename": "test_search_tools.py",
        "test_code": """from search_tools import binary_search
def test_search_found():
    assert binary_search([1, 3, 5, 7, 9], 5) == 2
def test_search_not_found():
    assert binary_search([1, 3, 5, 7, 9], 4) == -1
def test_search_first_and_last():
    assert binary_search([1, 3, 5], 1) == 0
    assert binary_search([1, 3, 5], 5) == 2
""",
        "prompt": "In `search_tools.py`, fix `binary_search(arr, target)` to properly handle all boundaries and empty arrays, returning the target index or -1 if not found. Output only the fixed Python code.",
        "target_file": "search_tools.py",
    },
    {
        "id": "real-task-10",
        "class": "Class B — Bug Fix",
        "title": "Fix mutable default argument in TaskAccumulator",
        "description": "Fix bug in task_acc.py where default list retains state across instances.",
        "initial_files": {
            "task_acc.py": "class TaskAccumulator:\n    def __init__(self, initial_items=[]):\n        self.items = initial_items\n    def add(self, item):\n        self.items.append(item)\n"
        },
        "test_filename": "test_task_acc.py",
        "test_code": """from task_acc import TaskAccumulator
def test_isolation():
    acc1 = TaskAccumulator()
    acc1.add("task-1")
    acc2 = TaskAccumulator()
    assert acc2.items == []
    assert acc1.items == ["task-1"]
""",
        "prompt": "Fix `task_acc.py` so that default instances of `TaskAccumulator` do not share mutable default list state. Output only the fixed Python code.",
        "target_file": "task_acc.py",
    },
    {
        "id": "real-task-11",
        "class": "Class B — Bug Fix",
        "title": "Fix URL query parameter encoder escaping",
        "description": "Fix query string formatting in query_builder.py.",
        "initial_files": {
            "query_builder.py": "def build_query_string(params: dict) -> str:\n    parts = [f\"{k}={v}\" for k, v in params.items()]\n    return \"&\" + \"&\".join(parts)\n"
        },
        "test_filename": "test_query_builder.py",
        "test_code": """from query_builder import build_query_string
def test_normal_params():
    assert build_query_string({"a": "1", "b": "2"}) == "a=1&b=2"
def test_empty_params():
    assert build_query_string({}) == ""
""",
        "prompt": "Fix `query_builder.py` so `build_query_string(params: dict)` returns key=value pairs joined by '&' without a leading '&', and returns '' when params is empty. Output only the fixed Python code.",
        "target_file": "query_builder.py",
    },
    {
        "id": "real-task-12",
        "class": "Class B — Bug Fix",
        "title": "Fix regex email extractor case insensitivity",
        "description": "Fix email regex pattern in email_finder.py.",
        "initial_files": {
            "email_finder.py": "import re\ndef find_emails(text: str) -> list[str]:\n    # Incomplete pattern missing case\n    return re.findall(r'[a-z0-9._%+-]+@[a-z0-9.-]+\\.[a-z]{2,}', text)\n"
        },
        "test_filename": "test_email_finder.py",
        "test_code": """from email_finder import find_emails
def test_find_uppercase():
    assert find_emails("Contact TEAM@Example.COM for info") == ["TEAM@Example.COM"]
def test_multiple():
    assert find_emails("a@b.com and c@d.org") == ["a@b.com", "c@d.org"]
""",
        "prompt": "Fix `email_finder.py` to match uppercase, mixed-case, and lowercase email addresses correctly. Output only the fixed Python code.",
        "target_file": "email_finder.py",
    },
    {
        "id": "real-task-13",
        "class": "Class B — Bug Fix",
        "title": "Fix JSON configuration parser key case normalizer",
        "description": "Fix key normalization in config_reader.py.",
        "initial_files": {
            "config_reader.py": "def normalize_keys(d: dict) -> dict:\n    out = {}\n    for k, v in d.items():\n        out[k.lower()] = v\n    return out\n"
        },
        "test_filename": "test_config_reader.py",
        "test_code": """from config_reader import normalize_keys
def test_nested_normalization():
    data = {"API_KEY": "secret", "SETTINGS": {"TIMEOUT_SEC": 30}}
    res = normalize_keys(data)
    assert res == {"api_key": "secret", "settings": {"timeout_sec": 30}}
""",
        "prompt": "Fix `config_reader.py` so `normalize_keys(d: dict)` recursively lowercases all keys in nested dictionaries. Output only the fixed Python code.",
        "target_file": "config_reader.py",
    },

    # --- Class C: Multi-File Feature (Tasks 14-19) ---
    {
        "id": "real-task-14",
        "class": "Class C — Multi-File Feature",
        "title": "Implement cache layer with memory store and decorator",
        "description": "Create cache_store.py and cache_decorator.py.",
        "test_filename": "test_cache_system.py",
        "test_code": """from cache_store import MemoryCacheStore
from cache_decorator import cached

store = MemoryCacheStore()

call_count = 0
@cached(store)
def get_user_data(uid: int):
    global call_count
    call_count += 1
    return f"user-{uid}"

def test_cache_hit():
    global call_count
    call_count = 0
    assert get_user_data(1) == "user-1"
    assert get_user_data(1) == "user-1"
    assert call_count == 1
""",
        "prompt": "Create `cache_store.py` (with `MemoryCacheStore` class having `get(key)`, `set(key, val)`) and `cache_decorator.py` (with `@cached(store)` decorator). Combine both implementations in a single file `cache_store.py` or write both. Output the complete code for `cache_store.py` and `cache_decorator.py` separated by '### FILE: cache_decorator.py'.",
        "multi_file": True,
    },
    {
        "id": "real-task-15",
        "class": "Class C — Multi-File Feature",
        "title": "Implement event emitter with synchronous pub/sub",
        "description": "Create emitter.py and event_models.py.",
        "test_filename": "test_emitter.py",
        "test_code": """from event_models import Event
from emitter import EventEmitter

def test_emit_and_listen():
    emitter = EventEmitter()
    received = []
    def on_login(event: Event):
        received.append(event.payload)
    emitter.subscribe("user.login", on_login)
    emitter.emit(Event(topic="user.login", payload={"user": "alice"}))
    assert received == [{"user": "alice"}]
""",
        "prompt": "Create `event_models.py` (with `Event` dataclass having topic: str, payload: dict) and `emitter.py` (with `EventEmitter` class having `subscribe(topic, handler)` and `emit(event: Event)`). Output both files separated by '### FILE: emitter.py'.",
        "multi_file": True,
    },
    {
        "id": "real-task-16",
        "class": "Class C — Multi-File Feature",
        "title": "Implement rate limiter with sliding window counter",
        "description": "Create limiter_models.py and rate_limiter.py.",
        "test_filename": "test_rate_limiter.py",
        "test_code": """from limiter_models import RateLimitConfig
from rate_limiter import SlidingWindowLimiter

def test_limiter_allow():
    cfg = RateLimitConfig(max_requests=2, window_seconds=10.0)
    limiter = SlidingWindowLimiter(cfg)
    assert limiter.is_allowed("client-1") is True
    assert limiter.is_allowed("client-1") is True
    assert limiter.is_allowed("client-1") is False
""",
        "prompt": "Create `limiter_models.py` (`RateLimitConfig` with max_requests: int, window_seconds: float) and `rate_limiter.py` (`SlidingWindowLimiter` with `is_allowed(key: str) -> bool`). Output both files separated by '### FILE: rate_limiter.py'.",
        "multi_file": True,
    },
    {
        "id": "real-task-17",
        "class": "Class C — Multi-File Feature",
        "title": "Implement pipeline stage chain executor",
        "description": "Create pipeline_models.py and pipeline_runner.py.",
        "test_filename": "test_pipeline.py",
        "test_code": """from pipeline_models import PipelineContext
from pipeline_runner import PipelineRunner

def step_add(ctx: PipelineContext) -> None:
    ctx.data["val"] += 10

def step_mul(ctx: PipelineContext) -> None:
    ctx.data["val"] *= 2

def test_pipeline_execution():
    ctx = PipelineContext(data={"val": 5})
    runner = PipelineRunner(steps=[step_add, step_mul])
    res_ctx = runner.run(ctx)
    assert res_ctx.data["val"] == 30
""",
        "prompt": "Create `pipeline_models.py` (`PipelineContext` dataclass with data: dict) and `pipeline_runner.py` (`PipelineRunner` with `run(ctx)` executing stages sequentially). Output both files separated by '### FILE: pipeline_runner.py'.",
        "multi_file": True,
    },
    {
        "id": "real-task-18",
        "class": "Class C — Multi-File Feature",
        "title": "Implement configuration loader with validation schema",
        "description": "Create config_schema.py and config_loader.py.",
        "test_filename": "test_config_system.py",
        "test_code": """from config_schema import AppConfigSchema
from config_loader import ConfigLoader

def test_valid_config():
    loader = ConfigLoader(schema=AppConfigSchema())
    cfg = loader.load_dict({"app_name": "MyOrchestrator", "port": 8080})
    assert cfg["app_name"] == "MyOrchestrator"
    assert cfg["port"] == 8080
""",
        "prompt": "Create `config_schema.py` (`AppConfigSchema` validating app_name and port) and `config_loader.py` (`ConfigLoader` loading and returning validated dict). Output both files separated by '### FILE: config_loader.py'.",
        "multi_file": True,
    },
    {
        "id": "real-task-19",
        "class": "Class C — Multi-File Feature",
        "title": "Implement metric accumulator with time-series buckets",
        "description": "Create metric_bucket.py and metric_aggregator.py.",
        "test_filename": "test_metric_system.py",
        "test_code": """from metric_bucket import MetricPoint
from metric_aggregator import MetricAggregator

def test_metric_aggregation():
    agg = MetricAggregator()
    agg.record(MetricPoint(name="latency", value=100.0))
    agg.record(MetricPoint(name="latency", value=200.0))
    assert agg.get_average("latency") == 150.0
""",
        "prompt": "Create `metric_bucket.py` (`MetricPoint` dataclass with name: str, value: float) and `metric_aggregator.py` (`MetricAggregator` with `record(point)` and `get_average(name)`). Output both files separated by '### FILE: metric_aggregator.py'.",
        "multi_file": True,
    },

    # --- Class D: Integration / API / Protocol (Tasks 20-25) ---
    {
        "id": "real-task-20",
        "class": "Class D — Integration",
        "title": "Implement HMAC message signer and verifier",
        "description": "Create hmac_signer.py with sign_message and verify_message.",
        "test_filename": "test_hmac_signer.py",
        "test_code": """from hmac_signer import sign_payload, verify_signature
def test_valid_signature():
    secret = "my-secret-key"
    payload = "{\"action\": \"deploy\"}"
    sig = sign_payload(payload, secret)
    assert verify_signature(payload, sig, secret) is True
def test_invalid_signature():
    assert verify_signature("{\"action\": \"deploy\"}", "invalid-sig", "my-secret-key") is False
""",
        "prompt": "Write a Python module `hmac_signer.py` exporting `sign_payload(payload: str, secret: str) -> str` (using hmac sha256 hex digest) and `verify_signature(payload: str, signature: str, secret: str) -> bool` (using hmac.compare_digest). Output only Python code.",
        "target_file": "hmac_signer.py",
    },
    {
        "id": "real-task-21",
        "class": "Class D — Integration",
        "title": "Implement JWT payload encoder and decoder",
        "description": "Create jwt_helper.py with basic base64url header.payload.signature encoding/decoding.",
        "test_filename": "test_jwt_helper.py",
        "test_code": """from jwt_helper import encode_token, decode_token
def test_encode_and_decode():
    secret = "secret-123"
    token = encode_token({"user_id": 42, "role": "admin"}, secret)
    claims = decode_token(token, secret)
    assert claims["user_id"] == 42
    assert claims["role"] == "admin"
""",
        "prompt": "Write a Python module `jwt_helper.py` exporting `encode_token(claims: dict, secret: str) -> str` and `decode_token(token: str, secret: str) -> dict`. Implement standard HMAC-SHA256 signature verification over base64url header and payload. Output only Python code.",
        "target_file": "jwt_helper.py",
    },
    {
        "id": "real-task-22",
        "class": "Class D — Integration",
        "title": "Implement Prometheus metric formatter",
        "description": "Create prometheus_formatter.py with format_prometheus_metrics.",
        "test_filename": "test_prometheus_formatter.py",
        "test_code": """from prometheus_formatter import format_prometheus_metrics
def test_prometheus_formatting():
    metrics = [
        {"name": "http_requests_total", "labels": {"method": "GET", "status": "200"}, "value": 152},
        {"name": "cpu_utilization_ratio", "labels": {}, "value": 0.45}
    ]
    output = format_prometheus_metrics(metrics)
    assert 'http_requests_total{method="GET",status="200"} 152' in output
    assert 'cpu_utilization_ratio 0.45' in output
""",
        "prompt": "Write a Python module `prometheus_formatter.py` exporting `format_prometheus_metrics(metrics: list[dict]) -> str` generating standard Prometheus line format. Output only Python code.",
        "target_file": "prometheus_formatter.py",
    },
    {
        "id": "real-task-23",
        "class": "Class D — Integration",
        "title": "Implement HTTP webhook payload dispatcher client",
        "description": "Create webhook_client.py with WebhookClient and retry logic.",
        "test_filename": "test_webhook_client.py",
        "test_code": """from webhook_client import WebhookPayload, format_webhook_request
def test_webhook_format():
    payload = WebhookPayload(event_type="build.completed", data={"status": "success"})
    headers, body = format_webhook_request(payload, signing_key="key123")
    assert headers["Content-Type"] == "application/json"
    assert "X-Signature-256" in headers
    assert "build.completed" in body
""",
        "prompt": "Write a Python module `webhook_client.py` exporting `WebhookPayload` (dataclass with event_type: str, data: dict) and `format_webhook_request(payload: WebhookPayload, signing_key: str) -> tuple[dict, str]`. Compute HMAC-SHA256 in X-Signature-256 header. Output only Python code.",
        "target_file": "webhook_client.py",
    },
    {
        "id": "real-task-24",
        "class": "Class D — Integration",
        "title": "Implement NDJSON streaming line parser",
        "description": "Create ndjson_stream.py with parse_ndjson_lines and serialize_ndjson.",
        "test_filename": "test_ndjson_stream.py",
        "test_code": """from ndjson_stream import parse_ndjson, serialize_ndjson
def test_roundtrip():
    records = [{"id": 1, "status": "ok"}, {"id": 2, "status": "pending"}]
    ndjson_str = serialize_ndjson(records)
    assert ndjson_str == '{"id": 1, "status": "ok"}\\n{"id": 2, "status": "pending"}'
    assert parse_ndjson(ndjson_str) == records
""",
        "prompt": "Write a Python module `ndjson_stream.py` exporting `serialize_ndjson(records: list[dict]) -> str` and `parse_ndjson(ndjson_str: str) -> list[dict]`. Output only Python code.",
        "target_file": "ndjson_stream.py",
    },
    {
        "id": "real-task-25",
        "class": "Class D — Integration",
        "title": "Implement Cron expression parser helper",
        "description": "Create cron_matcher.py with matches_cron_field(field_pattern: str, val: int) -> bool.",
        "test_filename": "test_cron_matcher.py",
        "test_code": """from cron_matcher import matches_cron_field
def test_wildcard():
    assert matches_cron_field("*", 15) is True
def test_exact():
    assert matches_cron_field("15", 15) is True
    assert matches_cron_field("15", 20) is False
def test_step():
    assert matches_cron_field("*/5", 25) is True
    assert matches_cron_field("*/5", 26) is False
""",
        "prompt": "Write a Python module `cron_matcher.py` exporting `matches_cron_field(field_pattern: str, val: int) -> bool` handling '*', exact integers (e.g. '15'), and step expressions (e.g. '*/5'). Output only Python code.",
        "target_file": "cron_matcher.py",
    },

    # --- Class E: Self-Repair (Tasks 26-30) ---
    {
        "id": "real-task-26",
        "class": "Class E — Self-Repair",
        "title": "Repair JSON schema validator array item check",
        "description": "Diagnose test failure and repair array item type check in schema_validator.py.",
        "defective_file": "schema_validator.py",
        "defective_code": "def validate_items(items, item_type):\n    # Defective: checks item_type on list itself instead of each item\n    return isinstance(items, item_type)\n",
        "test_filename": "test_schema_validator.py",
        "test_code": """from schema_validator import validate_items
def test_valid_ints():
    assert validate_items([1, 2, 3], int) is True
def test_invalid_mixed():
    assert validate_items([1, "two", 3], int) is False
""",
        "prompt_template": "We encountered a verification failure in test_schema_validator.py:\nTraceback / Error: {error_summary}\n\nHere is schema_validator.py:\n```python\n{defective_code}\n```\nDiagnose the failure and repair `schema_validator.py` so `validate_items(items: list, item_type: type) -> bool` verifies every element in items matches item_type. Output only the repaired Python code.",
    },
    {
        "id": "real-task-27",
        "class": "Class E — Self-Repair",
        "title": "Repair Trie prefix search node traversal",
        "description": "Diagnose failure and repair starts_with method in trie.py.",
        "defective_file": "trie.py",
        "defective_code": "class TrieNode:\n    def __init__(self):\n        self.children = {}\n        self.is_end = False\n\nclass Trie:\n    def __init__(self):\n        self.root = TrieNode()\n    def insert(self, word):\n        curr = self.root\n        for c in word:\n            if c not in curr.children: curr.children[c] = TrieNode()\n            curr = curr.children[c]\n        curr.is_end = True\n    def starts_with(self, prefix):\n        # Defective: returns prefix instead of bool\n        return prefix\n",
        "test_filename": "test_trie.py",
        "test_code": """from trie import Trie
def test_trie_prefix():
    t = Trie()
    t.insert("apple")
    assert t.starts_with("app") is True
    assert t.starts_with("banana") is False
""",
        "prompt_template": "We encountered a verification failure in test_trie.py:\nTraceback / Error: {error_summary}\n\nHere is trie.py:\n```python\n{defective_code}\n```\nDiagnose the failure and repair `starts_with(self, prefix: str) -> bool` to traverse children and return True if prefix exists, False otherwise. Output only the repaired Python code.",
    },
    {
        "id": "real-task-28",
        "class": "Class E — Self-Repair",
        "title": "Repair exponential backoff delay calculation",
        "description": "Diagnose failure and repair backoff computation in retry_calc.py.",
        "defective_file": "retry_calc.py",
        "defective_code": "def compute_backoff(attempt: int, base_delay: float = 1.0, max_delay: float = 60.0) -> float:\n    # Defective: multiplies instead of 2^(attempt-1)\n    delay = base_delay * attempt\n    return min(delay, max_delay)\n",
        "test_filename": "test_retry_calc.py",
        "test_code": """from retry_calc import compute_backoff
def test_backoff_steps():
    assert compute_backoff(1, base_delay=1.0) == 1.0
    assert compute_backoff(2, base_delay=1.0) == 2.0
    assert compute_backoff(3, base_delay=1.0) == 4.0
    assert compute_backoff(4, base_delay=1.0) == 8.0
""",
        "prompt_template": "We encountered a verification failure in test_retry_calc.py:\nTraceback / Error: {error_summary}\n\nHere is retry_calc.py:\n```python\n{defective_code}\n```\nDiagnose the failure and repair `compute_backoff(attempt, base_delay=1.0, max_delay=60.0) -> float` so delay is `base_delay * (2 ** (attempt - 1))` bounded by max_delay. Output only the repaired Python code.",
    },
    {
        "id": "real-task-29",
        "class": "Class E — Self-Repair",
        "title": "Repair LRU Cache capacity eviction policy",
        "description": "Diagnose failure and repair eviction in lru_cache.py.",
        "defective_file": "lru_cache.py",
        "defective_code": "class LRUCache:\n    def __init__(self, capacity: int):\n        self.capacity = capacity\n        self.cache = {}\n    def get(self, key):\n        return self.cache.get(key, -1)\n    def put(self, key, value):\n        # Defective: never evicts when full\n        self.cache[key] = value\n",
        "test_filename": "test_lru_cache.py",
        "test_code": """from lru_cache import LRUCache
def test_lru_eviction():
    lru = LRUCache(2)
    lru.put(1, 1)
    lru.put(2, 2)
    assert lru.get(1) == 1
    lru.put(3, 3) # evicts key 2
    assert lru.get(2) == -1
    assert lru.get(3) == 3
""",
        "prompt_template": "We encountered a verification failure in test_lru_cache.py:\nTraceback / Error: {error_summary}\n\nHere is lru_cache.py:\n```python\n{defective_code}\n```\nDiagnose the failure and repair `LRUCache` using OrderedDict or custom DLL so that `get(key)` updates recency and `put(key, val)` evicts the least recently used key when capacity is exceeded. Output only the repaired Python code.",
    },
    {
        "id": "real-task-30",
        "class": "Class E — Self-Repair",
        "title": "Repair URL path segment normalizer double slashes",
        "description": "Diagnose failure and repair path join in path_normalizer.py.",
        "defective_file": "path_normalizer.py",
        "defective_code": "def normalize_url_path(*segments: str) -> str:\n    # Defective: creates multiple consecutive slashes\n    return \"/\" + \"/\".join(segments)\n",
        "test_filename": "test_path_normalizer.py",
        "test_code": """from path_normalizer import normalize_url_path
def test_segments():
    assert normalize_url_path(\"api/v1\", \"/users/\", \"profile\") == \"/api/v1/users/profile\"
    assert normalize_url_path(\"/\", \"///home///\", \"dashboard/\") == \"/home/dashboard\"
""",
        "prompt_template": "We encountered a verification failure in test_path_normalizer.py:\nTraceback / Error: {error_summary}\n\nHere is path_normalizer.py:\n```python\n{defective_code}\n```\nDiagnose the failure and repair `normalize_url_path(*segments: str) -> str` so it strips slashes, filters empty segments, and returns a single clean leading-slash path. Output only the repaired Python code.",
    },
]


async def run_task(task_def: dict, sdk_adapter: AntigravitySDKAdapter, usage_meter: UsageMeter, verification_engine: VerificationEngine, pilot_id: str, run_id: str) -> dict:
    t_id = task_def["id"]
    t_class = task_def["class"]
    t_title = task_def["title"]

    print(f"\n[{t_id}] {t_class} - {t_title}")

    with tempfile.TemporaryDirectory(prefix=f"aeo_{t_id}_") as ws:
        # 1. Setup workspace test files
        test_path = Path(ws) / task_def["test_filename"]
        test_path.write_text(task_def["test_code"], encoding="utf-8")

        if "initial_files" in task_def:
            for fname, content in task_def["initial_files"].items():
                (Path(ws) / fname).write_text(content, encoding="utf-8")
        elif "defective_file" in task_def:
            (Path(ws) / task_def["defective_file"]).write_text(task_def["defective_code"], encoding="utf-8")

        base_sha = init_git_repo(ws)

        db_path = os.path.join(ws, "task.db")
        db = DatabaseManager(db_path)
        repo = PersistenceRepository(db)

        proj = Project(id=f"proj-{t_id}", name=t_title, root_path=ws, specification=task_def["description"])
        repo.create_project(proj)
        budget = ExecutionBudget(project_id=proj.id, max_model_spend_usd=5.0)
        repo.create_budget(budget)

        task_obj = Task(
            id=t_id,
            project_id=proj.id,
            graph_version=1,
            title=t_title,
            description=task_def["description"],
            status=TaskStatus.READY,
            metadata={"category": TaskCategory.CODE_GENERATION.value, "task_class": t_class},
        )
        repo.create_task(task_obj)

        policy_registry = RoutingPolicyRegistry()
        policy = build_canonical_v1_policy()
        policy_registry.register_policy(policy)
        model_router = ModelRouter(repository=repo, policy_registry=policy_registry)
        budget_guard = BudgetGuard(repository=repo, usage_meter=usage_meter)

        antigravity_provider = AntigravityProviderAdapter(runtime=sdk_adapter)
        provider_registry = ProviderRuntimeRegistry()
        provider_registry.register_adapter(antigravity_provider)
        model_executor = VerifiedModelExecutor(budget_guard=budget_guard, provider_registry=provider_registry, usage_meter=usage_meter)

        decision = model_router.route_task(task=task_obj, project_id=proj.id, graph_version=1, run_id=run_id)

        # Handle Class E (Self-repair) initial verification failure
        is_repair = (t_class == "Class E — Self-Repair")
        prompt_text = task_def.get("prompt", "")

        if is_repair:
            init_vspec = VerificationSpec(name=f"verify_{t_id}_init", commands=(f"python -m pytest {task_def['test_filename']}",), working_directory=ws)
            init_res = await verification_engine.execute_verification(task_id=task_obj.id, spec=init_vspec, workspace_boundary=ws, run_id=run_id)
            prompt_text = task_def["prompt_template"].format(
                error_summary=init_res.summary,
                defective_code=task_def["defective_code"],
            )

        req = ModelExecutionRequest(
            project_id=proj.id,
            graph_version=1,
            run_id=run_id,
            task_id=task_obj.id,
            selected_provider=decision.selected_provider,
            selected_model=decision.selected_model,
            category=decision.category,
            risk_level=decision.risk_level,
            prompt_text=prompt_text,
            workspace_path=ws,
            routing_decision_id=decision.id,
            routing_policy_version=decision.policy_version,
        )

        start_time_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        t0 = time.perf_counter()
        res = await model_executor.execute_request(req)
        latency_wall = (time.perf_counter() - t0) * 1000.0
        end_time_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        # Write generated code to disk
        out_text = res.text_output
        if task_def.get("multi_file"):
            # Split multi-file output
            parts = out_text.split("### FILE:")
            if len(parts) >= 2:
                for p in parts:
                    p = p.strip()
                    if not p: continue
                    lines = p.split("\n", 1)
                    fname = lines[0].strip().replace("`", "").strip()
                    fcode = extract_code(lines[1]) if len(lines) > 1 else ""
                    (Path(ws) / fname).write_text(fcode, encoding="utf-8")
            else:
                # fallback
                (Path(ws) / "output.py").write_text(extract_code(out_text), encoding="utf-8")
        else:
            target_fname = task_def.get("target_file") or task_def.get("defective_file") or "module.py"
            (Path(ws) / target_fname).write_text(extract_code(out_text), encoding="utf-8")

        # Run verification
        vspec = VerificationSpec(name=f"verify_{t_id}", commands=(f"python -m pytest {task_def['test_filename']}",), working_directory=ws)
        v_res = await verification_engine.execute_verification(task_id=task_obj.id, spec=vspec, workspace_boundary=ws, run_id=run_id)

        final_sha = base_sha
        if v_res.passed:
            subprocess.run(["git", "add", "."], cwd=ws, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", f"feat({t_id}): complete task"], cwd=ws, check=True, capture_output=True)
            final_sha = get_current_commit(ws)
            task_obj.status = TaskStatus.COMPLETED
        else:
            task_obj.status = TaskStatus.FAILED

        if is_repair:
            task_obj.attempt_count = 2
        repo.update_task(task_obj)

        sched = usage_meter.pricing_registry.get_schedule("antigravity", "primary-sdk")
        cost = sched.calculate_cost(res.input_tokens, res.output_tokens)

        obs = {
            "pilot_id": pilot_id,
            "run_id": run_id,
            "task_id": t_id,
            "task_class": t_class,
            "provider": res.provider,
            "model": res.model,
            "repository_commit_before": base_sha,
            "repository_commit_after": final_sha,
            "start_time": start_time_iso,
            "end_time": end_time_iso,
            "provider_latency_ms": round(res.latency_ms, 2),
            "total_wall_clock_ms": round(latency_wall, 2),
            "input_tokens": res.input_tokens,
            "output_tokens": res.output_tokens,
            "token_origin": res.token_usage_origin.value,
            "cost": round(cost, 6),
            "cost_origin": "DERIVED_FROM_ESTIMATED_USAGE",
            "task_outcome": "COMPLETED" if v_res.passed else "FAILED",
            "verification_outcome": "PASS" if v_res.passed else "FAIL",
            "human_intervention": False,
            "repair_attempts": 1 if is_repair else 0,
            "repair_success": (1 if v_res.passed else 0) if is_repair else 0,
            "failure_class": FailureClass.CLASS_A_REPAIRABLE.value if is_repair else None,
            "rollback_event": False,
            "final_git_state": "clean",
        }
        print(f"Task {t_id} Result: Outcome={obs['task_outcome']} | Latency={obs['provider_latency_ms']}ms | Tokens={obs['input_tokens']} in / {obs['output_tokens']} out | Verification={obs['verification_outcome']}")
        return obs


async def execute_remaining_baseline():
    print("================================================================================")
    print("STARTING EXECUTION OF REMAINING 27 REAL-AGENT TASKS (Tasks 4 to 30)")
    print("================================================================================")

    # 1. Load validation tranche observations (Tasks 1-3)
    val_path = "scratch/validation_tranche_raw.json"
    with open(val_path, "r", encoding="utf-8") as f:
        all_observations = json.load(f)

    print(f"Loaded {len(all_observations)} initial observations from {val_path}")

    sdk_adapter = AntigravitySDKAdapter()
    health = await sdk_adapter.check_health()
    if not health.is_available:
        print(f"ABORTED: Antigravity SDK unavailable ({health.reason})")
        return

    pricing_registry = PricingRegistry()
    usage_meter = UsageMeter(pricing_registry=pricing_registry)
    verification_engine = VerificationEngine()

    pilot_id = "pilot-real-single-agent-01"
    run_id = "baseline-run-01"

    for i, tdef in enumerate(TASK_DEFINITIONS, start=4):
        obs = await run_task(
            task_def=tdef,
            sdk_adapter=sdk_adapter,
            usage_meter=usage_meter,
            verification_engine=verification_engine,
            pilot_id=pilot_id,
            run_id=run_id,
        )
        all_observations.append(obs)

        # Checkpoint every 5 tasks
        if len(all_observations) % 5 == 0:
            print(f"--- CHECKPOINT: {len(all_observations)} / 30 observations collected ---")
            with open("scratch/real_agent_raw_results.json", "w", encoding="utf-8") as f:
                json.dump(all_observations, f, indent=2)

    # Write final 30-task dataset
    raw_path = "scratch/real_agent_raw_results.json"
    with open(raw_path, "w", encoding="utf-8") as f:
        json.dump(all_observations, f, indent=2)

    print("\n================================================================================")
    print(f"ALL 30 REAL-AGENT BASELINE TASKS COMPLETED!")
    print(f"Dataset persisted to {raw_path} ({len(all_observations)} total observations)")
    print("================================================================================")


if __name__ == "__main__":
    asyncio.run(execute_remaining_baseline())
