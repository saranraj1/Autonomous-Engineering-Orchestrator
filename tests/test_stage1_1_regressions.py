"""Stage 1.1 Regression Test Suite.

Verifies targeted defect closures:
- F-01: Verification status contract in OrchestratorService.get_project_diff (PASS -> True, FAIL -> False, Absent -> None).
- F-02: SingleTaskExecutionLoop post-repair integration handling (conflict vs safety refusal, diagnostic persistence, worktree retention).
- F-03: AntigravityPlannerProvider fenced JSON parsing and strict rejection of invalid structured specifications (no synthetic plan substitution).
"""

import asyncio
import os
import shutil
import subprocess
import tempfile
import pytest

from src.cli.factory import build_orchestrator_service
from src.project.models import Project
from src.tasks.models import Task, TaskStatus
from src.tasks.graph import TaskGraph, GraphStatus
from src.verification.models import VerificationResult, VerificationStatus, VerificationSpec
from src.worktree.models import IntegrationPolicy, CleanupPolicy
from src.runtime.interface import AgentRuntime
from src.runtime.models import RuntimeConfig, AgentExecutionResult, RuntimeStatus
from src.planner.models import PlanningBudget, PlanningFailedException


# =============================================================================
# FIXTURES
# =============================================================================

@pytest.fixture
def clean_db():
    """Provides a fresh isolated SQLite database path."""
    temp_dir = tempfile.mkdtemp(prefix="aeo_s1_1_db_")
    db_path = os.path.join(temp_dir, "aeo_test.db")
    yield db_path
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def disposable_repo():
    """Provides a fresh isolated Git repository on master."""
    temp_dir = tempfile.mkdtemp(prefix="aeo_s1_1_repo_")
    subprocess.run(["git", "init", "-b", "master"], cwd=temp_dir, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "AEO Tester"], cwd=temp_dir, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "tester@aeo.org"], cwd=temp_dir, capture_output=True, check=True)

    # Initial file
    init_file = os.path.join(temp_dir, "app.py")
    with open(init_file, "w", encoding="utf-8") as f:
        f.write("def run():\n    return 'initial'\n")
    subprocess.run(["git", "add", "app.py"], cwd=temp_dir, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=temp_dir, capture_output=True, check=True)

    yield temp_dir
    shutil.rmtree(temp_dir, ignore_errors=True)


# =============================================================================
# F-01: PROJECT-DIFF VERIFICATION STATUS CONTRACT TESTS
# =============================================================================

def test_f01_project_diff_verification_status_contract(clean_db, disposable_repo):
    """Verifies that get_project_diff correctly reports True for PASS, False for FAIL, and None when absent."""
    service, _ = build_orchestrator_service(db_path=clean_db)
    repo = service.repository

    proj = service.create_project(
        name="Project Diff Verification Contract",
        root_path=disposable_repo,
        specification="Test verification contract",
    )

    graph = TaskGraph(id="graph-v1", project_id=proj.id, version=1, status=GraphStatus.ACTIVE)
    task_pass = Task(id="TASK-P", project_id=proj.id, graph_version=1, title="Passing Task", status=TaskStatus.VERIFIED)
    task_fail = Task(id="TASK-F", project_id=proj.id, graph_version=1, title="Failing Task", status=TaskStatus.FAILED)
    task_none = Task(id="TASK-N", project_id=proj.id, graph_version=1, title="Unverified Task", status=TaskStatus.READY)

    graph.add_task(task_pass)
    graph.add_task(task_fail)
    graph.add_task(task_none)
    repo.save_graph(graph)

    # Allocate worktrees so get_task_diff can inspect branches
    service.worktree_manager.allocate_worktree(proj.root_path, "TASK-P")
    service.worktree_manager.allocate_worktree(proj.root_path, "TASK-F")
    service.worktree_manager.allocate_worktree(proj.root_path, "TASK-N")

    # Record verification results
    verif_pass = VerificationResult(
        task_id="TASK-P",
        passed=True,
        status=VerificationStatus.PASS,
        summary="Passed cleanly",
    )
    verif_fail = VerificationResult(
        task_id="TASK-F",
        passed=False,
        status=VerificationStatus.FAIL,
        summary="Failed with error",
    )
    repo.create_verification_result(verif_pass)
    repo.create_verification_result(verif_fail)

    diff_data = service.get_project_diff(proj.id, version=1)

    # 1. Verification succeeds -> True
    assert diff_data["tasks"]["TASK-P"]["verification_passed"] is True

    # 2. Verification fails -> False
    assert diff_data["tasks"]["TASK-F"]["verification_passed"] is False

    # 3. Verification absent -> None
    assert diff_data["tasks"]["TASK-N"]["verification_passed"] is None


# =============================================================================
# F-02: POST-REPAIR INTEGRATION STATE HANDLING TESTS
# =============================================================================

class MockFailingThenRepairedRuntime(AgentRuntime):
    """Simulates runtime failure on pass 1, then creates valid fix on repair pass."""

    def __init__(self, target_file: str, repair_content: str):
        self.target_file = target_file
        self.repair_content = repair_content
        self.calls = 0

    async def initialize(self, config: RuntimeConfig | None = None) -> None:
        pass

    async def execute_task(
        self,
        prompt: str,
        workspace_path: str,
        timeout_seconds: float | None = None,
        event_callback=None,
    ) -> AgentExecutionResult:
        self.calls += 1
        if self.calls == 1:
            # First pass: write broken code
            p = os.path.join(workspace_path, self.target_file)
            with open(p, "w", encoding="utf-8") as f:
                f.write("def broken():\n    return 0 / 0  # Broken\n")
        else:
            # Repair pass: write correct code
            p = os.path.join(workspace_path, self.target_file)
            with open(p, "w", encoding="utf-8") as f:
                f.write(self.repair_content)
        return AgentExecutionResult(status=RuntimeStatus.COMPLETED, text_output="Code written")

    async def cancel(self) -> None:
        pass

    async def close(self) -> None:
        pass


@pytest.mark.asyncio
async def test_f02_post_repair_integration_dirty_tree_refusal(clean_db, disposable_repo):
    """Verifies that a dirty primary working tree refuses integration and leaves task in READY_FOR_INTEGRATION with diagnostics."""
    runtime = MockFailingThenRepairedRuntime(
        target_file="feature.py",
        repair_content="def feature():\n    return 'repaired'\n",
    )

    service, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
        cleanup_policy=CleanupPolicy.PRUNE_COMPLETED,
        enable_int5_recovery=True,
        max_repair_attempts=1,
    )
    service.worktree_manager.allow_unauthorized_direct_merge_for_testing = True
    repo = service.repository
    wt_mgr = service.worktree_manager
    loop = service.scheduler.single_task_loop

    proj = Project(name="Post Repair Dirty Refusal", root_path=disposable_repo, specification="spec")
    repo.create_project(proj)

    test_file = os.path.join(disposable_repo, "test_feature.py")
    with open(test_file, "w", encoding="utf-8") as f:
        f.write("from feature import feature\nassert feature() == 'repaired'\n")
    subprocess.run(["git", "add", "test_feature.py"], cwd=disposable_repo, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "Add test"], cwd=disposable_repo, capture_output=True, check=True)

    task = Task(
        id="TASK-DIRTY-REFUSAL",
        project_id=proj.id,
        graph_version=1,
        title="Implement Feature",
        description="Implement and verify feature",
        status=TaskStatus.READY,
        verification_commands=("python test_feature.py",),
    )
    repo.create_task(task)

    # Intentionally dirty the primary repository working tree
    dirty_file = os.path.join(disposable_repo, "untracked_user_file.txt")
    with open(dirty_file, "w", encoding="utf-8") as f:
        f.write("User uncommitted work\n")

    verif_spec = VerificationSpec(
        name="test_feature_spec",
        commands=("python test_feature.py",),
        working_directory=".",
    )

    res_task = await loop.execute_task(
        task_id=task.id,
        verification_spec=verif_spec,
        workspace_path=disposable_repo,
        use_worktree=True,
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
    )

    # Must be READY_FOR_INTEGRATION, NOT INTEGRATION_CONFLICT
    assert res_task.status == TaskStatus.READY_FOR_INTEGRATION
    assert "refusing DIRECT_MERGE" in res_task.metadata.get("integration_diagnostic", "")

    # Worktree must be safely retained for diagnosis/recovery
    wt_meta = wt_mgr.get_task_worktree(disposable_repo, "TASK-DIRTY-REFUSAL")
    assert wt_meta is not None
    assert os.path.exists(wt_meta.worktree_path)


@pytest.mark.asyncio
async def test_f02_post_repair_integration_actual_merge_conflict(clean_db, disposable_repo):
    """Verifies that an actual Git conflict post-repair transitions task to INTEGRATION_CONFLICT and retains worktree."""
    runtime = MockFailingThenRepairedRuntime(
        target_file="conflict_mod.py",
        repair_content="def compute():\n    return 'branch_version'\n",
    )

    service, _ = build_orchestrator_service(
        db_path=clean_db,
        runtime=runtime,
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
        cleanup_policy=CleanupPolicy.PRUNE_COMPLETED,
        enable_int5_recovery=True,
        max_repair_attempts=1,
    )
    service.worktree_manager.allow_unauthorized_direct_merge_for_testing = True
    repo = service.repository
    wt_mgr = service.worktree_manager
    loop = service.scheduler.single_task_loop

    proj = Project(name="Post Repair Real Conflict", root_path=disposable_repo, specification="spec")
    repo.create_project(proj)

    # Base file in master
    mod_file = os.path.join(disposable_repo, "conflict_mod.py")
    with open(mod_file, "w", encoding="utf-8") as f:
        f.write("def compute():\n    return 'base'\n")
    test_file = os.path.join(disposable_repo, "test_conflict.py")
    with open(test_file, "w", encoding="utf-8") as f:
        f.write("from conflict_mod import compute\nassert compute() in ('branch_version', 'repaired')\n")
    subprocess.run(["git", "add", "conflict_mod.py", "test_conflict.py"], cwd=disposable_repo, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "Base commit"], cwd=disposable_repo, capture_output=True, check=True)

    task = Task(
        id="TASK-REAL-CONFLICT",
        project_id=proj.id,
        graph_version=1,
        title="Conflict Resolution Task",
        description="Verify merge conflict detection",
        status=TaskStatus.READY,
        verification_commands=("python test_conflict.py",),
    )
    repo.create_task(task)

    # Allocate worktree before conflicting commit on master
    wt_meta = wt_mgr.allocate_worktree(disposable_repo, "TASK-REAL-CONFLICT")

    # Introduce conflicting commit on master
    with open(mod_file, "w", encoding="utf-8") as f:
        f.write("def compute():\n    return 'master_conflicting_version'\n")
    subprocess.run(["git", "add", "conflict_mod.py"], cwd=disposable_repo, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "Conflicting master commit"], cwd=disposable_repo, capture_output=True, check=True)

    verif_spec = VerificationSpec(
        name="test_conflict_spec",
        commands=("python test_conflict.py",),
        working_directory=".",
    )

    res_task = await loop.execute_task(
        task_id=task.id,
        verification_spec=verif_spec,
        workspace_path=disposable_repo,
        use_worktree=True,
        integration_policy=IntegrationPolicy.DIRECT_MERGE,
    )

    # Must transition to INTEGRATION_CONFLICT
    assert res_task.status == TaskStatus.INTEGRATION_CONFLICT
    assert "Merge conflict detected" in res_task.metadata.get("integration_diagnostic", "")

    # Worktree retained
    assert os.path.exists(wt_meta.worktree_path)


# =============================================================================
# F-03: FENCED AND RAW JSON PLAN SPECIFICATION TESTS
# =============================================================================

@pytest.mark.asyncio
async def test_f03_valid_raw_and_fenced_json_specifications(clean_db):
    """Verifies that valid raw and fenced JSON specifications are directly accepted."""
    service, _ = build_orchestrator_service(db_path=clean_db)
    engine = service.planning_engine
    repo = service.repository

    proj = Project(name="Valid JSON Spec Project", root_path=".", specification="spec")
    repo.create_project(proj)

    valid_json = """{
      "summary": "Valid plan summary for project",
      "tasks": [
        {
          "id": "TASK-V1",
          "title": "Implement authentication service",
          "description": "Develop and unit test token generation module",
          "objective": "Provide secure JWT token generation",
          "acceptance_criteria": ["Generates valid JWT signature"],
          "verification_commands": ["pytest"]
        }
      ],
      "dependencies": []
    }"""

    # 1. Valid raw JSON
    graph_raw, resp_raw = await engine.plan_project(project_id=proj.id, specification=valid_json)
    assert "TASK-V1" in graph_raw.tasks
    assert resp_raw.metadata["source"] == "specification_json"

    # 2. Valid fenced JSON
    fenced_json = f"```json\n{valid_json}\n```"
    graph_fenced, resp_fenced = await engine.plan_project(project_id=proj.id, specification=fenced_json)
    assert "TASK-V1" in graph_fenced.tasks
    assert resp_fenced.metadata["source"] == "specification_json"


@pytest.mark.asyncio
async def test_f03_invalid_raw_and_fenced_json_rejects_synthetic_fallback(clean_db):
    """Verifies that invalid raw or fenced JSON plans emit schema diagnostics and NEVER silently become synthetic TASK-001."""
    service, _ = build_orchestrator_service(db_path=clean_db)
    engine = service.planning_engine
    repo = service.repository

    proj = Project(name="Invalid JSON Spec Project", root_path=".", specification="spec")
    repo.create_project(proj)

    invalid_json = """{
      "summary": "Invalid plan",
      "tasks": [
        {
          "id": "INVALID_TASK_ID_NO_PREFIX",
          "title": "T"
        }
      ]
    }"""

    # 1. Invalid raw JSON -> PlanningFailedException with schema diagnostics
    with pytest.raises(PlanningFailedException) as exc_raw:
        await engine.plan_project(
            project_id=proj.id,
            specification=invalid_json,
            budget=PlanningBudget(max_planning_attempts=1),
        )
    assert any("schema" in d.message.lower() or "validation" in d.message.lower() or "missing" in d.message.lower() for d in exc_raw.value.last_diagnostics)

    # 2. Invalid fenced JSON -> PlanningFailedException with schema diagnostics
    fenced_invalid = f"```json\n{invalid_json}\n```"
    with pytest.raises(PlanningFailedException) as exc_fenced:
        await engine.plan_project(
            project_id=proj.id,
            specification=fenced_invalid,
            budget=PlanningBudget(max_planning_attempts=1),
        )
    assert any("schema" in d.message.lower() or "validation" in d.message.lower() or "missing" in d.message.lower() for d in exc_fenced.value.last_diagnostics)

    # 3. Syntax error in fenced JSON -> PlanningFailedException
    broken_syntax = "```json\n{\n  \"summary\": \"Broken JSON\",\n  \"tasks\": [\n```"
    with pytest.raises(PlanningFailedException) as exc_syntax:
        await engine.plan_project(
            project_id=proj.id,
            specification=broken_syntax,
            budget=PlanningBudget(max_planning_attempts=1),
        )
    assert len(exc_syntax.value.last_diagnostics) > 0


@pytest.mark.asyncio
async def test_f03_natural_language_specification_uses_fallback_plan(clean_db):
    """Verifies that plain natural-language text without structured plan intention continues to use deterministic fallback."""
    class _OfflineRuntime:
        async def execute_task(self, *args, **kwargs):
            raise RuntimeError("Provider offline")

    service, _ = build_orchestrator_service(db_path=clean_db, runtime=_OfflineRuntime())
    engine = service.planning_engine
    repo = service.repository

    proj = Project(name="NL Spec Project", root_path=".", specification="spec")
    repo.create_project(proj)

    nl_spec = "Please build a simple mathematical utility that provides add and multiply operations."
    graph_nl, resp_nl = await engine.plan_project(project_id=proj.id, specification=nl_spec)

    assert "TASK-001" in graph_nl.tasks
    assert resp_nl.metadata["source"] == "deterministic_fallback"
