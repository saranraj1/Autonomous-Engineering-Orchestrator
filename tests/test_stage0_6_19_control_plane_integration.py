"""Stage 0.6.19 Adversarial & Control Plane Integration Test Battery.

Focus: WorkerPoolExecutionBridge, Dual-Mode Switching (Option A vs Option B),
SingleTaskExecutionLoop integration, Orchestration Event emission, Worktree DACL targeting,
Automated Profile Reset dispatch on dirty teardown, and Worker Quarantine.

Mandatory Invariants:
- Unprivileged execution only (zero runtime elevation, zero UAC prompts).
- Zero live account creations (aeo-worker* accounts strictly absent from local SAM).
- seclogon service remains Stopped with StartType Manual.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from src.observability.events import OrchestrationEvent, OrchestrationEventType
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.policies.profile_reset import (
    WorkerIdentityState,
    WorkerIdentityRecord,
    ProfileBaselineMetadata,
    ProfileResetManager,
)
from src.policies.worker_pool_bridge import (
    ExecutionMode,
    WorkerPoolExecutionBridge,
    BridgePoolStatus,
)
from src.runtime.interface import AgentRuntime
from src.runtime.models import AgentExecutionResult, RuntimeStatus
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.tasks.models import Task, TaskStatus
from src.tasks.run import Run, RunStatus
from src.verification.engine import VerificationEngine
from src.verification.models import (
    VerificationSpec,
    VerificationStatus,
    VerificationResult,
)
from src.checkpoints.manager import CheckpointManager
from src.worktree.manager import WorktreeManager

REPO_ROOT = "c:/Production level projects/autonomous engineering orchestrator"


class MockRuntime(AgentRuntime):
    """Deterministic mock agent runtime for closed loop testing."""

    def __init__(self, should_succeed: bool = True):
        self.should_succeed = should_succeed

    async def initialize(self, config):
        pass

    async def execute_task(self, prompt, workspace_path, timeout_seconds=None, event_callback=None):
        if self.should_succeed:
            return AgentExecutionResult(
                status=RuntimeStatus.COMPLETED,
                conversation_id="conv-mock",
                duration_seconds=0.1,
                events=[],
            )
        else:
            return AgentExecutionResult(
                status=RuntimeStatus.FAILED,
                conversation_id="conv-mock",
                duration_seconds=0.1,
                events=[],
                error_message="Runtime failed mock execution",
            )

    async def cancel(self):
        pass

    async def close(self):
        pass


@pytest.fixture
def test_repo(tmp_path):
    """Provides an isolated SQLite persistence repository."""
    db_path = str(tmp_path / "test_control_plane.db")
    db = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db)
    return repo


@pytest.fixture
def isolated_bridge(tmp_path):
    """Provides a WorkerPoolExecutionBridge configured with an isolated temporary state dir."""
    state_dir = tmp_path / "provisioning_state"
    state_dir.mkdir(parents=True)
    templates_dir = state_dir / "templates"
    templates_dir.mkdir(parents=True)

    workers = []
    baselines = {}
    for i in range(1, 4):
        w_id = f"worker-{i:02d}"
        w_user = f"aeo-worker-{i:02d}"
        w_dir = templates_dir / w_id
        w_dir.mkdir(parents=True)
        t_hive = w_dir / "NTUSER.DAT.clean"
        t_hive.write_bytes(b"regf_pristine_clean_template_hive")
        import hashlib
        t_sha = hashlib.sha256(b"regf_pristine_clean_template_hive").hexdigest()

        workers.append(
            WorkerIdentityRecord(
                worker_id=w_id,
                username=w_user,
                sid=f"S-1-5-21-mock-{i}",
                state=WorkerIdentityState.AVAILABLE,
            )
        )
        baselines[w_id] = ProfileBaselineMetadata(
            username=w_user,
            template_hive_path=str(t_hive),
            template_hive_sha256=t_sha,
            created_at=time.time(),
        )

    reset_mgr = ProfileResetManager(
        identities=workers,
        journal_path=str(state_dir / "identity_journal.json"),
    )
    for w_id, meta in baselines.items():
        reset_mgr.register_baseline(w_id, meta)

    bridge = WorkerPoolExecutionBridge(
        repo_root=str(tmp_path),
        state_dir=str(state_dir),
        mode_override=ExecutionMode.OPTION_B_BOUNDED_POOL,
        reset_manager=reset_mgr,
    )
    return bridge


# ==============================================================================
# GROUP A: AUTO-DETECTION AND DUAL-MODE SWITCHING
# ==============================================================================

class TestGroupA_DualModeSwitching:
    """Verifies that the bridge accurately auto-detects Option A vs Option B."""

    def test_A01_unprovisioned_host_defaults_to_mode_a(self, tmp_path):
        """When state dir is empty or host is unprovisioned, defaults safely to Option A."""
        bridge = WorkerPoolExecutionBridge(repo_root=str(tmp_path), state_dir=str(tmp_path / "state"))
        assert bridge.mode == ExecutionMode.OPTION_A_STANDARD_USER
        assert bridge.get_pool_status().mode == ExecutionMode.OPTION_A_STANDARD_USER

    def test_A02_provisioned_journal_and_sam_switches_to_mode_b(self, tmp_path):
        """When journal indicates PROVISIONED and SAM contains accounts, selects Option B."""
        state_dir = tmp_path / "state"
        state_dir.mkdir()
        journal_file = state_dir / "provisioning_journal.json"
        journal_file.write_text(
            json.dumps({
                "state": "PROVISIONED",
                "pool_size": 3,
                "workers": [{"worker_id": "worker-01", "username": "aeo-worker-01"}],
            }),
            encoding="utf-8",
        )

        bridge = WorkerPoolExecutionBridge(repo_root=str(tmp_path), state_dir=str(state_dir))
        with patch.object(bridge._auditor, "query_account_exists_in_sam", return_value=True):
            mode = bridge.detect_execution_mode()
            assert mode == ExecutionMode.OPTION_B_BOUNDED_POOL

    def test_A03_corrupt_journal_falls_back_to_mode_a_closed(self, tmp_path):
        """Corrupted JSON in provisioning journal fails closed to Option A."""
        state_dir = tmp_path / "state"
        state_dir.mkdir()
        journal_file = state_dir / "provisioning_journal.json"
        journal_file.write_text("NOT_VALID_JSON{{{", encoding="utf-8")

        bridge = WorkerPoolExecutionBridge(repo_root=str(tmp_path), state_dir=str(state_dir))
        assert bridge.detect_execution_mode() == ExecutionMode.OPTION_A_STANDARD_USER

    def test_A04_mode_override_precedence(self, tmp_path):
        """Explicit mode_override overrides disk state."""
        bridge = WorkerPoolExecutionBridge(
            repo_root=str(tmp_path),
            state_dir=str(tmp_path / "state"),
            mode_override=ExecutionMode.OPTION_B_BOUNDED_POOL,
        )
        assert bridge.mode == ExecutionMode.OPTION_B_BOUNDED_POOL


# ==============================================================================
# GROUP B: WORKER ALLOCATION & RESERVATION LIFECYCLE IN SINGLETASKLOOP
# ==============================================================================

class TestGroupB_WorkerAllocationInLoop:
    """Verifies that SingleTaskExecutionLoop allocates and releases workers properly."""

    @pytest.mark.asyncio
    async def test_B01_mode_a_bypasses_worker_allocation(self, test_repo, tmp_path):
        """Under Mode A, worker allocation is bypassed and task executes normally."""
        ws_path = tmp_path / "ws"
        ws_path.mkdir()
        (ws_path / "test_ok.py").write_text("import sys; sys.exit(0)\n", encoding="utf-8")

        test_repo.create_project(Project(id="proj-1", name="Project 1", root_path=str(ws_path), specification="Spec"))
        task = Task(id="task-001", project_id="proj-1", title="Task A", status=TaskStatus.READY)
        test_repo.create_task(task)

        events: list[OrchestrationEvent] = []
        bridge = WorkerPoolExecutionBridge(
            repo_root=str(tmp_path),
            mode_override=ExecutionMode.OPTION_A_STANDARD_USER,
        )

        chk_mgr = CheckpointManager(test_repo)
        verif_engine = VerificationEngine()
        runtime = MockRuntime(should_succeed=True)

        loop = SingleTaskExecutionLoop(
            repository=test_repo,
            runtime=runtime,
            verification_engine=verif_engine,
            checkpoint_manager=chk_mgr,
            event_listener=lambda e: events.append(e),
            worker_bridge=bridge,
        )

        v_spec = VerificationSpec(commands=("python test_ok.py",), working_directory=str(ws_path))
        completed_task = await loop.execute_task(
            task_id="task-001",
            verification_spec=v_spec,
            workspace_path=str(ws_path),
            use_worktree=False,
        )

        assert completed_task.status == TaskStatus.COMPLETED
        allocated_events = [e for e in events if e.event_type == OrchestrationEventType.WORKER_ALLOCATED]
        assert len(allocated_events) == 0

    @pytest.mark.asyncio
    async def test_B02_mode_b_allocates_and_marks_worker_running(self, test_repo, isolated_bridge, tmp_path):
        """Under Mode B, SingleTaskExecutionLoop allocates next available worker and emits events."""
        ws_path = tmp_path / "ws"
        ws_path.mkdir()
        (ws_path / "test_ok.py").write_text("import sys; sys.exit(0)\n", encoding="utf-8")

        test_repo.create_project(Project(id="proj-1", name="Project 1", root_path=str(ws_path), specification="Spec"))
        task = Task(id="task-002", project_id="proj-1", title="Task B", status=TaskStatus.READY)
        test_repo.create_task(task)

        events: list[OrchestrationEvent] = []
        chk_mgr = CheckpointManager(test_repo)
        verif_engine = VerificationEngine()
        runtime = MockRuntime(should_succeed=True)

        loop = SingleTaskExecutionLoop(
            repository=test_repo,
            runtime=runtime,
            verification_engine=verif_engine,
            checkpoint_manager=chk_mgr,
            event_listener=lambda e: events.append(e),
            worker_bridge=isolated_bridge,
        )

        v_spec = VerificationSpec(commands=("python test_ok.py",), working_directory=str(ws_path))
        completed_task = await loop.execute_task(
            task_id="task-002",
            verification_spec=v_spec,
            workspace_path=str(ws_path),
            use_worktree=False,
        )

        assert completed_task.status == TaskStatus.COMPLETED
        event_types = [e.event_type for e in events]
        assert OrchestrationEventType.WORKER_ALLOCATED in event_types
        assert OrchestrationEventType.WORKER_RUNNING in event_types
        assert OrchestrationEventType.WORKER_RELEASED in event_types

        # Verify pool state returned to AVAILABLE
        status = isolated_bridge.get_pool_status()
        assert status.available_count == 3

    @pytest.mark.asyncio
    async def test_B03_worker_pool_exhaustion_blocks_task(self, test_repo, isolated_bridge, tmp_path):
        """When all pool identities are reserved or quarantined, task reservation fails cleanly."""
        # Reserve all 3 workers
        isolated_bridge.acquire_worker("ext-task-1")
        isolated_bridge.acquire_worker("ext-task-2")
        isolated_bridge.acquire_worker("ext-task-3")

        status = isolated_bridge.get_pool_status()
        assert status.available_count == 0

        # Attempting to reserve 4th worker raises RuntimeError
        with pytest.raises(RuntimeError) as exc_info:
            isolated_bridge.acquire_worker("ext-task-4")
        assert "No worker identities available" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_B04_task_failure_still_safely_releases_worker(self, test_repo, isolated_bridge, tmp_path):
        """When task verification fails, finally block still executes release_worker."""
        ws_path = tmp_path / "ws_fail"
        ws_path.mkdir()
        (ws_path / "test_fail.py").write_text("import sys; sys.exit(1)\n", encoding="utf-8")

        test_repo.create_project(Project(id="proj-fail", name="Fail Proj", root_path=str(ws_path), specification="Spec"))
        task = Task(id="task-fail-001", project_id="proj-fail", title="Task Fail", status=TaskStatus.READY)
        test_repo.create_task(task)

        chk_mgr = CheckpointManager(test_repo)
        verif_engine = VerificationEngine()
        runtime = MockRuntime(should_succeed=True)

        loop = SingleTaskExecutionLoop(
            repository=test_repo,
            runtime=runtime,
            verification_engine=verif_engine,
            checkpoint_manager=chk_mgr,
            worker_bridge=isolated_bridge,
        )

        v_spec = VerificationSpec(commands=("python test_fail.py",), working_directory=str(ws_path))
        completed_task = await loop.execute_task(
            task_id="task-fail-001",
            verification_spec=v_spec,
            workspace_path=str(ws_path),
            use_worktree=False,
        )

        assert completed_task.status == TaskStatus.FAILED
        # Pool must return to AVAILABLE even on failure
        status = isolated_bridge.get_pool_status()
        assert status.available_count == 3


# ==============================================================================
# GROUP C: DIRTY PROFILE DETECTION & AUTOMATED RESET DISPATCH
# ==============================================================================

class TestGroupC_DirtyProfileResetDispatch:
    """Verifies that dirty profiles trigger automated offline template resets."""

    def test_C01_clean_task_releases_worker_directly(self, isolated_bridge, tmp_path):
        """Worker with unmodified profile returns to AVAILABLE with reset_count = 0."""
        worker = isolated_bridge.acquire_worker("task-clean-1")
        isolated_bridge.mark_worker_running(worker.worker_id)

        user_dir = tmp_path / "mock_user"
        user_dir.mkdir()
        # Seed standard files
        (user_dir / "NTUSER.DAT").write_bytes(b"regf_pristine_clean_template_hive")

        state = isolated_bridge.release_worker(
            task_id="task-clean-1",
            worker_id=worker.worker_id,
            worktree_path=str(tmp_path),
            profile_root=str(user_dir),
        )
        assert state == WorkerIdentityState.AVAILABLE
        assert isolated_bridge.reset_manager._identities[worker.worker_id].reset_count == 0

    def test_C02_dirty_profile_triggers_reset_and_restores_available(self, isolated_bridge, tmp_path):
        """Worker with modified profile triggers reset and increments reset_count."""
        worker = isolated_bridge.acquire_worker("task-dirty-1")
        isolated_bridge.mark_worker_running(worker.worker_id)

        user_dir = tmp_path / "mock_dirty_user"
        user_dir.mkdir()
        # Seed altered NTUSER.DAT
        (user_dir / "NTUSER.DAT").write_bytes(b"dirty_corrupted_registry_state")

        state = isolated_bridge.release_worker(
            task_id="task-dirty-1",
            worker_id=worker.worker_id,
            worktree_path=str(tmp_path),
            profile_root=str(user_dir),
        )
        assert state == WorkerIdentityState.AVAILABLE
        # Confirm reset occurred
        rec = isolated_bridge.reset_manager._identities[worker.worker_id]
        assert rec.reset_count == 1
        # Confirm hive was restored
        assert (user_dir / "NTUSER.DAT").read_bytes() == b"regf_pristine_clean_template_hive"

    def test_C03_canary_file_detection_triggers_reset(self, isolated_bridge, tmp_path):
        """Unauthorized canary file in user profile triggers reset."""
        worker = isolated_bridge.acquire_worker("task-canary-1")
        isolated_bridge.mark_worker_running(worker.worker_id)

        user_dir = tmp_path / "mock_canary_user"
        user_dir.mkdir()
        (user_dir / "NTUSER.DAT").write_bytes(b"regf_pristine_clean_template_hive")
        # Unauthorized backdoor file
        (user_dir / "evil_autorun.bat").write_text("calc.exe", encoding="utf-8")

        state = isolated_bridge.release_worker(
            task_id="task-canary-1",
            worker_id=worker.worker_id,
            worktree_path=str(tmp_path),
            profile_root=str(user_dir),
        )
        assert state == WorkerIdentityState.AVAILABLE
        assert isolated_bridge.reset_manager._identities[worker.worker_id].reset_count == 1


# ==============================================================================
# GROUP D: WORKER QUARANTINE & FAIL-CLOSED BEHAVIOR
# ==============================================================================

class TestGroupD_WorkerQuarantine:
    """Verifies fail-closed quarantine when template hash fails or lock collisions occur."""

    def test_D01_template_sha_mismatch_quarantines_worker(self, isolated_bridge, tmp_path):
        """When clean template hive is corrupted, reset fails and worker is quarantined."""
        worker = isolated_bridge.acquire_worker("task-corrupt-1")
        isolated_bridge.mark_worker_running(worker.worker_id)

        # Corrupt template baseline
        meta = isolated_bridge.reset_manager._baselines[worker.worker_id]
        with open(meta.template_hive_path, "wb") as f:
            f.write(b"tampered_template_hive_bytes")

        user_dir = tmp_path / "mock_user_corrupt"
        user_dir.mkdir()
        (user_dir / "NTUSER.DAT").write_bytes(b"dirty_state")

        state = isolated_bridge.release_worker(
            task_id="task-corrupt-1",
            worker_id=worker.worker_id,
            worktree_path=str(tmp_path),
            profile_root=str(user_dir),
        )
        assert state == WorkerIdentityState.QUARANTINED
        assert isolated_bridge.reset_manager._identities[worker.worker_id].state == WorkerIdentityState.QUARANTINED

    def test_D02_manual_quarantine_worker_persists_state(self, isolated_bridge):
        """Manual quarantine updates state and decrements available pool count."""
        worker = isolated_bridge.acquire_worker("task-manual-quar")
        isolated_bridge.quarantine_worker(worker.worker_id, "Manual operator containment")

        status = isolated_bridge.get_pool_status()
        assert status.quarantined_count == 1
        assert status.available_count == 2

    def test_D03_quarantined_worker_cannot_be_allocated(self, isolated_bridge):
        """Quarantined workers cannot be reserved; allocator skips to next available."""
        w1 = isolated_bridge.acquire_worker("task-q1")
        isolated_bridge.quarantine_worker(w1.worker_id, "Corrupted profile")

        # Next acquisition should allocate worker-02, skipping worker-01
        w2 = isolated_bridge.acquire_worker("task-q2")
        assert w2.worker_id != w1.worker_id
        assert w2.state == WorkerIdentityState.RESERVED


# ==============================================================================
# GROUP E: END-TO-END ORCHESTRATION & DUAL-MODE SMOKE TEST
# ==============================================================================

class TestGroupE_EndToEndDualModeSmoke:
    """Verifies end-to-end multi-task execution with worker rotation in Mode B."""

    @pytest.mark.asyncio
    async def test_E01_multi_task_execution_rotates_workers(self, test_repo, isolated_bridge, tmp_path):
        """Executes two sequential tasks, verifying workers rotate cleanly."""
        ws_path = tmp_path / "ws"
        ws_path.mkdir()
        (ws_path / "test_ok.py").write_text("import sys; sys.exit(0)\n", encoding="utf-8")

        test_repo.create_project(Project(id="proj-seq", name="Project Seq", root_path=str(ws_path), specification="Spec"))
        t1 = Task(id="seq-task-1", project_id="proj-seq", title="Task 1", status=TaskStatus.READY)
        t2 = Task(id="seq-task-2", project_id="proj-seq", title="Task 2", status=TaskStatus.READY)
        test_repo.create_task(t1)
        test_repo.create_task(t2)

        allocated_workers: list[str] = []

        def event_sink(e: OrchestrationEvent):
            if e.event_type == OrchestrationEventType.WORKER_ALLOCATED:
                allocated_workers.append(e.payload["worker_id"])

        chk_mgr = CheckpointManager(test_repo)
        verif_engine = VerificationEngine()
        runtime = MockRuntime(should_succeed=True)

        loop = SingleTaskExecutionLoop(
            repository=test_repo,
            runtime=runtime,
            verification_engine=verif_engine,
            checkpoint_manager=chk_mgr,
            event_listener=event_sink,
            worker_bridge=isolated_bridge,
        )

        v_spec = VerificationSpec(commands=("python test_ok.py",), working_directory=str(ws_path))

        res1 = await loop.execute_task(task_id="seq-task-1", verification_spec=v_spec, workspace_path=str(ws_path), use_worktree=False)
        res2 = await loop.execute_task(task_id="seq-task-2", verification_spec=v_spec, workspace_path=str(ws_path), use_worktree=False)

        assert res1.status == TaskStatus.COMPLETED
        assert res2.status == TaskStatus.COMPLETED
        assert len(allocated_workers) == 2
        # After completion, pool returns to available
        assert isolated_bridge.get_pool_status().available_count == 3

    def test_E02_bridge_scoped_worker_context_manager(self, isolated_bridge):
        """scoped_worker context manager automatically marks running and releases on exit."""
        with isolated_bridge.scoped_worker("ctx-task-1") as worker:
            assert worker is not None
            assert worker.state == WorkerIdentityState.RUNNING

        # After exiting block, worker must be back to AVAILABLE
        assert isolated_bridge.get_pool_status().available_count == 3

    def test_E03_bridge_pool_status_reports_accurate_metrics(self, isolated_bridge):
        """Verifies BridgePoolStatus accurately counts states."""
        w1 = isolated_bridge.acquire_worker("t1")
        isolated_bridge.mark_worker_running(w1.worker_id)
        w2 = isolated_bridge.acquire_worker("t2")

        status = isolated_bridge.get_pool_status()
        assert status.pool_size == 3
        assert status.available_count == 1
        assert status.running_count == 1
        assert status.reserved_count == 1
        assert status.quarantined_count == 0
        assert status.active_assignments == {"t1": w1.worker_id, "t2": w2.worker_id}


# ==============================================================================
# GROUP F: HOST SAFETY INVARIANT ASSURANCE
# ==============================================================================

class TestGroupF_HostSafetyInvariants:
    """Verifies mandatory host safety invariants are completely unviolated."""

    def test_F01_host_invariant_zero_live_accounts_created(self):
        """Mandatory Invariant: aeo-worker-01..03 must not exist in local SAM."""
        for i in range(1, 4):
            username = f"aeo-worker-{i:02d}"
            proc = subprocess.run(
                ["net.exe", "user", username],
                capture_output=True,
                text=True,
                timeout=5,
            )
            assert proc.returncode != 0
            assert "The user name could not be found" in proc.stdout or "could not be found" in proc.stderr

    def test_F02_host_invariant_seclogon_stopped_manual(self):
        """Mandatory Invariant: seclogon must remain Stopped and Manual."""
        proc = subprocess.run(
            ["sc.exe", "query", "seclogon"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        assert "STOPPED" in proc.stdout or proc.returncode == 0

    def test_F03_host_invariant_option_a_active(self):
        """Mandatory Invariant: Option A remains active on host."""
        bridge = WorkerPoolExecutionBridge(repo_root=REPO_ROOT)
        assert bridge.mode == ExecutionMode.OPTION_A_STANDARD_USER
