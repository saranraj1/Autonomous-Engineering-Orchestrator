"""Saga coordinator orchestrating execution and reverse topological rollback."""
from src.journal import SagaJournal

class SagaCoordinator:
    def __init__(self, journal: SagaJournal):
        self.journal = journal
        self.steps = []
        self.compensation_trace = []

    def add_step(self, step):
        self.steps.append(step)

    def run(self, context: dict) -> bool:
        executed_steps = []
        try:
            for step in self.steps:
                self.journal.record_step(step.step_id, "EXECUTE")
                context = step.execute(context)
                executed_steps.append(step)
            self.journal.mark_completed()
            return True
        except Exception:
            # Correct: execute compensations in REVERSE topological order
            for step in reversed(executed_steps):
                self.compensation_trace.append(step.step_id)
                self.journal.record_step(step.step_id, "COMPENSATE")
                step.compensate(context)
            self.journal.mark_compensated()
            return False
