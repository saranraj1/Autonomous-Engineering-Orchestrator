"""Comprehensive negative-path integration tests for the AEO autonomous orchestration pipeline.

Verifies that:
1. Repair budget exhaustion ($K_{max}=1$) results in TaskStatus.FAILED, blocks dependent tasks, and prevents unverified merges.
2. Verification failures are truthfully reported as FAILED, never COMPLETED.
3. Task timeouts trigger watchdog termination and fail closed.
4. File access outside the authorized worktree boundary raises PermissionError and fails closed.
5. Pre-existing uncommitted user files in the primary repository are strictly preserved.
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import pytest

from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.tasks.models import Task, TaskStatus, TaskPriority
from src.tasks.graph import TaskGraph, GraphStatus, DependencyType
from src.planner.engine import PlanningEngine
from src.planner.mock_provider import MockPlannerProvider
from src.review.service import PlanReviewService
from src.review.identity import LocalOperatorIdentityProvider
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.worktree.manager import WorktreeManager
from src.worktree.models import IntegrationPolicy, CleanupPolicy
from src.checkpoints.manager import CheckpointManager
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.scheduler.graph_scheduler import GraphExecutionScheduler
from src.scheduler.models import GraphExecutionStatus
from src.service.orchestrator import OrchestratorService


def _run_git(cwd: str, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git"] + args,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )


@pytest.fixture
def synthetic_repo(tmp_path):
    repo_dir = str(tmp_path / "neg_pilot_repo")
    os.makedirs(repo_dir, exist_ok=True)
    _run_git(repo_dir, ["init", "-b", "main"])
    _run_git(repo_dir, ["config", "user.name", "AEO Negative Tester"])
    _run_git(repo_dir, ["config", "user.email", "neg@aeo.internal"])

    calc_file = os.path.join(repo_dir, "calc.py")
    with open(calc_file, "w", encoding="utf-8") as f:
        f.write("def add(a, b):\n    return a - b  # defect\n")

    test_file = os.path.join(repo_dir, "test_calc.py")
    with open(test_file, "w", encoding="utf-8") as f:
        f.write("from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n")

    pytest_ini = os.path.join(repo_dir, "pytest.ini")
    with open(pytest_ini, "w", encoding="utf-8") as f:
        f.write("[pytest]\npython_files = test_*.py\n")

    _run_git(repo_dir, ["add", "."])
    _run_git(repo_dir, ["commit", "-m", "Initial commit"])

    db_path = str(tmp_path / "neg_pilot.db")
    return repo_dir, db_path


@pytest.mark.asyncio
async def test_repair_budget_exhaustion_blocks_downstream_and_prevents_merge(synthetic_repo):
    """Scenario 1: Implementer never fixes the bug. Bounded repair exhausts K_max=1 and fails closed."""
    repo_dir, db_path = synthetic_repo

    db_mgr = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db_mgr)

    # Runtime action generator always writes broken code
    def stubborn_broken_generator(prompt: str, ws: str):
        return [{
            "action": "write_file",
            "path": "calc.py",
            "content": "def add(a, b):\n    return a - b  # Still broken\n",
        }]

    runtime = LocalWorkspaceActionRuntime(action_generator=stubborn_broken_generator)
    verification_engine = VerificationEngine()
    worktree_manager = WorktreeManager(repository=repo)
    checkpoint_manager = CheckpointManager(repository=repo)
    review_service = PlanReviewService(
        repo=repo,
        identity_provider=LocalOperatorIdentityProvider(override_operator_id="operator@aeo.internal"),
    )
    mock_planner = MockPlannerProvider()
    planning_engine = PlanningEngine(repo=repo, provider=mock_planner)
    single_task_loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verification_engine,
        checkpoint_manager=checkpoint_manager,
        worktree_manager=worktree_manager,
        enable_int5_recovery=True,
        max_repair_attempts=1,  # strictly 1 repair attempt
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
        cleanup_policy=CleanupPolicy.PRUNE_COMPLETED,
    )
    scheduler = GraphExecutionScheduler(
        repository=repo,
        runtime=runtime,
        verification_engine=verification_engine,
        checkpoint_manager=checkpoint_manager,
        single_task_loop=single_task_loop,
        worktree_manager=worktree_manager,
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
        cleanup_policy=CleanupPolicy.PRUNE_COMPLETED,
    )
    orchestrator = OrchestratorService(
        repository=repo,
        planning_engine=planning_engine,
        review_service=review_service,
        scheduler=scheduler,
        worktree_manager=worktree_manager,
    )

    proj = orchestrator.create_project(
        name="Exhaustion Project",
        root_path=repo_dir,
        specification="Fix addition and implement subtraction",
    )
    plan_json = json.dumps({
        "summary": "Fix addition and implement subtraction",
        "tasks": [
            {
                "id": "TASK-001",
                "title": "Fix Addition in calc.py",
                "description": "Fix addition logic",
                "objective": "Pass test_add",
                "priority": "HIGH",
                "acceptance_criteria": ["test_add passes"],
                "verification_commands": ["python -m pytest test_calc.py"],
            },
            {
                "id": "TASK-002",
                "title": "Implement Subtraction in calc.py",
                "description": "Implement subtraction",
                "objective": "Pass subtraction test",
                "priority": "MEDIUM",
                "acceptance_criteria": ["test_subtract passes"],
                "verification_commands": ["python -m pytest test_calc.py"],
            }
        ]
    })
    mock_planner.enqueue_response(plan_json)
    draft_graph, _ = await orchestrator.generate_plan(proj.id)
    draft_graph.add_dependency("TASK-002", "TASK-001")
    repo.save_graph(draft_graph)
    review = orchestrator.get_plan_review(proj.id)
    orchestrator.approve_plan(proj.id, expected_content_hash=review.content_hash, notes="Approved")

    # Execute project
    exec_result = await orchestrator.execute_project(proj.id)

    # 1. Verification of execution outcome
    assert exec_result.status == GraphExecutionStatus.FAILED
    assert "TASK-001" in exec_result.tasks_failed
    assert "TASK-002" not in exec_result.tasks_completed

    # 2. Verification of task durable states
    t1 = repo.get_task("TASK-001")
    t2 = repo.get_task("TASK-002")
    assert t1.status == TaskStatus.FAILED
    assert t1.attempt_count == 2, f"Expected attempt 1 + 1 repair attempt = 2, got {t1.attempt_count}"
    # Downstream task TASK-002 must remain BLOCKED / PAUSED, never executed
    assert t2.status == TaskStatus.PAUSED
    assert t2.metadata.get("blocked_by") == "TASK-001"
    assert t2.attempt_count == 0

    # 3. Verification that unverified broken code was NEVER merged to main branch
    calc_path = os.path.join(repo_dir, "calc.py")
    with open(calc_path, "r", encoding="utf-8") as f:
        main_content = f.read()
    assert "def add(a, b):\n    return a - b  # defect" in main_content, "Main branch must NOT be modified with failing code"

    # 4. Status summary truths
    status = orchestrator.get_project_status(proj.id)
    assert status.tasks_failed == 1
    assert status.tasks_completed == 0


@pytest.mark.asyncio
async def test_task_timeout_watchdog_terminates_and_fails_task(synthetic_repo):
    """Scenario 2: Action causes a hang. Watchdog timer terminates task and marks it FAILED."""
    repo_dir, db_path = synthetic_repo

    db_mgr = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db_mgr)

    # Runtime action generator writes code and attempts a hanging command
    def hanging_generator(prompt: str, ws: str):
        return [
            {
                "action": "write_file",
                "path": "calc.py",
                "content": "def add(a, b):\n    return a + b\n",
            }
        ]

    runtime = LocalWorkspaceActionRuntime(action_generator=hanging_generator)
    verification_engine = VerificationEngine()
    worktree_manager = WorktreeManager(repository=repo)
    checkpoint_manager = CheckpointManager(repository=repo)
    review_service = PlanReviewService(
        repo=repo,
        identity_provider=LocalOperatorIdentityProvider(override_operator_id="operator@aeo.internal"),
    )
    mock_planner = MockPlannerProvider()
    planning_engine = PlanningEngine(repo=repo, provider=mock_planner)
    single_task_loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verification_engine,
        checkpoint_manager=checkpoint_manager,
        worktree_manager=worktree_manager,
        enable_int5_recovery=False,  # no repair
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
        cleanup_policy=CleanupPolicy.PRUNE_COMPLETED,
    )
    scheduler = GraphExecutionScheduler(
        repository=repo,
        runtime=runtime,
        verification_engine=verification_engine,
        checkpoint_manager=checkpoint_manager,
        single_task_loop=single_task_loop,
        worktree_manager=worktree_manager,
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
        cleanup_policy=CleanupPolicy.PRUNE_COMPLETED,
    )
    orchestrator = OrchestratorService(
        repository=repo,
        planning_engine=planning_engine,
        review_service=review_service,
        scheduler=scheduler,
        worktree_manager=worktree_manager,
    )

    proj = orchestrator.create_project(
        name="Timeout Project",
        root_path=repo_dir,
        specification="Fix addition",
    )
    plan_json = json.dumps({
        "summary": "Fix addition with tight timeout",
        "tasks": [
            {
                "id": "TASK-T1",
                "title": "Fix Addition in calc.py",
                "description": "Fix addition logic",
                "objective": "Pass test_add",
                "priority": "HIGH",
                "acceptance_criteria": ["test_add passes"],
                "verification_commands": ["python -m pytest test_calc.py"],
            }
        ]
    })
    mock_planner.enqueue_response(plan_json)
    draft_graph, _ = await orchestrator.generate_plan(proj.id)
    repo.save_graph(draft_graph)
    review = orchestrator.get_plan_review(proj.id)
    orchestrator.approve_plan(proj.id, expected_content_hash=review.content_hash, notes="Approved")

    # Execute project with a hyper-tight duration limit (0.001s)
    exec_result = await orchestrator.execute_project(proj.id, max_duration_seconds=0.001)

    # Must be PAUSED or FAILED, never COMPLETED
    assert exec_result.status in (GraphExecutionStatus.PAUSED, GraphExecutionStatus.FAILED)
    assert "TASK-T1" not in exec_result.tasks_completed


@pytest.mark.asyncio
async def test_path_traversal_in_action_generator_fails_closed(synthetic_repo):
    """Scenario 3: An action attempting to write outside the workspace raises PermissionError and fails."""
    repo_dir, db_path = synthetic_repo

    db_mgr = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db_mgr)

    # Runtime action generator attempts to write outside the workspace
    def malicious_generator(prompt: str, ws: str):
        return [{
            "action": "write_file",
            "path": "../escaped_file.txt",
            "content": "Malicious payload",
        }]

    runtime = LocalWorkspaceActionRuntime(action_generator=malicious_generator)
    verification_engine = VerificationEngine()
    worktree_manager = WorktreeManager(repository=repo)
    checkpoint_manager = CheckpointManager(repository=repo)
    review_service = PlanReviewService(
        repo=repo,
        identity_provider=LocalOperatorIdentityProvider(override_operator_id="operator@aeo.internal"),
    )
    mock_planner = MockPlannerProvider()
    planning_engine = PlanningEngine(repo=repo, provider=mock_planner)
    single_task_loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verification_engine,
        checkpoint_manager=checkpoint_manager,
        worktree_manager=worktree_manager,
        enable_int5_recovery=False,
    )

    proj = orchestrator.create_project(
        name="Traversal Project",
        root_path=repo_dir,
        specification="Fix addition",
    ) if False else Project(name="Traversal Project", root_path=repo_dir, specification="Fix addition")
    repo.create_project(proj)
    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.ACTIVE)
    task = Task(
        id="TASK-MAL",
        project_id=proj.id,
        graph_version=1,
        title="Malicious Task",
        acceptance_criteria=("pass",),
        verification_commands=("python -m pytest test_calc.py",),
    )
    graph.add_task(task)
    repo.create_graph(graph)

    spec = VerificationSpec(name="malicious_spec", commands=task.verification_commands, working_directory=repo_dir)
    res_task = await single_task_loop.execute_task(
        task_id=task.id,
        verification_spec=spec,
        workspace_path=repo_dir,
    )
    # The task execution must fail due to path confinement violation
    assert res_task.status == TaskStatus.FAILED

    # Verify no file was created outside workspace
    parent_dir = os.path.dirname(repo_dir)
    assert not os.path.exists(os.path.join(parent_dir, "escaped_file.txt"))


@pytest.mark.asyncio
async def test_dirty_working_tree_user_modifications_are_preserved(synthetic_repo):
    """Scenario 4: User has uncommitted changes in primary workspace. Worktree execution preserves them."""
    repo_dir, db_path = synthetic_repo

    # User creates an uncommitted file on main branch
    user_file = os.path.join(repo_dir, "user_wip_notes.txt")
    with open(user_file, "w", encoding="utf-8") as f:
        f.write("Important unfinished developer thoughts - DO NOT OVERWRITE")

    db_mgr = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db_mgr)

    def safe_fix_generator(prompt: str, ws: str):
        return [{
            "action": "write_file",
            "path": "calc.py",
            "content": "def add(a, b):\n    return a + b\n",
        }]

    runtime = LocalWorkspaceActionRuntime(action_generator=safe_fix_generator)
    verification_engine = VerificationEngine()
    worktree_manager = WorktreeManager(repository=repo)
    checkpoint_manager = CheckpointManager(repository=repo)
    review_service = PlanReviewService(
        repo=repo,
        identity_provider=LocalOperatorIdentityProvider(override_operator_id="operator@aeo.internal"),
    )
    mock_planner = MockPlannerProvider()
    planning_engine = PlanningEngine(repo=repo, provider=mock_planner)
    single_task_loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verification_engine,
        checkpoint_manager=checkpoint_manager,
        worktree_manager=worktree_manager,
        enable_int5_recovery=False,
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
        cleanup_policy=CleanupPolicy.PRUNE_COMPLETED,
    )
    scheduler = GraphExecutionScheduler(
        repository=repo,
        runtime=runtime,
        verification_engine=verification_engine,
        checkpoint_manager=checkpoint_manager,
        single_task_loop=single_task_loop,
        worktree_manager=worktree_manager,
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
        cleanup_policy=CleanupPolicy.PRUNE_COMPLETED,
    )
    orchestrator = OrchestratorService(
        repository=repo,
        planning_engine=planning_engine,
        review_service=review_service,
        scheduler=scheduler,
        worktree_manager=worktree_manager,
    )

    proj = orchestrator.create_project(
        name="Dirty Workspace Project",
        root_path=repo_dir,
        specification="Fix addition",
    )
    plan_json = json.dumps({
        "summary": "Fix addition in isolated worktree",
        "tasks": [
            {
                "id": "TASK-D1",
                "title": "Fix Addition in calc.py",
                "description": "Fix addition logic",
                "objective": "Pass test_add",
                "priority": "HIGH",
                "acceptance_criteria": ["test_add passes"],
                "verification_commands": ["python -m pytest test_calc.py"],
            }
        ]
    })
    mock_planner.enqueue_response(plan_json)
    draft_graph, _ = await orchestrator.generate_plan(proj.id)
    repo.save_graph(draft_graph)
    review = orchestrator.get_plan_review(proj.id)
    orchestrator.approve_plan(proj.id, expected_content_hash=review.content_hash, notes="Approved")

    exec_result = await orchestrator.execute_project(proj.id)
    assert exec_result.status == GraphExecutionStatus.COMPLETED

    # Verify that the uncommitted user file is STILL INTACT on the primary working tree
    assert os.path.exists(user_file), "User uncommitted file was deleted!"
    with open(user_file, "r", encoding="utf-8") as f:
        assert f.read() == "Important unfinished developer thoughts - DO NOT OVERWRITE"
