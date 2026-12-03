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
        self._lock = threading.Lock()

    def run(self) -> None:
        while self._running:
            task = self.local_deque.pop_bottom()
            if task:
                task_id, fn, args = task
                try:
                    fn(*args)
                except Exception:
                    pass
                with self._lock:
                    self.completed_tasks.append(task_id)
            else:
                # Local deque empty: attempt to steal from peer
                victim_id = self.arbiter.select_victim(self.worker_id, len(self.scheduler.workers))
                if victim_id is not None:
                    victim_deque = self.scheduler.workers[victim_id].local_deque
                    stolen = victim_deque.steal_top()
                    if stolen:
                        task_id, fn, args = stolen
                        try:
                            fn(*args)
                        except Exception:
                            pass
                        with self._lock:
                            self.completed_tasks.append(task_id)
                        continue
                self.arbiter.backoff()

    def stop(self) -> None:
        self._running = False

    def get_completed(self) -> list[str]:
        with self._lock:
            return list(self.completed_tasks)
