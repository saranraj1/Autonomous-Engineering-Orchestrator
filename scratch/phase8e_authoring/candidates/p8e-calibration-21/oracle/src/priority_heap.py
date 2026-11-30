"""Priority heap storage ordering tasks."""

import heapq

class PriorityHeap:
    def __init__(self):
        self._heap = []
        self._counter = 0

    def push(self, task):
        # High priority first (-priority), then earlier scheduled epoch, tie-breaker counter
        self._counter += 1
        heapq.heappush(self._heap, (-task.priority, task.next_run_epoch, self._counter, task))

    def pop_ready(self, now: float):
        # Scan for highest priority task whose next_run_epoch <= now
        for i, item in enumerate(self._heap):
            task = item[3]
            if task.next_run_epoch <= now:
                self._heap.pop(i)
                heapq.heapify(self._heap)
                return task
        return None

    def total_queued(self) -> int:
        return len(self._heap)
