import pytest
from src.journal import SagaJournal
from src.step import SagaStep
from src.coordinator import SagaCoordinator

class MockStep(SagaStep):
    def __init__(self, step_id, fail=False):
        super().__init__(step_id)
        self.fail = fail

    def execute(self, ctx):
        if self.fail:
            raise RuntimeError(f"Step {self.step_id} failed")
        ctx[self.step_id] = "done"
        return ctx

    def compensate(self, ctx):
        ctx[self.step_id] = "compensated"

def test_saga_successful_flow():
    journal = SagaJournal()
    coord = SagaCoordinator(journal)
    coord.add_step(MockStep("step_1"))
    coord.add_step(MockStep("step_2"))
    ok = coord.run({})
    assert ok is True
    assert journal.status == "COMPLETED"

def test_saga_rollback_on_step_failure():
    journal = SagaJournal()
    coord = SagaCoordinator(journal)
    coord.add_step(MockStep("step_1"))
    coord.add_step(MockStep("step_2"))
    coord.add_step(MockStep("step_3", fail=True))
    ok = coord.run({})
    assert ok is False
    assert journal.status == "COMPENSATED"
