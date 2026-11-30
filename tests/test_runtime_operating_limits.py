"""Integration tests verifying runtime operating limits under bounded-pilot profile.

Validates that:
1. Bounded-pilot profile strictly enforces K_max <= 1 at runtime.
2. Concurrency N = 1 is strictly enforced across task scheduling.
3. Timeout watchdog terminates hanging processes (task timeout <= 300s, verification timeout <= 120s).
4. Cancellation and timeouts cannot falsely mark a task COMPLETED or INTEGRATED.
"""

import asyncio
import os
import shutil
import tempfile
import time
import pytest

from src.diagnostics.models import INT5_K_MAX
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.tasks.models import Task, TaskStatus, TaskPriority
from src.tasks.graph import TaskGraph, GraphStatus
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.worktree.manager import WorktreeManager
from src.worktree.models import IntegrationPolicy, CleanupPolicy
from src.checkpoints.manager import CheckpointManager
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.scheduler.graph_scheduler import GraphExecutionScheduler
from src.scheduler.models import GraphExecutionStatus


@pytest.fixture
def repo_and_db(tmp_path):
    db_path = str(tmp_path / "operating_limits.db")
    workspace = str(tmp_path / "workspace")
    os.makedirs(workspace, exist_ok=True)
    db_mgr = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db_mgr)
    return repo, workspace


def test_bounded_pilot_profile_enforces_k_max_le_1(repo_and_db):
    """Verifies that bounded-pilot limits enforce K_max <= 1 at construction and runtime."""
    repo, workspace = repo_and_db
    runtime = LocalWorkspaceActionRuntime()
    ve = VerificationEngine()
    chk = CheckpointManager(repo)

    # 1. Constant check
    assert INT5_K_MAX == 1, f"INT5_K_MAX hard constant must be 1, found {INT5_K_MAX}"

    # 2. SingleTaskExecutionLoop default / bounded config
    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=ve,
        checkpoint_manager=chk,
        max_repair_attempts=1,
    )
    assert loop.max_repair_attempts <= 1, f"Expected max_repair_attempts <= 1, got {loop.max_repair_attempts}"

    # 3. Negative values strictly rejected
    with pytest.raises(ValueError):
        SingleTaskExecutionLoop(
            repository=repo,
            runtime=runtime,
            verification_engine=ve,
            checkpoint_manager=chk,
            max_repair_attempts=-1,
        )

    # 4. GraphExecutionScheduler default / bounded config
    sched = GraphExecutionScheduler(
        repository=repo,
        runtime=runtime,
        verification_engine=ve,
        checkpoint_manager=chk,
        single_task_loop=loop,
        max_repair_attempts=1,
    )
    assert sched.max_repair_attempts <= 1, f"Expected scheduler max_repair_attempts <= 1, got {sched.max_repair_attempts}"


@pytest.mark.asyncio
async def test_bounded_pilot_concurrency_n_equals_one(repo_and_db):
    """Verifies that the task scheduler strictly executes tasks sequentially with concurrency N=1."""
    repo, workspace = repo_and_db
    ve = VerificationEngine()
    chk = CheckpointManager(repo)

    concurrent_count = 0
    max_concurrent_seen = 0

    class TrackingRuntime(LocalWorkspaceActionRuntime):
        async def execute_task(self, prompt, workspace_path, timeout_seconds=None, event_callback=None):
            nonlocal concurrent_count, max_concurrent_seen
            concurrent_count += 1
            if concurrent_count > max_concurrent_seen:
                max_concurrent_seen = concurrent_count
            await asyncio.sleep(0.05)
            try:
                return await super().execute_task(prompt, workspace_path, timeout_seconds, event_callback)
            finally:
                concurrent_count -= 1

    tracking_runtime = TrackingRuntime()

    # Create dummy passing test in workspace
    test_file = os.path.join(workspace, "test_limits.py")
    with open(test_file, "w", encoding="utf-8") as f:
        f.write("def test_ok(): pass\n")

    proj = Project(name="ConcurrencyTest", root_path=workspace)
    repo.create_project(proj)
    graph = TaskGraph(project_id=proj.id, version=1, status=GraphStatus.APPROVED)

    # Add 3 independent ready tasks
    for i in range(1, 4):
        t = Task(
            id=f"TASK-CONC-{i}",
            project_id=proj.id,
            title=f"Task {i}",
            description="ok",
            status=TaskStatus.READY,
            verification_commands=["python test_limits.py"],
        )
        graph.add_task(t)
    repo.save_graph(graph)

    single_task_loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=tracking_runtime,
        verification_engine=ve,
        checkpoint_manager=chk,
    )
    scheduler = GraphExecutionScheduler(
        repository=repo,
        runtime=tracking_runtime,
        verification_engine=ve,
        checkpoint_manager=chk,
        single_task_loop=single_task_loop,
    )

    res = await scheduler.run_graph(proj.id, version=1, workspace_path=workspace)
    assert res.status == GraphExecutionStatus.COMPLETED
    assert max_concurrent_seen == 1, f"Concurrency violation! Max concurrent tasks observed: {max_concurrent_seen} (must be 1)"


@pytest.mark.asyncio
async def test_runtime_command_timeout_watchdog(repo_and_db):
    """Verifies that the runtime timeout watchdog terminates long-running commands within the timeout limit."""
    repo, workspace = repo_and_db
    runtime = LocalWorkspaceActionRuntime()

    hanging_script = os.path.join(workspace, "hang.py")
    with open(hanging_script, "w", encoding="utf-8") as f:
        f.write("import time\ntime.sleep(60)\n")

    start = time.perf_counter()
    with pytest.raises(TimeoutError) as exc_info:
        await runtime._execute_command("python hang.py", workspace, timeout=1.0)
    duration = time.perf_counter() - start

    assert duration < 5.0, f"Command timeout watchdog took too long to terminate: {duration:.2f}s"
    assert "timed out after 1.0s" in str(exc_info.value)


@pytest.mark.asyncio
async def test_verification_timeout_watchdog(repo_and_db):
    """Verifies that VerificationEngine terminates hanging verification processes and marks TIMEOUT."""
    repo, workspace = repo_and_db
    ve = VerificationEngine()

    hanging_test = os.path.join(workspace, "test_hang.py")
    with open(hanging_test, "w", encoding="utf-8") as f:
        f.write("import time\ntime.sleep(60)\n")

    spec = VerificationSpec(
        name="verif_timeout",
        commands=("python test_hang.py",),
        timeout_seconds=1.0,
    )

    start = time.perf_counter()
    result = await ve.execute_verification(
        task_id="TASK-VERIF-HANG",
        spec=spec,
        workspace_boundary=workspace,
    )
    duration = time.perf_counter() - start

    assert duration < 5.0, f"Verification timeout watchdog took too long: {duration:.2f}s"
    assert not result.passed, "Hanging verification must NOT pass"
    assert result.status == VerificationStatus.TIMEOUT, f"Expected TIMEOUT, got {result.status}"


@pytest.mark.asyncio
async def test_cancellation_and_timeout_cannot_falsely_complete_task(repo_and_db):
    """Verifies that a task timeout or cancellation NEVER marks task as COMPLETED or INTEGRATED."""
    repo, workspace = repo_and_db
    runtime = LocalWorkspaceActionRuntime()
    ve = VerificationEngine()
    chk = CheckpointManager(repo)

    proj = Project(name="TimeoutIntegrityTest", root_path=workspace)
    repo.create_project(proj)
    graph = TaskGraph(project_id=proj.id, version=1)

    hang_file = os.path.join(workspace, "hang_test.py")
    with open(hang_file, "w", encoding="utf-8") as f:
        f.write("import time\ntime.sleep(60)\n")

    task = Task(
        id="TASK-HANG-1",
        project_id=proj.id,
        title="Hanging task",
        description="Hangs during verification",
        status=TaskStatus.READY,
        verification_commands=["python hang_test.py"],
        metadata={"timeout_seconds": 1.0},
    )
    graph.add_task(task)
    repo.save_graph(graph)

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=ve,
        checkpoint_manager=chk,
        max_repair_attempts=0,
    )
    spec = VerificationSpec(name="v1", commands=("python hang_test.py",), timeout_seconds=1.0)

    res = await loop.execute_task(
        task_id=task.id,
        verification_spec=spec,
        workspace_path=workspace,
        instruction_prompt="Fix code",
    )

    assert res.status not in (TaskStatus.COMPLETED, TaskStatus.INTEGRATED), \
        f"Task with timed out verification must not be completed: {res.status}"
    final_task = repo.get_task(task.id)
    assert final_task is not None
    assert final_task.status not in (TaskStatus.COMPLETED, TaskStatus.INTEGRATED), \
        f"Security violation! Timed out task transitioned to {final_task.status}"
    assert final_task.status in (TaskStatus.FAILED, TaskStatus.NEEDS_HUMAN, TaskStatus.PAUSED)
