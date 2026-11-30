"""Tests for repair budget semantics, attempt counting, and retry boundary conditions."""

import os
import shutil
import tempfile
import pytest

from src.diagnostics.models import FailureClass, RemediationStatus
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.tasks.models import Task, TaskStatus
from src.tasks.graph import TaskGraph, GraphStatus
from src.verification.engine import VerificationEngine
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.worktree.manager import WorktreeManager
from src.worktree.models import IntegrationPolicy, CleanupPolicy
from src.checkpoints.manager import CheckpointManager
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.scheduler.graph_scheduler import GraphExecutionScheduler
from src.scheduler.models import GraphExecutionStatus


def init_git_repo(repo_dir: str):
    """Initializes a valid git repository with broken calc.py and test_calc.py."""
    os.makedirs(repo_dir, exist_ok=True)
    import subprocess
    subprocess.run(["git", "init", "-b", "master"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "AEO Tester"], cwd=repo_dir, check=True)
    subprocess.run(["git", "config", "user.email", "tester@aeo.internal"], cwd=repo_dir, check=True)

    calc_path = os.path.join(repo_dir, "calc.py")
    with open(calc_path, "w", encoding="utf-8") as f:
        f.write("def add(a, b):\n    return a - b  # defect\n")

    test_path = os.path.join(repo_dir, "test_calc.py")
    with open(test_path, "w", encoding="utf-8") as f:
        f.write("from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n")

    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial baseline with defect"], cwd=repo_dir, check=True, capture_output=True)


def test_repair_budget_constructor_validation():
    """Verifies that negative budgets are rejected and excessively high budgets are capped."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db = os.path.join(tmpdir, "test.db")
        repo = PersistenceRepository(DatabaseManager(db))
        runtime = LocalWorkspaceActionRuntime()
        ve = VerificationEngine()
        chk = CheckpointManager(repo)

        # Negative budget rejected
        with pytest.raises(ValueError) as exc:
            SingleTaskExecutionLoop(repo, runtime, ve, chk, max_repair_attempts=-1)
        assert "must be non-negative" in str(exc.value)

        with pytest.raises(ValueError) as exc:
            GraphExecutionScheduler(repo, runtime, ve, chk, max_repair_attempts=-1)
        assert "must be non-negative" in str(exc.value)

        # Excessively high budget capped at 3
        loop = SingleTaskExecutionLoop(repo, runtime, ve, chk, max_repair_attempts=10)
        assert loop.max_repair_attempts == 3

        sched = GraphExecutionScheduler(repo, runtime, ve, chk, max_repair_attempts=10)
        assert sched.max_repair_attempts == 3


@pytest.mark.asyncio
async def test_zero_repair_budget_fails_immediately():
    """When max_repair_attempts=0, task fails on initial attempt without executing repair."""
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_dir = os.path.join(tmpdir, "repo")
        init_git_repo(repo_dir)

        db_path = os.path.join(tmpdir, "test.db")
        repo = PersistenceRepository(DatabaseManager(db_path))

        proj = Project(id="PROJ-001", name="Zero Repair Test", root_path=repo_dir, specification="Fix defect")
        repo.create_project(proj)

        graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.APPROVED)
        t1 = Task(
            id="TASK-001",
            project_id=proj.id,
            graph_version=1,
            title="Fix calc.py",
            description="Fix add in calc.py",
            verification_commands=["python -m pytest test_calc.py"],
            status=TaskStatus.READY,
            max_attempts=3,
        )
        graph.add_task(t1)
        repo.save_graph(graph)

        runtime = LocalWorkspaceActionRuntime(action_generator=lambda p, w: [])
        ve = VerificationEngine()
        chk = CheckpointManager(repo)
        wt = WorktreeManager(repo)

        scheduler = GraphExecutionScheduler(
            repository=repo,
            runtime=runtime,
            verification_engine=ve,
            checkpoint_manager=chk,
            worktree_manager=wt,
            enable_int5_recovery=True,
            max_repair_attempts=0,  # Zero repairs permitted
            integration_policy=IntegrationPolicy.MANUAL_REVIEW,
        )

        res = await scheduler.run_graph(proj.id, 1, repo_dir)
        assert res.status == GraphExecutionStatus.FAILED
        assert "TASK-001" in res.tasks_failed

        reloaded_t1 = repo.get_task("TASK-001")
        assert reloaded_t1.status == TaskStatus.FAILED
        # Exactly 1 attempt consumed (initial attempt only, zero repairs)
        assert reloaded_t1.attempt_count == 1
        assert (reloaded_t1.metadata or {}).get("repair_attempt_count", 0) == 0

        failures = repo.get_failures_for_task(proj.id, "TASK-001", 1)
        assert len(failures) == 1
        assert failures[0].remediation_status == RemediationStatus.UNRESOLVED


@pytest.mark.asyncio
async def test_k_max_one_permits_exactly_one_repair():
    """When max_repair_attempts=1, task consumes initial attempt + 1 repair attempt = 2 total."""
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_dir = os.path.join(tmpdir, "repo")
        init_git_repo(repo_dir)

        db_path = os.path.join(tmpdir, "test.db")
        repo = PersistenceRepository(DatabaseManager(db_path))

        proj = Project(id="PROJ-002", name="K=1 Test", root_path=repo_dir, specification="Fix defect")
        repo.create_project(proj)

        graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.APPROVED)
        t1 = Task(
            id="TASK-001",
            project_id=proj.id,
            graph_version=1,
            title="Fix calc.py",
            description="Fix add in calc.py",
            verification_commands=["python -m pytest test_calc.py"],
            status=TaskStatus.READY,
            max_attempts=3,
        )
        graph.add_task(t1)
        repo.save_graph(graph)

        # Generator returns broken code on both initial and repair attempts
        runtime = LocalWorkspaceActionRuntime(
            action_generator=lambda p, w: [{
                "action": "write_file",
                "path": "calc.py",
                "content": "def add(a, b):\n    return a - b  # Still defect\n",
            }]
        )
        ve = VerificationEngine()
        chk = CheckpointManager(repo)
        wt = WorktreeManager(repo)

        scheduler = GraphExecutionScheduler(
            repository=repo,
            runtime=runtime,
            verification_engine=ve,
            checkpoint_manager=chk,
            worktree_manager=wt,
            enable_int5_recovery=True,
            max_repair_attempts=1,  # 1 repair permitted
            integration_policy=IntegrationPolicy.MANUAL_REVIEW,
        )

        res = await scheduler.run_graph(proj.id, 1, repo_dir)
        assert res.status == GraphExecutionStatus.FAILED
        assert "TASK-001" in res.tasks_failed

        reloaded_t1 = repo.get_task("TASK-001")
        assert reloaded_t1.status == TaskStatus.FAILED
        # 1 initial + 1 repair attempt = 2 total attempts
        assert reloaded_t1.attempt_count == 2
        assert (reloaded_t1.metadata or {}).get("repair_attempt_count") == 1

        failures = repo.get_failures_for_task(proj.id, "TASK-001", 1)
        assert len(failures) == 1
        assert failures[0].remediation_status == RemediationStatus.UNRESOLVED
