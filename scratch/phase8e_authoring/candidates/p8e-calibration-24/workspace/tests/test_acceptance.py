"""Acceptance tests for hierarchical workflow state machine and fork-join execution."""

from src.workflow_engine import WorkflowEngine
from src.transition_rule import TransitionRule

def test_sequential_and_fork_join_workflow_execution():
    engine = WorkflowEngine()
    engine.add_rule(TransitionRule("ROOT", "START", "PROCESSING"))
    engine.add_rule(TransitionRule("PROCESSING", "FORK", "IN_PARALLEL"))

    assert engine.trigger_event("START", now=1.0) is True
    assert engine.context.current_state == "PROCESSING"

    assert engine.trigger_event("FORK", now=2.0) is True
    assert engine.context.current_state == "IN_PARALLEL"

    # Start parallel fork branches: A and B
    engine.fork_join.start_fork("fork_1", ["branch_A", "branch_B"])
    engine.fork_join.complete_branch("fork_1", "branch_A")
    engine.fork_join.complete_branch("fork_1", "branch_B")

    # Both completed -> join succeeds
    assert engine.attempt_join("fork_1", "COMPLETED") is True
    assert engine.context.current_state == "COMPLETED"

def test_timer_deadline_timeout_transition():
    engine = WorkflowEngine()
    engine.context.transition_to("AWAITING_INPUT")
    engine.timers.set_timer("input_timeout", timeout_sec=5.0, now=10.0)

    # At now=12.0 (< 15.0), not timed out
    assert engine.check_timer_timeout("input_timeout", "TIMED_OUT", now=12.0) is False
    assert engine.context.current_state == "AWAITING_INPUT"

    # At now=15.5 (>= 15.0), timeout triggers
    assert engine.check_timer_timeout("input_timeout", "TIMED_OUT", now=15.5) is True
    assert engine.context.current_state == "TIMED_OUT"
