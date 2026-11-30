"""Comprehensive unit & integration tests for budget-aware task admission, model rescue, and safe pivot."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.budgets.models import ExecutionBudget
from src.checkpoints.manager import CheckpointManager
from src.economics.budget_guard import BudgetGuard
from src.economics.estimator import (
    AdmissionVerdict,
    BudgetStrategy,
    TaskCostEstimator,
)
from src.economics.models import InsufficientBudgetError, ModelInvocationRecord
from src.observability.events import OrchestrationEvent, OrchestrationEventType
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.routing.models import TaskCategory
from src.routing.policy import RoutingPolicyRegistry
from src.runtime.interface import AgentRuntime
from src.runtime.models import AgentExecutionResult, RuntimeConfig, RuntimeStatus
from src.scheduler.graph_scheduler import GraphExecutionScheduler
from src.scheduler.models import GraphExecutionStatus
from src.service.orchestrator import OrchestratorService
from src.tasks.graph import GraphStatus, TaskGraph
from src.tasks.models import Task, TaskPriority, TaskStatus
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationResult, VerificationSpec, VerificationStatus


class _RecordingRuntime(AgentRuntime):
    def __init__(self, executed: list[str] | None = None) -> None:
        self.executed = executed if executed is not None else []

    async def initialize(self, config: RuntimeConfig) -> None:
        return None

    async def execute_task(self, prompt: str, workspace_path: str, timeout_seconds: float | None = None, **kwargs):
        # Extract task ID hint from prompt
        for line in prompt.splitlines():
            if "TASK-" in line:
                self.executed.append(line.strip())
                break
        else:
            self.executed.append("task")
        return AgentExecutionResult(status=RuntimeStatus.COMPLETED, text_output="ok", total_tokens=150)

    async def cancel(self) -> None:
        return None

    async def close(self) -> None:
        return None


class _PassVerificationEngine(VerificationEngine):
    def __init__(self) -> None:
        super().__init__()

    async def execute_verification(self, task_id: str, spec: VerificationSpec, **kwargs):
        return VerificationResult(
            task_id=task_id,
            run_id=kwargs.get("run_id"),
            status=VerificationStatus.PASS,
            passed=True,
            command_results=[],
        )


def _setup_repo(tmp_path: Path, *, max_usd: float = 100.0, max_tokens: int = 10_000_000, budget_strategy: str = "downgrade_then_pivot"):
    db = DatabaseManager(db_path=str(tmp_path / "aeo_budget.db"))
    repo = PersistenceRepository(db)
    project = Project(
        id="proj-budget",
        name="BudgetTest",
        specification="Test budget-aware routing and safe pivot",
        root_path=str(tmp_path),
        metadata={"budget_strategy": budget_strategy},
    )
    repo.create_project(project)
    repo.create_budget(
        ExecutionBudget(
            project_id=project.id,
            max_model_spend_usd=max_usd,
            max_tokens_total=max_tokens,
        )
    )
    return db, repo, project


def test_budget_guard_token_cap_and_remaining_snapshot(tmp_path: Path) -> None:
    db, repo, project = _setup_repo(tmp_path, max_usd=50.0, max_tokens=5000)
    try:
        g = TaskGraph(project_id=project.id, version=1, status=GraphStatus.APPROVED)
        g.add_task(Task(id="TASK-000", project_id=project.id, graph_version=1, title="Baseline", acceptance_criteria=["ok"], verification_commands=["pytest"]))
        g.add_task(Task(id="TASK-001", project_id=project.id, graph_version=1, title="Next", acceptance_criteria=["ok"], verification_commands=["pytest"]))
        repo.create_graph(g)
        guard = BudgetGuard(repository=repo)
        repo.create_model_invocation(
            ModelInvocationRecord(
                project_id=project.id,
                graph_version=1,
                task_id="TASK-000",
                run_id="run-0",
                provider="gemini",
                model="gemini-3.1-flash-lite-preview",
                input_tokens=1500,
                output_tokens=1000,
                estimated_cost_usd=0.002,
                actual_cost_usd=0.002,
            )
        )

        snap = guard.get_remaining_budget(project.id, 1)
        assert snap.tokens_consumed == 2500
        assert snap.remaining_tokens == 2500
        assert snap.remaining_usd == pytest.approx(49.998, abs=1e-6)
        assert snap.is_exhausted is False

        # Request requiring >2500 remaining tokens must fail even though USD is abundant
        with pytest.raises(InsufficientBudgetError, match="token quota"):
            guard.request_reservation(
                project_id=project.id,
                graph_version=1,
                run_id="run-1",
                provider="gemini",
                model="gemini-3.1-flash-lite-preview",
                prompt_text="x " * 800,
                max_output_tokens=2600,
                task_id="TASK-001",
            )
    finally:
        db.close()


def test_estimator_complexity_multipliers_and_high_risk_no_downgrade(tmp_path: Path) -> None:
    db, repo, project = _setup_repo(tmp_path, max_usd=0.02, max_tokens=1_000_000)
    try:
        guard = BudgetGuard(repository=repo)
        estimator = TaskCostEstimator(pricing_registry=guard.pricing_registry)

        security_task = Task(
            id="TASK-SEC",
            project_id=project.id,
            title="Implement JWT auth security middleware and encryption guard",
            description="Architecture + database migration + secret token validation across all endpoints " * 3,
            priority=TaskPriority.CRITICAL,
            acceptance_criteria=["Auth rejects invalid tokens", "Secrets encrypted at rest"],
            verification_commands=["pytest -q tests/test_auth.py"],
        )
        diagnostic_task = Task(
            id="TASK-DIAG",
            project_id=project.id,
            title="Diagnostic triage summary for existing module logs",
            description="Analyze warning traces and extract summary notes for maintainers.",
            priority=TaskPriority.LOW,
            acceptance_criteria=["Summary produced"],
            verification_commands=["pytest -q"],
            metadata={"category": TaskCategory.DIAGNOSTIC_ANALYSIS.value},
        )

        rem = guard.get_remaining_budget(project.id)
        sec_decision = estimator.evaluate_admission(
            security_task, remaining=rem, strategy=BudgetStrategy.DOWNGRADE_THEN_PIVOT
        )
        assert sec_decision.verdict == AdmissionVerdict.BLOCKED_HIGH_RISK
        assert sec_decision.primary_estimate.allow_downgrade is False
        assert sec_decision.selected_provider is None
        assert sec_decision.shortfall_usd > 0

        diag_decision = estimator.evaluate_admission(
            diagnostic_task, remaining=rem, strategy=BudgetStrategy.DOWNGRADE_THEN_PIVOT
        )
        assert diag_decision.verdict == AdmissionVerdict.ADMIT_DOWNGRADED
        assert diag_decision.selected_provider in ("gemini", "google", "dahl", "ollama", "agy-cli", "gemini-cli")
        assert diag_decision.selected_estimate is not None
        assert diag_decision.selected_estimate.estimated_cost_usd <= rem.remaining_usd
    finally:
        db.close()


def test_scheduler_defers_heavy_tasks_pivots_to_fitting_doc_runs_audit_and_resumes(tmp_path: Path) -> None:
    db, repo, project = _setup_repo(tmp_path, max_usd=0.05, max_tokens=1_000_000)
    try:
        # Budget remaining is $0.05: heavy architecture/code task (~$0.25+ on primary) defers cleanly,
        # while a tiny EXTRACTION_SUMMARY doc task (~$0.008 on haiku / downgraded to flash-lite) executes!
        heavy_task = Task(
            id="TASK-HEAVY",
            project_id=project.id,
            graph_version=1,
            title="Implement distributed state architecture and database schema engine",
            description=("Implement full distributed consensus protocol, transactional persistence engine, "
                         "encryption layer, and multi-worker scheduler orchestration. ") * 5,
            priority=TaskPriority.HIGH,
            status=TaskStatus.READY,
            is_required=True,
            acceptance_criteria=["Consensus passes fault injection", "Migrations verified"],
            verification_commands=["pytest -q tests/test_engine.py"],
        )
        doc_task = Task(
            id="TASK-DOC",
            project_id=project.id,
            graph_version=1,
            title="Document summary and quickstart notes",
            description="Extract summary and usage examples for completed modules.",
            priority=TaskPriority.LOW,
            status=TaskStatus.READY,
            is_required=False,
            acceptance_criteria=["Quickstart guide exists"],
            verification_commands=["pytest -q"],
            metadata={"category": TaskCategory.EXTRACTION_SUMMARY.value},
        )
        graph = TaskGraph(project_id=project.id, version=1, status=GraphStatus.APPROVED)
        graph.add_task(heavy_task)
        graph.add_task(doc_task)
        repo.create_graph(graph)

        events: list[OrchestrationEvent] = []
        runtime = _RecordingRuntime()
        verifier = _PassVerificationEngine()
        chk = CheckpointManager(repository=repo)
        doc_engine = MagicMock()
        fake_report = MagicMock()
        fake_report.overall_status = MagicMock(value="PASSED")
        doc_engine.audit_and_persist.return_value = fake_report

        scheduler = GraphExecutionScheduler(
            repository=repo,
            runtime=runtime,
            verification_engine=verifier,
            checkpoint_manager=chk,
            event_listener=events.append,
            budget_guard=BudgetGuard(repository=repo),
            doc_engine=doc_engine,
        )

        result = asyncio.run(scheduler.run_graph(project.id, 1, str(tmp_path)))

        assert result.status == GraphExecutionStatus.PAUSED
        assert "TASK-DOC" in result.tasks_completed
        assert "TASK-HEAVY" in result.tasks_paused

        persisted_heavy = repo.get_task("TASK-HEAVY")
        persisted_doc = repo.get_task("TASK-DOC")
        assert persisted_heavy is not None and persisted_heavy.status == TaskStatus.PAUSED
        assert (persisted_heavy.metadata or {}).get("budget_deferred") is True
        assert float((persisted_heavy.metadata or {}).get("shortfall_usd", 0.0)) > 0.0
        assert persisted_doc is not None and persisted_doc.status == TaskStatus.COMPLETED

        pivot_actions = [
            e.payload.get("action")
            for e in events
            if e.event_type == OrchestrationEventType.BUDGET_PIVOT
        ]
        assert "DEFER_TASK" in pivot_actions
        assert "DOC_AUDIT_FALLBACK" in pivot_actions
        doc_engine.audit_and_persist.assert_called_once()
        _, kwargs = doc_engine.audit_and_persist.call_args
        assert kwargs.get("execute_snippets") is False

        # Top up budget and resume via OrchestratorService -> deferred TASK-HEAVY unpauses and completes!
        BudgetGuard(repository=repo).mutate_budget_limit(
            project_id=project.id,
            operator_id="op-1",
            new_max_spend_usd=25.0,
            new_max_tokens=10_000_000,
            reason="Operator topped up budget after pivot",
        )
        svc = OrchestratorService(
            repository=repo,
            planning_engine=MagicMock(),
            review_service=MagicMock(),
            scheduler=scheduler,
            budget_guard=BudgetGuard(repository=repo),
            doc_engine=doc_engine,
        )
        resumed = asyncio.run(svc.resume_project(project.id, 1, workspace_path=str(tmp_path)))
        assert resumed.status == GraphExecutionStatus.COMPLETED
        assert "TASK-HEAVY" in resumed.tasks_completed
        reloaded_heavy = repo.get_task("TASK-HEAVY")
        assert reloaded_heavy is not None
        assert reloaded_heavy.status == TaskStatus.COMPLETED
        assert "budget_deferred" not in (reloaded_heavy.metadata or {})
    finally:
        db.close()


def test_strict_halt_strategy_stops_without_pivoting(tmp_path: Path) -> None:
    db, repo, project = _setup_repo(tmp_path, max_usd=0.01, budget_strategy="strict_halt")
    try:
        heavy_task = Task(
            id="TASK-A",
            project_id=project.id,
            graph_version=1,
            title="Implement core module",
            description="Implement complex engine.",
            priority=TaskPriority.HIGH,
            status=TaskStatus.READY,
            acceptance_criteria=["Works"],
            verification_commands=["pytest -q"],
        )
        small_task = Task(
            id="TASK-B",
            project_id=project.id,
            graph_version=1,
            title="Extract summary",
            description="Extract summary",
            priority=TaskPriority.LOW,
            status=TaskStatus.READY,
            metadata={"category": TaskCategory.EXTRACTION_SUMMARY.value},
            acceptance_criteria=["Done"],
            verification_commands=["pytest -q"],
        )
        graph = TaskGraph(project_id=project.id, version=1, status=GraphStatus.APPROVED)
        graph.add_task(heavy_task)
        graph.add_task(small_task)
        repo.create_graph(graph)

        runtime = _RecordingRuntime()
        scheduler = GraphExecutionScheduler(
            repository=repo,
            runtime=runtime,
            verification_engine=_PassVerificationEngine(),
            checkpoint_manager=CheckpointManager(repository=repo),
            budget_guard=BudgetGuard(repository=repo),
        )
        result = asyncio.run(scheduler.run_graph(project.id, 1, str(tmp_path)))
        assert result.status == GraphExecutionStatus.PAUSED
        assert result.tasks_completed == []
        assert runtime.executed == []
    finally:
        db.close()


def test_api_admission_preview_budget_strategy_and_morning_dossier(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient
    from src.ui_server.app import create_ui_app

    repo_dir = tmp_path / "repo_api"
    repo_dir.mkdir()
    (repo_dir / "README.md").write_text("# Sample Repo\n", encoding="utf-8")
    db_file = tmp_path / "aeo_api.db"
    env_file = tmp_path / ".env"
    models_cfg = tmp_path / "models.json"
    env_file.write_text("AEO_RUNTIME=local\n", encoding="utf-8")
    monkeypatch.setenv("AEO_MODELS_CONFIG", str(models_cfg))

    app = create_ui_app(db_path=str(db_file), env_path=str(env_file))
    client = TestClient(app)

    create_res = client.post(
        "/api/projects",
        json={
            "name": "Budget API Test",
            "root_path": str(repo_dir),
            "specification": "Build resilient service with budget controls.",
            "budget_strategy": "downgrade_then_pivot",
        },
    )
    assert create_res.status_code == 201
    pid = create_res.json()["project"]["project_id"]

    db = DatabaseManager(db_path=str(db_file))
    try:
        repo = PersistenceRepository(db)
        repo.create_budget(ExecutionBudget(project_id=pid, max_model_spend_usd=0.05, max_tokens_total=500000))
        g = TaskGraph(project_id=pid, version=1, status=GraphStatus.APPROVED)
        g.add_task(
            Task(
                id="TASK-CORE",
                project_id=pid,
                graph_version=1,
                title="Implement auth security engine",
                description="Implement auth security engine and migrations " * 4,
                priority=TaskPriority.CRITICAL,
                status=TaskStatus.PAUSED,
                acceptance_criteria=["Auth passed"],
                verification_commands=["pytest -q"],
                metadata={
                    "budget_deferred": True,
                    "deferred_reason": "Primary exceeds $0.05",
                    "shortfall_usd": 0.14,
                    "shortfall_tokens": 2000,
                },
            )
        )
        g.add_task(
            Task(
                id="TASK-SMALL",
                project_id=pid,
                graph_version=1,
                title="Extract summary documentation",
                description="Extract summary notes",
                priority=TaskPriority.LOW,
                status=TaskStatus.READY,
                is_required=False,
                acceptance_criteria=["Doc summary exists"],
                verification_commands=["pytest -q"],
                metadata={"category": TaskCategory.EXTRACTION_SUMMARY.value},
            )
        )
        repo.create_graph(g)
    finally:
        db.close()

    # 1. Verify Admission Preview returns deferred & rescued breakdown
    prev_res = client.get(f"/api/projects/{pid}/budget/admission-preview")
    assert prev_res.status_code == 200
    prev = prev_res.json()
    assert prev["budget_strategy"] == "downgrade_then_pivot"
    assert prev["summary"]["deferred_count"] == 1
    by_id = {t["task_id"]: t for t in prev["tasks"]}
    assert by_id["TASK-CORE"]["verdict"] == "BLOCKED_HIGH_RISK"
    assert by_id["TASK-CORE"]["budget_deferred"] is True
    assert by_id["TASK-SMALL"]["verdict"] in ("ADMIT_PRIMARY", "ADMIT_DOWNGRADED")

    # 2. Update budget_strategy setting via PUT /settings
    set_res = client.put(
        f"/api/projects/{pid}/settings",
        json={"budget_strategy": "pivot_only"},
    )
    assert set_res.status_code == 200
    assert set_res.json()["project"]["metadata"]["budget_strategy"] == "pivot_only"

    # 3. Morning Dossier includes deferred_tasks & shortfall callout
    rep_res = client.get(f"/api/projects/{pid}/morning-report")
    assert rep_res.status_code == 200
    dossier = rep_res.json()["dossier"]
    assert dossier["metrics"]["deferred_tasks_count"] == 1
    assert len(dossier["deferred_tasks"]) == 1
    assert dossier["deferred_tasks"][0]["task_id"] == "TASK-CORE"
    assert "Budget-Deferred & Resumable Work" in rep_res.json()["markdown"]

    # 4. Top up budget returns refreshed admission_preview admitting TASK-CORE
    mut_res = client.post(
        f"/api/projects/{pid}/budget",
        json={"new_max_spend_usd": 25.0, "reason": "Add budget for core task"},
    )
    assert mut_res.status_code == 200
    new_prev = mut_res.json()["admission_preview"]
    new_by_id = {t["task_id"]: t for t in new_prev["tasks"]}
    assert new_by_id["TASK-CORE"]["is_admitted"] is True


def test_single_task_loop_forwards_budget_override_into_router(tmp_path: Path) -> None:
    db, repo, project = _setup_repo(tmp_path, max_usd=0.015, max_tokens=1_000_000)
    try:
        from src.routing.models import RoutingDecision

        class _OverrideSpyRouter:
            def __init__(self) -> None:
                self.policy_registry = RoutingPolicyRegistry()
                self.calls: list[dict] = []

            def route_task(
                self,
                task: Task,
                run_id: str = "",
                override_provider: str | None = None,
                override_model: str | None = None,
                override_reason: str | None = None,
                persist: bool = True,
            ):
                if run_id != "preflight":
                    self.calls.append(
                        {
                            "task_id": task.id,
                            "override_provider": override_provider,
                            "override_model": override_model,
                            "override_reason": override_reason,
                        }
                    )
                return RoutingDecision(
                    project_id=task.project_id,
                    graph_version=task.graph_version,
                    task_id=task.id,
                    run_id=run_id,
                    category=TaskCategory.EXTRACTION_SUMMARY.value,
                    risk_level="LOW_RISK",
                    selected_provider=override_provider or "anthropic",
                    selected_model=override_model or "claude-3-5-haiku",
                    policy_version="v1.0.0",
                    decision_reason=override_reason or "primary",
                )

        doc_task = Task(
            id="TASK-RESCUE",
            project_id=project.id,
            graph_version=1,
            title="Extract summary guide",
            description="Extract summary and usage examples for completed modules.",
            priority=TaskPriority.LOW,
            status=TaskStatus.READY,
            is_required=False,
            acceptance_criteria=["Guide ready"],
            verification_commands=["pytest -q"],
            metadata={"category": TaskCategory.EXTRACTION_SUMMARY.value},
        )
        g = TaskGraph(project_id=project.id, version=1, status=GraphStatus.APPROVED)
        g.add_task(doc_task)
        repo.create_graph(g)

        events: list[OrchestrationEvent] = []
        router = _OverrideSpyRouter()
        sched = GraphExecutionScheduler(
            repository=repo,
            runtime=_RecordingRuntime(),
            verification_engine=_PassVerificationEngine(),
            checkpoint_manager=CheckpointManager(repository=repo),
            event_listener=events.append,
            model_router=router,  # type: ignore[arg-type]
            budget_guard=BudgetGuard(repository=repo),
        )
        res = asyncio.run(sched.run_graph(project.id, 1, str(tmp_path)))
        assert res.status == GraphExecutionStatus.COMPLETED
        assert len(router.calls) == 1
        assert router.calls[0]["override_provider"] == "gemini"
        assert router.calls[0]["override_model"] == "gemini-3.1-flash-lite-preview"
        routed_evs = [e for e in events if e.event_type == OrchestrationEventType.MODEL_ROUTED]
        assert routed_evs and routed_evs[0].payload.get("budget_downgraded") is True
    finally:
        db.close()

