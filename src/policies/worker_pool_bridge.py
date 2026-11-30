"""Worker Pool Execution Bridge and Dual-Mode Orchestration Adapter (Stage 0.6.19).

Bridges AEO's core control plane (SingleTaskExecutionLoop, GraphExecutionScheduler,
WorktreeManager) with the Bounded Worker Pool lifecycle engine (Candidate E4R) and provides
transparent dual-mode fallback:
- Mode A (Standard User In-Process Confinement): Used when Option B is unprovisioned.
- Mode B (Bounded Worker Pool Candidate E4R): Used when pool accounts (aeo-worker-01..03) are provisioned.
"""

from __future__ import annotations

import contextlib
import enum
import json
import os
import subprocess
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple, Generator

from src.policies.profile_reset import (
    WorkerIdentityState,
    WorkerIdentityRecord,
    ProfileBaselineMetadata,
    ProfileResetManager,
    ProfileResetRequest,
    ProfileResetReceipt,
    ProfileResetMode,
)
from src.policies.provisioning_preflight import (
    HostPrerequisiteAuditor,
    PreflightAuditEngine,
)


class ExecutionMode(str, enum.Enum):
    """Execution containment mode selected by the orchestrator."""
    OPTION_A_STANDARD_USER = "OPTION_A_STANDARD_USER"
    OPTION_B_BOUNDED_POOL = "OPTION_B_BOUNDED_POOL"


@dataclass
class BridgePoolStatus:
    """Snapshot of current bridge and worker pool status."""
    mode: ExecutionMode
    pool_size: int
    available_count: int
    reserved_count: int
    running_count: int
    quarantined_count: int
    active_assignments: dict[str, str]  # task_id -> worker_id


class WorkerPoolExecutionBridge:
    """Coordinates worker identity allocation, task binding, and automated trust reset."""

    def __init__(
        self,
        repo_root: str,
        state_dir: Optional[str] = None,
        mode_override: Optional[ExecutionMode] = None,
        reset_manager: Optional[ProfileResetManager] = None,
    ):
        self.repo_root = os.path.abspath(repo_root)
        self.state_dir = os.path.abspath(state_dir) if state_dir else os.path.join(self.repo_root, "scratch", "provisioning_state")
        self.journal_path = os.path.join(self.state_dir, "provisioning_journal.json")
        self.mode_override = mode_override
        self._auditor = HostPrerequisiteAuditor()

        # Initialize or resolve ProfileResetManager
        if reset_manager:
            self.reset_manager = reset_manager
        else:
            self.reset_manager = self._init_default_reset_manager()

        self.mode = self.detect_execution_mode()

    def _init_default_reset_manager(self) -> ProfileResetManager:
        """Initializes a ProfileResetManager populated from provisioning journal or defaults."""
        identity_journal = os.path.join(self.state_dir, "identity_journal.json")
        workers: list[WorkerIdentityRecord] = []
        baselines: dict[str, ProfileBaselineMetadata] = {}

        if os.path.exists(self.journal_path):
            try:
                with open(self.journal_path, "r", encoding="utf-8-sig") as f:
                    p_data = json.load(f)
                for w in p_data.get("workers", []):
                    w_id = w["worker_id"]
                    w_user = w["username"]
                    w_sid = w.get("sid", "S-1-5-21-mock")
                    workers.append(
                        WorkerIdentityRecord(
                            worker_id=w_id,
                            username=w_user,
                            sid=w_sid,
                            state=WorkerIdentityState.AVAILABLE,
                        )
                    )
                    t_hive = w.get("template_hive_path", "")
                    t_sha = w.get("template_sha256", "")
                    if t_hive and t_sha:
                        baselines[w_id] = ProfileBaselineMetadata(
                            username=w_user,
                            template_hive_path=t_hive,
                            template_hive_sha256=t_sha,
                            created_at=time.time(),
                        )
            except Exception:
                pass

        # If no workers loaded, initialize empty or default pool records
        if not workers:
            for i in range(1, 4):
                w_id = f"worker-{i:02d}"
                w_user = f"aeo-worker-{i:02d}"
                workers.append(
                    WorkerIdentityRecord(
                        worker_id=w_id,
                        username=w_user,
                        sid=f"S-1-5-21-AEO-{i:02d}",
                        state=WorkerIdentityState.AVAILABLE,
                    )
                )

        mgr = ProfileResetManager(identities=workers, journal_path=identity_journal)
        for w_id, b_meta in baselines.items():
            mgr.register_baseline(w_id, b_meta)
        return mgr

    def detect_execution_mode(self) -> ExecutionMode:
        """Determines whether to run under Option A (Standard User) or Option B (Bounded Pool)."""
        if self.mode_override:
            return self.mode_override

        # Check if provisioning journal exists and indicates PROVISIONED
        if os.path.exists(self.journal_path):
            try:
                with open(self.journal_path, "r", encoding="utf-8-sig") as f:
                    data = json.load(f)
                if data.get("state") == "PROVISIONED":
                    # Verify if accounts actually exist in local SAM
                    workers = data.get("workers", [])
                    if workers and all(self._auditor.query_account_exists_in_sam(w["username"]) for w in workers):
                        return ExecutionMode.OPTION_B_BOUNDED_POOL
            except Exception:
                pass

        return ExecutionMode.OPTION_A_STANDARD_USER

    def acquire_worker(self, task_id: str) -> Optional[WorkerIdentityRecord]:
        """Reserves a worker identity for the given task.
        
        In Mode A: returns None (indicating task runs under orchestrator standard account).
        In Mode B: reserves an available worker from the pool.
        """
        if self.mode == ExecutionMode.OPTION_A_STANDARD_USER:
            return None

        # Mode B: reserve from pool
        worker = self.reset_manager.reserve_worker(task_id=task_id)
        return worker

    def mark_worker_running(self, worker_id: str) -> None:
        """Transitions worker to RUNNING state."""
        if self.mode == ExecutionMode.OPTION_B_BOUNDED_POOL:
            self.reset_manager.mark_running(worker_id)

    def release_worker(
        self,
        task_id: str,
        worker_id: Optional[str] = None,
        worktree_path: Optional[str] = None,
        profile_root: Optional[str] = None,
    ) -> WorkerIdentityState:
        """Completes task execution, audits profile cleanliness, and executes reset if needed.
        
        Returns the resulting WorkerIdentityState (AVAILABLE or QUARANTINED).
        """
        if self.mode == ExecutionMode.OPTION_A_STANDARD_USER:
            return WorkerIdentityState.AVAILABLE

        # Resolve worker_id from task_id if omitted
        target_w_id = worker_id
        if not target_w_id:
            for w in self.reset_manager._identities.values():
                if w.current_task_id == task_id:
                    target_w_id = w.worker_id
                    break

        if not target_w_id:
            return WorkerIdentityState.AVAILABLE

        state = self.reset_manager.complete_task_and_verify(
            worker_id=target_w_id,
            worktree_path=worktree_path or "",
            profile_root=profile_root,
        )
        return state

    def quarantine_worker(self, worker_id: str, reason: str) -> None:
        """Forces an identity into QUARANTINED state."""
        if self.mode == ExecutionMode.OPTION_B_BOUNDED_POOL:
            self.reset_manager.quarantine_worker(worker_id, reason)

    def get_pool_status(self) -> BridgePoolStatus:
        """Queries the current operational status of the bridge and worker pool."""
        if self.mode == ExecutionMode.OPTION_A_STANDARD_USER:
            return BridgePoolStatus(
                mode=self.mode,
                pool_size=0,
                available_count=0,
                reserved_count=0,
                running_count=0,
                quarantined_count=0,
                active_assignments={},
            )

        avail = 0
        res = 0
        run = 0
        quar = 0
        assignments = {}

        for w in self.reset_manager._identities.values():
            if w.state == WorkerIdentityState.AVAILABLE:
                avail += 1
            elif w.state == WorkerIdentityState.RESERVED:
                res += 1
            elif w.state == WorkerIdentityState.RUNNING:
                run += 1
            elif w.state == WorkerIdentityState.QUARANTINED:
                quar += 1

            if w.current_task_id:
                assignments[w.current_task_id] = w.worker_id

        return BridgePoolStatus(
            mode=self.mode,
            pool_size=len(self.reset_manager._identities),
            available_count=avail,
            reserved_count=res,
            running_count=run,
            quarantined_count=quar,
            active_assignments=assignments,
        )

    @contextlib.contextmanager
    def scoped_worker(
        self,
        task_id: str,
        worktree_path: Optional[str] = None,
        profile_root: Optional[str] = None,
    ) -> Generator[Optional[WorkerIdentityRecord], None, None]:
        """Context manager for safely scoping worker reservation, execution, and release."""
        worker = self.acquire_worker(task_id)
        if worker:
            self.mark_worker_running(worker.worker_id)
        try:
            yield worker
        finally:
            if worker:
                self.release_worker(
                    task_id=task_id,
                    worker_id=worker.worker_id,
                    worktree_path=worktree_path,
                    profile_root=profile_root,
                )
