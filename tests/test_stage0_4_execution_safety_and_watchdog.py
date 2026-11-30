"""Stage 0.4 Execution Safety, Watchdog, Process-Tree Termination, and Startup Reconciliation Tests."""

import asyncio
import os
import shutil
import tempfile
import time
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.runtime.interface import AgentRuntime
from src.runtime.models import RuntimeConfig, AgentExecutionResult, RuntimeStatus
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus
from src.checkpoints.manager import CheckpointManager
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.scheduler.graph_scheduler import GraphExecutionScheduler
from src.scheduler.models import GraphExecutionStatus
from src.tasks.graph import TaskGraph, GraphStatus, TaskStatus
from src.tasks.models import Task, TaskPriority
from src.tasks.run import Run, RunStatus
from src.worktree.manager import WorktreeManager
from src.service.orchestrator import OrchestratorService
from src.project.models import Project


@pytest.fixture
def repo_and_db():
    db_fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(db_fd)
    db_mgr = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db_mgr)
    yield repo, db_mgr
    db_mgr.close()
    try:
        os.remove(db_path)
    except OSError:
        pass


@pytest.fixture
def temp_workspace():
    ws = tempfile.mkdtemp(prefix="aeo_safety_test_")
    yield ws
    shutil.rmtree(ws, ignore_errors=True)


class TestLocalRuntimeProcessSafety:
    """Tests process-tree cancellation and timeout cleanup in LocalWorkspaceActionRuntime."""

    @pytest.mark.asyncio
    async def test_runtime_cancel_terminates_active_process(self, temp_workspace):
        """runtime.cancel() must terminate active child process via kill_process_tree."""
        runtime = LocalWorkspaceActionRuntime()
        await runtime.initialize(RuntimeConfig(allowed_commands=["python"]))

        test_script = os.path.join(temp_workspace, "long_running.py")
        with open(test_script, "w") as f:
            f.write("import time\ntime.sleep(60)\n")

        killed_pids = []

        def mock_kill(pid):
            killed_pids.append(pid)

        with patch("src.runtime.local_action_runtime.kill_process_tree", side_effect=mock_kill):
            # Launch command task asynchronously
            exec_task = asyncio.create_task(
                runtime._execute_command("python long_running.py", workspace_path=temp_workspace, timeout=30.0)
            )

            # Wait briefly for subprocess spawn
            for _ in range(50):
                if runtime._current_proc is not None:
                    break
                await asyncio.sleep(0.05)

            assert runtime._current_proc is not None
            running_pid = runtime._current_proc.pid
            assert running_pid is not None

            # Cancel runtime
            await runtime.cancel()

            assert running_pid in killed_pids
            exec_task.cancel()
            try:
                await exec_task
            except (asyncio.CancelledError, TimeoutError, Exception):
                pass

    @pytest.mark.asyncio
    async def test_runtime_command_timeout_kills_process(self, temp_workspace):
        """Subprocess exceeding command timeout must trigger kill_process_tree."""
        runtime = LocalWorkspaceActionRuntime()
        await runtime.initialize(RuntimeConfig(allowed_commands=["python"]))

        test_script = os.path.join(temp_workspace, "hang.py")
        with open(test_script, "w") as f:
            f.write("import time\ntime.sleep(10)\n")

        killed_pids = []

        def mock_kill(pid):
            killed_pids.append(pid)

        with patch("src.runtime.local_action_runtime.kill_process_tree", side_effect=mock_kill):
            with pytest.raises(TimeoutError) as exc_info:
                await runtime._execute_command(
                    "python hang.py", workspace_path=temp_workspace, timeout=0.3
                )
            assert "timed out after 0.3s" in str(exc_info.value)
            assert len(killed_pids) > 0


class TestSingleTaskWatchdog:
    """Tests execution deadline and timeout handling in SingleTaskExecutionLoop."""

    @pytest.mark.asyncio
    async def test_single_task_execution_timeout_halts_agent(self, repo_and_db, temp_workspace):
        """SingleTaskExecutionLoop must halt hanging agent runtime and record failure."""
        repo, _ = repo_and_db
        repo.create_project(Project(id="proj-watchdog", name="WatchdogProject", root_path=temp_workspace))

        task = Task(
            id="task-watchdog-1",
            project_id="proj-watchdog",
            title="Hanging Task",
            status=TaskStatus.READY,
            verification_commands=["python -m pytest"],
        )
        repo.create_task(task)

        class HangingRuntime(AgentRuntime):
            async def initialize(self, config: RuntimeConfig) -> None:
                pass

            async def execute_task(self, prompt: str, workspace_path: str, timeout_seconds=None, event_callback=None):
                await asyncio.sleep(10.0)  # Hangs beyond timeout
                return AgentExecutionResult(status=RuntimeStatus.COMPLETED, text_output="done")

            async def cancel(self) -> None:
                self.cancelled = True

            async def check_health(self, model=None):
                return None

            async def close(self) -> None:
                pass

        hanging_runtime = HangingRuntime()
        hanging_runtime.cancelled = False

        verif_engine = VerificationEngine()
        chk_mgr = CheckpointManager(repository=repo)

        loop = SingleTaskExecutionLoop(
            repository=repo,
            runtime=hanging_runtime,
            verification_engine=verif_engine,
            checkpoint_manager=chk_mgr,
            enable_int5_recovery=False,
        )

        verif_spec = VerificationSpec(name="test_verif", commands=("python -m pytest",))

        # Execute with 0.4s timeout
        executed_task = await loop.execute_task(
            task_id="task-watchdog-1",
            verification_spec=verif_spec,
            workspace_path=temp_workspace,
            use_worktree=False,
            timeout_seconds=0.4,
        )

        assert hanging_runtime.cancelled is True
        assert executed_task.status == TaskStatus.FAILED


class TestGraphSchedulerWatchdogAndReconciliation:
    """Tests graph-level deadline, worktree reconciliation, and stale active run recovery."""

    @pytest.mark.asyncio
    async def test_graph_execution_deadline_pauses_graph(self, repo_and_db, temp_workspace):
        """GraphScheduler must pause execution when max_duration_seconds deadline is reached."""
        repo, _ = repo_and_db
        repo.create_project(Project(id="proj-deadline", name="DeadlineProject", root_path=temp_workspace))

        graph = TaskGraph(id="g-watchdog", project_id="proj-deadline", version=1, status=GraphStatus.APPROVED)
        t1 = Task(id="t-d1", project_id="proj-deadline", title="Task 1", status=TaskStatus.READY)
        t2 = Task(id="t-d2", project_id="proj-deadline", title="Task 2", status=TaskStatus.PENDING)
        graph.add_task(t1)
        graph.add_task(t2)
        graph.add_dependency(task_id="t-d2", depends_on_task_id="t-d1")
        repo.create_graph(graph)

        class SlowRuntime(AgentRuntime):
            async def initialize(self, config: RuntimeConfig) -> None:
                pass

            async def execute_task(self, prompt: str, workspace_path: str, timeout_seconds=None, event_callback=None):
                await asyncio.sleep(0.5)
                return AgentExecutionResult(status=RuntimeStatus.COMPLETED, text_output="done")

            async def cancel(self) -> None:
                pass

            async def check_health(self, model=None):
                return None

            async def close(self) -> None:
                pass

        runtime = SlowRuntime()
        verif_engine = VerificationEngine()
        chk_mgr = CheckpointManager(repository=repo)

        scheduler = GraphExecutionScheduler(
            repository=repo,
            runtime=runtime,
            verification_engine=verif_engine,
            checkpoint_manager=chk_mgr,
        )

        # Set max_duration_seconds to 0.3s (so after task 1 takes 0.5s, graph pauses before task 2)
        result = await scheduler.run_graph(
            project_id="proj-deadline",
            version=1,
            workspace_path=temp_workspace,
            max_duration_seconds=0.3,
        )

        assert result.status == GraphExecutionStatus.PAUSED
        assert "Execution deadline exceeded" in result.reason

    def test_reconcile_graph_state_cleans_stale_active_runs(self, repo_and_db, temp_workspace):
        """reconcile_graph_state must transition stale RunStatus.ACTIVE runs to RunStatus.FAILED."""
        repo, _ = repo_and_db
        repo.create_project(Project(id="proj-recon", name="ReconProject", root_path=temp_workspace))

        graph = TaskGraph(id="g-recon", project_id="proj-recon", version=1, status=GraphStatus.APPROVED)
        t1 = Task(id="t-recon-1", project_id="proj-recon", title="Task 1", status=TaskStatus.RUNNING)
        graph.add_task(t1)
        repo.create_graph(graph)

        # Create active run left behind by simulated crash
        stale_run = Run(
            id="stale-run-123",
            project_id="proj-recon",
            target_task_id="t-recon-1",
            status=RunStatus.ACTIVE,
        )
        repo.create_run(stale_run)

        runtime = MagicMock()
        verif_engine = VerificationEngine()
        chk_mgr = CheckpointManager(repository=repo)

        scheduler = GraphExecutionScheduler(
            repository=repo,
            runtime=runtime,
            verification_engine=verif_engine,
            checkpoint_manager=chk_mgr,
        )

        # Run reconciliation
        scheduler.reconcile_graph_state("proj-recon", 1, temp_workspace)

        # Stale run must be marked FAILED
        runs = repo.get_runs_for_task("t-recon-1")
        assert len(runs) == 1
        assert runs[0].status == RunStatus.FAILED

        # Task must be transitioned to READY
        reloaded_task = repo.get_task("t-recon-1")
        assert reloaded_task.status == TaskStatus.READY

    def test_reconcile_graph_state_invokes_worktree_reconciliation(self, repo_and_db, temp_workspace):
        """reconcile_graph_state must safely invoke worktree_manager.reconcile_orphaned_worktrees."""
        repo, _ = repo_and_db
        repo.create_project(Project(id="proj-wt-recon", name="WtReconProject", root_path=temp_workspace))

        graph = TaskGraph(id="g-wt-recon", project_id="proj-wt-recon", version=1, status=GraphStatus.APPROVED)
        t1 = Task(id="t-wt-1", project_id="proj-wt-recon", title="Task 1", status=TaskStatus.READY)
        graph.add_task(t1)
        repo.create_graph(graph)

        mock_wt_mgr = MagicMock()
        mock_wt_mgr.is_git_repository.return_value = True
        mock_wt_mgr.reconcile_orphaned_worktrees.return_value = []

        runtime = MagicMock()
        verif_engine = VerificationEngine()
        chk_mgr = CheckpointManager(repository=repo)

        scheduler = GraphExecutionScheduler(
            repository=repo,
            runtime=runtime,
            verification_engine=verif_engine,
            checkpoint_manager=chk_mgr,
            worktree_manager=mock_wt_mgr,
        )

        scheduler.reconcile_graph_state("proj-wt-recon", 1, temp_workspace)

        mock_wt_mgr.reconcile_orphaned_worktrees.assert_called_once_with(temp_workspace)


class TestProcessLifecycleIntegrity:
    """Verifies process handle isolation, cancellation race conditions, and clean handle clearing."""

    @pytest.mark.asyncio
    async def test_runtime_cancel_before_spawn_aborts_without_leaking_process(self, temp_workspace):
        """Pre-spawn cancellation must abort immediately with CancelledError without leaking a process."""
        runtime = LocalWorkspaceActionRuntime()
        await runtime.initialize(RuntimeConfig(allowed_commands=["python"]))
        await runtime.cancel()

        test_script = os.path.join(temp_workspace, "noop.py")
        with open(test_script, "w") as f:
            f.write("print('hello')\n")

        with pytest.raises(asyncio.CancelledError):
            await runtime._execute_command("python noop.py", workspace_path=temp_workspace)

        assert runtime._current_proc is None

    @pytest.mark.asyncio
    async def test_process_handle_cleared_after_successful_completion(self, temp_workspace):
        """Process handle must be reset to None immediately upon command completion."""
        runtime = LocalWorkspaceActionRuntime()
        await runtime.initialize(RuntimeConfig(allowed_commands=["python"]))

        test_script = os.path.join(temp_workspace, "quick.py")
        with open(test_script, "w") as f:
            f.write("print('quick_done')\n")

        out = await runtime._execute_command("python quick.py", workspace_path=temp_workspace)
        assert "quick_done" in out
        assert runtime._current_proc is None

    @pytest.mark.asyncio
    async def test_task_cancellation_marks_run_failed_and_cancels_runtime(self, repo_and_db, temp_workspace):
        """External cancellation of single task loop must invoke runtime.cancel() and mark run FAILED."""
        repo, _ = repo_and_db
        repo.create_project(Project(id="proj-cancel", name="CancelProject", root_path=temp_workspace))
        task = Task(id="t-cancel-1", project_id="proj-cancel", title="Cancel Task", status=TaskStatus.READY)
        repo.create_task(task)

        class CancellableRuntime(AgentRuntime):
            def __init__(self):
                self.cancelled = False

            async def initialize(self, config=None):
                pass

            async def execute_task(self, prompt, workspace_path, timeout_seconds=None, event_callback=None):
                await asyncio.sleep(10.0)
                return AgentExecutionResult(status=RuntimeStatus.COMPLETED, text_output="done")

            async def cancel(self):
                self.cancelled = True

            async def close(self):
                pass

        runtime = CancellableRuntime()
        verif = VerificationEngine()
        chk = CheckpointManager(repository=repo)
        loop = SingleTaskExecutionLoop(
            repository=repo,
            runtime=runtime,
            verification_engine=verif,
            checkpoint_manager=chk,
        )

        exec_coro = loop.execute_task(
            task_id="t-cancel-1",
            verification_spec=VerificationSpec(name="v", commands=("pytest",)),
            workspace_path=temp_workspace,
            use_worktree=False,
        )
        task_future = asyncio.create_task(exec_coro)
        await asyncio.sleep(0.1)

        task_future.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task_future

        assert runtime.cancelled is True
        runs = repo.get_runs_for_task("t-cancel-1")
        assert len(runs) == 1
        assert runs[0].status == RunStatus.FAILED
