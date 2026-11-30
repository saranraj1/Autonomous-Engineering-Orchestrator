"""Job workflow orchestrator executing reverse compensation on step failure."""
from src.job_state import JobState, StepState
from src.compensation_journal import CompensationJournal

class JobOrchestrator:
    def __init__(self):
        self.journal = CompensationJournal()
        self.state = JobState.PENDING
        self.executed_compensations = []

    def execute_workflow(self, workers: list, context: dict) -> JobState:
        self.state = JobState.RUNNING
        for worker in workers:
            try:
                worker.run(context)
                self.journal.record_success(worker.name, worker.undo_fn, context)
            except Exception as e:
                self.state = JobState.COMPENSATING
                self._run_compensations(context)
                return self.state

        self.state = JobState.COMPLETED
        return self.state

    def _run_compensations(self, context: dict):
        try:
            for step_name, undo_fn, undo_args in self.journal.get_compensations_reverse():
                if undo_fn:
                    undo_fn(undo_args)
                    self.executed_compensations.append(step_name)
            self.state = JobState.COMPENSATED
        except Exception:
            self.state = JobState.COMPENSATION_FAILED
