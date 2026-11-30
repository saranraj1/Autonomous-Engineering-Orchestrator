"""Work-stealing scheduler facade."""

import threading
from src.stealing_scheduler.worker_thread import WorkerThread
from src.stealing_scheduler.work_deque import WorkDeque
from src.stealing_scheduler.thief_arbiter import ThiefArbiter


class WorkStealingScheduler:
    """Coordinates a pool of workers with work-stealing load balancing."""

    def __init__(self, num_workers: int = 2):
        if num_workers <= 0:
            raise ValueError("Worker count must be positive")
        self.num_workers = num_workers
        self.arbiter = ThiefArbiter()
        self.workers: list[WorkerThread] = []
        self._next_worker = 0
        for i in range(num_workers):
            deque = WorkDeque()
            worker = WorkerThread(worker_id=i, local_deque=deque, arbiter=self.arbiter, scheduler=self)
            self.workers.append(worker)

    def submit(self, task_id: str, func, *args) -> None:
        # Round-robin distribution to initial deques
        target_worker = self.workers[self._next_worker % self.num_workers]
        self._next_worker += 1
        target_worker.local_deque.push_bottom((task_id, func, args))

    def start(self) -> None:
        for w in self.workers:
            w.start()

    def shutdown(self, timeout: float = 2.0) -> None:
        for w in self.workers:
            w.stop()
        for w in self.workers:
            w.join(timeout=timeout)

    def get_executed_tasks(self) -> list[str]:
        executed = []
        for w in self.workers:
            executed.extend(w.get_completed())
        return executed
