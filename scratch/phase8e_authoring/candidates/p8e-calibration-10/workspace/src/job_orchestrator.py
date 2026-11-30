"""Job workflow orchestrator."""
from src.job_state import JobState, StepState
from src.compensation_journal import CompensationJournal

class JobOrchestrator:
    def __init__(self):
        self.journal = CompensationJournal()
        self.state = JobState.PENDING

    def execute_workflow(self, workers: list, context: dict) -> JobState:
        self.state = JobState.RUNNING
        for worker in workers:
            try:
                worker.run(context)
                self.journal.record_success(worker.name, worker.undo_fn, context)
            except Exception:
                # Defect: simply marks FAILED without running compensations
                self.state = JobState.FAILED
                return self.state
        self.state = JobState.COMPLETED
        return self.state
