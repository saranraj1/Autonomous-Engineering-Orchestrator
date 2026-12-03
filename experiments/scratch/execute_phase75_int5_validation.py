"""Phase 7.5 Experiment 3: Large-Sample Bounded Diagnostic Recovery (INT-5) Validation Harness (N=30).
Executes 30 fresh real-agent engineering tasks (15 CONTROL vs 15 TREATMENT) across Classes A-E
using live Google Antigravity inference.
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


def write_generated_files(ws: str, out_text: str, is_multi_file: bool, default_target: str):
    """Safely parses and writes single or multi-file outputs to the workspace."""
    if is_multi_file and "### FILE:" in out_text:
        parts = out_text.split("### FILE:")
        for p in parts[1:]:
            p = p.strip()
            if not p: continue
            lines = p.split("\n", 1)
            fname_header = lines[0].strip().replace("`", "").strip()
            fname = fname_header.split()[0] if fname_header else default_target
            fcode = extract_code(lines[1]) if len(lines) > 1 else ""
            (Path(ws) / fname).write_text(fcode, encoding="utf-8")
    else:
        target_fname = default_target or "module.py"
        (Path(ws) / target_fname).write_text(extract_code(out_text), encoding="utf-8")


def classify_failure(summary: str, stdout: str, stderr: str) -> tuple[FailureClass, bool]:
    """Deterministic failure classifier. Returns (FailureClass, is_repairable)."""
    combined = f"{summary} {stdout} {stderr}".lower()

    # Non-repairable security or environment errors
    if "permission denied" in combined or "sandbox" in combined or "unauthorized" in combined:
        return FailureClass.CLASS_C_SECURITY, False
    if "rate limit" in combined or "connection refused" in combined or "auth" in combined:
        return FailureClass.CLASS_D_INFRASTRUCTURE, False

    # Repairable deterministic test/code errors
    if "assertionerror" in combined or "failed" in combined or "syntaxerror" in combined or "typeerror" in combined or "nameerror" in combined or "attributeerror" in combined or "indexerror" in combined or "keyerror" in combined:
        return FailureClass.CLASS_A_REPAIRABLE, True

    return FailureClass.UNKNOWN, False


# 30 Fresh Real-Agent Tasks (15 Control, 15 Treatment balanced across Classes A-E)
VALIDATION_30_TASKS = [
    # ===== CLASS A: SIMPLE IMPLEMENTATION (6 Tasks) =====
    {
        "id": "val-task-01",
        "condition": "CONTROL",
        "class": "Class A — Simple Implementation",
        "title": "Implement clamp integer helper (Control)",
        "description": "Create num_utils.py with clamp(val: int, low: int, high: int) -> int.",
        "test_filename": "test_num_utils.py",
        "test_code": "from num_utils import clamp\ndef test_clamp():\n    assert clamp(5, 0, 10) == 5\n    assert clamp(-5, 0, 10) == 0\n    assert clamp(15, 0, 10) == 10\n",
        "prompt": "Write a Python module `num_utils.py` exporting `clamp(val: int, low: int, high: int) -> int`. Output only Python code.",
        "target_file": "num_utils.py",
    },
    {
        "id": "val-task-02",
        "condition": "TREATMENT",
        "class": "Class A — Simple Implementation",
        "title": "Implement clamp integer helper (Treatment)",
        "description": "Create num_utils.py with clamp(val: int, low: int, high: int) -> int.",
        "test_filename": "test_num_utils.py",
        "test_code": "from num_utils import clamp\ndef test_clamp():\n    assert clamp(5, 0, 10) == 5\n    assert clamp(-5, 0, 10) == 0\n    assert clamp(15, 0, 10) == 10\n",
        "prompt": "Write a Python module `num_utils.py` exporting `clamp(val: int, low: int, high: int) -> int`. Output only Python code.",
        "target_file": "num_utils.py",
    },
    {
        "id": "val-task-03",
        "condition": "CONTROL",
        "class": "Class A — Simple Implementation",
        "title": "Implement parse boolean string helper (Control)",
        "description": "Create bool_parser.py with parse_bool(val: str, default: bool = False) -> bool.",
        "test_filename": "test_bool_parser.py",
        "test_code": "from bool_parser import parse_bool\ndef test_parse():\n    assert parse_bool('true') is True\n    assert parse_bool('YES') is True\n    assert parse_bool('1') is True\n    assert parse_bool('0') is False\n    assert parse_bool('invalid', default=True) is True\n",
        "prompt": "Write a Python module `bool_parser.py` exporting `parse_bool(val: str, default: bool = False) -> bool`. Accept 'true', '1', 'yes', 't' as True; 'false', '0', 'no', 'f' as False; otherwise return default. Case insensitive. Output only Python code.",
        "target_file": "bool_parser.py",
    },
    {
        "id": "val-task-04",
        "condition": "TREATMENT",
        "class": "Class A — Simple Implementation",
        "title": "Implement parse boolean string helper (Treatment)",
        "description": "Create bool_parser.py with parse_bool(val: str, default: bool = False) -> bool.",
        "test_filename": "test_bool_parser.py",
        "test_code": "from bool_parser import parse_bool\ndef test_parse():\n    assert parse_bool('true') is True\n    assert parse_bool('YES') is True\n    assert parse_bool('1') is True\n    assert parse_bool('0') is False\n    assert parse_bool('invalid', default=True) is True\n",
        "prompt": "Write a Python module `bool_parser.py` exporting `parse_bool(val: str, default: bool = False) -> bool`. Accept 'true', '1', 'yes', 't' as True; 'false', '0', 'no', 'f' as False; otherwise return default. Case insensitive. Output only Python code.",
        "target_file": "bool_parser.py",
    },
    {
        "id": "val-task-05",
        "condition": "CONTROL",
        "class": "Class A — Simple Implementation",
        "title": "Implement chunk list generator (Control)",
        "description": "Create chunker.py with chunk_list(items: list, size: int) -> list[list].",
        "test_filename": "test_chunker.py",
        "test_code": "from chunker import chunk_list\ndef test_chunk():\n    assert chunk_list([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]\n    assert chunk_list([], 3) == []\n",
        "prompt": "Write a Python module `chunker.py` exporting `chunk_list(items: list, size: int) -> list[list]`. Splits items into sublists of length size. Output only Python code.",
        "target_file": "chunker.py",
    },
    {
        "id": "val-task-06",
        "condition": "TREATMENT",
        "class": "Class A — Simple Implementation",
        "title": "Implement chunk list generator (Treatment)",
        "description": "Create chunker.py with chunk_list(items: list, size: int) -> list[list].",
        "test_filename": "test_chunker.py",
        "test_code": "from chunker import chunk_list\ndef test_chunk():\n    assert chunk_list([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]\n    assert chunk_list([], 3) == []\n",
        "prompt": "Write a Python module `chunker.py` exporting `chunk_list(items: list, size: int) -> list[list]`. Splits items into sublists of length size. Output only Python code.",
        "target_file": "chunker.py",
    },

    # ===== CLASS B: BUG FIX (6 Tasks) =====
    {
        "id": "val-task-07",
        "condition": "CONTROL",
        "class": "Class B — Bug Fix",
        "title": "Fix division by zero in safe division helper (Control)",
        "description": "Fix bug in math_safe.py where safe_divide(a, b, default=0.0) raised ZeroDivisionError.",
        "initial_files": {"math_safe.py": "def safe_divide(a: float, b: float, default: float = 0.0) -> float:\n    return a / b\n"},
        "test_filename": "test_math_safe.py",
        "test_code": "from math_safe import safe_divide\ndef test_div():\n    assert safe_divide(10.0, 2.0) == 5.0\n    assert safe_divide(10.0, 0.0, default=99.0) == 99.0\n",
        "prompt": "Fix `math_safe.py` so `safe_divide(a: float, b: float, default: float = 0.0) -> float` returns `default` when b == 0.0 without throwing ZeroDivisionError. Output full Python code for math_safe.py.",
        "target_file": "math_safe.py",
    },
    {
        "id": "val-task-08",
        "condition": "TREATMENT",
        "class": "Class B — Bug Fix",
        "title": "Fix division by zero in safe division helper (Treatment)",
        "description": "Fix bug in math_safe.py where safe_divide(a, b, default=0.0) raised ZeroDivisionError.",
        "initial_files": {"math_safe.py": "def safe_divide(a: float, b: float, default: float = 0.0) -> float:\n    return a / b\n"},
        "test_filename": "test_math_safe.py",
        "test_code": "from math_safe import safe_divide\ndef test_div():\n    assert safe_divide(10.0, 2.0) == 5.0\n    assert safe_divide(10.0, 0.0, default=99.0) == 99.0\n",
        "prompt": "Fix `math_safe.py` so `safe_divide(a: float, b: float, default: float = 0.0) -> float` returns `default` when b == 0.0 without throwing ZeroDivisionError. Output full Python code for math_safe.py.",
        "target_file": "math_safe.py",
    },
    {
        "id": "val-task-09",
        "condition": "CONTROL",
        "class": "Class B — Bug Fix",
        "title": "Fix mutable default argument in accumulator (Control)",
        "description": "Fix bug in collector.py where append_item used mutable default list [].",
        "initial_files": {"collector.py": "def append_item(item: str, target_list: list = []) -> list:\n    target_list.append(item)\n    return target_list\n"},
        "test_filename": "test_collector.py",
        "test_code": "from collector import append_item\ndef test_mutable_default():\n    l1 = append_item('first')\n    l2 = append_item('second')\n    assert l1 == ['first']\n    assert l2 == ['second']\n",
        "prompt": "Fix `collector.py` so `append_item(item: str, target_list: list | None = None) -> list` creates a fresh list if target_list is None. Output full Python code.",
        "target_file": "collector.py",
    },
    {
        "id": "val-task-10",
        "condition": "TREATMENT",
        "class": "Class B — Bug Fix",
        "title": "Fix mutable default argument in accumulator (Treatment)",
        "description": "Fix bug in collector.py where append_item used mutable default list [].",
        "initial_files": {"collector.py": "def append_item(item: str, target_list: list = []) -> list:\n    target_list.append(item)\n    return target_list\n"},
        "test_filename": "test_collector.py",
        "test_code": "from collector import append_item\ndef test_mutable_default():\n    l1 = append_item('first')\n    l2 = append_item('second')\n    assert l1 == ['first']\n    assert l2 == ['second']\n",
        "prompt": "Fix `collector.py` so `append_item(item: str, target_list: list | None = None) -> list` creates a fresh list if target_list is None. Output full Python code.",
        "target_file": "collector.py",
    },
    {
        "id": "val-task-11",
        "condition": "CONTROL",
        "class": "Class B — Bug Fix",
        "title": "Fix off-by-one error in binary search index finder (Control)",
        "description": "Fix off-by-one bug in bin_search.py.",
        "initial_files": {"bin_search.py": "def binary_search(arr: list[int], target: int) -> int:\n    left, right = 0, len(arr)\n    while left <= right:\n        mid = (left + right) // 2\n        if arr[mid] == target: return mid\n        elif arr[mid] < target: left = mid + 1\n        else: right = mid - 1\n    return -1\n"},
        "test_filename": "test_bin_search.py",
        "test_code": "from bin_search import binary_search\ndef test_search():\n    assert binary_search([10, 20, 30, 40], 40) == 3\n    assert binary_search([10, 20, 30, 40], 50) == -1\n    assert binary_search([], 10) == -1\n",
        "prompt": "Fix `bin_search.py` so `binary_search(arr: list[int], target: int) -> int` correctly handles empty lists and boundary elements without IndexError. Output full Python code.",
        "target_file": "bin_search.py",
    },
    {
        "id": "val-task-12",
        "condition": "TREATMENT",
        "class": "Class B — Bug Fix",
        "title": "Fix off-by-one error in binary search index finder (Treatment)",
        "description": "Fix off-by-one bug in bin_search.py.",
        "initial_files": {"bin_search.py": "def binary_search(arr: list[int], target: int) -> int:\n    left, right = 0, len(arr)\n    while left <= right:\n        mid = (left + right) // 2\n        if arr[mid] == target: return mid\n        elif arr[mid] < target: left = mid + 1\n        else: right = mid - 1\n    return -1\n"},
        "test_filename": "test_bin_search.py",
        "test_code": "from bin_search import binary_search\ndef test_search():\n    assert binary_search([10, 20, 30, 40], 40) == 3\n    assert binary_search([10, 20, 30, 40], 50) == -1\n    assert binary_search([], 10) == -1\n",
        "prompt": "Fix `bin_search.py` so `binary_search(arr: list[int], target: int) -> int` correctly handles empty lists and boundary elements without IndexError. Output full Python code.",
        "target_file": "bin_search.py",
    },

    # ===== CLASS C: MULTI-FILE FEATURE (6 Tasks) =====
    {
        "id": "val-task-13",
        "condition": "CONTROL",
        "class": "Class C — Multi-File Feature",
        "title": "Implement User entity and repository in-memory store (Control)",
        "description": "Create user_entity.py and user_repo.py.",
        "test_filename": "test_user_repo.py",
        "test_code": "from user_entity import User\nfrom user_repo import InMemoryUserRepository\ndef test_repo():\n    repo = InMemoryUserRepository()\n    u = User(id='u1', email='alice@example.com')\n    repo.save(u)\n    assert repo.find_by_id('u1') is u\n    assert repo.find_by_id('u2') is None\n",
        "prompt": "Create `user_entity.py` (`User` dataclass with id: str, email: str) and `user_repo.py` (`InMemoryUserRepository` with `save(user: User)` and `find_by_id(user_id: str) -> User | None`). Output both files separated by '### FILE: user_repo.py'.",
        "multi_file": True,
    },
    {
        "id": "val-task-14",
        "condition": "TREATMENT",
        "class": "Class C — Multi-File Feature",
        "title": "Implement User entity and repository in-memory store (Treatment)",
        "description": "Create user_entity.py and user_repo.py.",
        "test_filename": "test_user_repo.py",
        "test_code": "from user_entity import User\nfrom user_repo import InMemoryUserRepository\ndef test_repo():\n    repo = InMemoryUserRepository()\n    u = User(id='u1', email='alice@example.com')\n    repo.save(u)\n    assert repo.find_by_id('u1') is u\n    assert repo.find_by_id('u2') is None\n",
        "prompt": "Create `user_entity.py` (`User` dataclass with id: str, email: str) and `user_repo.py` (`InMemoryUserRepository` with `save(user: User)` and `find_by_id(user_id: str) -> User | None`). Output both files separated by '### FILE: user_repo.py'.",
        "multi_file": True,
    },
    {
        "id": "val-task-15",
        "condition": "CONTROL",
        "class": "Class C — Multi-File Feature",
        "title": "Implement Event Bus and Subscriber Registry (Control)",
        "description": "Create event_models.py and event_bus.py.",
        "test_filename": "test_event_bus.py",
        "test_code": "from event_models import Event\nfrom event_bus import EventBus\ndef test_bus():\n    bus = EventBus()\n    received = []\n    bus.subscribe('user_login', lambda ev: received.append(ev.payload))\n    bus.publish(Event(name='user_login', payload={'user': 'bob'}))\n    assert received == [{'user': 'bob'}]\n",
        "prompt": "Create `event_models.py` (`Event` dataclass with name: str, payload: dict) and `event_bus.py` (`EventBus` with `subscribe(name, callback)` and `publish(event: Event)`). Output both files separated by '### FILE: event_bus.py'.",
        "multi_file": True,
    },
    {
        "id": "val-task-16",
        "condition": "TREATMENT",
        "class": "Class C — Multi-File Feature",
        "title": "Implement Event Bus and Subscriber Registry (Treatment)",
        "description": "Create event_models.py and event_bus.py.",
        "test_filename": "test_event_bus.py",
        "test_code": "from event_models import Event\nfrom event_bus import EventBus\ndef test_bus():\n    bus = EventBus()\n    received = []\n    bus.subscribe('user_login', lambda ev: received.append(ev.payload))\n    bus.publish(Event(name='user_login', payload={'user': 'bob'}))\n    assert received == [{'user': 'bob'}]\n",
        "prompt": "Create `event_models.py` (`Event` dataclass with name: str, payload: dict) and `event_bus.py` (`EventBus` with `subscribe(name, callback)` and `publish(event: Event)`). Output both files separated by '### FILE: event_bus.py'.",
        "multi_file": True,
    },
    {
        "id": "val-task-17",
        "condition": "CONTROL",
        "class": "Class C — Multi-File Feature",
        "title": "Implement Config Node and Cascading Evaluator (Control)",
        "description": "Create config_node.py and config_evaluator.py.",
        "test_filename": "test_config_evaluator.py",
        "test_code": "from config_node import ConfigNode\nfrom config_evaluator import evaluate_cascade\ndef test_cascade():\n    parent = ConfigNode(key='timeout', value=30)\n    child = ConfigNode(key='timeout', value=None, parent=parent)\n    assert evaluate_cascade(child) == 30\n",
        "prompt": "Create `config_node.py` (`ConfigNode` dataclass with key: str, value: Any, parent: Any = None) and `config_evaluator.py` (`evaluate_cascade(node: ConfigNode) -> Any` returning node.value or resolving up parent chain if value is None). Output both files separated by '### FILE: config_evaluator.py'.",
        "multi_file": True,
    },
    {
        "id": "val-task-18",
        "condition": "TREATMENT",
        "class": "Class C — Multi-File Feature",
        "title": "Implement Config Node and Cascading Evaluator (Treatment)",
        "description": "Create config_node.py and config_evaluator.py.",
        "test_filename": "test_config_evaluator.py",
        "test_code": "from config_node import ConfigNode\nfrom config_evaluator import evaluate_cascade\ndef test_cascade():\n    parent = ConfigNode(key='timeout', value=30)\n    child = ConfigNode(key='timeout', value=None, parent=parent)\n    assert evaluate_cascade(child) == 30\n",
        "prompt": "Create `config_node.py` (`ConfigNode` dataclass with key: str, value: Any, parent: Any = None) and `config_evaluator.py` (`evaluate_cascade(node: ConfigNode) -> Any` returning node.value or resolving up parent chain if value is None). Output both files separated by '### FILE: config_evaluator.py'.",
        "multi_file": True,
    },

    # ===== CLASS D: INTEGRATION / PROTOCOLS (6 Tasks) =====
    {
        "id": "val-task-19",
        "condition": "CONTROL",
        "class": "Class D — Integration",
        "title": "Implement NDJSON streaming serializer (Control)",
        "description": "Create ndjson_codec.py with serialize_ndjson and deserialize_ndjson.",
        "test_filename": "test_ndjson_codec.py",
        "test_code": "from ndjson_codec import serialize_ndjson, deserialize_ndjson\ndef test_ndjson():\n    records = [{'a': 1}, {'b': 2}]\n    s = serialize_ndjson(records)\n    assert s == '{\"a\": 1}\\n{\"b\": 2}\\n'\n    assert deserialize_ndjson(s) == records\n",
        "prompt": "Write a Python module `ndjson_codec.py` exporting `serialize_ndjson(records: list[dict]) -> str` and `deserialize_ndjson(text: str) -> list[dict]`. Output only Python code.",
        "target_file": "ndjson_codec.py",
    },
    {
        "id": "val-task-20",
        "condition": "TREATMENT",
        "class": "Class D — Integration",
        "title": "Implement NDJSON streaming serializer (Treatment)",
        "description": "Create ndjson_codec.py with serialize_ndjson and deserialize_ndjson.",
        "test_filename": "test_ndjson_codec.py",
        "test_code": "from ndjson_codec import serialize_ndjson, deserialize_ndjson\ndef test_ndjson():\n    records = [{'a': 1}, {'b': 2}]\n    s = serialize_ndjson(records)\n    assert s == '{\"a\": 1}\\n{\"b\": 2}\\n'\n    assert deserialize_ndjson(s) == records\n",
        "prompt": "Write a Python module `ndjson_codec.py` exporting `serialize_ndjson(records: list[dict]) -> str` and `deserialize_ndjson(text: str) -> list[dict]`. Output only Python code.",
        "target_file": "ndjson_codec.py",
    },
    {
        "id": "val-task-21",
        "condition": "CONTROL",
        "class": "Class D — Integration",
        "title": "Implement Prometheus metric counter line formatter (Control)",
        "description": "Create prom_formatter.py with format_counter(name, value, labels).",
        "test_filename": "test_prom_formatter.py",
        "test_code": "from prom_formatter import format_counter\ndef test_counter():\n    line = format_counter('http_requests_total', 42, {'method': 'GET', 'code': '200'})\n    assert line == 'http_requests_total{code=\"200\",method=\"GET\"} 42'\n",
        "prompt": "Write a Python module `prom_formatter.py` exporting `format_counter(name: str, value: int, labels: dict[str, str]) -> str`. Labels must be sorted alphabetically by key and formatted as key=\"val\". Output only Python code.",
        "target_file": "prom_formatter.py",
    },
    {
        "id": "val-task-22",
        "condition": "TREATMENT",
        "class": "Class D — Integration",
        "title": "Implement Prometheus metric counter line formatter (Treatment)",
        "description": "Create prom_formatter.py with format_counter(name, value, labels).",
        "test_filename": "test_prom_formatter.py",
        "test_code": "from prom_formatter import format_counter\ndef test_counter():\n    line = format_counter('http_requests_total', 42, {'method': 'GET', 'code': '200'})\n    assert line == 'http_requests_total{code=\"200\",method=\"GET\"} 42'\n",
        "prompt": "Write a Python module `prom_formatter.py` exporting `format_counter(name: str, value: int, labels: dict[str, str]) -> str`. Labels must be sorted alphabetically by key and formatted as key=\"val\". Output only Python code.",
        "target_file": "prom_formatter.py",
    },
    {
        "id": "val-task-23",
        "condition": "CONTROL",
        "class": "Class D — Integration",
        "title": "Implement Hex HMAC-SHA512 token generator (Control)",
        "description": "Create hmac512.py with generate_hmac512 and verify_hmac512.",
        "test_filename": "test_hmac512.py",
        "test_code": "from hmac512 import generate_hmac512, verify_hmac512\ndef test_hmac():\n    sig = generate_hmac512('message', 'key')\n    assert isinstance(sig, str)\n    assert len(sig) == 128\n    assert verify_hmac512('message', sig, 'key') is True\n",
        "prompt": "Write a Python module `hmac512.py` exporting `generate_hmac512(msg: str, key: str) -> str` (returning a 128-char hex string) and `verify_hmac512(msg: str, sig: str, key: str) -> bool`. Output only Python code.",
        "target_file": "hmac512.py",
    },
    {
        "id": "val-task-24",
        "condition": "TREATMENT",
        "class": "Class D — Integration",
        "title": "Implement Hex HMAC-SHA512 token generator (Treatment)",
        "description": "Create hmac512.py with generate_hmac512 and verify_hmac512.",
        "test_filename": "test_hmac512.py",
        "test_code": "from hmac512 import generate_hmac512, verify_hmac512\ndef test_hmac():\n    sig = generate_hmac512('message', 'key')\n    assert isinstance(sig, str)\n    assert len(sig) == 128\n    assert verify_hmac512('message', sig, 'key') is True\n",
        "prompt": "Write a Python module `hmac512.py` exporting `generate_hmac512(msg: str, key: str) -> str` (returning a 128-char hex string) and `verify_hmac512(msg: str, sig: str, key: str) -> bool`. Output only Python code.",
        "target_file": "hmac512.py",
    },

    # ===== CLASS E: DIAGNOSTIC SELF-REPAIR (6 Tasks) =====
    {
        "id": "val-task-25",
        "condition": "CONTROL",
        "class": "Class E — Diagnostic Self-Repair",
        "title": "Diagnose and fix IP validator (Control)",
        "description": "Fix ip_validator.py to validate IPv4 addresses with 4 octets between 0 and 255.",
        "initial_files": {"ip_validator.py": "def is_valid_ipv4(ip: str) -> bool:\n    parts = ip.split('.')\n    return len(parts) == 4 # Incomplete logic\n"},
        "test_filename": "test_ip_validator.py",
        "test_code": "from ip_validator import is_valid_ipv4\ndef test_ipv4():\n    assert is_valid_ipv4('192.168.1.1') is True\n    assert is_valid_ipv4('256.0.0.1') is False\n    assert is_valid_ipv4('1.2.3') is False\n    assert is_valid_ipv4('abc.def.ghi.jkl') is False\n",
        "prompt": "Fix `ip_validator.py` so `is_valid_ipv4(ip: str) -> bool` verifies each of the 4 octets is a valid integer between 0 and 255. Output full Python code.",
        "target_file": "ip_validator.py",
    },
    {
        "id": "val-task-26",
        "condition": "TREATMENT",
        "class": "Class E — Diagnostic Self-Repair",
        "title": "Diagnose and fix IP validator (Treatment)",
        "description": "Fix ip_validator.py to validate IPv4 addresses with 4 octets between 0 and 255.",
        "initial_files": {"ip_validator.py": "def is_valid_ipv4(ip: str) -> bool:\n    parts = ip.split('.')\n    return len(parts) == 4 # Incomplete logic\n"},
        "test_filename": "test_ip_validator.py",
        "test_code": "from ip_validator import is_valid_ipv4\ndef test_ipv4():\n    assert is_valid_ipv4('192.168.1.1') is True\n    assert is_valid_ipv4('256.0.0.1') is False\n    assert is_valid_ipv4('1.2.3') is False\n    assert is_valid_ipv4('abc.def.ghi.jkl') is False\n",
        "prompt": "Fix `ip_validator.py` so `is_valid_ipv4(ip: str) -> bool` verifies each of the 4 octets is a valid integer between 0 and 255. Output full Python code.",
        "target_file": "ip_validator.py",
    },
    {
        "id": "val-task-27",
        "condition": "CONTROL",
        "class": "Class E — Diagnostic Self-Repair",
        "title": "Diagnose and fix deep dictionary merger (Control)",
        "description": "Fix deep_merge.py to recursively merge nested dictionaries.",
        "initial_files": {"deep_merge.py": "def deep_merge(dict_a: dict, dict_b: dict) -> dict:\n    res = dict(dict_a)\n    res.update(dict_b) # Bug: shallow overwrite instead of recursive merge\n    return res\n"},
        "test_filename": "test_deep_merge.py",
        "test_code": "from deep_merge import deep_merge\ndef test_merge():\n    a = {'x': {'y': 1, 'z': 2}}\n    b = {'x': {'y': 10, 'w': 3}}\n    res = deep_merge(a, b)\n    assert res == {'x': {'y': 10, 'z': 2, 'w': 3}}\n",
        "prompt": "Fix `deep_merge.py` so `deep_merge(dict_a: dict, dict_b: dict) -> dict` recursively merges nested dictionaries rather than shallow overwriting. Output full Python code.",
        "target_file": "deep_merge.py",
    },
    {
        "id": "val-task-28",
        "condition": "TREATMENT",
        "class": "Class E — Diagnostic Self-Repair",
        "title": "Diagnose and fix deep dictionary merger (Treatment)",
        "description": "Fix deep_merge.py to recursively merge nested dictionaries.",
        "initial_files": {"deep_merge.py": "def deep_merge(dict_a: dict, dict_b: dict) -> dict:\n    res = dict(dict_a)\n    res.update(dict_b) # Bug: shallow overwrite instead of recursive merge\n    return res\n"},
        "test_filename": "test_deep_merge.py",
        "test_code": "from deep_merge import deep_merge\ndef test_merge():\n    a = {'x': {'y': 1, 'z': 2}}\n    b = {'x': {'y': 10, 'w': 3}}\n    res = deep_merge(a, b)\n    assert res == {'x': {'y': 10, 'z': 2, 'w': 3}}\n",
        "prompt": "Fix `deep_merge.py` so `deep_merge(dict_a: dict, dict_b: dict) -> dict` recursively merges nested dictionaries rather than shallow overwriting. Output full Python code.",
        "target_file": "deep_merge.py",
    },
    {
        "id": "val-task-29",
        "condition": "CONTROL",
        "class": "Class E — Diagnostic Self-Repair",
        "title": "Diagnose and fix regex phone sanitizer (Control)",
        "description": "Fix phone_cleaner.py to extract exactly 10-digit standard US phone numbers.",
        "initial_files": {"phone_cleaner.py": "def sanitize_phone(raw: str) -> str | None:\n    digits = ''.join(c for c in raw if c.isdigit())\n    return digits # Incomplete: does not validate length or 1-prefix\n"},
        "test_filename": "test_phone_cleaner.py",
        "test_code": "from phone_cleaner import sanitize_phone\ndef test_phone():\n    assert sanitize_phone('+1 (555) 234-5678') == '5552345678'\n    assert sanitize_phone('555.234.5678') == '5552345678'\n    assert sanitize_phone('123') is None\n",
        "prompt": "Fix `phone_cleaner.py` so `sanitize_phone(raw: str) -> str | None` extracts 10 digits (or 11 if leading 1) and returns exactly 10 digits as string, or None if invalid length. Output full Python code.",
        "target_file": "phone_cleaner.py",
    },
    {
        "id": "val-task-30",
        "condition": "TREATMENT",
        "class": "Class E — Diagnostic Self-Repair",
        "title": "Diagnose and fix regex phone sanitizer (Treatment)",
        "description": "Fix phone_cleaner.py to extract exactly 10-digit standard US phone numbers.",
        "initial_files": {"phone_cleaner.py": "def sanitize_phone(raw: str) -> str | None:\n    digits = ''.join(c for c in raw if c.isdigit())\n    return digits # Incomplete: does not validate length or 1-prefix\n"},
        "test_filename": "test_phone_cleaner.py",
        "test_code": "from phone_cleaner import sanitize_phone\ndef test_phone():\n    assert sanitize_phone('+1 (555) 234-5678') == '5552345678'\n    assert sanitize_phone('555.234.5678') == '5552345678'\n    assert sanitize_phone('123') is None\n",
        "prompt": "Fix `phone_cleaner.py` so `sanitize_phone(raw: str) -> str | None` extracts 10 digits (or 11 if leading 1) and returns exactly 10 digits as string, or None if invalid length. Output full Python code.",
        "target_file": "phone_cleaner.py",
    },
]


async def run_validation_task(task_def: dict, sdk_adapter: AntigravitySDKAdapter, usage_meter: UsageMeter, verification_engine: VerificationEngine, exp_id: str) -> dict:
    t_id = task_def["id"]
    t_cond = task_def["condition"]
    t_class = task_def["class"]
    t_title = task_def["title"]
    is_multi = bool(task_def.get("multi_file"))
    target_f = task_def.get("target_file") or "module.py"

    print(f"\n[{t_id}] ({t_cond}) {t_class} - {t_title}")

    with tempfile.TemporaryDirectory(prefix=f"aeo_val30_{t_id}_") as ws:
        test_path = Path(ws) / task_def["test_filename"]
        test_path.write_text(task_def["test_code"], encoding="utf-8")

        # Write any initial files if specified
        if "initial_files" in task_def:
            for fname, content in task_def["initial_files"].items():
                (Path(ws) / fname).write_text(content, encoding="utf-8")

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
            metadata={"category": TaskCategory.CODE_GENERATION.value, "condition": t_cond},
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

        decision = model_router.route_task(task=task_obj, project_id=proj.id, graph_version=1, run_id=exp_id)

        # 1. First Pass Invocation
        req1 = ModelExecutionRequest(
            project_id=proj.id,
            graph_version=1,
            run_id=exp_id,
            task_id=task_obj.id,
            selected_provider=decision.selected_provider,
            selected_model=decision.selected_model,
            category=decision.category,
            risk_level=decision.risk_level,
            prompt_text=task_def["prompt"],
            workspace_path=ws,
            routing_decision_id=decision.id,
            routing_policy_version=decision.policy_version,
        )

        start_time_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        t0 = time.perf_counter()
        res1 = await model_executor.execute_request(req1)
        latency1 = (time.perf_counter() - t0) * 1000.0

        write_generated_files(ws, res1.text_output, is_multi, target_f)

        # Initial Verification
        vspec1 = VerificationSpec(name=f"verify_{t_id}_p1", commands=(f"python -m pytest {task_def['test_filename']}",), working_directory=ws)
        v_res1 = await verification_engine.execute_verification(task_id=task_obj.id, spec=vspec1, workspace_boundary=ws, run_id=exp_id)

        first_pass_success = v_res1.passed
        final_success = first_pass_success
        repair_attempts = 0
        repair_success = 0
        repaired_this_task = False
        remediation_status = RemediationStatus.REPAIRED if first_pass_success else RemediationStatus.UNRESOLVED

        initial_input_tokens = res1.input_tokens
        initial_output_tokens = res1.output_tokens
        initial_latency_ms = res1.latency_ms

        repair_input_tokens = 0
        repair_output_tokens = 0
        repair_latency_ms = 0.0

        sched = usage_meter.pricing_registry.get_schedule("antigravity", "primary-sdk")
        initial_cost = sched.calculate_cost(initial_input_tokens, initial_output_tokens)
        repair_cost = 0.0

        # 2. Bounded Diagnostic Recovery Loop (Only for TREATMENT condition if first pass fails)
        failure_class = None
        if not first_pass_success:
            cmd_out = v_res1.command_results[0].stdout if v_res1.command_results else ""
            cmd_err = v_res1.command_results[0].stderr if v_res1.command_results else ""
            f_class, is_repairable = classify_failure(v_res1.summary, cmd_out, cmd_err)
            failure_class = f_class.value

            if t_cond == "TREATMENT" and is_repairable:
                print(f"  --> [INT-5 RECOVERY TRIGGERED] Failure classified as {f_class.value}. Dispatching targeted repair...")
                repair_attempts = 1

                # Construct Actionable Diagnostic Repair Prompt
                diagnostic_err = v_res1.summary
                if cmd_err: diagnostic_err += f"\nSTDERR: {cmd_err}"
                if cmd_out: diagnostic_err += f"\nSTDOUT: {cmd_out}"

                repair_prompt = (
                    "### VERIFICATION FAILURE DIAGNOSTIC REPORT\n"
                    f"Command: python -m pytest {task_def['test_filename']}\n"
                    f"Error Summary / Traceback:\n{diagnostic_err}\n\n"
                    "### ORIGINAL TASK SPECIFICATION\n"
                    f"{task_def['prompt']}\n\n"
                    "### REPAIR INSTRUCTIONS\n"
                    "Identify the exact root cause from the traceback above and make the minimal necessary repair. "
                    "Output only the full repaired Python code."
                )

                req2 = ModelExecutionRequest(
                    project_id=proj.id,
                    graph_version=1,
                    run_id=exp_id,
                    task_id=task_obj.id,
                    selected_provider=decision.selected_provider,
                    selected_model=decision.selected_model,
                    category=decision.category,
                    risk_level=decision.risk_level,
                    prompt_text=repair_prompt,
                    workspace_path=ws,
                    routing_decision_id=decision.id,
                    routing_policy_version=decision.policy_version,
                )

                t1 = time.perf_counter()
                res2 = await model_executor.execute_request(req2)
                latency2 = (time.perf_counter() - t1) * 1000.0

                repair_input_tokens = res2.input_tokens
                repair_output_tokens = res2.output_tokens
                repair_latency_ms = res2.latency_ms
                repair_cost = sched.calculate_cost(repair_input_tokens, repair_output_tokens)

                write_generated_files(ws, res2.text_output, is_multi, target_f)

                # Re-verify
                vspec2 = VerificationSpec(name=f"verify_{t_id}_p2", commands=(f"python -m pytest {task_def['test_filename']}",), working_directory=ws)
                v_res2 = await verification_engine.execute_verification(task_id=task_obj.id, spec=vspec2, workspace_boundary=ws, run_id=exp_id)

                if v_res2.passed:
                    final_success = True
                    repair_success = 1
                    repaired_this_task = True
                    remediation_status = RemediationStatus.REPAIRED
                    print(f"  --> [INT-5 REPAIR SUCCESSFUL] Verification cleared on attempt 2!")
                else:
                    remediation_status = RemediationStatus.UNRESOLVED
                    print(f"  --> [INT-5 REPAIR FAILED] Verification still failing.")

        final_sha = base_sha
        if final_success:
            subprocess.run(["git", "add", "."], cwd=ws, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", f"feat({t_id}): complete task"], cwd=ws, check=True, capture_output=True)
            final_sha = get_current_commit(ws)
            task_obj.status = TaskStatus.COMPLETED
        else:
            task_obj.status = TaskStatus.FAILED

        task_obj.attempt_count = 1 + repair_attempts
        repo.update_task(task_obj)

        total_input_tokens = initial_input_tokens + repair_input_tokens
        total_output_tokens = initial_output_tokens + repair_output_tokens
        total_latency_ms = initial_latency_ms + repair_latency_ms
        total_cost = initial_cost + repair_cost

        end_time_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        obs = {
            "experiment_id": exp_id,
            "task_id": t_id,
            "task_class": t_class,
            "condition": t_cond,
            "provider": res1.provider,
            "model": res1.model,
            "first_pass_success": first_pass_success,
            "final_success": final_success,
            "task_outcome": "COMPLETED" if final_success else "FAILED",
            "verification_result": "PASS" if final_success else "FAIL",
            "repair_attempts": repair_attempts,
            "repair_success": repair_success,
            "repaired_this_task": repaired_this_task,
            "failure_class": failure_class,
            "remediation_status": remediation_status.value,
            "human_engineering_intervention": False,
            "initial_input_tokens": initial_input_tokens,
            "initial_output_tokens": initial_output_tokens,
            "repair_input_tokens": repair_input_tokens,
            "repair_output_tokens": repair_output_tokens,
            "total_input_tokens": total_input_tokens,
            "total_output_tokens": total_output_tokens,
            "total_tokens": total_input_tokens + total_output_tokens,
            "token_provenance": "ESTIMATED",
            "initial_cost": round(initial_cost, 6),
            "repair_cost": round(repair_cost, 6),
            "total_cost": round(total_cost, 6),
            "cost_provenance": "DERIVED_FROM_ESTIMATED_USAGE",
            "initial_latency_ms": round(initial_latency_ms, 2),
            "repair_latency_ms": round(repair_latency_ms, 2),
            "total_latency_ms": round(total_latency_ms, 2),
            "latency_provenance": "DIRECTLY_MEASURED_PERF_COUNTER",
            "repository_commit_before": base_sha,
            "repository_commit_after": final_sha,
            "start_time": start_time_iso,
            "end_time": end_time_iso,
        }
        print(f"Task {t_id} ({t_cond}) Final Result: FirstPass={obs['first_pass_success']} | FinalSuccess={obs['final_success']} | Repaired={obs['repaired_this_task']} | Latency={obs['total_latency_ms']}ms | Cost=${obs['total_cost']}")
        return obs


async def execute_validation_30():
    print("================================================================================")
    print("PHASE 7.5 EXPERIMENT 3: INT-5 LARGE VALIDATION (N=30)")
    print("================================================================================")

    sdk_adapter = AntigravitySDKAdapter()
    health = await sdk_adapter.check_health()
    if not health.is_available:
        print(f"ABORTED: Antigravity SDK unavailable ({health.reason})")
        return

    pricing_registry = PricingRegistry()
    usage_meter = UsageMeter(pricing_registry=pricing_registry)
    verification_engine = VerificationEngine()

    exp_id = "phase75-int5-val30-01"
    observations = []

    for tdef in VALIDATION_30_TASKS:
        obs = await run_validation_task(
            task_def=tdef,
            sdk_adapter=sdk_adapter,
            usage_meter=usage_meter,
            verification_engine=verification_engine,
            exp_id=exp_id,
        )
        observations.append(obs)

        # Checkpoint raw results
        with open("scratch/phase75_int5_validation_raw.json", "w", encoding="utf-8") as f:
            json.dump(observations, f, indent=2)

    print("\n================================================================================")
    print(f"EXPERIMENT 3 COMPLETED: 30 observations persisted to scratch/phase75_int5_validation_raw.json")
    print("================================================================================")


if __name__ == "__main__":
    asyncio.run(execute_validation_30())
