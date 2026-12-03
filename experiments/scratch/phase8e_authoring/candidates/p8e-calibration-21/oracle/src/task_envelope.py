"""Task envelope encapsulating task payload and lifecycle state."""

class TaskState:
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    DEAD_LETTER = "DEAD_LETTER"

class TaskEnvelope:
    def __init__(self, task_id: str, priority: int, payload: dict, max_retries: int = 3):
        self.task_id = task_id
        self.priority = priority
        self.payload = payload
        self.max_retries = max_retries
        self.attempts = 0
        self.state = TaskState.PENDING
        self.next_run_epoch = 0.0

    def record_failure(self):
        self.attempts += 1

    def is_exhausted(self) -> bool:
        return self.attempts >= self.max_retries
