"""Worker thread executing local deque and stealing on idle."""

import threading
import time
from src.stealing_scheduler.work_deque import WorkDeque
from src.stealing_scheduler.thief_arbiter import ThiefArbiter


class WorkerThread(threading.Thread):
    """Worker running tasks from local deque or stealing from peers."""

    def __init__(self, worker_id: int, local_deque: WorkDeque, arbiter: ThiefArbiter, scheduler):
        super().__init__(daemon=True)
        self.worker_id = worker_id
        self.local_deque = local_deque
        self.arbiter = arbiter
        self.scheduler = scheduler
        self._running = True
        self.completed_tasks: list[str] = []

    def run(self) -> None:
        while self._running:
            task = self.local_deque.pop_bottom()
            if task:
                task_id, fn, args = task
                fn(*args)
                self.completed_tasks.append(task_id)
            else:
                # Defect: Busy-loops without stealing from peers
                time.sleep(0.01)

    def stop(self) -> None:
        self._running = False

    def get_completed(self) -> list[str]:
        return list(self.completed_tasks)
