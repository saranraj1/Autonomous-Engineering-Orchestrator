"""Crash recovery test runner executing in a dedicated standalone OS process.

Supports intentional hard process termination via os._exit() at exact lifecycle boundaries
to verify cross-process crash recovery, state reconciliation, and restart idempotency.
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

# Ensure repo root is on sys.path
sys.path.insert(0, os.path.abspath("."))

from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.tasks.models import Task, TaskStatus
from src.tasks.graph import TaskGraph, GraphStatus, DependencyType
from src.planner.engine import PlanningEngine
from src.planner.mock_provider import MockPlannerProvider
from src.review.service import PlanReviewService
from src.review.identity import LocalOperatorIdentityProvider
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationStatus
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.worktree.manager import WorktreeManager
from src.worktree.models import IntegrationPolicy, CleanupPolicy
from src.checkpoints.manager import CheckpointManager
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.scheduler.graph_scheduler import GraphExecutionScheduler
from src.scheduler.models import GraphExecutionStatus
from src.service.orchestrator import OrchestratorService
from src.observability.events import OrchestrationEvent, OrchestrationEventType


def build_action_generator():
    """Generates deterministic mutations: fixes calc.py and adds test."""
    def action_gen(prompt: str, ws: str) -> list[dict]:
        if "TASK-001" in prompt:
            return [{
                "action": "write_file",
                "path": "calc.py",
                "content": "def add(a, b):\n    return a + b\n",
            }]
        elif "TASK-002" in prompt:
            return [
                {
                    "action": "write_file",
                    "path": "calc.py",
                    "content": "def add(a, b):\n    return a + b\n\ndef multiply(a, b):\n    return a * b\n",
                },
                {
                    "action": "write_file",
                    "path": "test_calc.py",
                    "content": "from calc import add, multiply\n\ndef test_add():\n    assert add(2, 3) == 5\n\ndef test_multiply():\n    assert multiply(3, 4) == 12\n",
                }
            ]
        return []
    return action_gen


async def run_harness(args):
    db_mgr = DatabaseManager(db_path=args.db)
    repo = PersistenceRepository(db_mgr)
    runtime = LocalWorkspaceActionRuntime(action_generator=build_action_generator())
    verification_engine = VerificationEngine()
    worktree_manager = WorktreeManager(repository=repo, allow_unauthorized_direct_merge_for_testing=True)
    checkpoint_manager = CheckpointManager(repository=repo)
    review_service = PlanReviewService(
        repo=repo,
        identity_provider=LocalOperatorIdentityProvider(override_operator_id="operator@aeo.internal"),
    )
    mock_planner = MockPlannerProvider()
    planning_engine = PlanningEngine(repo=repo, provider=mock_planner)

    def event_listener(event: OrchestrationEvent) -> None:
        if args.crash_boundary:
            if args.crash_boundary == "after_run_creation" and event.event_type == OrchestrationEventType.TASK_STARTED:
                print(f"[CRASH_TRIGGER] Abruptly terminating process at boundary '{args.crash_boundary}' (run_id={event.run_id})", flush=True)
                os._exit(42)
            elif args.crash_boundary == "after_task1_completed" and event.event_type == OrchestrationEventType.TASK_COMPLETED and event.task_id == "TASK-001":
                print(f"[CRASH_TRIGGER] Abruptly terminating process at boundary '{args.crash_boundary}' (task_id={event.task_id})", flush=True)
                os._exit(44)
            elif args.crash_boundary == "before_integration" and event.event_type == OrchestrationEventType.VERIFICATION_COMPLETED and event.payload.get("passed") is True:
                print(f"[CRASH_TRIGGER] Abruptly terminating process at boundary '{args.crash_boundary}' (task_id={event.task_id})", flush=True)
                os._exit(46)
            elif args.crash_boundary == "during_report" and event.event_type == OrchestrationEventType.GRAPH_COMPLETED:
                print(f"[CRASH_TRIGGER] Abruptly terminating process at boundary '{args.crash_boundary}'", flush=True)
                os._exit(48)

    if args.crash_boundary == "after_integration_before_terminal_state":
        orig_integrate_task = worktree_manager.integrate_task

        def crashing_integrate_task(*w_args, **w_kwargs):
            res = orig_integrate_task(*w_args, **w_kwargs)
            if res.success and res.integration_status == "INTEGRATED":
                print(f"[CRASH_TRIGGER] Abruptly terminating process at boundary '{args.crash_boundary}' (task_id={res.task_id})", flush=True)
                os._exit(47)
            return res

        worktree_manager.integrate_task = crashing_integrate_task

    single_task_loop = SingleTaskExecutionLoop(
        repository=repo,
        runtime=runtime,
        verification_engine=verification_engine,
        checkpoint_manager=checkpoint_manager,
        worktree_manager=worktree_manager,
        event_listener=event_listener,
        enable_int5_recovery=True,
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
        event_listener=event_listener,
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

    if args.mode == "init_and_plan":
        proj = orchestrator.create_project(
            name=args.project_name,
            root_path=args.workspace,
            specification="Fix addition and implement multiplication",
        )
        plan_json = json.dumps({
            "summary": "Fix addition and add multiplication",
            "tasks": [
                {
                    "id": "TASK-001",
                    "title": "Fix Addition in calc.py",
                    "description": "Ensure add(a, b) returns a + b",
                    "objective": "Pass test_add",
                    "priority": "HIGH",
                    "acceptance_criteria": ["test_add passes"],
                    "verification_commands": ["python -m pytest test_calc.py"],
                },
                {
                    "id": "TASK-002",
                    "title": "Add Multiplication to calc.py",
                    "description": "Implement multiply(a, b)",
                    "objective": "Pass test_multiply",
                    "priority": "MEDIUM",
                    "acceptance_criteria": ["test_multiply passes"],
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
        print(f"[INIT_OK] project_id={proj.id}", flush=True)

    elif args.mode == "execute":
        print(f"[EXECUTE_START] project_id={args.project_id}", flush=True)
        res = await orchestrator.execute_project(args.project_id)
        print(f"[EXECUTE_DONE] status={res.status.value} completed={res.tasks_completed}", flush=True)

    elif args.mode == "resume":
        print(f"[RESUME_START] project_id={args.project_id}", flush=True)
        res = await orchestrator.resume_project(args.project_id)
        print(f"[RESUME_DONE] status={res.status.value} completed={res.tasks_completed}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    parser.add_argument("--workspace", default="")
    parser.add_argument("--project-name", default="CrashRecoveryProject")
    parser.add_argument("--project-id", default="")
    parser.add_argument("--mode", choices=["init_and_plan", "execute", "resume"], required=True)
    parser.add_argument("--crash-boundary", default=None)
    parsed_args = parser.parse_args()

    asyncio.run(run_harness(parsed_args))
