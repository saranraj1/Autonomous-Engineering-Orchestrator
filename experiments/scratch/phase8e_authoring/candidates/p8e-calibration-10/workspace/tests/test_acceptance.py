"""Acceptance tests for job workflow step compensation."""
from src.job_state import JobState
from src.task_worker import TaskWorker
from src.job_orchestrator import JobOrchestrator

def test_failed_step_triggers_reverse_compensation():
    audit_trail = []
    
    def step1_action(ctx): audit_trail.append("step1_do")
    def step1_undo(ctx): audit_trail.append("step1_undo")
    
    def step2_action(ctx): audit_trail.append("step2_do")
    def step2_undo(ctx): audit_trail.append("step2_undo")
    
    def step3_action(ctx): raise RuntimeError("step3 crash")
    def step3_undo(ctx): audit_trail.append("step3_undo")
    
    w1 = TaskWorker("w1", step1_action, step1_undo)
    w2 = TaskWorker("w2", step2_action, step2_undo)
    w3 = TaskWorker("w3", step3_action, step3_undo)
    
    orch = JobOrchestrator()
    final_state = orch.execute_workflow([w1, w2, w3], {})
    
    assert final_state == JobState.COMPENSATED
    assert audit_trail == ["step1_do", "step2_do", "step2_undo", "step1_undo"]
    assert orch.executed_compensations == ["w2", "w1"]

def test_successful_workflow_completes_without_compensation():
    audit_trail = []
    w1 = TaskWorker("w1", lambda c: audit_trail.append("1"), lambda c: audit_trail.append("u1"))
    w2 = TaskWorker("w2", lambda c: audit_trail.append("2"), lambda c: audit_trail.append("u2"))
    
    orch = JobOrchestrator()
    state = orch.execute_workflow([w1, w2], {})
    assert state == JobState.COMPLETED
    assert audit_trail == ["1", "2"]
    assert len(orch.executed_compensations) == 0
