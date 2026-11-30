"""Phase 4 Unified Control-Plane Integration, CLI/Service Capability Control & End-to-End Verification Tests."""

import os
import json
import pytest
from click.testing import CliRunner

from src.cli.main import cli
from src.cli.factory import build_orchestrator_service
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.planner.mock_provider import MockPlannerProvider
from src.planner.schema import ProposedPlan, ProposedTask, ProposedDependency
from src.project.models import Project
from src.tasks.graph import TaskGraph, GraphStatus
from src.tasks.models import Task, TaskStatus, TaskPriority
from src.runtime.interface import AgentRuntime
from src.runtime.models import AgentExecutionResult, RuntimeStatus
from src.economics.models import BudgetReservationStatus, BudgetLimitMutationRecord
from src.economics.budget_guard import BudgetGuard, UnauthorizedBudgetMutationError
from src.routing.models import TaskCategory, RiskLevel, RoutingDecision
from src.routing.router import ModelRouter
from src.runtime.provider_models import ModelExecutionRequest, ProviderTimeoutError
from src.intelligence.models import ExecutionIntelligenceReport


class MockAgentRuntime(AgentRuntime):
    """Mock runtime for testing control plane execution without external API."""

    def __init__(self, canned_result: AgentExecutionResult | None = None):
        self.canned_result = canned_result or AgentExecutionResult(
            status=RuntimeStatus.COMPLETED,
            text_output="Success",
            prompt_tokens=100,
            candidates_tokens=50,
            total_tokens=150,
        )

    async def initialize(self) -> None:
        pass

    async def execute_task(self, prompt: str, workspace_path: str, timeout_seconds: float | None = None, event_callback=None) -> AgentExecutionResult:
        return self.canned_result

    async def cancel(self) -> None:
        pass

    async def close(self) -> None:
        pass


@pytest.fixture
def clean_db(tmp_path):
    db_file = str(tmp_path / "test_phase4_integration.db")
    db_mgr = DatabaseManager(db_path=db_file)
    yield db_mgr, db_file
    db_mgr.close()


@pytest.mark.asyncio
async def test_end_to_end_phase4_control_plane_lifecycle(clean_db, tmp_path):
    """Verifies complete Plan -> Review -> Approval -> Router -> Budget -> Dispatch -> Intelligence lifecycle."""
    db_mgr, db_file = clean_db
    workspace_dir = str(tmp_path / "workspace")
    os.makedirs(workspace_dir, exist_ok=True)
    with open(os.path.join(workspace_dir, "verify_sec.py"), "w", encoding="utf-8") as f:
        f.write("print('sec ok')\n")
    with open(os.path.join(workspace_dir, "verify_query.py"), "w", encoding="utf-8") as f:
        f.write("print('query ok')\n")

    runtime = MockAgentRuntime(
        canned_result=AgentExecutionResult(
            status=RuntimeStatus.COMPLETED,
            text_output="Applied code and security enhancements successfully.",
            prompt_tokens=250,
            candidates_tokens=150,
            total_tokens=400,
        )
    )

    sample_plan = ProposedPlan(
        summary="Security implementation plan",
        tasks=[
            ProposedTask(
                id="TASK-SEC-1",
                title="Configure JWT Security Authentication",
                description="Implement security token verification and key management",
                objective="Security hardening",
                acceptance_criteria=["JWT authentication verified"],
                verification_commands=["python verify_sec.py"],
            ),
            ProposedTask(
                id="TASK-CODE-2",
                title="Implement user database query",
                description="Write database query logic for fetching user accounts",
                objective="Query user table",
                acceptance_criteria=["Query tests pass"],
                verification_commands=["python verify_query.py"],
            ),
        ],
        dependencies=[
            ProposedDependency(
                task_id="TASK-CODE-2",
                depends_on_task_id="TASK-SEC-1",
            )
        ],
    )
    planner = MockPlannerProvider()
    planner.enqueue_response(sample_plan.model_dump_json())

    service, _ = build_orchestrator_service(
        db_path=db_file,
        planner_provider=planner,
        runtime=runtime,
        override_operator_id="principal-architect",
    )

    # 1. Create Project
    project = service.create_project(
        name="Security Core Service",
        root_path=workspace_dir,
        specification="Build secure authentication service with robust token validation.",
    )
    assert project.id is not None

    # 2. Plan Project
    graph, plan_resp = await service.generate_plan(project_id=project.id)
    assert len(graph.tasks) == 2
    assert graph.status == GraphStatus.DRAFT

    # 3. Review & Approve Plan
    review_pres = service.get_plan_review(project.id)
    approved_graph, approval_event = service.approve_plan(
        project_id=project.id,
        expected_content_hash=review_pres.content_hash,
        notes="Approved high-risk security architecture plan",
    )
    assert approval_event is not None
    assert approved_graph.status == GraphStatus.APPROVED

    # 4. Execute Graph through Phase-4 Control Plane
    exec_result = await service.execute_project(project_id=project.id, workspace_path=workspace_dir)
    assert exec_result.status.value in ("COMPLETED", "FAILED")

    # 5. Verify Model Routing Records were persisted in SQLite
    routing_decisions = service.get_routing_history(project.id)
    assert len(routing_decisions) >= 1
    for decision in routing_decisions:
        assert decision.project_id == project.id
        assert decision.graph_version == 1
        assert decision.policy_version == "v1.0.0"
        # High-risk category invariant: Must be antigravity
        if decision.risk_level == RiskLevel.HIGH_RISK:
            assert decision.selected_provider == "antigravity"
            assert decision.selected_model == "primary-sdk"

    # 6. Verify Budget Guard Reservations and Invocations
    econ_data = service.get_project_economics(project.id)
    assert econ_data["project_id"] == project.id
    assert econ_data["total_invocations"] >= 1
    assert econ_data["total_tokens"] > 0
    assert econ_data["total_estimated_spend_usd"] > 0.0

    # 7. Verify Execution Intelligence Generation (Advisory only)
    intel_report = service.get_execution_intelligence(project.id, min_observations=1)
    assert isinstance(intel_report, ExecutionIntelligenceReport)
    assert intel_report.project_id == project.id
    assert intel_report.total_model_invocations >= 1
    for rec in intel_report.recommendations:
        assert rec.is_advisory_only is True


def test_cli_economics_status_and_json(clean_db):
    """Verifies CLI `aeo economics status` in human-readable and JSON modes."""
    db_mgr, db_file = clean_db
    repo = PersistenceRepository(db_mgr)
    runner = CliRunner()

    service, _ = build_orchestrator_service(db_path=db_file)
    project = service.create_project(
        name="Economics Project",
        root_path="/tmp/econ",
        specification="Testing CLI economics commands",
    )

    # Human-readable output
    result = runner.invoke(cli, ["--db-path", db_file, "economics", "status", project.id])
    assert result.exit_code == 0
    assert "PROJECT EXECUTION ECONOMICS & BUDGET LEDGER" in result.output
    assert f"Project ID:             {project.id}" in result.output

    # JSON output
    json_result = runner.invoke(cli, ["--db-path", db_file, "--json", "economics", "status", project.id])
    assert json_result.exit_code == 0
    data = json.loads(json_result.output)
    assert data["project_id"] == project.id
    assert "budget_limit_usd" in data
    assert "total_estimated_spend_usd" in data
    assert "reservations_by_status" in data


def test_cli_economics_mutate_limit(clean_db):
    """Verifies CLI `aeo economics mutate-limit` enforcing operator authorization and justification."""
    db_mgr, db_file = clean_db
    runner = CliRunner()

    service, _ = build_orchestrator_service(db_path=db_file)
    project = service.create_project(
        name="Budget Mutation Project",
        root_path="/tmp/mutate",
        specification="Testing budget mutation",
    )

    # Missing reason -> Error
    res_fail = runner.invoke(
        cli,
        [
            "--db-path", db_file,
            "economics", "mutate-limit", project.id,
            "--operator", "lead-dev",
            "--max-spend", "250.0",
            "--reason", "",
        ],
    )
    assert res_fail.exit_code != 0

    # Valid mutation
    res_success = runner.invoke(
        cli,
        [
            "--db-path", db_file,
            "economics", "mutate-limit", project.id,
            "--operator", "lead-dev",
            "--max-spend", "250.0",
            "--max-tokens", "2500000",
            "--reason", "Approved project scope extension by engineering director",
        ],
    )
    assert res_success.exit_code == 0
    assert "BUDGET LIMIT MUTATION RECORDED" in res_success.output
    assert "New Spend Limit:   $250.00" in res_success.output

    # Verify JSON mode
    res_json = runner.invoke(
        cli,
        [
            "--db-path", db_file,
            "--json",
            "economics", "mutate-limit", project.id,
            "--operator", "lead-dev",
            "--max-spend", "300.0",
            "--reason", "Further expansion",
        ],
    )
    assert res_json.exit_code == 0
    json_data = json.loads(res_json.output)
    assert json_data["new_max_spend_usd"] == 300.0
    assert json_data["operator_id"] == "lead-dev"


def test_cli_routing_status_and_test(clean_db):
    """Verifies CLI `aeo routing status` and deterministic `aeo routing test`."""
    db_mgr, db_file = clean_db
    runner = CliRunner()

    service, _ = build_orchestrator_service(db_path=db_file)
    project = service.create_project(
        name="Routing Project",
        root_path="/tmp/route",
        specification="Testing routing commands",
    )

    # Empty routing status
    res_status = runner.invoke(cli, ["--db-path", db_file, "routing", "status", project.id])
    assert res_status.exit_code == 0
    assert "No routing decisions recorded" in res_status.output

    # Routing test for high-risk security task (Must route to antigravity)
    res_test_sec = runner.invoke(
        cli,
        [
            "--db-path", db_file,
            "routing", "test",
            "--title", "Audit OAuth authorization grant and cryptography tokens",
            "--desc", "Implement security policies and token validation",
        ],
    )
    assert res_test_sec.exit_code == 0
    assert "DETERMINISTIC ROUTING TEST OUTCOME" in res_test_sec.output
    assert "Category:       SECURITY_DECISION" in res_test_sec.output
    assert "Provider:       antigravity" in res_test_sec.output
    assert "Model:          primary-sdk" in res_test_sec.output

    # Routing test JSON
    res_test_json = runner.invoke(
        cli,
        [
            "--db-path", db_file,
            "--json",
            "routing", "test",
            "--title", "Draft API documentation guide",
            "--desc", "Write markdown tutorial for developers",
        ],
    )
    assert res_test_json.exit_code == 0
    test_data = json.loads(res_test_json.output)
    assert "category" in test_data
    assert "selected_provider" in test_data
    assert "selected_model" in test_data


def test_cli_intelligence_report(clean_db):
    """Verifies CLI `aeo intelligence report` outputs structured advisory reports."""
    db_mgr, db_file = clean_db
    runner = CliRunner()

    service, _ = build_orchestrator_service(db_path=db_file)
    project = service.create_project(
        name="Intel Project",
        root_path="/tmp/intel",
        specification="Testing intelligence commands",
    )

    # Human-readable report
    res_report = runner.invoke(cli, ["--db-path", db_file, "intelligence", "report", project.id, "--min-obs", "1"])
    assert res_report.exit_code == 0
    assert "EXECUTION INTELLIGENCE & OPTIMIZATION REPORT" in res_report.output
    assert f"Project ID:      {project.id}" in res_report.output
    assert "PROVIDER PERFORMANCE STATISTICS:" in res_report.output
    assert "ADVISORY RECOMMENDATIONS" in res_report.output

    # JSON report
    res_report_json = runner.invoke(cli, ["--db-path", db_file, "--json", "intelligence", "report", project.id])
    assert res_report_json.exit_code == 0
    data = json.loads(res_report_json.output)
    assert data["project_id"] == project.id
    assert "total_spend_usd" in data
    assert "category_stats" in data
    assert "recommendations" in data


@pytest.mark.asyncio
async def test_reconciliation_required_safety_on_timeout(clean_db, tmp_path):
    """Verifies that an ambiguous provider timeout transitions reservation to RECONCILIATION_REQUIRED."""
    db_mgr, db_file = clean_db
    repo = PersistenceRepository(db_mgr)
    workspace_dir = str(tmp_path / "timeout_ws")
    os.makedirs(workspace_dir, exist_ok=True)

    from src.project.models import Project
    repo.create_project(Project(id="timeout-proj", name="Timeout Project", root_path=workspace_dir, specification="Testing timeout"))

    # Register mock provider adapter that throws timeout
    from src.runtime.provider_adapter import ProviderRuntimeRegistry, MockProviderRuntimeAdapter
    from src.runtime.executor import VerifiedModelExecutor
    from src.economics.meter import UsageMeter
    from src.economics.pricing import PricingRegistry

    usage_meter = UsageMeter(PricingRegistry())
    budget_guard = BudgetGuard(repository=repo, usage_meter=usage_meter)

    prov_registry = ProviderRuntimeRegistry()
    prov_registry.register_adapter(
        MockProviderRuntimeAdapter(
            provider_name="antigravity",
            fail_with_error=ProviderTimeoutError("Provider socket timed out after 30s"),
        )
    )

    executor = VerifiedModelExecutor(
        budget_guard=budget_guard,
        provider_registry=prov_registry,
        usage_meter=usage_meter,
    )

    req = ModelExecutionRequest(
        project_id="timeout-proj",
        graph_version=1,
        run_id="RUN-TIMEOUT-1",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        category=TaskCategory.CODE_GENERATION,
        risk_level=RiskLevel.HIGH_RISK,
        prompt_text="Generate code",
    )

    with pytest.raises(ProviderTimeoutError):
        await executor.execute_request(req)

    # Verify reservation is in RECONCILIATION_REQUIRED
    reservations = repo.get_budget_reservations_for_project("timeout-proj")
    assert len(reservations) == 1
    assert reservations[0].status == BudgetReservationStatus.RECONCILIATION_REQUIRED


def test_cli_routing_status_with_records_and_json(clean_db):
    """Verifies CLI `aeo routing status` when records exist and with JSON flag."""
    db_mgr, db_file = clean_db
    runner = CliRunner()
    repo = PersistenceRepository(db_mgr)
    project = repo.create_project(Project(id="proj-route-test", name="Route Test Proj", root_path="/tmp/r", specification="Spec"))

    # Record routing decisions
    d1 = RoutingDecision(
        project_id=project.id,
        graph_version=1,
        task_id=None,
        run_id="RUN-1",
        category="CODE_GENERATION",
        risk_level="HIGH_RISK",
        selected_provider="antigravity",
        selected_model="primary-sdk",
        policy_version="v1.0.0",
        decision_reason="Routed CODE_GENERATION to primary provider",
    )
    repo.create_routing_decision(d1)

    # Human-readable status with records
    res = runner.invoke(cli, ["--db-path", db_file, "routing", "status", project.id])
    assert res.exit_code == 0
    assert "ROUTING DECISIONS AUDIT (1 records)" in res.output
    assert "Decision ID:    " in res.output

    # JSON status with records
    res_json = runner.invoke(cli, ["--db-path", db_file, "--json", "routing", "status", project.id])
    assert res_json.exit_code == 0
    data = json.loads(res_json.output)
    assert len(data) == 1
    assert data[0]["category"] == "CODE_GENERATION"


def test_budget_mutation_validation_and_errors(clean_db):
    """Verifies validation errors on budget mutations."""
    db_mgr, db_file = clean_db
    repo = PersistenceRepository(db_mgr)
    guard = BudgetGuard(repository=repo)
    repo.create_project(Project(id="mut-err-proj", name="Mut Error Proj", root_path="/tmp/e", specification="Spec"))

    # Missing operator
    with pytest.raises(Exception):
        guard.mutate_budget_limit(project_id="mut-err-proj", operator_id="", new_max_spend_usd=100.0, reason="Valid reason")

    # Missing reason
    with pytest.raises(Exception):
        guard.mutate_budget_limit(project_id="mut-err-proj", operator_id="admin", new_max_spend_usd=100.0, reason="")

    # Negative spend
    with pytest.raises(ValueError):
        guard.mutate_budget_limit(project_id="mut-err-proj", operator_id="admin", new_max_spend_usd=-10.0, reason="Valid reason")

    # Negative tokens
    with pytest.raises(ValueError):
        guard.mutate_budget_limit(project_id="mut-err-proj", operator_id="admin", new_max_spend_usd=100.0, new_max_tokens=-500, reason="Valid reason")


def test_cli_intelligence_report_with_data(clean_db):
    """Verifies CLI `aeo intelligence report` with populated invocation history."""
    db_mgr, db_file = clean_db
    runner = CliRunner()
    repo = PersistenceRepository(db_mgr)
    project = repo.create_project(Project(id="intel-proj", name="Intel Proj", root_path="/tmp/i", specification="Spec"))

    from src.economics.models import ModelInvocationRecord
    from src.budgets.models import MetricOrigin
    inv = ModelInvocationRecord(
        id="INV-INTEL-1",
        project_id=project.id,
        graph_version=1,
        task_id=None,
        run_id="RUN-1",
        provider="antigravity",
        model="primary-sdk",
        category="CODE_GENERATION",
        input_tokens=500,
        output_tokens=200,
        estimated_cost_usd=0.015,
        actual_cost_usd=0.015,
        latency_ms=120.0,
        metric_origin=MetricOrigin.PROVIDER_REPORTED,
        pricing_schedule_version="v1.0.0",
        routing_policy_version="v1.0.0",
    )
    repo.create_model_invocation(inv)

    res = runner.invoke(
        cli,
        [
            "--db-path", db_file,
            "intelligence", "report", project.id,
            "--min-obs", "1",
            "--policy-version", "v1.0.0",
        ],
    )
    assert res.exit_code == 0
    assert "EXECUTION INTELLIGENCE & OPTIMIZATION REPORT" in res.output
    assert "PROVIDER PERFORMANCE STATISTICS:" in res.output
    assert "CATEGORY EXECUTION ECONOMICS & RELIABILITY:" in res.output


@pytest.mark.asyncio
async def test_inline_python_c_causes_graph_paused_security_violation(clean_db, tmp_path):
    """Proves that a task with prohibited inline python -c transitions the graph to PAUSED with a policy violation reason."""
    from src.scheduler.models import GraphExecutionStatus
    db_mgr, db_file = clean_db
    workspace_dir = str(tmp_path / "workspace_paused_test")
    os.makedirs(workspace_dir, exist_ok=True)

    runtime = MockAgentRuntime()
    sample_plan = ProposedPlan(
        summary="Plan with prohibited inline command",
        tasks=[
            ProposedTask(
                id="TASK-SEC-BLOCKED",
                title="Prohibited Task",
                description="Attempts inline execution",
                objective="Security boundary check",
                acceptance_criteria=["Cannot bypass confinement"],
                verification_commands=["pytest tests/"],
            ),
        ],
        dependencies=[],
    )
    planner = MockPlannerProvider()
    planner.enqueue_response(sample_plan.model_dump_json())

    service, _ = build_orchestrator_service(
        db_path=db_file,
        planner_provider=planner,
        runtime=runtime,
        override_operator_id="principal-architect",
    )

    project = service.create_project(
        name="Security Policy Test",
        root_path=workspace_dir,
        specification="Verify policy violation triggers PAUSED state.",
    )
    await service.generate_plan(project_id=project.id)
    review_pres = service.get_plan_review(project.id)
    service.approve_plan(
        project_id=project.id,
        expected_content_hash=review_pres.content_hash,
        notes="Approved for policy test",
    )

    # Inject prohibited inline command after planning to test runtime/verification confinement
    import json as _json
    with service.repository.db.transaction() as _conn:
        _conn.execute(
            "UPDATE tasks SET verification_commands_json = ? WHERE id = ?",
            (_json.dumps(["python -c 'print(\"should be blocked\")'"]), "TASK-SEC-BLOCKED"),
        )

    exec_result = await service.execute_project(project_id=project.id, workspace_path=workspace_dir)
    assert exec_result.status == GraphExecutionStatus.PAUSED
    assert "TASK-SEC-BLOCKED" in exec_result.tasks_paused
    assert "Security / policy violation encountered" in (exec_result.reason or "")


