"""Real-Agent Antigravity Smoke Verification Script.
Executes exactly ONE genuine Antigravity model invocation through the full production path:
Task -> ModelRouter -> RoutingInvariantGuard -> ProviderRuntimeRegistry -> AntigravityProviderAdapter -> AntigravitySDKAdapter -> VerifiedModelExecutor.
"""

import asyncio
import os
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
from src.budgets.models import ExecutionBudget, BudgetMetric, MetricOrigin
from src.project.models import Project
from src.tasks.models import Task, TaskStatus


async def run_real_smoke_test():
    print("================ CHECKING ANTIGRAVITY ENVIRONMENT ================")
    key_present = bool(os.environ.get("GEMINI_API_KEY"))
    project_present = bool(os.environ.get("GOOGLE_CLOUD_PROJECT"))
    location_present = bool(os.environ.get("GOOGLE_CLOUD_LOCATION"))

    print(f"GEMINI_API_KEY:        {'PRESENT' if key_present else 'MISSING'}")
    print(f"GOOGLE_CLOUD_PROJECT:  {'PRESENT' if project_present else 'MISSING'}")
    print(f"GOOGLE_CLOUD_LOCATION: {'PRESENT' if location_present else 'MISSING'}")

    if not key_present and not (project_present and location_present):
        print("\nSMOKE TEST BLOCKED: Required environment credentials missing.")
        return False

    # 1. Initialize Runtime and Check Health
    sdk_adapter = AntigravitySDKAdapter()
    health = await sdk_adapter.check_health()
    print(f"\nRuntime Health Check: {health.is_available} ({health.reason})")

    if not health.is_available:
        print(f"SMOKE TEST BLOCKED: {health.reason}")
        return False

    # 2. Build Authoritative Execution Path
    with tempfile.TemporaryDirectory(prefix="aeo_real_smoke_") as temp_dir:
        db_path = os.path.join(temp_dir, "smoke.db")
        db = DatabaseManager(db_path)
        repo = PersistenceRepository(db)

        # Create Project, Task & Budget in DB
        proj = Project(id="smoke-proj-01", name="Smoke Project", root_path=temp_dir, specification="Smoke Spec")
        repo.create_project(proj)
        budget = ExecutionBudget(
            project_id="smoke-proj-01",
            max_model_spend_usd=10.0,
        )
        repo.create_budget(budget)

        task = Task(
            id="smoke-task-01",
            project_id="smoke-proj-01",
            graph_version=1,
            title="Implement format_git_branch_name helper",
            description="Write a Python utility function to format Git branch names safely.",
            status=TaskStatus.READY,
            metadata={"category": TaskCategory.CODE_GENERATION.value},
        )
        repo.create_task(task)

        policy_registry = RoutingPolicyRegistry()
        policy = build_canonical_v1_policy()
        policy_registry.register_policy(policy)

        model_router = ModelRouter(
            repository=repo,
            policy_registry=policy_registry,
        )

        pricing_registry = PricingRegistry()
        usage_meter = UsageMeter(pricing_registry=pricing_registry)
        budget_guard = BudgetGuard(repository=repo, usage_meter=usage_meter)

        antigravity_provider = AntigravityProviderAdapter(runtime=sdk_adapter)
        provider_registry = ProviderRuntimeRegistry()
        provider_registry.register_adapter(antigravity_provider)

        model_executor = VerifiedModelExecutor(
            budget_guard=budget_guard,
            provider_registry=provider_registry,
            usage_meter=usage_meter,
        )

        # 3. Create Routing Decision through ModelRouter
        decision = model_router.route_task(
            task=task,
            project_id=proj.id,
            graph_version=1,
            run_id="smoke-run-01",
        )

        print("\n================ ROUTING DECISION ================")
        print(f"Category:          {decision.category}")
        print(f"Risk Level:        {decision.risk_level}")
        print(f"Selected Provider: {decision.selected_provider}")
        print(f"Selected Model:    {decision.selected_model}")
        print(f"Policy Version:    {decision.policy_version}")

        # 4. Dispatch Genuine Model Request
        prompt = (
            "Write a Python function `format_git_branch_name(raw: str) -> str` that converts spaces "
            "to hyphens, converts uppercase to lowercase, and strips trailing periods. "
            "Output only the valid Python function code without markdown blocks."
        )

        request = ModelExecutionRequest(
            project_id="smoke-proj-01",
            graph_version=1,
            run_id="smoke-run-01",
            task_id="smoke-task-01",
            selected_provider=decision.selected_provider,
            selected_model=decision.selected_model,
            category=decision.category,
            risk_level=decision.risk_level,
            prompt_text=prompt,
            workspace_path=temp_dir,
            routing_decision_id=decision.id,
            routing_policy_version=decision.policy_version,
        )

        print("\n================ DISPATCHING REAL MODEL INFERENCE ================")
        start_perf = time.perf_counter()
        result = await model_executor.execute_request(request)
        elapsed_ms = (time.perf_counter() - start_perf) * 1000.0

        print(f"Result Status:      {'SUCCESS' if result.is_success else 'FAILED'}")
        print(f"Measured Latency:   {elapsed_ms:.2f} ms (provider recorded: {result.latency_ms:.2f} ms)")
        print(f"Input Tokens:       {result.input_tokens}")
        print(f"Output Tokens:      {result.output_tokens}")
        print(f"Token Origin:       {result.token_usage_origin.value}")
        print(f"Generated Output Preview (first 140 chars):\n{result.text_output[:140]}...\n")

        # 5. Verify Genuineness
        assert result.is_success, "Expected successful model execution"
        assert result.provider == "antigravity", f"Expected provider 'antigravity', got {result.provider}"
        assert len(result.text_output.strip()) > 0, "Expected non-empty generated code"
        assert "format_git_branch_name" in result.text_output, "Expected function name in generated code"

        print("================ REAL-AGENT SMOKE TEST: PASS ================")
        return True


if __name__ == "__main__":
    asyncio.run(run_real_smoke_test())
