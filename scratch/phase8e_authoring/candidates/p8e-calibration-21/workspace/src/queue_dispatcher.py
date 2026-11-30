"""Task queue dispatcher managing worker dispatch and dead-lettering."""

from src.task_envelope import TaskEnvelope, TaskState
from src.priority_heap import PriorityHeap
from src.retry_backoff_policy import RetryBackoffPolicy

class QueueDispatcher:
    def __init__(self):
        self.heap = PriorityHeap()
        self.backoff_policy = RetryBackoffPolicy()
        self.dead_letter_queue = []

    def enqueue(self, task: TaskEnvelope, now: float):
        task.next_run_epoch = now
        self.heap.push(task)

    def dispatch_next(self, now: float) -> TaskEnvelope | None:
        return self.heap.pop_ready(now)

    def handle_task_failure(self, task: TaskEnvelope, now: float):
        # Defect: deletes failed tasks immediately rather than checking max retries
        pass
