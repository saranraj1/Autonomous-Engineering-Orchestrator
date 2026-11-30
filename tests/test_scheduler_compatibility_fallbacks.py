"""Regression test suite for Priority 1: Compatibility Fallback Defect Remediation.

Verifies:
1. Legacy runtimes without timeout_seconds are invoked with legacy parameters cleanly.
2. Modern runtimes with timeout_seconds receive the timeout parameter cleanly.
3. Runtimes raising internal TypeErrors are NEVER retried with a legacy signature.
4. Task loops raising internal TypeErrors are NEVER retried with fallback signatures.
5. Invariant: Tasks execute at most once per scheduled attempt.
"""

import sys
import os
import pytest
import asyncio
from typing import Any
from pathlib import Path

from src.runtime.interface import AgentRuntime
from src.runtime.models import AgentExecutionResult, RuntimeStatus
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.scheduler.graph_scheduler import GraphExecutionScheduler
from src.tasks.graph import TaskGraph, GraphStatus
from src.tasks.models import Task, TaskStatus, TaskPriority
from src.project.models import Project
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec
from src.checkpoints.manager import CheckpointManager
from src.checkpoints.recovery import ThreeTierRecoveryEngine
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository


class LegacyMockRuntime(AgentRuntime):
    """Scenario 1: Legacy runtime that only accepts (prompt, workspace_path, event_callback=None)."""
    def __init__(self):
        self.call_count = 0
        self.invocations: list[dict[str, Any]] = []

    async def initialize(self, config=None):
        pass

    async def cancel(self):
        pass

    async def close(self):
        pass

    async def execute_task(self, prompt: str, workspace_path: str, event_callback=None) -> AgentExecutionResult:
        self.call_count += 1
        self.invocations.append({"prompt": prompt, "workspace_path": workspace_path})
        return AgentExecutionResult(status=RuntimeStatus.COMPLETED, text_output="legacy_ok")


class ModernMockRuntime(AgentRuntime):
    """Scenario 2: Modern runtime accepting timeout_seconds."""
    def __init__(self):
        self.call_count = 0
        self.invocations: list[dict[str, Any]] = []

    async def initialize(self, config=None):
        pass

    async def cancel(self):
        pass

    async def close(self):
        pass

    async def execute_task(
        self, prompt: str, workspace_path: str, timeout_seconds: float | None = None, event_callback=None
    ) -> AgentExecutionResult:
        self.call_count += 1
        self.invocations.append({"prompt": prompt, "workspace_path": workspace_path, "timeout_seconds": timeout_seconds})
        return AgentExecutionResult(status=RuntimeStatus.COMPLETED, text_output="modern_ok")


class ModernRuntimeInternalTypeError(AgentRuntime):
    """Scenario 3: Modern runtime accepting timeout_seconds but raising TypeError internally after starting."""
    def __init__(self):
        self.call_count = 0

    async def initialize(self, config=None):
        pass

    async def cancel(self):
        pass

    async def close(self):
        pass

    async def execute_task(
        self, prompt: str, workspace_path: str, timeout_seconds: float | None = None, event_callback=None
    ) -> AgentExecutionResult:
        self.call_count += 1
        # Real-world scenario: internal coding error or library bug inside agent runtime
        raise TypeError("Internal runtime exception: unsupported operand type(s) for +: 'NoneType' and 'int'")


class LegacyTaskLoop:
    """Task loop accepting only 4 arguments (legacy signature)."""
    def __init__(self, repository):
        self.repository = repository
        self.call_count = 0

    async def execute_task(self, task_id, verification_spec, workspace_path, instruction_prompt):
        self.call_count += 1
        task = self.repository.get_task(task_id)
        if task.status == TaskStatus.READY:
            task = self.repository.transition_task_status(task_id, TaskStatus.RUNNING)
            task = self.repository.transition_task_status(task_id, TaskStatus.COMPLETED)
        return task


class ModernTaskLoopInternalTypeError:
    """Scenario 4: Modern task loop that accepts all arguments, produces side effects, and raises TypeError."""
    def __init__(self, repository):
        self.repository = repository
        self.call_count = 0
        self.side_effects: list[str] = []

    async def execute_task(
        self,
        task_id: str,
        verification_spec: Any,
        workspace_path: str,
        instruction_prompt: str,
        base_ref: str = "HEAD",
        integration_policy: Any = None,
        cleanup_policy: Any = None,
        timeout_seconds: float | None = None,
    ):
        self.call_count += 1
        self.side_effects.append(f"side_effect_pass_{self.call_count}")
        # Produce side-effect in database: transition task to RUNNING
        task = self.repository.get_task(task_id)
        if task.status == TaskStatus.READY:
            self.repository.transition_task_status(task_id, TaskStatus.RUNNING)
        # Internal bug inside task loop:
        raise TypeError("Internal task loop defect: tuple index out of range")


@pytest.fixture
def test_env(tmp_path: Path):
    db_path = str(tmp_path / "audit_test.db")
    db = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db)
    ws = tmp_path / "workspace"
    ws.mkdir()
    proj = Project(id="proj-audit-1", name="Audit Proj", root_path=str(ws))
    repo.create_project(proj)
    return {"repo": repo, "proj": proj, "ws": str(ws), "db": db}


@pytest.mark.asyncio
async def test_scenario_1_legacy_runtime_succeeds_once(test_env):
    """Scenario 1: Legacy runtime without timeout_seconds is called once and succeeds."""
    repo = test_env["repo"]
    ws = test_env["ws"]
    runtime = LegacyMockRuntime()
    verif = VerificationEngine()
    chk = CheckpointManager(repository=repo)

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verif,
        checkpoint_manager=chk,
    )

    result = await loop._safe_execute_runtime("prompt text", ws, timeout_seconds=10.0)
    assert result.status == RuntimeStatus.COMPLETED
    assert result.text_output == "legacy_ok"
    assert runtime.call_count == 1


@pytest.mark.asyncio
async def test_scenario_2_modern_runtime_succeeds_once(test_env):
    """Scenario 2: Modern runtime with timeout_seconds is called once with timeout passed."""
    repo = test_env["repo"]
    ws = test_env["ws"]
    runtime = ModernMockRuntime()
    verif = VerificationEngine()
    chk = CheckpointManager(repository=repo)

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verif,
        checkpoint_manager=chk,
    )

    result = await loop._safe_execute_runtime("prompt text", ws, timeout_seconds=10.0)
    assert result.status == RuntimeStatus.COMPLETED
    assert result.text_output == "modern_ok"
    assert runtime.call_count == 1
    assert runtime.invocations[0]["timeout_seconds"] == 10.0


@pytest.mark.asyncio
async def test_scenario_3_runtime_internal_type_error_never_retried(test_env):
    """Scenario 3 & 5: Internal TypeError inside modern runtime must NOT trigger fallback retry."""
    repo = test_env["repo"]
    ws = test_env["ws"]
    runtime = ModernRuntimeInternalTypeError()
    verif = VerificationEngine()
    chk = CheckpointManager(repository=repo)

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verif,
        checkpoint_manager=chk,
    )

    with pytest.raises(TypeError, match="unsupported operand type"):
        await loop._safe_execute_runtime("prompt text", ws, timeout_seconds=10.0)

    # Must be called EXACTLY once!
    assert runtime.call_count == 1, f"Defect: Runtime executed {runtime.call_count} times instead of 1!"


@pytest.mark.asyncio
async def test_scenario_4_task_loop_internal_type_error_never_retried_within_attempt(test_env):
    """Scenario 4 & 5: Internal TypeError inside task loop must NOT trigger fallback retry in graph scheduler.
    
    With max_attempts=1, task loop must execute EXACTLY once (proving zero fallback retry).
    Before fix, this executed 2 times (initial call + legacy fallback retry).
    """
    repo = test_env["repo"]
    ws = test_env["ws"]
    task_loop = ModernTaskLoopInternalTypeError(repo)
    runtime = ModernMockRuntime()
    verif = VerificationEngine()
    chk = CheckpointManager(repository=repo)
    rec = ThreeTierRecoveryEngine(repository=repo)

    graph = TaskGraph(id="g-audit", project_id=test_env["proj"].id, version=1, status=GraphStatus.APPROVED)
    t1 = Task(id="t-audit-1", project_id=test_env["proj"].id, title="Audit Task", status=TaskStatus.READY, max_attempts=1)
    graph.add_task(t1)
    repo.create_graph(graph)

    scheduler = GraphExecutionScheduler(
        repository=repo,
        runtime=runtime,
        verification_engine=verif,
        checkpoint_manager=chk,
        recovery_engine=rec,
        single_task_loop=task_loop,
    )

    await scheduler.run_graph(test_env["proj"].id, 1, ws)

    # Must be called EXACTLY once! Side effects must occur once!
    assert task_loop.call_count == 1, f"Defect: Task loop executed {task_loop.call_count} times! Side effects: {task_loop.side_effects}"
    assert len(task_loop.side_effects) == 1
