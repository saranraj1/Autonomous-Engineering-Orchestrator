"""Invariant tests for job workflow step compensation."""
from src.job_state import JobState
from src.task_worker import TaskWorker
from src.job_orchestrator import JobOrchestrator

def test_compensation_failure_marks_state_compensation_failed():
    def bad_undo(ctx): raise ValueError("undo exploded")
    w1 = TaskWorker("w1", lambda c: None, bad_undo)
    w2 = TaskWorker("w2", lambda c: (_ for _ in ()).throw(RuntimeError("fail")), None)
    
    orch = JobOrchestrator()
    state = orch.execute_workflow([w1, w2], {})
    assert state == JobState.COMPENSATION_FAILED

def test_empty_workflow_completes_cleanly():
    orch = JobOrchestrator()
    state = orch.execute_workflow([], {})
    assert state == JobState.COMPLETED
