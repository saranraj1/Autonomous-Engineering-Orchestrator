"""Workflow execution engine orchestrating transitions, timers, and fork-join."""

from src.state_context import StateContext
from src.transition_rule import TransitionRule
from src.timer_scheduler import TimerScheduler
from src.fork_join_coordinator import ForkJoinCoordinator

class WorkflowTransitionError(Exception):
    pass

class WorkflowEngine:
    def __init__(self):
        self.context = StateContext()
        self.rules = []
        self.timers = TimerScheduler()
        self.fork_join = ForkJoinCoordinator()

    def add_rule(self, rule: TransitionRule):
        self.rules.append(rule)

    def trigger_event(self, event: str, now: float) -> bool:
        curr = self.context.current_state
        for rule in self.rules:
            if rule.can_transition(curr, event, self.context):
                self.context.transition_to(rule.to_state)
                return True
        return False

    def attempt_join(self, fork_id: str, target_state: str) -> bool:
        if not self.fork_join.is_join_ready(fork_id):
            raise WorkflowTransitionError(f"Join barrier {fork_id} not satisfied: pending branches remain")
        self.context.transition_to(target_state)
        return True

    def check_timer_timeout(self, timer_id: str, timeout_target_state: str, now: float) -> bool:
        if self.timers.is_expired(timer_id, now):
            self.context.transition_to(timeout_target_state)
            self.timers.clear_timer(timer_id)
            return True
        return False
