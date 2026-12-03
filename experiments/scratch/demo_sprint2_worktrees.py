"""End-to-End Sprint 2 Demonstration: Isolated Engineering Workspaces & Reliable Multi-Task Execution.

Demonstrates:
1. Initialize a small repository with source code and tests.
2. Create at least two independent engineering tasks.
3. Give each task its own AEO-managed worktree.
4. Execute and verify the tasks independently.
5. Show that changes from one task do not appear in the other task's worktree before integration.
6. Persist worktree and task metadata.
7. Restart the AEO service and recover the recorded state.
8. Integrate or explicitly stage verified changes according to the configured policy.
9. Demonstrate how a conflicting or failed integration is handled.
10. Verify the final repository state and preserve the original user's repository.
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.project.models import Project
from src.tasks.models import Task, TaskStatus, TaskPriority
from src.tasks.graph import TaskGraph, GraphStatus
from src.budgets.models import ExecutionBudget
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus
from src.checkpoints.manager import CheckpointManager
from src.checkpoints.models import WorkspaceOwnership
from src.worktree.models import (
    WorktreeMetadata,
    WorktreeLifecycleState,
    IntegrationPolicy,
    CleanupPolicy,
    UserRepoSnapshot,
    IntegrationResult,
)
from src.worktree.manager import WorktreeManager
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.scheduler.graph_scheduler import GraphExecutionScheduler, GraphExecutionStatus
from src.service.orchestrator import OrchestratorService


def run_cmd(cwd: str, cmd: list[str]) -> tuple[int, str, str]:
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


async def run_demonstration():
    print("=" * 80)
    print(" AEO SPRINT 2: ISOLATED WORKSPACES & MULTI-TASK EXECUTION DEMONSTRATION")
    print("=" * 80)

    demo_base = tempfile.mkdtemp(prefix="aeo_sprint2_demo_")
    repo_dir = os.path.join(demo_base, "user_project")
    os.makedirs(repo_dir, exist_ok=True)
    db_file = os.path.join(demo_base, "aeo_demo.db")

    print(f"\n[STEP 1] Initializing disposable Git repository at: {repo_dir}")
    run_cmd(repo_dir, ["git", "init"])
    run_cmd(repo_dir, ["git", "config", "user.name", "AEO Orchestrator Demo"])
    run_cmd(repo_dir, ["git", "config", "user.email", "aeo-demo@orchestrator.local"])

    # Create initial files
    os.makedirs(os.path.join(repo_dir, "src"), exist_ok=True)
    os.makedirs(os.path.join(repo_dir, "tests"), exist_ok=True)
    open(os.path.join(repo_dir, "src", "__init__.py"), "w").close()
    open(os.path.join(repo_dir, "tests", "__init__.py"), "w").close()

    math_py = os.path.join(repo_dir, "src", "math_service.py")
    with open(math_py, "w", encoding="utf-8") as f:
        f.write("def multiply(a: float, b: float) -> float:\n    return a * b\n")

    test_math_py = os.path.join(repo_dir, "tests", "test_math.py")
    with open(test_math_py, "w", encoding="utf-8") as f:
        f.write("from src.math_service import multiply\n\ndef test_multiply():\n    assert multiply(3, 4) == 12\n")

    readme = os.path.join(repo_dir, "README.md")
    with open(readme, "w", encoding="utf-8") as f:
        f.write("# Math Service Core\nProduction engineering project.\n")

    gitignore = os.path.join(repo_dir, ".gitignore")
    with open(gitignore, "w", encoding="utf-8") as f:
        f.write("__pycache__/\n*.pyc\n.pytest_cache/\n.aeo/\n")

    run_cmd(repo_dir, ["git", "add", "."])
    run_cmd(repo_dir, ["git", "commit", "-m", "Initial commit: math_service core"])
    _, default_branch, _ = run_cmd(repo_dir, ["git", "branch", "--show-current"])
    default_branch = default_branch or "master"
    print(f"  Initialized Git repo on branch '{default_branch}'. Initial commit captured.")

    # Initialize persistence
    db_mgr = DatabaseManager(db_file)
    repo = PersistenceRepository(db_mgr)
    project_id = str(uuid.uuid4())
    project = Project(id=project_id, name="Math Service Project", root_path=repo_dir)
    repo.create_project(project)
    budget = ExecutionBudget(project_id=project_id, max_attempts=5, max_tokens_total=100000)
    repo.create_budget(budget)

    wt_mgr = WorktreeManager(repo)
    initial_snapshot = wt_mgr.snapshot_user_repo(repo_dir)
    print(f"  Initial repository snapshot: branch={initial_snapshot.initial_branch}, is_dirty={initial_snapshot.is_dirty}, head={initial_snapshot.initial_head_sha[:8]}")

    print("\n[STEP 2] Creating two independent engineering tasks")
    task_div = Task(
        id="TASK-DIV-001",
        project_id=project_id,
        title="Implement division service",
        description="Write src/div_service.py and tests/test_div.py",
        verification_commands=("pytest tests/test_div.py -v",),
    )
    task_add = Task(
        id="TASK-ADD-002",
        project_id=project_id,
        title="Implement addition service",
        description="Write src/add_service.py and tests/test_add.py",
        verification_commands=("pytest tests/test_add.py -v",),
    )
    repo.create_task(task_div)
    repo.create_task(task_add)
    print(f"  Task 1 created: {task_div.id} - '{task_div.title}'")
    print(f"  Task 2 created: {task_add.id} - '{task_add.title}'")

    print("\n[STEP 3] Allocating isolated Git worktrees for each task")
    wt_div = wt_mgr.allocate_worktree(repo_dir, task_div.id, project_id=project_id)
    wt_add = wt_mgr.allocate_worktree(repo_dir, task_add.id, project_id=project_id)

    print(f"  Worktree 1 allocated: {wt_div.worktree_path} (branch: {wt_div.branch_name}, ownership: {wt_div.ownership.value})")
    print(f"  Worktree 2 allocated: {wt_add.worktree_path} (branch: {wt_add.branch_name}, ownership: {wt_add.ownership.value})")

    print("\n[STEP 4] Executing and independently verifying each task in its isolated workspace")
    runtime = LocalWorkspaceActionRuntime()
    verif_engine = VerificationEngine()
    chk_mgr = CheckpointManager(repo)

    loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verif_engine,
        checkpoint_manager=chk_mgr,
        worktree_manager=wt_mgr,
        integration_policy=IntegrationPolicy.MANUAL_REVIEW, # Stage changes awaiting review
        cleanup_policy=CleanupPolicy.RETAIN_ALL,
    )

    # Task 1 execution: writes division service
    prompt_div = """
```write_file: src/div_service.py
def divide(a: float, b: float) -> float:
    if b == 0:
        raise ValueError("Cannot divide by zero")
    return a / b
```
```write_file: tests/test_div.py
import pytest
from src.div_service import divide

def test_divide():
    assert divide(10, 2) == 5.0
    with pytest.raises(ValueError):
        divide(10, 0)
```
"""
    vspec_div = VerificationSpec(name="verif_div", commands=("pytest tests/test_div.py -v",))
    print(f"  Executing {task_div.id} in isolated worktree...")
    exec_div = await loop.execute_task(
        task_id=task_div.id,
        verification_spec=vspec_div,
        workspace_path=repo_dir,
        instruction_prompt=prompt_div,
    )
    print(f"  Task 1 Status: {exec_div.status.value}")

    # Task 2 execution: writes addition service
    prompt_add = """
```write_file: src/add_service.py
def add(a: float, b: float) -> float:
    return a + b
```
```write_file: tests/test_add.py
from src.add_service import add

def test_add():
    assert add(5, 7) == 12.0
```
"""
    vspec_add = VerificationSpec(name="verif_add", commands=("pytest tests/test_add.py -v",))
    print(f"  Executing {task_add.id} in isolated worktree...")
    exec_add = await loop.execute_task(
        task_id=task_add.id,
        verification_spec=vspec_add,
        workspace_path=repo_dir,
        instruction_prompt=prompt_add,
    )
    print(f"  Task 2 Status: {exec_add.status.value}")

    print("\n[STEP 5] Verifying workspace isolation across boundaries")
    div_file_in_wt1 = os.path.exists(os.path.join(wt_div.worktree_path, "src", "div_service.py"))
    add_file_in_wt1 = os.path.exists(os.path.join(wt_div.worktree_path, "src", "add_service.py"))
    div_file_in_wt2 = os.path.exists(os.path.join(wt_add.worktree_path, "src", "div_service.py"))
    add_file_in_wt2 = os.path.exists(os.path.join(wt_add.worktree_path, "src", "add_service.py"))
    div_file_in_user = os.path.exists(os.path.join(repo_dir, "src", "div_service.py"))
    add_file_in_user = os.path.exists(os.path.join(repo_dir, "src", "add_service.py"))

    print(f"  Worktree 1 has div_service: {div_file_in_wt1} | has add_service: {add_file_in_wt1} (ISOLATED)")
    print(f"  Worktree 2 has add_service: {add_file_in_wt2} | has div_service: {div_file_in_wt2} (ISOLATED)")
    print(f"  User primary repo has div_service: {div_file_in_user} | has add_service: {add_file_in_user} (PROTECTED)")

    assert div_file_in_wt1 and not add_file_in_wt1
    assert add_file_in_wt2 and not div_file_in_wt2
    assert not div_file_in_user and not add_file_in_user
    print("  -> Physical isolation confirmed: zero leakage between workspaces!")

    print("\n[STEP 6 & 7] Simulating AEO service restart & durable state recovery")
    db_mgr.close()
    time.sleep(0.5)

    fresh_db_mgr = DatabaseManager(db_file)
    fresh_repo = PersistenceRepository(fresh_db_mgr)
    fresh_wt_mgr = WorktreeManager(fresh_repo)

    reconciled = fresh_wt_mgr.reconcile_orphaned_worktrees(repo_dir)
    recovered_wts = fresh_repo.list_worktrees(project_id=project_id)
    print(f"  Recovered {len(recovered_wts)} worktrees from SQLite database across restart:")
    for rwt in recovered_wts:
        print(f"    - Task: {rwt.task_id} | State: {rwt.lifecycle_state.value} | Branch: {rwt.branch_name}")

    print("\n[STEP 8] Integrating verified task branches into primary project")
    # Clean integration check and direct merge
    integ_div = fresh_wt_mgr.integrate_task(
        task_id=task_div.id,
        repo_path=repo_dir,
        target_branch=default_branch,
        policy=IntegrationPolicy.DIRECT_MERGE,
    )
    integ_add = fresh_wt_mgr.integrate_task(
        task_id=task_add.id,
        repo_path=repo_dir,
        target_branch=default_branch,
        policy=IntegrationPolicy.DIRECT_MERGE,
    )
    print(f"  Task 1 Integration: status={integ_div.integration_status}, diag={integ_div.diagnostic}")
    print(f"  Task 2 Integration: status={integ_add.integration_status}, diag={integ_add.diagnostic}")

    assert os.path.exists(os.path.join(repo_dir, "src", "div_service.py"))
    assert os.path.exists(os.path.join(repo_dir, "src", "add_service.py"))
    print("  -> Both verified tasks successfully integrated into user repository!")

    print("\n[STEP 9] Demonstrating conflicting integration handling")
    # Allocate a task worktree for Task 3 off current HEAD
    task_conflict = Task(
        id="TASK-CONFLICT-003",
        project_id=project_id,
        title="Modify math service",
        description="Modifies multiply signature in conflicting way",
    )
    fresh_repo.create_task(task_conflict)
    wt_conf = fresh_wt_mgr.allocate_worktree(repo_dir, task_conflict.id, project_id=project_id)

    # In Task 3 worktree, rewrite math_service.py
    with open(os.path.join(wt_conf.worktree_path, "src", "math_service.py"), "w", encoding="utf-8") as f:
        f.write("def multiply(a, b, c):\n    return a * b * c # Divergent change\n")
    fresh_wt_mgr.commit_worktree_changes(task_conflict.id, "aeo(conflict): modify multiply signature")

    # Now simulate a concurrent human commit in the user's primary repo modifying the exact same lines differently
    with open(os.path.join(repo_dir, "src", "math_service.py"), "w", encoding="utf-8") as f:
        f.write("def multiply(x, y):\n    '''Human change with docstring.'''\n    return x * y\n")
    run_cmd(repo_dir, ["git", "add", "src/math_service.py"])
    run_cmd(repo_dir, ["git", "commit", "-m", "Human concurrent commit on main branch"])

    # Attempt integration check: MUST detect conflict and refuse to overwrite user repo
    conflict_check = fresh_wt_mgr.check_integration(task_conflict.id, repo_dir, target_branch=default_branch)
    print(f"  Conflict detection check: can_merge={conflict_check.can_merge}")
    print(f"  Conflict diagnostic: {conflict_check.diagnostic}")
    print(f"  Conflicting files: {conflict_check.conflicting_files}")

    integ_conf_res = fresh_wt_mgr.integrate_task(
        task_id=task_conflict.id,
        repo_path=repo_dir,
        target_branch=default_branch,
        policy=IntegrationPolicy.DIRECT_MERGE,
    )
    print(f"  Integration attempt outcome: success={integ_conf_res.success}, status={integ_conf_res.integration_status}")
    assert integ_conf_res.success is False
    assert integ_conf_res.integration_status == "INTEGRATION_CONFLICT"

    # Retain worktree for human diagnosis per policy
    fresh_wt_mgr.cleanup_worktree(task_conflict.id, repo_dir, policy=CleanupPolicy.PRUNE_COMPLETED)
    conf_meta = fresh_repo.get_worktree(task_conflict.id)
    print(f"  Worktree retention: state={conf_meta.lifecycle_state.value}, path_exists={os.path.isdir(conf_meta.worktree_path)}")
    assert conf_meta.lifecycle_state == WorktreeLifecycleState.RETAINED_FOR_DIAGNOSIS
    assert os.path.isdir(conf_meta.worktree_path)
    print("  -> Conflicting worktree safely retained for diagnosis; user repository preserved!")

    print("\n[STEP 10] Final verification of preserved repository state")
    final_snapshot = fresh_wt_mgr.snapshot_user_repo(repo_dir)
    print(f"  Final repository state: branch={final_snapshot.initial_branch}, is_dirty={final_snapshot.is_dirty}")
    # Run full verification suite on the integrated repository
    rc_final, out_final, err_final = run_cmd(repo_dir, [sys.executable, "-m", "pytest", "tests", "-v"])
    print(f"  Final repo tests exit code: {rc_final}")
    print(f"  Test summary output: {out_final.splitlines()[-1] if out_final else err_final}")
    assert rc_final == 0
    print("  -> Repository health confirmed: all original and integrated tests PASS!")

    fresh_db_mgr.close()
    print("\n" + "=" * 80)
    print(" SPRINT 2 DEMONSTRATION COMPLETED SUCCESSFULLY")
    print("=" * 80)

    # Cleanup temp directory
    try:
        shutil.rmtree(demo_base, ignore_errors=True)
    except Exception:
        pass


if __name__ == "__main__":
    asyncio.run(run_demonstration())
