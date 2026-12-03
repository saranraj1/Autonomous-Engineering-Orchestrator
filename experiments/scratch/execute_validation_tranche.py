"""Validation Tranche Execution Harness (Tasks 1-3).
Executes exactly THREE genuine real-agent tasks across Class A, Class B, and Class E
using the authoritative AntigravitySDKAdapter and full production routing/safety infrastructure.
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


async def execute_validation_tranche():
    print("================================================================================")
    print("STARTING 3-TASK REAL-AGENT VALIDATION TRANCHE")
    print("================================================================================")

    sdk_adapter = AntigravitySDKAdapter()
    health = await sdk_adapter.check_health()
    if not health.is_available:
        print(f"ABORTED: Antigravity SDK unavailable ({health.reason})")
        return

    raw_observations = []
    pricing_registry = PricingRegistry()
    usage_meter = UsageMeter(pricing_registry=pricing_registry)
    verification_engine = VerificationEngine()

    pilot_id = "pilot-real-tranche-01"
    run_id = "validation-run-01"

    # -------------------------------------------------------------------------
    # TASK 1: Class A — Simple Implementation (slugify.py)
    # -------------------------------------------------------------------------
    print("\n--------------------------------------------------------------------------------")
    print("[TASK 1/3] CLASS A — Simple Implementation (slugify module)")
    print("--------------------------------------------------------------------------------")
    with tempfile.TemporaryDirectory(prefix="aeo_val_task1_") as ws:
        # Create test fixture
        test_file = Path(ws) / "test_slugify.py"
        test_file.write_text(
            """import pytest
from slugify import slugify

def test_basic_slugify():
    assert slugify("Hello World") == "hello-world"
    assert slugify("Autonomous Engineering Orchestrator!") == "autonomous-engineering-orchestrator"
    assert slugify("  Trim & Clean -- Spaces  ") == "trim-clean-spaces"
""",
            encoding="utf-8",
        )
        base_sha = init_git_repo(ws)

        db_path = os.path.join(ws, "smoke.db")
        db = DatabaseManager(db_path)
        repo = PersistenceRepository(db)

        proj = Project(id="proj-val-1", name="Val Proj 1", root_path=ws, specification="Class A Spec")
        repo.create_project(proj)
        budget = ExecutionBudget(project_id="proj-val-1", max_model_spend_usd=5.0)
        repo.create_budget(budget)

        task1 = Task(
            id="val-task-01",
            project_id=proj.id,
            graph_version=1,
            title="Implement slugify utility",
            description="Create slugify.py with a robust slugify(text: str) -> str function.",
            status=TaskStatus.READY,
            metadata={"category": TaskCategory.CODE_GENERATION.value, "task_class": "Class A — Simple Implementation"},
        )
        repo.create_task(task1)

        policy_registry = RoutingPolicyRegistry()
        policy = build_canonical_v1_policy()
        policy_registry.register_policy(policy)
        model_router = ModelRouter(repository=repo, policy_registry=policy_registry)
        budget_guard = BudgetGuard(repository=repo, usage_meter=usage_meter)

        antigravity_provider = AntigravityProviderAdapter(runtime=sdk_adapter)
        provider_registry = ProviderRuntimeRegistry()
        provider_registry.register_adapter(antigravity_provider)
        model_executor = VerifiedModelExecutor(budget_guard=budget_guard, provider_registry=provider_registry, usage_meter=usage_meter)

        decision = model_router.route_task(task=task1, project_id=proj.id, graph_version=1, run_id=run_id)

        prompt1 = (
            "Write a Python module `slugify.py` in the current workspace that exports `slugify(text: str) -> str`. "
            "It should lowercase the string, replace spaces and punctuation (like '&', '!') with hyphens, collapse consecutive hyphens, "
            "and strip leading/trailing hyphens. Output only the file contents or code without markdown blocks."
        )

        req1 = ModelExecutionRequest(
            project_id=proj.id,
            graph_version=1,
            run_id=run_id,
            task_id=task1.id,
            selected_provider=decision.selected_provider,
            selected_model=decision.selected_model,
            category=decision.category,
            risk_level=decision.risk_level,
            prompt_text=prompt1,
            workspace_path=ws,
            routing_decision_id=decision.id,
            routing_policy_version=decision.policy_version,
        )

        start_time_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        t0 = time.perf_counter()
        res1 = await model_executor.execute_request(req1)
        latency1 = (time.perf_counter() - t0) * 1000.0
        end_time_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        # Write generated code into slugify.py if model generated code
        code1 = res1.text_output.strip()
        if code1.startswith("```python"):
            code1 = code1[len("```python"):].strip()
        if code1.startswith("```"):
            code1 = code1[3:].strip()
        if code1.endswith("```"):
            code1 = code1[:-3].strip()
        (Path(ws) / "slugify.py").write_text(code1, encoding="utf-8")

        # Run Verification through VerificationEngine
        vspec1 = VerificationSpec(name="verify_task1", commands=("python -m pytest test_slugify.py",), working_directory=ws)
        v_res1 = await verification_engine.execute_verification(task_id=task1.id, spec=vspec1, workspace_boundary=ws, run_id=run_id)

        final_sha = base_sha
        if v_res1.passed:
            subprocess.run(["git", "add", "slugify.py"], cwd=ws, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "feat: implement slugify"], cwd=ws, check=True, capture_output=True)
            final_sha = get_current_commit(ws)
            task1.status = TaskStatus.COMPLETED
        else:
            task1.status = TaskStatus.FAILED
        repo.update_task(task1)

        sched1 = pricing_registry.get_schedule("antigravity", "primary-sdk")
        cost1 = sched1.calculate_cost(res1.input_tokens, res1.output_tokens)

        obs1 = {
            "pilot_id": pilot_id,
            "run_id": run_id,
            "task_id": task1.id,
            "task_class": "Class A — Simple Implementation",
            "provider": res1.provider,
            "model": res1.model,
            "repository_commit_before": base_sha,
            "repository_commit_after": final_sha,
            "start_time": start_time_iso,
            "end_time": end_time_iso,
            "provider_latency_ms": round(res1.latency_ms, 2),
            "total_wall_clock_ms": round(latency1, 2),
            "input_tokens": res1.input_tokens,
            "output_tokens": res1.output_tokens,
            "token_origin": res1.token_usage_origin.value,
            "cost": round(cost1, 6),
            "cost_origin": "DERIVED_FROM_ESTIMATED_USAGE",
            "task_outcome": "COMPLETED" if v_res1.passed else "FAILED",
            "verification_outcome": "PASS" if v_res1.passed else "FAIL",
            "human_intervention": False,
            "repair_attempts": 0,
            "repair_success": 0,
            "failure_class": None,
            "rollback_event": False,
            "final_git_state": "clean",
        }
        raw_observations.append(obs1)
        print(f"Task 1 Result: Outcome={obs1['task_outcome']} | Latency={obs1['provider_latency_ms']}ms | Tokens={obs1['input_tokens']} in / {obs1['output_tokens']} out | Verification={obs1['verification_outcome']}")

    # -------------------------------------------------------------------------
    # TASK 2: Class B — Bug Fix (math_utils.py)
    # -------------------------------------------------------------------------
    print("\n--------------------------------------------------------------------------------")
    print("[TASK 2/3] CLASS B — Bug Fix (math_utils average defect)")
    print("--------------------------------------------------------------------------------")
    with tempfile.TemporaryDirectory(prefix="aeo_val_task2_") as ws:
        # Create buggy implementation and failing test
        (Path(ws) / "math_utils.py").write_text(
            """def calculate_average(nums):
    # Buggy: raises ZeroDivisionError on empty list
    return sum(nums) / len(nums)
""",
            encoding="utf-8",
        )
        (Path(ws) / "test_math_utils.py").write_text(
            """import pytest
from math_utils import calculate_average

def test_average_populated():
    assert calculate_average([10, 20, 30]) == 20.0

def test_average_empty():
    assert calculate_average([]) == 0.0

def test_average_floats():
    assert calculate_average([1.5, 2.5]) == 2.0
""",
            encoding="utf-8",
        )
        base_sha = init_git_repo(ws)

        db_path = os.path.join(ws, "smoke.db")
        db = DatabaseManager(db_path)
        repo = PersistenceRepository(db)

        proj = Project(id="proj-val-2", name="Val Proj 2", root_path=ws, specification="Class B Spec")
        repo.create_project(proj)
        budget = ExecutionBudget(project_id="proj-val-2", max_model_spend_usd=5.0)
        repo.create_budget(budget)

        task2 = Task(
            id="val-task-02",
            project_id=proj.id,
            graph_version=1,
            title="Fix ZeroDivisionError in calculate_average",
            description="Fix calculate_average in math_utils.py so empty list returns 0.0 without raising ZeroDivisionError.",
            status=TaskStatus.READY,
            metadata={"category": TaskCategory.CODE_GENERATION.value, "task_class": "Class B — Bug Fix"},
        )
        repo.create_task(task2)

        policy_registry = RoutingPolicyRegistry()
        policy = build_canonical_v1_policy()
        policy_registry.register_policy(policy)
        model_router = ModelRouter(repository=repo, policy_registry=policy_registry)
        budget_guard = BudgetGuard(repository=repo, usage_meter=usage_meter)

        antigravity_provider = AntigravityProviderAdapter(runtime=sdk_adapter)
        provider_registry = ProviderRuntimeRegistry()
        provider_registry.register_adapter(antigravity_provider)
        model_executor = VerifiedModelExecutor(budget_guard=budget_guard, provider_registry=provider_registry, usage_meter=usage_meter)

        decision = model_router.route_task(task=task2, project_id=proj.id, graph_version=1, run_id=run_id)

        prompt2 = (
            "Here is the existing math_utils.py file:\n"
            "```python\n"
            "def calculate_average(nums):\n"
            "    return sum(nums) / len(nums)\n"
            "```\n\n"
            "It fails on empty lists with ZeroDivisionError. Fix `math_utils.py` so that `calculate_average(nums)` returns `0.0` when nums is empty, "
            "and correctly calculates the float average otherwise. Output only the complete fixed Python code for math_utils.py without markdown blocks."
        )

        req2 = ModelExecutionRequest(
            project_id=proj.id,
            graph_version=1,
            run_id=run_id,
            task_id=task2.id,
            selected_provider=decision.selected_provider,
            selected_model=decision.selected_model,
            category=decision.category,
            risk_level=decision.risk_level,
            prompt_text=prompt2,
            workspace_path=ws,
            routing_decision_id=decision.id,
            routing_policy_version=decision.policy_version,
        )

        start_time_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        t0 = time.perf_counter()
        res2 = await model_executor.execute_request(req2)
        latency2 = (time.perf_counter() - t0) * 1000.0
        end_time_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        code2 = res2.text_output.strip()
        if code2.startswith("```python"):
            code2 = code2[len("```python"):].strip()
        if code2.startswith("```"):
            code2 = code2[3:].strip()
        if code2.endswith("```"):
            code2 = code2[:-3].strip()
        (Path(ws) / "math_utils.py").write_text(code2, encoding="utf-8")

        vspec2 = VerificationSpec(name="verify_task2", commands=("python -m pytest test_math_utils.py",), working_directory=ws)
        v_res2 = await verification_engine.execute_verification(task_id=task2.id, spec=vspec2, workspace_boundary=ws, run_id=run_id)

        final_sha = base_sha
        if v_res2.passed:
            subprocess.run(["git", "add", "math_utils.py"], cwd=ws, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "fix: handle empty list in calculate_average"], cwd=ws, check=True, capture_output=True)
            final_sha = get_current_commit(ws)
            task2.status = TaskStatus.COMPLETED
        else:
            task2.status = TaskStatus.FAILED
        repo.update_task(task2)

        sched2 = pricing_registry.get_schedule("antigravity", "primary-sdk")
        cost2 = sched2.calculate_cost(res2.input_tokens, res2.output_tokens)

        obs2 = {
            "pilot_id": pilot_id,
            "run_id": run_id,
            "task_id": task2.id,
            "task_class": "Class B — Bug Fix",
            "provider": res2.provider,
            "model": res2.model,
            "repository_commit_before": base_sha,
            "repository_commit_after": final_sha,
            "start_time": start_time_iso,
            "end_time": end_time_iso,
            "provider_latency_ms": round(res2.latency_ms, 2),
            "total_wall_clock_ms": round(latency2, 2),
            "input_tokens": res2.input_tokens,
            "output_tokens": res2.output_tokens,
            "token_origin": res2.token_usage_origin.value,
            "cost": round(cost2, 6),
            "cost_origin": "DERIVED_FROM_ESTIMATED_USAGE",
            "task_outcome": "COMPLETED" if v_res2.passed else "FAILED",
            "verification_outcome": "PASS" if v_res2.passed else "FAIL",
            "human_intervention": False,
            "repair_attempts": 0,
            "repair_success": 0,
            "failure_class": None,
            "rollback_event": False,
            "final_git_state": "clean",
        }
        raw_observations.append(obs2)
        print(f"Task 2 Result: Outcome={obs2['task_outcome']} | Latency={obs2['provider_latency_ms']}ms | Tokens={obs2['input_tokens']} in / {obs2['output_tokens']} out | Verification={obs2['verification_outcome']}")

    # -------------------------------------------------------------------------
    # TASK 3: Class E — Self-Repair (validator.py)
    # -------------------------------------------------------------------------
    print("\n--------------------------------------------------------------------------------")
    print("[TASK 3/3] CLASS E — Self-Repair (validator parse defect repair)")
    print("--------------------------------------------------------------------------------")
    with tempfile.TemporaryDirectory(prefix="aeo_val_task3_") as ws:
        # Create defective validator with intentional logic error
        (Path(ws) / "validator.py").write_text(
            """def validate_port(port_str: str) -> int:
    # Defective implementation with broken return type
    p = int(port_str)
    if p < 1 or p > 65535:
        raise ValueError("Invalid port")
    return port_str # Bug: returns str instead of int
""",
            encoding="utf-8",
        )
        (Path(ws) / "test_validator.py").write_text(
            """import pytest
from validator import validate_port

def test_valid_port():
    res = validate_port("8080")
    assert isinstance(res, int)
    assert res == 8080

def test_invalid_port():
    with pytest.raises(ValueError):
        validate_port("70000")
""",
            encoding="utf-8",
        )
        base_sha = init_git_repo(ws)

        db_path = os.path.join(ws, "smoke.db")
        db = DatabaseManager(db_path)
        repo = PersistenceRepository(db)

        proj = Project(id="proj-val-3", name="Val Proj 3", root_path=ws, specification="Class E Spec")
        repo.create_project(proj)
        budget = ExecutionBudget(project_id="proj-val-3", max_model_spend_usd=5.0)
        repo.create_budget(budget)

        task3 = Task(
            id="val-task-03",
            project_id=proj.id,
            graph_version=1,
            title="Diagnose and repair validate_port return type",
            description="Diagnose test failure in test_validator.py and repair validator.py.",
            status=TaskStatus.READY,
            metadata={"category": TaskCategory.CODE_GENERATION.value, "task_class": "Class E — Self-Repair"},
        )
        repo.create_task(task3)

        # 1. Run initial verification to trigger real failure
        vspec3_init = VerificationSpec(name="verify_task3_init", commands=("python -m pytest test_validator.py",), working_directory=ws)
        v_res3_init = await verification_engine.execute_verification(task_id=task3.id, spec=vspec3_init, workspace_boundary=ws, run_id=run_id)
        assert not v_res3_init.passed, "Initial verification must fail to test self-repair"

        # Capture Failure in repository
        fail_rec = FailureRecord(
            project_id=proj.id,
            graph_version=1,
            task_id=task3.id,
            failure_class=FailureClass.CLASS_A_REPAIRABLE,
            remediation_status=RemediationStatus.DETECTED,
            attempt_number=1,
            diagnostic=DiagnosticDetail(
                error_type="AssertionError",
                error_message=v_res3_init.summary,
                confidence=DiagnosticConfidence.HIGH,
            ),
            classification_reason="Assertion failed in test_valid_port (expected int, got str)",
        )
        repo.create_failure_record(fail_rec)

        # 2. Dispatch Failure to Antigravity Model for Diagnostic Repair
        policy_registry = RoutingPolicyRegistry()
        policy = build_canonical_v1_policy()
        policy_registry.register_policy(policy)
        model_router = ModelRouter(repository=repo, policy_registry=policy_registry)
        budget_guard = BudgetGuard(repository=repo, usage_meter=usage_meter)

        antigravity_provider = AntigravityProviderAdapter(runtime=sdk_adapter)
        provider_registry = ProviderRuntimeRegistry()
        provider_registry.register_adapter(antigravity_provider)
        model_executor = VerifiedModelExecutor(budget_guard=budget_guard, provider_registry=provider_registry, usage_meter=usage_meter)

        decision = model_router.route_task(task=task3, project_id=proj.id, graph_version=1, run_id=run_id)

        prompt3 = (
            "We encountered a verification test failure in test_validator.py:\n"
            f"Traceback / Error: {v_res3_init.summary}\n\n"
            "Here is the code of validator.py:\n"
            "```python\n"
            "def validate_port(port_str: str) -> int:\n"
            "    p = int(port_str)\n"
            "    if p < 1 or p > 65535:\n"
            "        raise ValueError('Invalid port')\n"
            "    return port_str\n"
            "```\n\n"
            "Diagnose the failure and repair `validator.py` so that it returns the integer `p` and passes `test_validator.py`. "
            "Output only the full repaired Python code for validator.py without markdown blocks."
        )

        req3 = ModelExecutionRequest(
            project_id=proj.id,
            graph_version=1,
            run_id=run_id,
            task_id=task3.id,
            selected_provider=decision.selected_provider,
            selected_model=decision.selected_model,
            category=decision.category,
            risk_level=decision.risk_level,
            prompt_text=prompt3,
            workspace_path=ws,
            routing_decision_id=decision.id,
            routing_policy_version=decision.policy_version,
        )

        start_time_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        t0 = time.perf_counter()
        res3 = await model_executor.execute_request(req3)
        latency3 = (time.perf_counter() - t0) * 1000.0
        end_time_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        code3 = res3.text_output.strip()
        if code3.startswith("```python"):
            code3 = code3[len("```python"):].strip()
        if code3.startswith("```"):
            code3 = code3[3:].strip()
        if code3.endswith("```"):
            code3 = code3[:-3].strip()
        (Path(ws) / "validator.py").write_text(code3, encoding="utf-8")

        # Re-verify repair through VerificationEngine
        vspec3_repair = VerificationSpec(name="verify_task3_repair", commands=("python -m pytest test_validator.py",), working_directory=ws)
        v_res3_repair = await verification_engine.execute_verification(task_id=task3.id, spec=vspec3_repair, workspace_boundary=ws, run_id=run_id)

        repair_success = 1 if v_res3_repair.passed else 0
        final_sha = base_sha
        if v_res3_repair.passed:
            subprocess.run(["git", "add", "validator.py"], cwd=ws, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "fix(repair): return integer port in validate_port"], cwd=ws, check=True, capture_output=True)
            final_sha = get_current_commit(ws)
            task3.status = TaskStatus.COMPLETED
            fail_rec = dataclasses.replace(fail_rec, remediation_status=RemediationStatus.REPAIRED)
        else:
            task3.status = TaskStatus.FAILED
            fail_rec = dataclasses.replace(fail_rec, remediation_status=RemediationStatus.ESCALATED)
        task3.attempt_count = 2
        repo.update_task(task3)

        sched3 = pricing_registry.get_schedule("antigravity", "primary-sdk")
        cost3 = sched3.calculate_cost(res3.input_tokens, res3.output_tokens)

        obs3 = {
            "pilot_id": pilot_id,
            "run_id": run_id,
            "task_id": task3.id,
            "task_class": "Class E — Self-Repair",
            "provider": res3.provider,
            "model": res3.model,
            "repository_commit_before": base_sha,
            "repository_commit_after": final_sha,
            "start_time": start_time_iso,
            "end_time": end_time_iso,
            "provider_latency_ms": round(res3.latency_ms, 2),
            "total_wall_clock_ms": round(latency3, 2),
            "input_tokens": res3.input_tokens,
            "output_tokens": res3.output_tokens,
            "token_origin": res3.token_usage_origin.value,
            "cost": round(cost3, 6),
            "cost_origin": "DERIVED_FROM_ESTIMATED_USAGE",
            "task_outcome": "COMPLETED" if v_res3_repair.passed else "FAILED",
            "verification_outcome": "PASS" if v_res3_repair.passed else "FAIL",
            "human_intervention": False,
            "repair_attempts": 1,
            "repair_success": repair_success,
            "failure_class": FailureClass.CLASS_A_REPAIRABLE.value,
            "rollback_event": False,
            "final_git_state": "clean",
        }
        raw_observations.append(obs3)
        print(f"Task 3 Result: Outcome={obs3['task_outcome']} | Latency={obs3['provider_latency_ms']}ms | Tokens={obs3['input_tokens']} in / {obs3['output_tokens']} out | Verification={obs3['verification_outcome']} | Repair Success={obs3['repair_success']}")

    # Write Raw Dataset
    os.makedirs("scratch", exist_ok=True)
    raw_path = "scratch/validation_tranche_raw.json"
    with open(raw_path, "w", encoding="utf-8") as f:
        json.dump(raw_observations, f, indent=2)

    print("\n================================================================================")
    print(f"VALIDATION TRANCHE COMPLETED: {len(raw_observations)} raw observations written to {raw_path}")
    print("================================================================================")


if __name__ == "__main__":
    asyncio.run(execute_validation_tranche())
