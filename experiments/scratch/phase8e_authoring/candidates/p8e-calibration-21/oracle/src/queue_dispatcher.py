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
        task.state = TaskState.PENDING
        self.heap.push(task)

    def dispatch_next(self, now: float) -> TaskEnvelope | None:
        task = self.heap.pop_ready(now)
        if task:
            task.state = TaskState.RUNNING
        return task

    def handle_task_failure(self, task: TaskEnvelope, now: float):
        task.record_failure()
        if task.is_exhausted():
            task.state = TaskState.DEAD_LETTER
            self.dead_letter_queue.append(task)
        else:
            delay = self.backoff_policy.calculate_delay(task.attempts)
            task.next_run_epoch = now + delay
            task.state = TaskState.PENDING
            self.heap.push(task)
