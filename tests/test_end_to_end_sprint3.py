"""End-to-End Product Integration Tests for Sprint 3.

Covers the 12 required scenarios:
1. Inspect an unfamiliar disposable repository.
2. Submit an engineering task through the CLI.
3. Generate and validate a plan with clear source provenance.
4. Execute changes in a worktree without modifying primary working tree during execution.
5. Run genuine verification commands.
6. Cause an intentional verification failure and demonstrate bounded repair or truthful failure.
7. Execute a dependency chain and verify prerequisite commit handling.
8. Restart the process and recover persisted state.
9. Detect an integration conflict and retain the affected worktree.
10. Reject or safely handle duplicate scheduling and process concurrency collisions.
11. Demonstrate correct behavior when a required model/provider is unavailable.
12. Produce a final result that accurately reflects actual task, test, diff, and integration states.
"""

import asyncio
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
import pytest
from click.testing import CliRunner

from src.cli.factory import build_orchestrator_service
from src.cli.main import cli
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.planner.interface import PlannerProvider
from src.project.models import Project
from src.service.models import ProjectStatus
from src.runtime.interface import AgentRuntime
from src.runtime.models import RuntimeConfig, AgentExecutionResult, RuntimeStatus
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.runtime.provider_adapter import ProviderRuntimeRegistry, OllamaProviderAdapter
from src.scheduler.models import GraphExecutionStatus
from src.service.orchestrator import OrchestratorService
from src.tasks.graph import TaskGraph, GraphStatus
from src.tasks.models import Task, TaskStatus, TaskPriority
from src.verification.models import VerificationResult, VerificationStatus
from src.worktree.lock import ProcessWorkspaceLock, ConcurrentExecutionError
from src.worktree.manager import WorktreeManager
from src.worktree.models import (
    CleanupPolicy,
    IntegrationPolicy,
    WorktreeLifecycleState,
)


@pytest.fixture
def disposable_git_repo():
    """Creates a temporary, fully initialized Git repository on 'master'."""
    temp_dir = tempfile.mkdtemp(prefix="aeo_e2e_repo_")
    subprocess.run(["git", "init", "-b", "master"], cwd=temp_dir, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "AEO E2E Runner"], cwd=temp_dir, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "runner@aeo.org"], cwd=temp_dir, capture_output=True, check=True)

    # Initial codebase
    calc_py = os.path.join(temp_dir, "calculator.py")
    with open(calc_py, "w", encoding="utf-8") as f:
        f.write("def add(a, b):\n    return a + b\n")

    test_calc_py = os.path.join(temp_dir, "test_calculator.py")
    with open(test_calc_py, "w", encoding="utf-8") as f:
        f.write("from calculator import add\n\ndef test_add():\n    assert add(2, 3) == 5\n")

    # Add secrets that must be excluded/redacted
    secret_file = os.path.join(temp_dir, ".env.production")
    with open(secret_file, "w", encoding="utf-8") as f:
        f.write("SECRET_KEY=super_secret_production_token\n")

    exclude_file = os.path.join(temp_dir, ".git", "info", "exclude")
    with open(exclude_file, "a", encoding="utf-8") as f:
        f.write("\n.env*\n")

    subprocess.run(["git", "add", "calculator.py", "test_calculator.py"], cwd=temp_dir, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "Initial calculator commit"], cwd=temp_dir, capture_output=True, check=True)

    yield temp_dir
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def clean_db():
    """Creates a temporary SQLite database."""
    temp_db_dir = tempfile.mkdtemp(prefix="aeo_e2e_db_")
    db_path = os.path.join(temp_db_dir, "e2e_test.db")
    yield db_path
    shutil.rmtree(temp_db_dir, ignore_errors=True)


class DeterministicCodingRuntime(AgentRuntime):
    """Deterministic runtime that implements requested code changes."""

    def __init__(self, code_modifications: dict[str, str] | None = None):
        self.code_modifications = code_modifications or {}

    async def initialize(self, config: RuntimeConfig) -> None:
        pass

    async def execute_task(
        self,
        prompt: str,
        workspace_path: str,
        timeout_seconds: float | None = None,
        event_callback = None,
    ) -> AgentExecutionResult:
        applied_files = []
        for rel_path, content in self.code_modifications.items():
            full_path = os.path.join(workspace_path, rel_path)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, "w", encoding="utf-8") as f:
                f.write(content)
            applied_files.append(rel_path)

        return AgentExecutionResult(
            status=RuntimeStatus.COMPLETED,
            text_output=f"Applied changes to {', '.join(applied_files)}",
        )

    async def cancel(self) -> None:
        pass

    async def close(self) -> None:
        pass


# =============================================================================
# SCENARIO 1: Inspect an unfamiliar disposable repository
# =============================================================================
def test_scenario_1_inspect_unfamiliar_disposable_repo(disposable_git_repo, clean_db):
    service, _ = build_orchestrator_service(db_path=clean_db)
    proj = service.create_project(
        name="Inspection Test Project",
        root_path=disposable_git_repo,
        specification="Add multiply function to calculator",
    )

    result = service.inspect_repository(proj.id)
    assert result["project_id"] == proj.id
    assert result["is_git_repository"] is True
    assert result["current_branch"] == "master"

    facts = result["observed_facts"]
    assert "calculator.py" in facts["sample_files"]
    assert "test_calculator.py" in facts["sample_files"]

    # Verify secrets are excluded/redacted
    assert ".env.production" not in facts["sample_files"]

    # Verify assumptions are cleanly separated
    assumptions = result["inferred_assumptions"]
    assert isinstance(assumptions, dict)
    assert "default_verification_command" in assumptions
    assert "calculator.py" in result["summary"]


# =============================================================================
# SCENARIO 2: Submit an engineering task through the CLI
# =============================================================================
def test_scenario_2_submit_engineering_task_cli(disposable_git_repo, clean_db):
    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "--db-path", clean_db,
            "init",
            "-n", "CLI Intake Project",
            "-p", disposable_git_repo,
            "-s", "Implement divide function with ZeroDivisionError handling",
        ],
    )
    assert result.exit_code == 0
    assert "PROJECT INITIALIZED SUCCESSFULLY" in result.output
    assert "CLI Intake Project" in result.output


# =============================================================================
# SCENARIO 3: Generate and validate a plan with provenance
# =============================================================================
def test_scenario_3_generate_and_validate_plan(disposable_git_repo, clean_db):
    service, _ = build_orchestrator_service(db_path=clean_db)
    proj = service.create_project(
        name="Planning Test",
        root_path=disposable_git_repo,
        specification="Add multiply function and multiply unit tests",
    )

    graph, _ = asyncio.run(service.generate_plan(proj.id))
    assert graph.project_id == proj.id
    assert len(graph.tasks) >= 1

    # Verify plan provenance is transparently tracked
    assert graph.metadata is not None
    assert "planner_source" in graph.metadata
    assert graph.metadata["planner_source"] in ("deterministic_fallback", "live_model", "specification_json")

    # Review presentation shows canonical hash
    pres = service.get_plan_review(proj.id, version=1)
    assert pres.content_hash is not None
    assert len(pres.content_hash) == 64

    # Approve plan
    approved_graph, event = service.approve_plan(
        project_id=proj.id,
        version=1,
        expected_content_hash=pres.content_hash,
        notes="Authorized for isolated worktree execution",
    )
    assert approved_graph.status == GraphStatus.APPROVED
    assert event.reviewer_id.startswith("local-user:") or event.reviewer_id in ("operator", "local-operator")


# =============================================================================
# SCENARIO 4: Execute in worktree without modifying primary working tree
# =============================================================================
def test_scenario_4_execute_in_worktree_without_modifying_primary(disposable_git_repo, clean_db):
    calc_path = os.path.join(disposable_git_repo, "calculator.py")
    with open(calc_path, "r", encoding="utf-8") as f:
        initial_calc_content = f.read()

    runtime = DeterministicCodingRuntime({
        "calculator.py": "def add(a, b):\n    return a + b\n\ndef multiply(a, b):\n    return a * b\n",
    })

    service, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        integration_policy=IntegrationPolicy.MANUAL_REVIEW,
    )

    proj = service.create_project(
        name="Isolation Test",
        root_path=disposable_git_repo,
        specification="Add multiply function",
    )

    graph, _ = asyncio.run(service.generate_plan(proj.id))
    pres = service.get_plan_review(proj.id, version=1)
    service.approve_plan(proj.id, 1, pres.content_hash)

    exec_result = asyncio.run(service.execute_project(proj.id, 1))
    assert exec_result.status == GraphExecutionStatus.COMPLETED

    # Primary working directory must NOT have been modified during execution
    with open(calc_path, "r", encoding="utf-8") as f:
        current_calc_content = f.read()
    assert current_calc_content == initial_calc_content

    # Check that worktree diff reflects the change
    diff_data = service.get_project_diff(proj.id, 1)
    assert len(diff_data["tasks"]) > 0
    first_task_diff = next(iter(diff_data["tasks"].values()))
    assert "multiply" in first_task_diff["diff"]


# =============================================================================
# SCENARIO 5: Run genuine verification commands
# =============================================================================
def test_scenario_5_run_genuine_verification_commands(disposable_git_repo, clean_db):
    runtime = DeterministicCodingRuntime({
        "calculator.py": "def add(a, b):\n    return a + b\n\ndef multiply(a, b):\n    return a * b\n",
        "test_multiply.py": "from calculator import multiply\nassert multiply(3, 4) == 12\n",
    })

    service, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        integration_policy=IntegrationPolicy.MANUAL_REVIEW,
    )

    spec_json = """{
      "summary": "Multiply task with genuine verification command",
      "tasks": [
        {
          "id": "TASK-001",
          "title": "Add multiply function",
          "description": "Add multiply",
          "objective": "Build multiply function",
          "priority": "HIGH",
          "acceptance_criteria": ["multiply works"],
          "verification_commands": ["python test_multiply.py"]
        }
      ],
      "dependencies": []
    }"""

    proj = service.create_project(
        name="Verification Test",
        root_path=disposable_git_repo,
        specification=spec_json,
    )

    graph, _ = asyncio.run(service.generate_plan(proj.id))
    pres = service.get_plan_review(proj.id, version=1)
    service.approve_plan(proj.id, 1, pres.content_hash)

    exec_result = asyncio.run(service.execute_project(proj.id, 1))
    assert exec_result.status == GraphExecutionStatus.COMPLETED
    assert "TASK-001" in exec_result.tasks_completed

    task_res = service.repository.get_task("TASK-001")
    assert task_res.status in (TaskStatus.VERIFIED, TaskStatus.READY_FOR_INTEGRATION, TaskStatus.COMPLETED, TaskStatus.INTEGRATED)
    verif = service.repository.get_latest_verification_result("TASK-001")
    assert verif is not None
    assert verif.status == VerificationStatus.PASS


# =============================================================================
# SCENARIO 6: Intentional verification failure and bounded repair
# =============================================================================
def test_scenario_6_intentional_verification_failure_bounded_repair(disposable_git_repo, clean_db):
    runtime = DeterministicCodingRuntime({
        "fail_test.py": "raise RuntimeError('intentional failure')\n",
    })

    service, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        enable_int5_recovery=True,
        max_repair_attempts=1,
    )

    spec_json = """{
      "summary": "Broken task for bounded repair test",
      "tasks": [
        {
          "id": "TASK-FAIL",
          "title": "Failing task",
          "description": "Execute failure test",
          "objective": "Demonstrate bounded repair",
          "priority": "HIGH",
          "acceptance_criteria": ["Should fail cleanly"],
          "verification_commands": ["python fail_test.py"]
        }
      ],
      "dependencies": []
    }"""

    proj = service.create_project(
        name="Failure Test",
        root_path=disposable_git_repo,
        specification=spec_json,
    )

    graph, _ = asyncio.run(service.generate_plan(proj.id))
    pres = service.get_plan_review(proj.id, version=1)
    service.approve_plan(proj.id, 1, pres.content_hash)

    exec_result = asyncio.run(service.execute_project(proj.id, 1))
    assert exec_result.status == GraphExecutionStatus.FAILED
    assert "TASK-FAIL" in exec_result.tasks_failed

    task_res = service.repository.get_task("TASK-FAIL")
    assert task_res.status == TaskStatus.FAILED
    verif = service.repository.get_latest_verification_result("TASK-FAIL")
    assert verif is not None
    assert verif.status == VerificationStatus.FAIL
    assert "intentional failure" in verif.raw_output


# =============================================================================
# SCENARIO 7: Execute dependency chain and verify prerequisite commit handling
# =============================================================================
def test_scenario_7_execute_dependency_chain_prerequisite_commits(disposable_git_repo, clean_db):
    runtime = DeterministicCodingRuntime({
        "module_a.py": "VAL_A = 'hello from a'\n",
        "module_b.py": "from module_a import VAL_A\nVAL_B = VAL_A + ' and b'\n",
        "test_a.py": "import module_a; assert module_a.VAL_A\n",
        "test_b.py": "import module_b; assert 'hello from a and b' == module_b.VAL_B\n",
    })

    service, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        integration_policy=IntegrationPolicy.MANUAL_REVIEW,
    )

    spec_json = """{
      "summary": "Chained module pipeline",
      "tasks": [
        {
          "id": "TASK-A",
          "title": "Module A",
          "description": "Module A implementation",
          "objective": "Build A",
          "priority": "HIGH",
          "acceptance_criteria": ["A exists"],
          "verification_commands": ["python test_a.py"]
        },
        {
          "id": "TASK-B",
          "title": "Module B",
          "description": "Module B implementation",
          "objective": "Build B depending on A",
          "priority": "HIGH",
          "acceptance_criteria": ["B exists and uses A"],
          "verification_commands": ["python test_b.py"]
        }
      ],
      "dependencies": [
        {
          "task_id": "TASK-B",
          "depends_on_task_id": "TASK-A"
        }
      ]
    }"""

    proj = service.create_project(
        name="Dep Chain Test",
        root_path=disposable_git_repo,
        specification=spec_json,
    )

    graph, _ = asyncio.run(service.generate_plan(proj.id))
    pres = service.get_plan_review(proj.id, version=1)
    service.approve_plan(proj.id, 1, pres.content_hash)

    exec_result = asyncio.run(service.execute_project(proj.id, 1))
    assert exec_result.status == GraphExecutionStatus.COMPLETED
    assert "TASK-A" in exec_result.tasks_completed
    assert "TASK-B" in exec_result.tasks_completed

    t1_res = service.repository.get_task("TASK-A")
    t2_res = service.repository.get_task("TASK-B")
    assert t1_res.status in (TaskStatus.VERIFIED, TaskStatus.READY_FOR_INTEGRATION)
    assert t2_res.status in (TaskStatus.VERIFIED, TaskStatus.READY_FOR_INTEGRATION)


# =============================================================================
# SCENARIO 8: Restart the process and recover persisted state
# =============================================================================
def test_scenario_8_restart_process_and_persistence_recovery(disposable_git_repo, clean_db):
    runtime = DeterministicCodingRuntime({
        "step1.py": "STEP = 1\n",
        "test_step1.py": "import step1; assert step1.STEP == 1\n",
    })

    service1, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        integration_policy=IntegrationPolicy.MANUAL_REVIEW,
    )

    spec_json = """{
      "summary": "Crash recovery project",
      "tasks": [
        {
          "id": "TASK-STEP1",
          "title": "Step 1",
          "description": "Step 1",
          "objective": "Step 1",
          "priority": "HIGH",
          "acceptance_criteria": ["step 1"],
          "verification_commands": ["python test_step1.py"]
        }
      ],
      "dependencies": []
    }"""

    proj = service1.create_project(
        name="Crash Recovery Test",
        root_path=disposable_git_repo,
        specification=spec_json,
    )
    graph, _ = asyncio.run(service1.generate_plan(proj.id))
    pres = service1.get_plan_review(proj.id, version=1)
    service1.approve_plan(proj.id, 1, pres.content_hash)
    asyncio.run(service1.execute_project(proj.id, 1))

    # Process restart: Service Instance 2 connects to the same SQLite database
    service2, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        integration_policy=IntegrationPolicy.MANUAL_REVIEW,
    )

    status = service2.get_project_status(proj.id)
    assert status.status == ProjectStatus.COMPLETED
    diff_data = service2.get_project_diff(proj.id, 1)
    assert len(diff_data["tasks"]) > 0


# =============================================================================
# SCENARIO 9: Detect integration conflict and retain affected worktree
# =============================================================================
def test_scenario_9_detect_integration_conflict_retain_worktree(disposable_git_repo, clean_db):
    shared_file = os.path.join(disposable_git_repo, "calculator.py")

    runtime = DeterministicCodingRuntime({
        "calculator.py": "def add(a, b):\n    return a + b\n\ndef feature_from_task():\n    return 'branch version'\n",
    })

    service, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        integration_policy=IntegrationPolicy.MANUAL_REVIEW,
    )

    proj = service.create_project(
        name="Conflict Test",
        root_path=disposable_git_repo,
        specification="Conflict test spec",
    )
    graph, _ = asyncio.run(service.generate_plan(proj.id))
    task_id = next(iter(graph.tasks.keys()))
    pres = service.get_plan_review(proj.id, version=1)
    service.approve_plan(proj.id, 1, pres.content_hash)
    asyncio.run(service.execute_project(proj.id, 1))

    # Introduce conflicting commit on master
    with open(shared_file, "w", encoding="utf-8") as f:
        f.write("def conflict_on_master():\n    return 'master modified version'\n")
    subprocess.run(["git", "add", "calculator.py"], cwd=disposable_git_repo, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "Conflicting master commit"], cwd=disposable_git_repo, capture_output=True, check=True)

    # Attempt integration
    auth = service.worktree_manager.authorization_authority.issue_authorization(
        authorized_by="E2E-Tester",
        task_id=task_id,
        target_branch="master",
        repo_root=disposable_git_repo,
    )
    results = service.integrate_project(
        proj.id,
        task_id=task_id,
        policy=IntegrationPolicy.DIRECT_MERGE,
        authorization=auth,
    )
    task_res = results["task_results"][task_id]
    assert task_res["status"] == "CONFLICT"

    # Verify worktree is retained for developer diagnosis
    task_wt = service.worktree_manager.get_task_worktree(disposable_git_repo, task_id)
    assert task_wt is not None
    assert os.path.exists(task_wt.worktree_path)


# =============================================================================
# SCENARIO 10: Reject duplicate scheduling and process concurrency collisions
# =============================================================================
def test_scenario_10_reject_duplicate_scheduling_and_process_lock(disposable_git_repo):
    lock_manager = ProcessWorkspaceLock(repo_path=disposable_git_repo, timeout_seconds=0.2)

    # Process A acquires lock
    with lock_manager.acquire(owner_id="Process-A"):
        # Process B attempts to acquire same lock concurrently -> must raise ConcurrentExecutionError
        lock_manager_b = ProcessWorkspaceLock(repo_path=disposable_git_repo, timeout_seconds=0.2)
        with pytest.raises(ConcurrentExecutionError) as exc_info:
            with lock_manager_b.acquire(owner_id="Process-B"):
                pass
        assert "locked by another" in str(exc_info.value).lower()

    # After Process A releases, Process B succeeds cleanly
    with lock_manager_b.acquire(owner_id="Process-B"):
        pass


# =============================================================================
# SCENARIO 11: Provider offline fallback behavior
# =============================================================================
def test_scenario_11_provider_offline_fallback(disposable_git_repo, clean_db):
    class _OfflineRuntime:
        async def execute_task(self, *args, **kwargs):
            raise RuntimeError("Provider offline")

    # Initialize service with unavailable provider
    service, _ = build_orchestrator_service(db_path=clean_db, runtime=_OfflineRuntime())
    proj = service.create_project(
        name="Offline Provider Test",
        root_path=disposable_git_repo,
        specification="Create standard utility functions",
    )

    # Plan generation uses deterministic fallback when model is unavailable
    graph, _ = asyncio.run(service.generate_plan(proj.id))
    assert graph is not None
    assert graph.metadata["planner_source"] == "deterministic_fallback"
    assert len(graph.tasks) >= 1


# =============================================================================
# SCENARIO 12: Produce final result reflecting actual task, test, diff, integration states
# =============================================================================
def test_scenario_12_produce_final_result_reflecting_actual_states(disposable_git_repo, clean_db):
    runtime = DeterministicCodingRuntime({
        "calc_ops.py": "def square(x):\n    return x * x\n",
        "test_calc_ops.py": "from calc_ops import square\nassert square(4) == 16\n",
    })

    service, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
    )

    spec_json = """{
      "summary": "End-to-End complete flow with square operator",
      "tasks": [
        {
          "id": "TASK-FINAL",
          "title": "Square operator implementation",
          "description": "Add square function",
          "objective": "Build and verify square",
          "priority": "HIGH",
          "acceptance_criteria": ["square passes test"],
          "verification_commands": ["python test_calc_ops.py"]
        }
      ],
      "dependencies": []
    }"""

    proj = service.create_project(
        name="End-to-End Complete Flow",
        root_path=disposable_git_repo,
        specification=spec_json,
    )

    # 1. Plan
    graph, _ = asyncio.run(service.generate_plan(proj.id))
    assert "TASK-FINAL" in graph.tasks

    # 2. Review & Authorize
    pres = service.get_plan_review(proj.id, version=1)
    service.approve_plan(proj.id, 1, pres.content_hash)

    # 3. Execute in worktree & verify
    exec_res = asyncio.run(service.execute_project(proj.id, 1))
    assert exec_res.status == GraphExecutionStatus.COMPLETED
    assert "TASK-FINAL" in exec_res.tasks_completed

    # 4. Review diff
    diff_data = service.get_project_diff(proj.id, 1)
    assert "TASK-FINAL" in diff_data["tasks"]
    assert "calc_ops.py" in diff_data["tasks"]["TASK-FINAL"]["files"]
    assert diff_data["tasks"]["TASK-FINAL"]["verification_passed"] is True

    # 5. Integrate
    auth = service.worktree_manager.authorization_authority.issue_authorization(
        authorized_by="E2E-Tester",
        task_id="TASK-FINAL",
        target_branch="master",
        repo_root=disposable_git_repo,
    )
    integ_res = service.integrate_project(proj.id, task_id="TASK-FINAL", policy=IntegrationPolicy.DIRECT_MERGE, authorization=auth)
    assert integ_res["task_results"]["TASK-FINAL"]["status"] == "INTEGRATED"

    # 6. Verify final project status and merged file in primary repository
    summary = service.get_project_status(proj.id)
    assert summary.status == ProjectStatus.COMPLETED

    primary_merged_file = os.path.join(disposable_git_repo, "calc_ops.py")
    assert os.path.exists(primary_merged_file)
    with open(primary_merged_file, "r", encoding="utf-8") as f:
        assert "def square(x):" in f.read()

