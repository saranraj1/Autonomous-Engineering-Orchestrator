import asyncio, os, json, tempfile, shutil, sys
sys.path.insert(0, '.')
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.verification.engine import VerificationEngine
from src.worktree.manager import WorktreeManager
from src.checkpoints.manager import CheckpointManager
from src.review.service import PlanReviewService
from src.review.identity import LocalOperatorIdentityProvider
from src.planner.engine import PlanningEngine
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.scheduler.graph_scheduler import GraphExecutionScheduler
from src.service.orchestrator import OrchestratorService
from src.worktree.models import IntegrationPolicy, CleanupPolicy
from tests.test_pilot_negative_paths import MockPlannerProvider, _init_repo

async def run():
    td = tempfile.mkdtemp()
    repo_dir = os.path.join(td, 'repo')
    db_path = os.path.join(td, 'db.sqlite')
    _init_repo(repo_dir)
    user_file = os.path.join(repo_dir, 'user_wip_notes.txt')
    with open(user_file, 'w', encoding='utf-8') as f:
        f.write('notes')

    repo = PersistenceRepository(DatabaseManager(db_path=db_path))
    runtime = LocalWorkspaceActionRuntime(action_generator=lambda p, ws: [{'action': 'write_file', 'path': 'calc.py', 'content': 'def add(a, b):\n return a + b\n'}])
    verification_engine = VerificationEngine()
    worktree_manager = WorktreeManager(repository=repo)
    checkpoint_manager = CheckpointManager(repository=repo)
    review_service = PlanReviewService(repo=repo, identity_provider=LocalOperatorIdentityProvider(override_operator_id='op'))
    mock_planner = MockPlannerProvider()
    planning_engine = PlanningEngine(repo=repo, provider=mock_planner)
    loop = SingleTaskExecutionLoop(repository=repo, runtime=runtime, verification_engine=verification_engine, checkpoint_manager=checkpoint_manager, worktree_manager=worktree_manager, enable_int5_recovery=False, integration_policy=IntegrationPolicy.DIRECT_MERGE, cleanup_policy=CleanupPolicy.PRUNE_COMPLETED)
    sched = GraphExecutionScheduler(repository=repo, runtime=runtime, verification_engine=verification_engine, checkpoint_manager=checkpoint_manager, single_task_loop=loop, worktree_manager=worktree_manager, integration_policy=IntegrationPolicy.DIRECT_MERGE, cleanup_policy=CleanupPolicy.PRUNE_COMPLETED)
    orch = OrchestratorService(repository=repo, planning_engine=planning_engine, review_service=review_service, scheduler=sched, worktree_manager=worktree_manager)

    proj = orch.create_project(name='Test', root_path=repo_dir, specification='Fix')
    mock_planner.enqueue_response(json.dumps({'summary': 'S', 'tasks': [{'id': 'T1', 'title': 'T1', 'description': 'D', 'objective': 'O', 'priority': 'HIGH', 'acceptance_criteria': [], 'verification_commands': ['python test_calc.py']}]}))
    g, _ = await orch.generate_plan(proj.id)
    repo.save_graph(g)
    rev = orch.get_plan_review(proj.id)
    orch.approve_plan(proj.id, expected_content_hash=rev.content_hash)
    res = await orch.execute_project(proj.id)
    print('Exec result status:', res.status)
    t = repo.get_task('T1')
    print('Task status:', t.status)
    print('Task metadata:', t.metadata)
    shutil.rmtree(td, ignore_errors=True)

if __name__ == '__main__':
    asyncio.run(run())
