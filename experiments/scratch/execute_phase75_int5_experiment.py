"""Phase 7.5 Experiment 2: Bounded Closed-Loop Diagnostic Recovery (INT-5) Harness.
Executes 15 fresh diagnostic tasks comparing CONTROL (Single-shot) vs
INT5_TREATMENT (Bounded 1-retry diagnostic recovery loop) using genuine Antigravity inference.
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
        # parts[0] is preamble text before the first ### FILE: marker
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
    if "assertionerror" in combined or "failed" in combined or "syntaxerror" in combined or "typeerror" in combined or "nameerror" in combined or "attributeerror" in combined:
        return FailureClass.CLASS_A_REPAIRABLE, True

    return FailureClass.UNKNOWN, False


INT5_TASK_DEFINITIONS = [
    # --- TASK 1: Class D (Control) - Base64 Safe Decoupler ---
    {
        "id": "int5-task-01",
        "condition": "CONTROL",
        "class": "Class D — Integration",
        "title": "Implement Base64 safe line wrapper",
        "description": "Create b64_wrapper.py with wrap_b64_lines(data: bytes, width: int = 76) -> str.",
        "test_filename": "test_b64_wrapper.py",
        "test_code": """from b64_wrapper import wrap_b64_lines
def test_wrap():
    raw = b"A" * 100
    res = wrap_b64_lines(raw, width=20)
    lines = res.splitlines()
    assert all(len(line) <= 20 for line in lines)
    assert "".join(lines) == "QUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFB"
""",
        "prompt": "Write a Python module `b64_wrapper.py` exporting `wrap_b64_lines(data: bytes, width: int = 76) -> str`. Encode data to standard base64 and wrap into lines of length width. Output only the Python code.",
        "target_file": "b64_wrapper.py",
    },

    # --- TASK 2: Class D (Treatment) - Base64 Safe Decoupler ---
    {
        "id": "int5-task-02",
        "condition": "TREATMENT",
        "class": "Class D — Integration",
        "title": "Implement Base64 safe line wrapper (Recovery Enabled)",
        "description": "Create b64_wrapper.py with wrap_b64_lines(data: bytes, width: int = 76) -> str.",
        "test_filename": "test_b64_wrapper.py",
        "test_code": """from b64_wrapper import wrap_b64_lines
def test_wrap():
    raw = b"A" * 100
    res = wrap_b64_lines(raw, width=20)
    lines = res.splitlines()
    assert all(len(line) <= 20 for line in lines)
    assert "".join(lines) == "QUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFB"
""",
        "prompt": "Write a Python module `b64_wrapper.py` exporting `wrap_b64_lines(data: bytes, width: int = 76) -> str`. Encode data to standard base64 and wrap into lines of length width. Output only the Python code.",
        "target_file": "b64_wrapper.py",
    },

    # --- TASK 3: Class C (Control) - Pipeline accumulator ---
    {
        "id": "int5-task-03",
        "condition": "CONTROL",
        "class": "Class C — Multi-File Feature",
        "title": "Implement multi-pass transform pipeline (Control)",
        "description": "Create state_model.py and pipeline_exec.py.",
        "test_filename": "test_pipeline_exec.py",
        "test_code": """from state_model import StateData
from pipeline_exec import PipelineExecutor

def transform_inc(state: StateData):
    state.count += 5

def test_pipeline_mutation():
    state = StateData(count=10)
    exec_engine = PipelineExecutor(stages=[transform_inc])
    res = exec_engine.execute(state)
    assert res is state
    assert state.count == 15
""",
        "prompt": "Create `state_model.py` (`StateData` dataclass with count: int) and `pipeline_exec.py` (`PipelineExecutor` with stages and `execute(state: StateData) -> StateData`). Output both files separated by '### FILE: pipeline_exec.py'.",
        "multi_file": True,
    },

    # --- TASK 4: Class C (Treatment) - Pipeline accumulator ---
    {
        "id": "int5-task-04",
        "condition": "TREATMENT",
        "class": "Class C — Multi-File Feature",
        "title": "Implement multi-pass transform pipeline (Recovery Enabled)",
        "description": "Create state_model.py and pipeline_exec.py.",
        "test_filename": "test_pipeline_exec.py",
        "test_code": """from state_model import StateData
from pipeline_exec import PipelineExecutor

def transform_inc(state: StateData):
    state.count += 5

def test_pipeline_mutation():
    state = StateData(count=10)
    exec_engine = PipelineExecutor(stages=[transform_inc])
    res = exec_engine.execute(state)
    assert res is state
    assert state.count == 15
""",
        "prompt": "Create `state_model.py` (`StateData` dataclass with count: int) and `pipeline_exec.py` (`PipelineExecutor` with stages and `execute(state: StateData) -> StateData`). Output both files separated by '### FILE: pipeline_exec.py'.",
        "multi_file": True,
    },

    # --- TASK 5: Class A (Control) - Camel to Kebab Case ---
    {
        "id": "int5-task-05",
        "condition": "CONTROL",
        "class": "Class A — Simple Implementation",
        "title": "Implement camelToKebab converter (Control)",
        "description": "Create case_tools.py with camel_to_kebab(s: str) -> str.",
        "test_filename": "test_case_tools.py",
        "test_code": """from case_tools import camel_to_kebab
def test_camel():
    assert camel_to_kebab("myVariableName") == "my-variable-name"
    assert camel_to_kebab("HTTPRequest") == "http-request"
    assert camel_to_kebab("already-kebab") == "already-kebab"
""",
        "prompt": "Write a Python module `case_tools.py` exporting `camel_to_kebab(s: str) -> str` converting camelCase or PascalCase into kebab-case. Output only the Python code.",
        "target_file": "case_tools.py",
    },

    # --- TASK 6: Class A (Treatment) - Camel to Kebab Case ---
    {
        "id": "int5-task-06",
        "condition": "TREATMENT",
        "class": "Class A — Simple Implementation",
        "title": "Implement camelToKebab converter (Recovery Enabled)",
        "description": "Create case_tools.py with camel_to_kebab(s: str) -> str.",
        "test_filename": "test_case_tools.py",
        "test_code": """from case_tools import camel_to_kebab
def test_camel():
    assert camel_to_kebab("myVariableName") == "my-variable-name"
    assert camel_to_kebab("HTTPRequest") == "http-request"
    assert camel_to_kebab("already-kebab") == "already-kebab"
""",
        "prompt": "Write a Python module `case_tools.py` exporting `camel_to_kebab(s: str) -> str` converting camelCase or PascalCase into kebab-case. Output only the Python code.",
        "target_file": "case_tools.py",
    },

    # --- TASK 7: Class D (Control) - HTTP Basic Auth Header ---
    {
        "id": "int5-task-07",
        "condition": "CONTROL",
        "class": "Class D — Integration",
        "title": "Implement HTTP Basic Auth builder (Control)",
        "description": "Create basic_auth.py with make_basic_auth_header.",
        "test_filename": "test_basic_auth.py",
        "test_code": """from basic_auth import make_basic_auth_header
def test_basic_auth():
    hdr = make_basic_auth_header("aladdin", "opensesame")
    assert hdr["Authorization"] == "Basic YWxhZGRpbjpvcGVuc2VzYW1l"
    assert hdr["Content-Type"] == "application/json"
""",
        "prompt": "Write a Python module `basic_auth.py` exporting `make_basic_auth_header(user: str, passw: str) -> dict[str, str]`. Output only the Python code.",
        "target_file": "basic_auth.py",
    },

    # --- TASK 8: Class D (Treatment) - HTTP Basic Auth Header ---
    {
        "id": "int5-task-08",
        "condition": "TREATMENT",
        "class": "Class D — Integration",
        "title": "Implement HTTP Basic Auth builder (Recovery Enabled)",
        "description": "Create basic_auth.py with make_basic_auth_header.",
        "test_filename": "test_basic_auth.py",
        "test_code": """from basic_auth import make_basic_auth_header
def test_basic_auth():
    hdr = make_basic_auth_header("aladdin", "opensesame")
    assert hdr["Authorization"] == "Basic YWxhZGRpbjpvcGVuc2VzYW1l"
    assert hdr["Content-Type"] == "application/json"
""",
        "prompt": "Write a Python module `basic_auth.py` exporting `make_basic_auth_header(user: str, passw: str) -> dict[str, str]`. Output only the Python code.",
        "target_file": "basic_auth.py",
    },

    # --- TASK 9: Class C (Control) - Key-Value TTL Store ---
    {
        "id": "int5-task-09",
        "condition": "CONTROL",
        "class": "Class C — Multi-File Feature",
        "title": "Implement TTL Cache Item and Store (Control)",
        "description": "Create ttl_models.py and ttl_store.py.",
        "test_filename": "test_ttl_store.py",
        "test_code": """from ttl_models import CacheItem
from ttl_store import TTLCacheStore

def test_ttl_get():
    store = TTLCacheStore()
    item = CacheItem(key="k1", value="v1", expires_at=9999999999.0)
    store.put(item)
    assert store.get("k1") == "v1"
    assert store.get("nonexistent") is None
""",
        "prompt": "Create `ttl_models.py` (`CacheItem` with key: str, value: str, expires_at: float) and `ttl_store.py` (`TTLCacheStore` with `put(item: CacheItem)` and `get(key: str) -> str | None`). Output both files separated by '### FILE: ttl_store.py'.",
        "multi_file": True,
    },

    # --- TASK 10: Class C (Treatment) - Key-Value TTL Store ---
    {
        "id": "int5-task-10",
        "condition": "TREATMENT",
        "class": "Class C — Multi-File Feature",
        "title": "Implement TTL Cache Item and Store (Recovery Enabled)",
        "description": "Create ttl_models.py and ttl_store.py.",
        "test_filename": "test_ttl_store.py",
        "test_code": """from ttl_models import CacheItem
from ttl_store import TTLCacheStore

def test_ttl_get():
    store = TTLCacheStore()
    item = CacheItem(key="k1", value="v1", expires_at=9999999999.0)
    store.put(item)
    assert store.get("k1") == "v1"
    assert store.get("nonexistent") is None
""",
        "prompt": "Create `ttl_models.py` (`CacheItem` with key: str, value: str, expires_at: float) and `ttl_store.py` (`TTLCacheStore` with `put(item: CacheItem)` and `get(key: str) -> str | None`). Output both files separated by '### FILE: ttl_store.py'.",
        "multi_file": True,
    },

    # --- TASK 11: Class A (Control) - Markdown Bold & Italic Stripper ---
    {
        "id": "int5-task-11",
        "condition": "CONTROL",
        "class": "Class A — Simple Implementation",
        "title": "Implement Markdown markup stripper (Control)",
        "description": "Create md_cleaner.py with strip_markdown_decorations.",
        "test_filename": "test_md_cleaner.py",
        "test_code": """from md_cleaner import strip_markdown
def test_strip():
    assert strip_markdown("**bold** text and *italic*") == "bold text and italic"
    assert strip_markdown("`code block` inline") == "code block inline"
""",
        "prompt": "Write a Python module `md_cleaner.py` exporting `strip_markdown(text: str) -> str` that removes `**`, `*`, `_`, and `` ` `` markup characters. Output only Python code.",
        "target_file": "md_cleaner.py",
    },

    # --- TASK 12: Class A (Treatment) - Markdown Bold & Italic Stripper ---
    {
        "id": "int5-task-12",
        "condition": "TREATMENT",
        "class": "Class A — Simple Implementation",
        "title": "Implement Markdown markup stripper (Recovery Enabled)",
        "description": "Create md_cleaner.py with strip_markdown_decorations.",
        "test_filename": "test_md_cleaner.py",
        "test_code": """from md_cleaner import strip_markdown
def test_strip():
    assert strip_markdown("**bold** text and *italic*") == "bold text and italic"
    assert strip_markdown("`code block` inline") == "code block inline"
""",
        "prompt": "Write a Python module `md_cleaner.py` exporting `strip_markdown(text: str) -> str` that removes `**`, `*`, `_`, and `` ` `` markup characters. Output only Python code.",
        "target_file": "md_cleaner.py",
    },

    # --- TASK 13: Class D (Treatment) - URI Query Param Sorter ---
    {
        "id": "int5-task-13",
        "condition": "TREATMENT",
        "class": "Class D — Integration",
        "title": "Implement Canonical URI Query Sorter (Recovery Enabled)",
        "description": "Create uri_canonicalizer.py with canonicalize_query(query_str: str) -> str.",
        "test_filename": "test_uri_canonicalizer.py",
        "test_code": """from uri_canonicalizer import canonicalize_query
def test_sort_query():
    assert canonicalize_query("z=1&a=2&m=3") == "a=2&m=3&z=1"
    assert canonicalize_query("flag&b=4") == "b=4&flag="
""",
        "prompt": "Write a Python module `uri_canonicalizer.py` exporting `canonicalize_query(query_str: str) -> str` that parses query parameters, ensures key=val format (bare keys get '=' appended), sorts alphabetically by key, and joins with '&'. Output only Python code.",
        "target_file": "uri_canonicalizer.py",
    },

    # --- TASK 14: Class C (Treatment) - Command Invocation Builder ---
    {
        "id": "int5-task-14",
        "condition": "TREATMENT",
        "class": "Class C — Multi-File Feature",
        "title": "Implement CLI Command Spec and Builder (Recovery Enabled)",
        "description": "Create cmd_spec.py and cmd_builder.py.",
        "test_filename": "test_cmd_builder.py",
        "test_code": """from cmd_spec import CommandSpec
from cmd_builder import CommandBuilder

def test_build_command():
    spec = CommandSpec(binary="git", args=["status", "--short"], env={"GIT_PAGER": "cat"})
    builder = CommandBuilder()
    cmd_str, env = builder.build(spec)
    assert cmd_str == "git status --short"
    assert env["GIT_PAGER"] == "cat"
""",
        "prompt": "Create `cmd_spec.py` (`CommandSpec` dataclass with binary: str, args: list, env: dict) and `cmd_builder.py` (`CommandBuilder` with `build(spec) -> tuple[str, dict]`). Output both files separated by '### FILE: cmd_builder.py'.",
        "multi_file": True,
    },

    # --- TASK 15: Class A (Control) - List Deduplication Preserving Order ---
    {
        "id": "int5-task-15",
        "condition": "CONTROL",
        "class": "Class A — Simple Implementation",
        "title": "Implement order-preserving list deduplicator (Control)",
        "description": "Create list_tools.py with deduplicate_ordered(items: list) -> list.",
        "test_filename": "test_list_tools.py",
        "test_code": """from list_tools import deduplicate_ordered
def test_dedup():
    assert deduplicate_ordered([3, 1, 2, 3, 1, 4]) == [3, 1, 2, 4]
    assert deduplicate_ordered(["a", "b", "a"]) == ["a", "b"]
""",
        "prompt": "Write a Python module `list_tools.py` exporting `deduplicate_ordered(items: list) -> list` that removes duplicate items while strictly preserving the first appearance order. Output only Python code.",
        "target_file": "list_tools.py",
    },
]


async def run_int5_task(task_def: dict, sdk_adapter: AntigravitySDKAdapter, usage_meter: UsageMeter, verification_engine: VerificationEngine, exp_id: str) -> dict:
    t_id = task_def["id"]
    t_cond = task_def["condition"]
    t_class = task_def["class"]
    t_title = task_def["title"]
    is_multi = bool(task_def.get("multi_file"))
    target_f = task_def.get("target_file") or "module.py"

    print(f"\n[{t_id}] ({t_cond}) {t_class} - {t_title}")

    with tempfile.TemporaryDirectory(prefix=f"aeo_int5_{t_id}_") as ws:
        test_path = Path(ws) / task_def["test_filename"]
        test_path.write_text(task_def["test_code"], encoding="utf-8")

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

        total_input_tokens = res1.input_tokens
        total_output_tokens = res1.output_tokens
        total_latency_ms = res1.latency_ms
        total_wall_clock_ms = latency1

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

                total_input_tokens += res2.input_tokens
                total_output_tokens += res2.output_tokens
                total_latency_ms += res2.latency_ms
                total_wall_clock_ms += latency2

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

        sched = usage_meter.pricing_registry.get_schedule("antigravity", "primary-sdk")
        cost = sched.calculate_cost(total_input_tokens, total_output_tokens)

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
            "input_tokens": total_input_tokens,
            "output_tokens": total_output_tokens,
            "total_tokens": total_input_tokens + total_output_tokens,
            "token_provenance": "ESTIMATED",
            "cost": round(cost, 6),
            "cost_provenance": "DERIVED_FROM_ESTIMATED_USAGE",
            "latency_ms": round(total_latency_ms, 2),
            "total_wall_clock_ms": round(total_wall_clock_ms, 2),
            "latency_provenance": "DIRECTLY_MEASURED_PERF_COUNTER",
            "repository_commit_before": base_sha,
            "repository_commit_after": final_sha,
            "start_time": start_time_iso,
            "end_time": end_time_iso,
        }
        print(f"Task {t_id} ({t_cond}) Final Result: FirstPass={obs['first_pass_success']} | FinalSuccess={obs['final_success']} | Repaired={obs['repaired_this_task']} | Latency={obs['latency_ms']}ms | Cost=${obs['cost']}")
        return obs


async def execute_experiment_2():
    print("================================================================================")
    print("PHASE 7.5 EXPERIMENT 2: BOUNDED DIAGNOSTIC RECOVERY (INT-5) (15 TASKS)")
    print("================================================================================")

    sdk_adapter = AntigravitySDKAdapter()
    health = await sdk_adapter.check_health()
    if not health.is_available:
        print(f"ABORTED: Antigravity SDK unavailable ({health.reason})")
        return

    pricing_registry = PricingRegistry()
    usage_meter = UsageMeter(pricing_registry=pricing_registry)
    verification_engine = VerificationEngine()

    exp_id = "phase75-int5-recovery-01"
    observations = []

    for tdef in INT5_TASK_DEFINITIONS:
        obs = await run_int5_task(
            task_def=tdef,
            sdk_adapter=sdk_adapter,
            usage_meter=usage_meter,
            verification_engine=verification_engine,
            exp_id=exp_id,
        )
        observations.append(obs)

        # Checkpoint raw results
        with open("scratch/phase75_int5_raw.json", "w", encoding="utf-8") as f:
            json.dump(observations, f, indent=2)

    print("\n================================================================================")
    print(f"EXPERIMENT 2 COMPLETED: 15 observations persisted to scratch/phase75_int5_raw.json")
    print("================================================================================")


if __name__ == "__main__":
    asyncio.run(execute_experiment_2())
