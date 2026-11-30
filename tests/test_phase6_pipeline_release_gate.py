"""Comprehensive Integration Tests for TASK-6.4: Extended Lifecycle Documentation, Multi-Task Pipeline & Release Gate."""

import asyncio
import json
from pathlib import Path
import tempfile
from typing import Any
import pytest

from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.tasks.models import Task, TaskStatus, TaskPriority
from src.tasks.graph import TaskGraph, GraphStatus, TaskDependency
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationResult, VerificationStatus, VerificationCommandResult
from src.economics.budget_guard import BudgetGuard
from src.budgets.models import ExecutionBudget, MetricOrigin
from src.economics.models import BudgetReservationStatus
from src.routing.router import ModelRouter
from src.routing.models import TaskCategory, RiskLevel, RoutingDecision
from src.runtime.executor import VerifiedModelExecutor
from src.runtime.provider_adapter import ProviderRuntimeAdapter
from src.runtime.provider_models import ModelExecutionRequest, ModelExecutionResult
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.scheduler.graph_scheduler import GraphExecutionScheduler
from src.documentation.engine import LivingDocumentationEngine
from src.documentation.verifier import DocumentationVerifier
from src.documentation.models import DocumentationClass, ReleaseGateStatus
from src.documentation.release_gate import ReleaseVerificationGate
from src.service.orchestrator import OrchestratorService
from src.review.service import PlanReviewService
from src.review.identity import LocalOperatorIdentityProvider
from src.diagnostics.classifier import FailureClass
from src.diagnostics.models import FailureRecord, DiagnosticDetail


@pytest.fixture
def temp_workspace():
    with tempfile.TemporaryDirectory() as td:
        yield Path(td)


@pytest.fixture
def persistence_repo():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        db_path = Path(td) / "test_orchestrator.db"
        db = DatabaseManager(str(db_path))
        repo = PersistenceRepository(db)
        yield repo


# =============================================================================
# 1. EXTENDED LIFECYCLE DOCUMENTATION SCAFFOLDING TESTS
# =============================================================================

def test_changelog_scaffold_grounding(persistence_repo, temp_workspace):
    """Verifies CHANGELOG.md is derived from completed task records and handles empty state."""
    doc_engine = LivingDocumentationEngine(repository=persistence_repo)

    proj = persistence_repo.create_project(
        Project(id="proj-cl", name="Changelog Proj", root_path=str(temp_workspace), specification="Building changelog test")
    )
    graph = TaskGraph(id="g-cl", project_id=proj.id, version=1, status=GraphStatus.ACTIVE)
    persistence_repo.save_graph(graph)

    # Empty changelog
    empty_cl = doc_engine.generate_scaffold(DocumentationClass.CHANGELOG, temp_workspace, proj.name, proj.specification, project_id=proj.id)
    assert "No completed tasks or release entries recorded in project history." in empty_cl

    # Add completed tasks
    t1 = Task(
        id="T1",
        project_id=proj.id,
        graph_version=1,
        title="Setup database migrations",
        description="Created SQLite schema v7",
        status=TaskStatus.COMPLETED,
        metadata={"evidence_hash": "a1b2c3d4e5f6g7h8i9j0"},
    )
    t2 = Task(
        id="T2",
        project_id=proj.id,
        graph_version=1,
        title="Implement authentication API",
        description="Added JWT route",
        status=TaskStatus.COMPLETED,
        metadata={"evidence_hash": "fedcba9876543210"},
    )
    persistence_repo.create_task(t1)
    persistence_repo.create_task(t2)

    cl = doc_engine.generate_scaffold(DocumentationClass.CHANGELOG, temp_workspace, proj.name, proj.specification, project_id=proj.id)
    assert "### Completed Engineering Tasks" in cl
    assert "- **Task `T1`**: Setup database migrations" in cl
    assert "- **Task `T2`**: Implement authentication API" in cl
    assert "a1b2c3d4e5f6g7h8" in cl


def test_adr_scaffold_grounding(persistence_repo, temp_workspace):
    """Verifies ADR is grounded in model routing and architectural decision records."""
    doc_engine = LivingDocumentationEngine(repository=persistence_repo)

    proj = persistence_repo.create_project(
        Project(id="proj-adr", name="ADR Proj", root_path=str(temp_workspace), specification="Architecture testing")
    )
    graph = TaskGraph(id="g-adr", project_id=proj.id, version=1, status=GraphStatus.ACTIVE)
    persistence_repo.save_graph(graph)
    t_sec = Task(id="T-SEC", project_id=proj.id, graph_version=1, title="Security Decision Task")
    persistence_repo.create_task(t_sec)

    # Empty ADR
    empty_adr = doc_engine.generate_scaffold(DocumentationClass.ADR, temp_workspace, proj.name, proj.specification, project_id=proj.id)
    assert "# ADR-001: Architecture & Technology Selection for ADR Proj" in empty_adr
    assert "No automated model routing decisions recorded." in empty_adr

    # Add routing decision history
    r_dec = RoutingDecision(
        project_id=proj.id,
        graph_version=1,
        task_id="T-SEC",
        category=TaskCategory.SECURITY_DECISION.value,
        risk_level=RiskLevel.HIGH_RISK.value,
        selected_provider="antigravity",
        selected_model="primary-sdk",
        decision_reason="Routed SECURITY_DECISION to primary provider",
    )
    persistence_repo.create_routing_decision(r_dec)

    adr = doc_engine.generate_scaffold(DocumentationClass.ADR, temp_workspace, proj.name, proj.specification, project_id=proj.id)
    assert "### Model Routing Decisions" in adr
    assert "Routed task category `SECURITY_DECISION` to `antigravity`" in adr


def test_deployment_scaffold_grounding(persistence_repo, temp_workspace):
    """Verifies DEPLOYMENT.md identifies discovered Dockerfile, compose, and dependencies."""
    doc_engine = LivingDocumentationEngine(repository=persistence_repo)

    # 1. No deployment manifests
    no_deploy = doc_engine.generate_scaffold(DocumentationClass.DEPLOYMENT_GUIDE, temp_workspace, "Deploy App", "Deploy spec")
    assert "No container or deployment manifests (Dockerfile, docker-compose, CI/CD) discovered in workspace." in no_deploy

    # 2. Add Dockerfile and docker-compose.yml and requirements.txt
    (temp_workspace / "Dockerfile").write_text("FROM python:3.11-slim\n", encoding="utf-8")
    (temp_workspace / "docker-compose.yml").write_text("version: '3.8'\n", encoding="utf-8")
    (temp_workspace / "requirements.txt").write_text("fastapi>=0.100.0\nuvicorn>=0.22.0\n", encoding="utf-8")

    deploy_with_manifests = doc_engine.generate_scaffold(DocumentationClass.DEPLOYMENT_GUIDE, temp_workspace, "Deploy App", "Deploy spec")
    assert "Dockerfile" in deploy_with_manifests
    assert "docker-compose.yml" in deploy_with_manifests
    assert "fastapi" in deploy_with_manifests


def test_security_and_contributing_scaffolding(persistence_repo, temp_workspace):
    """Verifies SECURITY.md and CONTRIBUTING.md scaffolds document active controls and developer instructions."""
    doc_engine = LivingDocumentationEngine(repository=persistence_repo)

    sec = doc_engine.generate_scaffold(DocumentationClass.SECURITY, temp_workspace, "Secure App", "Security testing")
    assert "Workspace Boundary Confinement" in sec
    assert "Secret & Credential Redaction" in sec
    assert "Sandbox Command Whitelisting" in sec

    contrib = doc_engine.generate_scaffold(DocumentationClass.CONTRIBUTING, temp_workspace, "Contrib App", "Contrib testing")
    assert "pytest tests/" in contrib
    assert "Pull requests must satisfy statement coverage thresholds." in contrib


def test_troubleshooting_scaffold_grounding(persistence_repo, temp_workspace):
    """Verifies TROUBLESHOOTING.md includes failure classifications and project failure records."""
    doc_engine = LivingDocumentationEngine(repository=persistence_repo)

    proj = persistence_repo.create_project(
        Project(id="proj-tb", name="TB Proj", root_path=str(temp_workspace), specification="Troubleshooting test")
    )
    graph = TaskGraph(id="g-tb", project_id=proj.id, version=1, status=GraphStatus.ACTIVE)
    persistence_repo.save_graph(graph)
    t_fail = Task(id="T-FAIL-01", project_id=proj.id, graph_version=1, title="Failing Task")
    persistence_repo.create_task(t_fail)

    # Empty troubleshooting
    tb_clean = doc_engine.generate_scaffold(DocumentationClass.TROUBLESHOOTING, temp_workspace, proj.name, proj.specification, project_id=proj.id)
    assert "### 1. `VERIFICATION_FAILED`" in tb_clean
    assert "BUDGET_EXCEEDED" in tb_clean

    # Add failure record
    fail_rec = FailureRecord(
        project_id=proj.id,
        graph_version=1,
        task_id="T-FAIL-01",
        failure_class=FailureClass.CLASS_A_REPAIRABLE,
        classification_reason="Unit test failed on assertion",
    )
    persistence_repo.create_failure_record(fail_rec)

    tb_with_failures = doc_engine.generate_scaffold(DocumentationClass.TROUBLESHOOTING, temp_workspace, proj.name, proj.specification, project_id=proj.id)
    assert "## Recorded Project Failures" in tb_with_failures
    assert "**Task `T-FAIL-01`** (`CLASS_A_REPAIRABLE`)" in tb_with_failures


# =============================================================================
# 2. RELEASE VERIFICATION GATE TESTS
# =============================================================================

def test_release_gate_blocked_on_nonexistent_project(persistence_repo, temp_workspace):
    """Verifies ReleaseVerificationGate returns BLOCKED when project does not exist."""
    gate = ReleaseVerificationGate(repository=persistence_repo)
    report = gate.evaluate(project_id="non-existent-proj", graph_version=1, workspace_path=temp_workspace)
    assert report.status == ReleaseGateStatus.BLOCKED
    assert "Project 'non-existent-proj' does not exist" in report.checks[0].message
    assert report.evidence_hash != ""


def test_release_gate_fails_on_incomplete_tasks(persistence_repo, temp_workspace):
    """Verifies ReleaseVerificationGate returns FAIL when tasks are not all COMPLETED."""
    gate = ReleaseVerificationGate(repository=persistence_repo)

    proj = persistence_repo.create_project(
        Project(id="proj-gate", name="Gate Proj", root_path=str(temp_workspace), specification="Gate test")
    )
    graph = TaskGraph(id="g-gate", project_id=proj.id, version=1, status=GraphStatus.ACTIVE)
    persistence_repo.save_graph(graph)

    t1 = Task(id="T1", project_id=proj.id, graph_version=1, title="Task 1", status=TaskStatus.COMPLETED)
    t2 = Task(id="T2", project_id=proj.id, graph_version=1, title="Task 2", status=TaskStatus.PENDING)
    persistence_repo.create_task(t1)
    persistence_repo.create_task(t2)

    report = gate.evaluate(project_id=proj.id, graph_version=1, workspace_path=temp_workspace)
    assert report.status == ReleaseGateStatus.FAIL
    check_tg = next(c for c in report.checks if c.name == "task_graph_completion")
    assert check_tg.passed is False
    assert "1 task(s) not completed" in check_tg.message


def test_release_gate_passes_on_fully_verified_project(persistence_repo, temp_workspace):
    """Verifies ReleaseVerificationGate returns PASS when all tasks are completed, verified, and audited."""
    gate = ReleaseVerificationGate(repository=persistence_repo)

    proj = persistence_repo.create_project(
        Project(id="proj-pass", name="Passed Proj", root_path=str(temp_workspace), specification="Gate test pass")
    )
    graph = TaskGraph(id="g-pass", project_id=proj.id, version=1, status=GraphStatus.ACTIVE)
    persistence_repo.save_graph(graph)

    # Completed task with verification hash
    t1 = Task(
        id="T1",
        project_id=proj.id,
        graph_version=1,
        title="Task 1",
        status=TaskStatus.COMPLETED,
        metadata={"evidence_hash": "hash1234567890"},
    )
    persistence_repo.create_task(t1)

    # Create README in workspace
    (temp_workspace / "README.md").write_text("# Passed Proj\n\nAll verified.", encoding="utf-8")

    # Run doc audit
    doc_engine = LivingDocumentationEngine(repository=persistence_repo)
    doc_engine.audit_and_persist(temp_workspace, proj.id, graph_version=1)

    # Create budget within limits
    persistence_repo.create_budget(
        ExecutionBudget(
            project_id=proj.id,
            max_model_spend_usd=10.0,
            max_attempts=10,
            attempts_consumed=1,
        )
    )

    report = gate.evaluate(project_id=proj.id, graph_version=1, workspace_path=temp_workspace)
    assert report.status == ReleaseGateStatus.PASS
    assert all(c.passed for c in report.checks)
    assert "RELEASE AUTHORIZED" in report.summary


def test_release_gate_fails_on_doc_errors(persistence_repo, temp_workspace):
    """Verifies ReleaseVerificationGate returns FAIL when latest documentation audit has ground-truth errors."""
    gate = ReleaseVerificationGate(repository=persistence_repo)

    proj = persistence_repo.create_project(
        Project(id="proj-docfail", name="Doc Fail Proj", root_path=str(temp_workspace), specification="Doc fail test")
    )
    graph = TaskGraph(id="g-docfail", project_id=proj.id, version=1, status=GraphStatus.ACTIVE)
    persistence_repo.save_graph(graph)

    t1 = Task(
        id="T1",
        project_id=proj.id,
        graph_version=1,
        title="Task 1",
        status=TaskStatus.COMPLETED,
        metadata={"evidence_hash": "hash1234567890"},
    )
    persistence_repo.create_task(t1)

    # Create README with broken relative file link that fails verification
    (temp_workspace / "README.md").write_text(
        "# Broken Proj\n\nSee [Missing Component](non_existent_module.py) for details.\n",
        encoding="utf-8",
    )

    doc_engine = LivingDocumentationEngine(repository=persistence_repo)
    doc_engine.audit_and_persist(temp_workspace, proj.id, graph_version=1)

    report = gate.evaluate(project_id=proj.id, graph_version=1, workspace_path=temp_workspace)
    assert report.status == ReleaseGateStatus.FAIL
    doc_check = next(c for c in report.checks if c.name == "documentation_audit")
    assert doc_check.passed is False
    assert "error(s)" in doc_check.message


# =============================================================================
# 3. END-TO-END MULTI-TASK PIPELINE & RELEASE GATE VERIFICATION
# =============================================================================

@pytest.mark.asyncio
async def test_full_pipeline_multi_task_with_repair_and_release_gate(persistence_repo, temp_workspace):
    """Complete end-to-end multi-task execution loop with deterministic repair turn and release gate verification."""
    from src.checkpoints.manager import CheckpointManager
    from src.checkpoints.recovery import ThreeTierRecoveryEngine
    from src.runtime.interface import AgentRuntime
    from src.runtime.models import AgentExecutionResult, RuntimeStatus
    from src.scheduler.models import GraphExecutionStatus

    # 1. Initialize project
    proj = persistence_repo.create_project(
        Project(
            id="proj-pipeline",
            name="Autonomous Pipeline App",
            root_path=str(temp_workspace),
            specification="Build multi-task application with automated verification and living documentation.",
        )
    )

    # 2. Build task graph with dependencies: T1 -> T2
    (temp_workspace / "test_add.py").write_text(
        "import sys\nsys.path.insert(0, '.')\nfrom calculator import add\nassert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    (temp_workspace / "test_mult.py").write_text(
        "import sys\nsys.path.insert(0, '.')\nfrom calculator import multiply\nassert multiply(3, 4) == 12\n",
        encoding="utf-8",
    )

    graph = TaskGraph(id="g-pipeline", project_id=proj.id, version=1, status=GraphStatus.DRAFT)
    t1 = Task(
        id="task_1",
        project_id=proj.id,
        graph_version=1,
        title="Implement Calculator Core",
        description="Write calculator.py with add function",
        priority=TaskPriority.HIGH,
        status=TaskStatus.PENDING,
        verification_commands=["python test_add.py"],
    )
    t2 = Task(
        id="task_2",
        project_id=proj.id,
        graph_version=1,
        title="Implement Calculator Multiplier",
        description="Write multiply function in calculator.py",
        priority=TaskPriority.MEDIUM,
        status=TaskStatus.PENDING,
        verification_commands=["python test_mult.py"],
    )
    graph.add_task(t1)
    graph.add_task(t2)
    graph.add_dependency("task_2", "task_1")
    persistence_repo.save_graph(graph)

    # 3. Plan Review & Human Approval
    review_service = PlanReviewService(repo=persistence_repo, identity_provider=LocalOperatorIdentityProvider())
    presentation = review_service.present_plan(proj.id, 1)
    review_service.approve_plan(proj.id, 1, expected_content_hash=presentation.content_hash, notes="Approved for autonomous execution")

    active_graph = persistence_repo.get_graph(proj.id, 1)
    assert active_graph.status == GraphStatus.APPROVED

    # 4. Set up mock provider runtime that performs deterministic code modifications
    class DynamicCodingProvider(ProviderRuntimeAdapter, AgentRuntime):
        def __init__(self):
            super().__init__()
            self.task_attempts = {}

        @property
        def provider_name(self) -> str:
            return "antigravity"

        async def initialize(self, config=None) -> None:
            pass

        async def cancel(self) -> None:
            pass

        async def close(self) -> None:
            pass

        async def check_health(self):
            from src.routing.models import ProviderHealth
            return ProviderHealth(provider="antigravity", model="primary-sdk", is_available=True)

        async def execute(self, request: ModelExecutionRequest) -> ModelExecutionResult:
            tid = request.task_id or ""
            ws = Path(request.workspace_path or "")
            self.task_attempts[tid] = self.task_attempts.get(tid, 0) + 1
            attempt = self.task_attempts[tid]

            if tid == "task_1":
                # First attempt creates faulty code to trigger deterministic repair turn
                if attempt == 1:
                    (ws / "calculator.py").write_text("def add(a, b):\n    return a - b  # Faulty\n", encoding="utf-8")
                else:
                    (ws / "calculator.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            elif tid == "task_2":
                # Appends multiply function
                existing = (ws / "calculator.py").read_text(encoding="utf-8") if (ws / "calculator.py").exists() else ""
                (ws / "calculator.py").write_text(existing + "\ndef multiply(a, b):\n    return a * b\n", encoding="utf-8")

            return ModelExecutionResult(
                provider="antigravity",
                model="primary-sdk",
                category="CODE_GENERATION",
                text_output="Code written",
                is_success=True,
                input_tokens=50,
                output_tokens=50,
                token_usage_origin=MetricOrigin.DIRECTLY_MEASURED,
            )

        async def execute_task(self, prompt: str, workspace_path: str, timeout_seconds: float | None = None, extra_options: dict[str, Any] | None = None, event_callback: Any = None) -> AgentExecutionResult:
            tid = "task_1" if ("task_1" in prompt or "Calculator Core" in prompt) else "task_2"
            self.task_attempts[tid] = self.task_attempts.get(tid, 0) + 1
            attempt = self.task_attempts[tid]
            ws = Path(workspace_path)

            if tid == "task_1":
                if attempt == 1:
                    (ws / "calculator.py").write_text("def add(a, b):\n    return a - b  # Faulty\n", encoding="utf-8")
                else:
                    (ws / "calculator.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            elif tid == "task_2":
                existing = (ws / "calculator.py").read_text(encoding="utf-8") if (ws / "calculator.py").exists() else ""
                (ws / "calculator.py").write_text(existing + "\ndef multiply(a, b):\n    return a * b\n", encoding="utf-8")

            return AgentExecutionResult(
                status=RuntimeStatus.COMPLETED,
                text_output="Code written",
                total_tokens=100,
                prompt_tokens=50,
                candidates_tokens=50,
            )

    from src.runtime.provider_adapter import ProviderRuntimeRegistry

    provider_adapter = DynamicCodingProvider()
    provider_registry = ProviderRuntimeRegistry()
    provider_registry.register_adapter(provider_adapter)
    budget_guard = BudgetGuard(repository=persistence_repo)
    model_router = ModelRouter()
    model_executor = VerifiedModelExecutor(
        budget_guard=budget_guard,
        provider_registry=provider_registry,
    )
    verification_engine = VerificationEngine()
    chk_manager = CheckpointManager(repository=persistence_repo)
    rec_engine = ThreeTierRecoveryEngine(repository=persistence_repo)
    doc_verifier = DocumentationVerifier(verification_engine=verification_engine)
    doc_engine = LivingDocumentationEngine(
        repository=persistence_repo,
        verifier=doc_verifier,
    )

    single_task_loop = SingleTaskExecutionLoop(
        repository=persistence_repo,
        runtime=provider_adapter,
        verification_engine=verification_engine,
        checkpoint_manager=chk_manager,
        model_router=model_router,
        model_executor=model_executor,
    )

    scheduler = GraphExecutionScheduler(
        repository=persistence_repo,
        runtime=provider_adapter,
        verification_engine=verification_engine,
        checkpoint_manager=chk_manager,
        recovery_engine=rec_engine,
        single_task_loop=single_task_loop,
        model_router=model_router,
        model_executor=model_executor,
    )

    # 5. Initialize project budget
    persistence_repo.create_budget(
        ExecutionBudget(
            project_id=proj.id,
            max_model_spend_usd=10.0,
            max_attempts=10,
        )
    )

    # 6. Execute full task graph
    exec_result = await scheduler.run_graph(
        project_id=proj.id,
        version=1,
        workspace_path=str(temp_workspace),
    )

    # Verify task 1 and task 2 completed
    assert exec_result.status == GraphExecutionStatus.COMPLETED
    assert "task_1" in exec_result.tasks_completed
    assert "task_2" in exec_result.tasks_completed

    # Verify calculator.py contains working functions
    calc_code = (temp_workspace / "calculator.py").read_text(encoding="utf-8")
    assert "def add(a, b):" in calc_code
    assert "def multiply(a, b):" in calc_code

    # 7. Generate Living Documentation (README, CHANGELOG, ADR, DEPLOYMENT, SECURITY)
    readme_content = doc_engine.generate_scaffold(DocumentationClass.README, temp_workspace, proj.name, proj.specification, project_id=proj.id)
    (temp_workspace / "README.md").write_text(readme_content, encoding="utf-8")

    cl_content = doc_engine.generate_scaffold(DocumentationClass.CHANGELOG, temp_workspace, proj.name, proj.specification, project_id=proj.id)
    (temp_workspace / "CHANGELOG.md").write_text(cl_content, encoding="utf-8")

    adr_content = doc_engine.generate_scaffold(DocumentationClass.ADR, temp_workspace, proj.name, proj.specification, project_id=proj.id)
    (temp_workspace / "ADR.md").write_text(adr_content, encoding="utf-8")

    # Run Living Documentation Audit
    doc_report = doc_engine.audit_and_persist(temp_workspace, proj.id, graph_version=1)
    assert doc_report.is_valid is True
    assert doc_report.errors_count == 0

    # 8. Run Release Verification Gate
    release_gate = ReleaseVerificationGate(repository=persistence_repo, verifier=doc_verifier)
    release_report = release_gate.evaluate(proj.id, graph_version=1, workspace_path=temp_workspace)

    assert release_report.status == ReleaseGateStatus.PASS
    assert "RELEASE AUTHORIZED" in release_report.summary
    assert release_report.evidence_hash != ""


# =============================================================================
# 4. CLI RELEASE GATE INTEGRATION TESTS
# =============================================================================

def test_cli_release_gate_command(temp_workspace):
    """Verifies that `aeo doc release-gate` command executes and outputs structured report."""
    from click.testing import CliRunner
    from src.cli.main import cli

    runner = CliRunner()
    db_path = str(temp_workspace / "cli_gate.db")

    # 1. Initialize project
    init_res = runner.invoke(
        cli,
        ["--db-path", db_path, "--json", "init", "-n", "CLI Gate App", "-p", str(temp_workspace), "-s", "Testing CLI release gate"],
    )
    assert init_res.exit_code == 0
    proj_id = json.loads(init_res.output)["id"]

    # 2. Run release gate on newly initialized project (will FAIL or BLOCK because no tasks exist)
    gate_res = runner.invoke(cli, ["--db-path", db_path, "doc", "release-gate", proj_id])
    assert gate_res.exit_code == 1  # Exit code 1 on non-PASS
    assert "RELEASE VERIFICATION GATE REPORT" in gate_res.output

    # 3. Run with --json
    gate_json = runner.invoke(cli, ["--db-path", db_path, "--json", "doc", "release-gate", proj_id])
    assert gate_json.exit_code == 1
    data = json.loads(gate_json.output)
    assert data["project_id"] == proj_id
    assert data["status"] in ("FAIL", "BLOCKED")
