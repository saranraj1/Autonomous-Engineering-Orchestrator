"""SagaStep base definitions."""
class SagaStep:
    def __init__(self, step_id: str):
        self.step_id = step_id

    def execute(self, context: dict) -> dict:
        raise NotImplementedError

    def compensate(self, context: dict) -> None:
        raise NotImplementedError
