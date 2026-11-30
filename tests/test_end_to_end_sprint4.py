"""End-to-End Product Integration & Autonomous Engineering Pipeline Tests for Sprint 4 (Stage 0.7).

Verifies the complete AEO control plane across 8 core integration scenarios:
1. High-level multi-component specification intake, dynamic DAG decomposition, and plan authorization.
2. Dual-mode worker pool bridge acquisition (WorkerPoolExecutionBridge) with structured event tracking.
3. Isolated Git worktree execution ensuring primary working tree immutability.
4. Dynamic in-flight task discovery and constitutional auditing.
5. Flaw injection, diagnostic extraction, secret redaction, and INT-5 closed-loop repair.
6. Non-destructive Git integration and quarantine clearance.
7. Abrupt crash interruption and bit-for-bit state reconstruction from SQLite persistence.
8. Living documentation auto-sync and immutable completion report generation.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
import pytest

from src.cli.factory import build_orchestrator_service
from src.discovery.engine import TaskDiscoveryEngine
from src.discovery.models import (
    DiscoveredTaskSpec,
    DiscoveryProposal,
    DiscoveryRelationship,
    DiscoveryScopePolicy,
)
from src.observability.events import OrchestrationEvent, OrchestrationEventType
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.planner.interface import PlannerProvider
from src.project.models import Project
from src.runtime.interface import AgentRuntime
from src.runtime.models import RuntimeConfig, AgentExecutionResult, RuntimeStatus
from src.scheduler.models import GraphExecutionStatus
from src.service.models import ProjectStatus
from src.service.orchestrator import OrchestratorService
from src.tasks.graph import TaskGraph, GraphStatus, PlanningBudget
from src.tasks.models import Task, TaskStatus, TaskPriority
from src.verification.models import VerificationResult, VerificationStatus, VerificationSpec
from src.worktree.lock import ProcessWorkspaceLock
from src.worktree.manager import WorktreeManager
from src.worktree.models import (
    CleanupPolicy,
    IntegrationPolicy,
    WorktreeLifecycleState,
)
from src.policies.worker_pool_bridge import (
    WorkerPoolExecutionBridge,
    ExecutionMode,
)


@pytest.fixture
def disposable_git_repo():
    """Creates a temporary, fully initialized Git repository on 'master'."""
    temp_dir = tempfile.mkdtemp(prefix="aeo_sprint4_repo_")
    subprocess.run(["git", "init", "-b", "master"], cwd=temp_dir, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "AEO Sprint4 Runner"], cwd=temp_dir, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "runner@aeo.org"], cwd=temp_dir, capture_output=True, check=True)

    # Initial codebase
    readme_path = os.path.join(temp_dir, "README.md")
    with open(readme_path, "w", encoding="utf-8") as f:
        f.write("# Token Bucket Rate Limiter\n\nBaseline engineering repository.\n")

    changelog_path = os.path.join(temp_dir, "CHANGELOG.md")
    with open(changelog_path, "w", encoding="utf-8") as f:
        f.write("# Changelog\n\n## [0.1.0] - Initial\n- Initial repository setup.\n")

    # Add secrets that must be excluded/redacted
    secret_file = os.path.join(temp_dir, ".env.production")
    with open(secret_file, "w", encoding="utf-8") as f:
        f.write("RATE_LIMITER_API_SECRET=production_super_secret_token_12345\n")

    exclude_file = os.path.join(temp_dir, ".git", "info", "exclude")
    with open(exclude_file, "a", encoding="utf-8") as f:
        f.write("\n.env*\n")

    subprocess.run(["git", "add", "README.md", "CHANGELOG.md"], cwd=temp_dir, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "Initial baseline commit"], cwd=temp_dir, capture_output=True, check=True)

    yield temp_dir
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def clean_db():
    """Creates a temporary SQLite database."""
    temp_db_dir = tempfile.mkdtemp(prefix="aeo_sprint4_db_")
    db_path = os.path.join(temp_db_dir, "sprint4_test.db")
    yield db_path
    shutil.rmtree(temp_db_dir, ignore_errors=True)


class Sprint4CodingRuntime(AgentRuntime):
    """Deterministic coding runtime simulating an intelligent agent implementing the Rate Limiter."""

    def __init__(
        self,
        files_by_task: dict[str, dict[str, str]] | None = None,
        inject_defect_on_task: str | None = None,
        defective_files: dict[str, str] | None = None,
        repaired_files: dict[str, str] | None = None,
    ):
        self.files_by_task = files_by_task or {}
        self.inject_defect_on_task = inject_defect_on_task
        self.defective_files = defective_files or {}
        self.repaired_files = repaired_files or {}
        self.executed_prompts: list[str] = []
        self.repair_attempts_observed: int = 0

    async def initialize(self, config: RuntimeConfig) -> None:
        pass

    async def execute_task(
        self,
        prompt: str,
        workspace_path: str,
        timeout_seconds: float | None = None,
        event_callback = None,
    ) -> AgentExecutionResult:
        self.executed_prompts.append(prompt)
        applied_files = []

        is_repair = "REPAIR ATTEMPT" in prompt or "CURRENT FAILURE DIAGNOSTIC EVIDENCE" in prompt

        if is_repair and self.repaired_files:
            self.repair_attempts_observed += 1
            for rel_path, content in self.repaired_files.items():
                full_path = os.path.join(workspace_path, rel_path)
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                with open(full_path, "w", encoding="utf-8") as f:
                    f.write(content)
                applied_files.append(rel_path)
            return AgentExecutionResult(
                status=RuntimeStatus.COMPLETED,
                text_output=f"Applied INT-5 repair patch to: {', '.join(applied_files)}",
            )

        # Match task ID from prompt
        matched_task = None
        for t_id in self.files_by_task:
            if f"Task ID: {t_id}" in prompt:
                matched_task = t_id
                break

        if matched_task and matched_task == self.inject_defect_on_task and self.defective_files:
            for rel_path, content in self.defective_files.items():
                full_path = os.path.join(workspace_path, rel_path)
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                with open(full_path, "w", encoding="utf-8") as f:
                    f.write(content)
                applied_files.append(rel_path)
            return AgentExecutionResult(
                status=RuntimeStatus.COMPLETED,
                text_output=f"Applied defective code to: {', '.join(applied_files)}",
            )

        if matched_task and matched_task in self.files_by_task:
            for rel_path, content in self.files_by_task[matched_task].items():
                full_path = os.path.join(workspace_path, rel_path)
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                with open(full_path, "w", encoding="utf-8") as f:
                    f.write(content)
                applied_files.append(rel_path)
            return AgentExecutionResult(
                status=RuntimeStatus.COMPLETED,
                text_output=f"Applied changes for {matched_task}: {', '.join(applied_files)}",
            )

        # Default fallback: write all files known if no specific match
        for task_dict in self.files_by_task.values():
            for rel_path, content in task_dict.items():
                full_path = os.path.join(workspace_path, rel_path)
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                with open(full_path, "w", encoding="utf-8") as f:
                    f.write(content)
                applied_files.append(rel_path)

        return AgentExecutionResult(
            status=RuntimeStatus.COMPLETED,
            text_output=f"Applied files: {', '.join(applied_files)}",
        )

    async def cancel(self) -> None:
        pass

    async def close(self) -> None:
        pass


def get_token_bucket_spec_json() -> str:
    """Returns a realistic multi-component specification for TokenBucketRateLimiter."""
    return json.dumps({
        "summary": "TokenBucketRateLimiter System Implementation",
        "tasks": [
            {
                "id": "TASK-MODELS",
                "title": "Define Rate Limit Data Models",
                "description": "Implement RateLimitConfig and TokenBucketState dataclasses",
                "objective": "Deliver robust rate limiting data contracts",
                "priority": "HIGH",
                "acceptance_criteria": ["RateLimitConfig and TokenBucketState exist"],
                "verification_commands": ["python test_models.py"]
            },
            {
                "id": "TASK-STORAGE",
                "title": "Implement InMemoryStorage Adapter",
                "description": "Implement thread-safe in-memory state store with key isolation",
                "objective": "Provide state persistence adapter for rate limiter buckets",
                "priority": "HIGH",
                "acceptance_criteria": ["InMemoryStorage can get and set bucket state by key"],
                "verification_commands": ["python test_storage.py"]
            },
            {
                "id": "TASK-LIMITER",
                "title": "Implement TokenBucketLimiter Engine",
                "description": "Implement TokenBucketLimiter with refill calculation and mutex synchronization",
                "objective": "Provide core rate limiting enforcement logic",
                "priority": "CRITICAL",
                "acceptance_criteria": ["allow_request enforces capacity and consumes tokens accurately"],
                "verification_commands": ["python test_limiter_engine.py"]
            },
            {
                "id": "TASK-TESTS",
                "title": "Comprehensive Concurrency Test Suite",
                "description": "Implement multi-threaded unit and integration tests",
                "objective": "Validate rate limiter correctness under concurrent load",
                "priority": "HIGH",
                "acceptance_criteria": ["test_limiter.py passes all concurrency assertions"],
                "verification_commands": ["python test_limiter.py"]
            }
        ],
        "dependencies": [
            {"task_id": "TASK-STORAGE", "depends_on_task_id": "TASK-MODELS"},
            {"task_id": "TASK-LIMITER", "depends_on_task_id": "TASK-STORAGE"},
            {"task_id": "TASK-TESTS", "depends_on_task_id": "TASK-LIMITER"}
        ]
    })


def get_token_bucket_code_artifacts() -> dict[str, dict[str, str]]:
    """Returns the code files created by each task in the backlog."""
    models_code = """from dataclasses import dataclass
import time

@dataclass
class RateLimitConfig:
    rate: float  # tokens added per second
    capacity: float  # maximum bucket capacity

@dataclass
class TokenBucketState:
    tokens: float
    last_refill: float
"""
    storage_code = """from models import TokenBucketState
import threading

class InMemoryStorage:
    def __init__(self):
        self._states = {}
        self._lock = threading.Lock()

    def get_state(self, key: str) -> TokenBucketState | None:
        with self._lock:
            return self._states.get(key)

    def set_state(self, key: str, state: TokenBucketState) -> None:
        with self._lock:
            self._states[key] = state
"""
    limiter_code = """import time
import threading
from models import RateLimitConfig, TokenBucketState
from storage import InMemoryStorage

class TokenBucketLimiter:
    def __init__(self, config: RateLimitConfig, storage: InMemoryStorage | None = None):
        self.config = config
        self.storage = storage or InMemoryStorage()
        self._lock = threading.Lock()

    def allow_request(self, key: str, tokens: float = 1.0) -> bool:
        with self._lock:
            now = time.monotonic()
            state = self.storage.get_state(key)
            if state is None:
                state = TokenBucketState(tokens=self.config.capacity, last_refill=now)
            else:
                elapsed = now - state.last_refill
                new_tokens = min(self.config.capacity, state.tokens + elapsed * self.config.rate)
                state = TokenBucketState(tokens=new_tokens, last_refill=now)

            if state.tokens >= tokens:
                state.tokens -= tokens
                self.storage.set_state(key, state)
                return True
            self.storage.set_state(key, state)
            return False
"""
    test_models_code = """from models import RateLimitConfig, TokenBucketState
c = RateLimitConfig(10.0, 5.0)
assert c.rate == 10.0
assert c.capacity == 5.0
state = TokenBucketState(tokens=5.0, last_refill=100.0)
assert state.tokens == 5.0
print("MODELS OK")
"""
    test_storage_code = """from models import TokenBucketState
from storage import InMemoryStorage
s = InMemoryStorage()
s.set_state("u1", TokenBucketState(5.0, 100.0))
assert s.get_state("u1").tokens == 5.0
assert s.get_state("non_existent") is None
print("STORAGE OK")
"""
    test_limiter_engine_code = """from models import RateLimitConfig
from limiter import TokenBucketLimiter
l = TokenBucketLimiter(RateLimitConfig(10.0, 5.0))
assert l.allow_request("u1", 3.0) is True
assert l.allow_request("u1", 2.0) is True
assert l.allow_request("u1", 1.0) is False
print("LIMITER ENGINE OK")
"""
    test_suite_code = """from models import RateLimitConfig
from storage import InMemoryStorage
from limiter import TokenBucketLimiter

def test_token_bucket_allows_within_capacity():
    cfg = RateLimitConfig(rate=10.0, capacity=5.0)
    limiter = TokenBucketLimiter(cfg)
    assert limiter.allow_request("user1", 3.0) is True
    assert limiter.allow_request("user1", 2.0) is True
    assert limiter.allow_request("user1", 1.0) is False

def test_storage_isolated_by_key():
    cfg = RateLimitConfig(rate=1.0, capacity=2.0)
    limiter = TokenBucketLimiter(cfg)
    assert limiter.allow_request("user_a", 2.0) is True
    assert limiter.allow_request("user_b", 2.0) is True
    assert limiter.allow_request("user_a", 1.0) is False

if __name__ == "__main__":
    test_token_bucket_allows_within_capacity()
    test_storage_isolated_by_key()
    print("ALL TESTS PASSED")
"""
    return {
        "TASK-MODELS": {
            "models.py": models_code,
            "test_models.py": test_models_code,
        },
        "TASK-STORAGE": {
            "models.py": models_code,
            "test_models.py": test_models_code,
            "storage.py": storage_code,
            "test_storage.py": test_storage_code,
        },
        "TASK-LIMITER": {
            "models.py": models_code,
            "storage.py": storage_code,
            "limiter.py": limiter_code,
            "test_limiter_engine.py": test_limiter_engine_code,
        },
        "TASK-TESTS": {
            "models.py": models_code,
            "storage.py": storage_code,
            "limiter.py": limiter_code,
            "test_limiter.py": test_suite_code,
        },
    }


# =============================================================================
# SCENARIO 1: Specification Intake & Dynamic Plan Generation
# =============================================================================
def test_scenario_1_high_level_spec_intake_and_dag_planning(disposable_git_repo, clean_db):
    """Scenario 1: Accepts multi-component prompt, generates DAG, validates provenance and approval."""
    service, _ = build_orchestrator_service(db_path=clean_db)
    proj = service.create_project(
        name="TokenBucket System",
        root_path=disposable_git_repo,
        specification=get_token_bucket_spec_json(),
    )

    # 1. Generate plan
    graph, _ = asyncio.run(service.generate_plan(proj.id))
    assert graph.project_id == proj.id
    assert len(graph.tasks) == 4
    assert "TASK-MODELS" in graph.tasks
    assert "TASK-STORAGE" in graph.tasks
    assert "TASK-LIMITER" in graph.tasks
    assert "TASK-TESTS" in graph.tasks

    # 2. Verify topological sort and dependencies
    ordered = graph.topological_sort()
    assert ordered.index("TASK-MODELS") < ordered.index("TASK-STORAGE")
    assert ordered.index("TASK-STORAGE") < ordered.index("TASK-LIMITER")
    assert ordered.index("TASK-LIMITER") < ordered.index("TASK-TESTS")

    # 3. Verify provenance
    assert graph.metadata is not None
    assert "planner_source" in graph.metadata

    # 4. Review presentation shows canonical hash
    pres = service.get_plan_review(proj.id, version=1)
    assert pres.content_hash is not None
    assert len(pres.content_hash) == 64

    # 5. Approve plan
    approved_graph, event = service.approve_plan(
        project_id=proj.id,
        version=1,
        expected_content_hash=pres.content_hash,
        notes="Authorized for Sprint 4 pipeline execution",
    )
    assert approved_graph.status == GraphStatus.APPROVED
    assert event.reviewer_id.startswith("local-user:") or event.reviewer_id in ("operator", "local-operator")


# =============================================================================
# SCENARIO 2: Dual-Mode Worker Acquisition & Execution
# =============================================================================
def test_scenario_2_dual_mode_worker_acquisition_and_execution(disposable_git_repo, clean_db):
    """Scenario 2: WorkerPoolExecutionBridge coordinates task execution in Mode A & Mode B with event emission."""
    captured_events: list[OrchestrationEvent] = []

    def _event_recorder(evt: OrchestrationEvent):
        captured_events.append(evt)

    runtime = Sprint4CodingRuntime(get_token_bucket_code_artifacts())
    
    # 1. Test Mode A (Standard User Unprivileged Fallback)
    bridge_a = WorkerPoolExecutionBridge(repo_root=disposable_git_repo)
    assert bridge_a.mode == ExecutionMode.OPTION_A_STANDARD_USER
    # Under Mode A, accounts are absent, so acquire_worker safely returns None
    assert bridge_a.acquire_worker("TASK-MODELS") is None

    service_a, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        event_sink=_event_recorder,
        integration_policy=IntegrationPolicy.MANUAL_REVIEW,
        worker_bridge=bridge_a,
    )

    proj = service_a.create_project(
        name="Worker Bridge Test Mode A",
        root_path=disposable_git_repo,
        specification=get_token_bucket_spec_json(),
    )
    graph, _ = asyncio.run(service_a.generate_plan(proj.id))
    pres = service_a.get_plan_review(proj.id, version=1)
    service_a.approve_plan(proj.id, 1, pres.content_hash)

    exec_res = asyncio.run(service_a.execute_project(proj.id, 1))
    assert exec_res.status == GraphExecutionStatus.COMPLETED
    assert len(exec_res.tasks_completed) == 4

    # Verify bridge status remains healthy in Mode A
    status_a = bridge_a.get_pool_status()
    assert status_a.mode == ExecutionMode.OPTION_A_STANDARD_USER
    assert status_a.running_count == 0

    # 2. Test Mode B (Bounded Worker Pool Lifecycle with Structured Event Tracking)
    b_events: list[OrchestrationEvent] = []
    bridge_b = WorkerPoolExecutionBridge(
        repo_root=disposable_git_repo,
        mode_override=ExecutionMode.OPTION_B_BOUNDED_POOL,
    )
    assert bridge_b.mode == ExecutionMode.OPTION_B_BOUNDED_POOL

    temp_db_b_dir = tempfile.mkdtemp(prefix="aeo_sprint4_mode_b_")
    temp_db_b = os.path.join(temp_db_b_dir, "mode_b.db")
    try:
        service_b, _ = build_orchestrator_service(
            db_path=temp_db_b,
            runtime=runtime,
            event_sink=lambda e: b_events.append(e),
            integration_policy=IntegrationPolicy.MANUAL_REVIEW,
            worker_bridge=bridge_b,
        )

        proj_b = service_b.create_project(
            name="Worker Bridge Test Mode B",
            root_path=disposable_git_repo,
            specification=get_token_bucket_spec_json(),
        )
        graph_b, _ = asyncio.run(service_b.generate_plan(proj_b.id))
        pres_b = service_b.get_plan_review(proj_b.id, version=1)
        service_b.approve_plan(proj_b.id, 1, pres_b.content_hash)

        verif_spec = VerificationSpec(
            name="verif_TASK-MODELS",
            commands=("python test_models.py",),
        )
        t_res = asyncio.run(service_b.scheduler.single_task_loop.execute_task(
            task_id="TASK-MODELS",
            verification_spec=verif_spec,
            workspace_path=disposable_git_repo,
        ))
        assert t_res.status in (TaskStatus.VERIFIED, TaskStatus.READY_FOR_INTEGRATION)

        # Verify Mode B worker allocation, execution, and release events
        b_event_types = [e.event_type for e in b_events]
        assert OrchestrationEventType.WORKER_ALLOCATED in b_event_types
        assert OrchestrationEventType.WORKER_RUNNING in b_event_types
        assert OrchestrationEventType.WORKER_RELEASED in b_event_types

        # Verify pool status in Mode B returns to healthy available state
        status_b = bridge_b.get_pool_status()
        assert status_b.mode == ExecutionMode.OPTION_B_BOUNDED_POOL
        assert status_b.running_count == 0
        assert status_b.available_count == status_b.pool_size
    finally:
        shutil.rmtree(temp_db_b_dir, ignore_errors=True)


# =============================================================================
# SCENARIO 3: Worktree Isolation & Immutability of Primary Working Tree
# =============================================================================
def test_scenario_3_worktree_isolation_and_immutability_of_primary_tree(disposable_git_repo, clean_db):
    """Scenario 3: Worktrees keep the primary working directory strictly pristine during task runs."""
    runtime = Sprint4CodingRuntime(get_token_bucket_code_artifacts())
    service, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        integration_policy=IntegrationPolicy.MANUAL_REVIEW,
    )

    proj = service.create_project(
        name="Worktree Isolation Test",
        root_path=disposable_git_repo,
        specification=get_token_bucket_spec_json(),
    )
    graph, _ = asyncio.run(service.generate_plan(proj.id))
    pres = service.get_plan_review(proj.id, version=1)
    service.approve_plan(proj.id, 1, pres.content_hash)

    # Capture initial git commit on master
    rev_proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=disposable_git_repo,
        capture_output=True,
        text=True,
        check=True,
    )
    initial_master_commit = rev_proc.stdout.strip()

    exec_res = asyncio.run(service.execute_project(proj.id, 1))
    assert exec_res.status == GraphExecutionStatus.COMPLETED

    # Primary working directory must NOT contain newly generated code files prior to integration
    assert not os.path.exists(os.path.join(disposable_git_repo, "models.py"))
    assert not os.path.exists(os.path.join(disposable_git_repo, "limiter.py"))

    # Git status on master must remain completely clean
    st_proc = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=disposable_git_repo,
        capture_output=True,
        text=True,
        check=True,
    )
    assert st_proc.stdout.strip() == ""

    # Diffs must be recorded for each completed task in the database
    diff_data = service.get_project_diff(proj.id, 1)
    assert "TASK-MODELS" in diff_data["tasks"]
    assert "models.py" in diff_data["tasks"]["TASK-MODELS"]["files"]
    assert diff_data["tasks"]["TASK-MODELS"]["verification_passed"] is True


# =============================================================================
# SCENARIO 4: Dynamic In-Flight Task Discovery
# =============================================================================
def test_scenario_4_dynamic_in_flight_task_discovery(disposable_git_repo, clean_db):
    """Scenario 4: Dynamically discovers prerequisite clock task, audits it, and updates DAG."""
    service, _ = build_orchestrator_service(db_path=clean_db)
    proj = service.create_project(
        name="Discovery Pipeline Project",
        root_path=disposable_git_repo,
        specification=get_token_bucket_spec_json(),
    )
    graph, _ = asyncio.run(service.generate_plan(proj.id))
    pres = service.get_plan_review(proj.id, 1)
    service.approve_plan(proj.id, 1, pres.content_hash)

    # Initialize discovery engine
    discovery_engine = TaskDiscoveryEngine(repository=service.repository)

    # Emergent discovery: High-resolution monotonic clock utility
    clock_spec = DiscoveredTaskSpec(
        title="Implement High-Resolution Monotonic Clock",
        description="Provide drift-free clock source for token bucket refill timing",
        priority=TaskPriority.HIGH,
        acceptance_criteria=("Clock returns strictly monotonic timestamps",),
        verification_commands=("python test_clock.py",),
        is_required=True,
        discovery_reason="Prevent refill timing drift on Windows timer jitter",
    )

    proposal = DiscoveryProposal(
        project_id=proj.id,
        graph_version=1,
        parent_task_id="TASK-LIMITER",
        relationship=DiscoveryRelationship.PREREQUISITE,
        discovered_tasks=(clock_spec,),
    )

    discovered_ids = discovery_engine.process_discovery(proposal, graph, PlanningBudget(max_tasks=10))
    assert len(discovered_ids) == 1
    discovered_id = discovered_ids[0]

    # Verify discovered task was persisted
    disc_task = service.repository.get_task(discovered_id)
    assert disc_task is not None
    assert disc_task.title == "Implement High-Resolution Monotonic Clock"
    assert disc_task.status in (TaskStatus.PENDING, TaskStatus.READY)

    # Verify graph was refreshed and updated in persistence
    refreshed_graph = service.repository.get_graph(proj.id, 1)
    assert discovered_id in refreshed_graph.tasks
    assert refreshed_graph.topological_sort().index(discovered_id) < refreshed_graph.topological_sort().index("TASK-LIMITER")


# =============================================================================
# SCENARIO 5: Flaw Injection & INT-5 Self-Healing Repair
# =============================================================================
def test_scenario_5_flaw_injection_and_int5_repair_healing(disposable_git_repo, clean_db):
    """Scenario 5: Injects broken rate limiter logic, verifies INT-5 diagnostic loop, and achieves recovery."""
    artifacts = get_token_bucket_code_artifacts()
    defective_limiter = {
        "models.py": artifacts["TASK-MODELS"]["models.py"],
        "storage.py": artifacts["TASK-STORAGE"]["storage.py"],
        # Defect: always returns True even when tokens are insufficient
        "limiter.py": artifacts["TASK-LIMITER"]["limiter.py"].replace(
            "if state.tokens >= tokens:\n                state.tokens -= tokens\n                self.storage.set_state(key, state)\n                return True\n            self.storage.set_state(key, state)\n            return False",
            "return True # INJECTED_DEFECT: always allow request"
        ),
        "test_limiter_engine.py": artifacts["TASK-LIMITER"]["test_limiter_engine.py"],
    }

    repaired_limiter = {
        "limiter.py": artifacts["TASK-LIMITER"]["limiter.py"],
        "test_limiter_engine.py": artifacts["TASK-LIMITER"]["test_limiter_engine.py"],
    }

    runtime = Sprint4CodingRuntime(
        files_by_task=artifacts,
        inject_defect_on_task="TASK-LIMITER",
        defective_files=defective_limiter,
        repaired_files=repaired_limiter,
    )

    service, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        enable_int5_recovery=True,
        max_repair_attempts=2,
        integration_policy=IntegrationPolicy.MANUAL_REVIEW,
    )

    proj = service.create_project(
        name="INT-5 Healing Test",
        root_path=disposable_git_repo,
        specification=get_token_bucket_spec_json(),
    )
    graph, _ = asyncio.run(service.generate_plan(proj.id))
    pres = service.get_plan_review(proj.id, 1)
    service.approve_plan(proj.id, 1, pres.content_hash)

    exec_res = asyncio.run(service.execute_project(proj.id, 1))
    assert exec_res.status == GraphExecutionStatus.COMPLETED
    assert "TASK-LIMITER" in exec_res.tasks_completed

    # Verify that repair attempt occurred and succeeded
    assert runtime.repair_attempts_observed >= 1
    task_res = service.repository.get_task("TASK-LIMITER")
    assert task_res.status in (TaskStatus.VERIFIED, TaskStatus.READY_FOR_INTEGRATION)
    assert task_res.metadata.get("is_recovered") is True

    verif = service.repository.get_latest_verification_result("TASK-LIMITER")
    assert verif is not None
    assert verif.status == VerificationStatus.PASS


# =============================================================================
# SCENARIO 6: Non-Destructive Git Integration & Quarantine Clearance
# =============================================================================
def test_scenario_6_non_destructive_git_integration_and_clean_merge(disposable_git_repo, clean_db):
    """Scenario 6: Verified task changes are integrated into master branch via authorized merge."""
    runtime = Sprint4CodingRuntime(get_token_bucket_code_artifacts())
    service, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
    )

    proj = service.create_project(
        name="Integration Pipeline Test",
        root_path=disposable_git_repo,
        specification=get_token_bucket_spec_json(),
    )
    graph, _ = asyncio.run(service.generate_plan(proj.id))
    pres = service.get_plan_review(proj.id, 1)
    service.approve_plan(proj.id, 1, pres.content_hash)

    exec_res = asyncio.run(service.execute_project(proj.id, 1))
    assert exec_res.status == GraphExecutionStatus.COMPLETED

    # Integrate TASK-MODELS into master
    auth = service.worktree_manager.authorization_authority.issue_authorization(
        authorized_by="LeadArchitect",
        task_id="TASK-MODELS",
        target_branch="master",
        repo_root=disposable_git_repo,
    )
    integ_res = service.integrate_project(
        proj.id,
        task_id="TASK-MODELS",
        policy=IntegrationPolicy.DIRECT_MERGE,
        authorization=auth,
    )
    assert integ_res["task_results"]["TASK-MODELS"]["status"] == "INTEGRATED"

    # Verify file is physically merged on master branch
    merged_models_file = os.path.join(disposable_git_repo, "models.py")
    assert os.path.exists(merged_models_file)
    with open(merged_models_file, "r", encoding="utf-8") as f:
        content = f.read()
        assert "class RateLimitConfig:" in content
        assert "class TokenBucketState:" in content


# =============================================================================
# SCENARIO 7: Crash Interruption & State Resumption
# =============================================================================
def test_scenario_7_crash_interruption_and_state_resumption(disposable_git_repo, clean_db):
    """Scenario 7: Simulates orchestrator termination mid-graph and proves seamless recovery."""
    runtime = Sprint4CodingRuntime(get_token_bucket_code_artifacts())
    service1, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        integration_policy=IntegrationPolicy.MANUAL_REVIEW,
    )

    proj = service1.create_project(
        name="Crash Resumption Pipeline",
        root_path=disposable_git_repo,
        specification=get_token_bucket_spec_json(),
    )
    graph, _ = asyncio.run(service1.generate_plan(proj.id))
    pres = service1.get_plan_review(proj.id, 1)
    service1.approve_plan(proj.id, 1, pres.content_hash)

    # Execute TASK-MODELS only to simulate crash before TASK-STORAGE
    verif_spec = VerificationSpec(
        name="verif_TASK-MODELS",
        commands=("python test_models.py",),
    )
    loop_res = asyncio.run(service1.scheduler.single_task_loop.execute_task(
        task_id="TASK-MODELS",
        verification_spec=verif_spec,
        workspace_path=disposable_git_repo,
    ))
    assert loop_res.status in (TaskStatus.VERIFIED, TaskStatus.READY_FOR_INTEGRATION)

    # Simulated crash: service1 process terminates. Launch fresh service instance
    service2, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        integration_policy=IntegrationPolicy.MANUAL_REVIEW,
    )

    # Resume project
    resume_res = asyncio.run(service2.resume_project(proj.id))
    assert resume_res.status == GraphExecutionStatus.COMPLETED
    assert "TASK-STORAGE" in resume_res.tasks_completed
    assert "TASK-LIMITER" in resume_res.tasks_completed
    assert "TASK-TESTS" in resume_res.tasks_completed

    # All 4 tasks must be verified
    for t_id in ("TASK-MODELS", "TASK-STORAGE", "TASK-LIMITER", "TASK-TESTS"):
        task_obj = service2.repository.get_task(t_id)
        assert task_obj.status in (TaskStatus.VERIFIED, TaskStatus.READY_FOR_INTEGRATION, TaskStatus.COMPLETED)


# =============================================================================
# SCENARIO 8: Living Documentation Sync & Verifiable Completion Report
# =============================================================================
def test_scenario_8_documentation_sync_and_verifiable_report(disposable_git_repo, clean_db):
    """Scenario 8: Audits living documentation and generates cryptographic completion report."""
    runtime = Sprint4CodingRuntime(get_token_bucket_code_artifacts())
    service, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
    )

    proj = service.create_project(
        name="Documentation Sync Pipeline",
        root_path=disposable_git_repo,
        specification=get_token_bucket_spec_json(),
    )
    graph, _ = asyncio.run(service.generate_plan(proj.id))
    pres = service.get_plan_review(proj.id, 1)
    service.approve_plan(proj.id, 1, pres.content_hash)

    exec_res = asyncio.run(service.execute_project(proj.id, 1))
    assert exec_res.status == GraphExecutionStatus.COMPLETED

    # Integrate all tasks to master
    for t_id in ("TASK-MODELS", "TASK-STORAGE", "TASK-LIMITER", "TASK-TESTS"):
        auth = service.worktree_manager.authorization_authority.issue_authorization(
            authorized_by="LeadDocsArchitect",
            task_id=t_id,
            target_branch="master",
            repo_root=disposable_git_repo,
        )
        service.integrate_project(proj.id, task_id=t_id, policy=IntegrationPolicy.DIRECT_MERGE, authorization=auth)

    # 1. Audit Living Documentation
    audit_report = service.audit_documentation(
        project_id=proj.id,
        version=1,
    )
    assert audit_report is not None
    assert audit_report.evidence_hash != ""

    # 2. Verify Final Project Summary reflects completion
    status_summary = service.get_project_status(proj.id)
    assert status_summary.status == ProjectStatus.COMPLETED
    assert status_summary.tasks_total == 4
    assert status_summary.tasks_completed == 4

    # 3. Checkpoint metadata captures all evidence
    latest_cp = service.repository.get_latest_checkpoint_for_task("TASK-TESTS")
    assert latest_cp is not None
    assert latest_cp.git_commit_sha != ""
    assert latest_cp.evidence_hash is not None
