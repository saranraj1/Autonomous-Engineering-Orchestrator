"""Invariant tests for join barrier enforcement and guard condition protection."""

import pytest
from src.workflow_engine import WorkflowEngine, WorkflowTransitionError
from src.transition_rule import TransitionRule

def test_premature_join_attempt_raises_workflow_transition_error():
    engine = WorkflowEngine()
    engine.context.transition_to("PARALLEL_WORK")
    engine.fork_join.start_fork("f1", ["job_1", "job_2", "job_3"])
    
    # Only 1 of 3 finished
    engine.fork_join.complete_branch("f1", "job_1")

    with pytest.raises(WorkflowTransitionError, match="pending branches remain"):
        engine.attempt_join("f1", "DONE")
    
    assert engine.context.current_state == "PARALLEL_WORK"

def test_guard_condition_blocks_transition_when_false():
    engine = WorkflowEngine()
    engine.context.data["authorized"] = False
    
    def require_auth(ctx):
        return ctx.data.get("authorized", False)

    engine.add_rule(TransitionRule("ROOT", "SUBMIT", "APPROVED", guard_fn=require_auth))

    # Guard is False -> event does not fire
    assert engine.trigger_event("SUBMIT", now=1.0) is False
    assert engine.context.current_state == "ROOT"

    # When Guard is True -> event fires
    engine.context.data["authorized"] = True
    assert engine.trigger_event("SUBMIT", now=2.0) is True
    assert engine.context.current_state == "APPROVED"
