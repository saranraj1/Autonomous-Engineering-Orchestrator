"""Workflow execution engine orchestrating transitions, timers, and fork-join."""

from src.state_context import StateContext
from src.transition_rule import TransitionRule
from src.timer_scheduler import TimerScheduler
from src.fork_join_coordinator import ForkJoinCoordinator

class WorkflowEngine:
    def __init__(self):
        self.context = StateContext()
        self.rules = []
        self.timers = TimerScheduler()
        self.fork_join = ForkJoinCoordinator()

    def add_rule(self, rule: TransitionRule):
        self.rules.append(rule)

    def trigger_event(self, event: str, now: float) -> bool:
        for rule in self.rules:
            if rule.can_transition(self.context.active_state, event, self.context):
                self.context.set_state(rule.to_state)
                return True
        return False
