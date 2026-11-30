"""Priority heap storage ordering tasks."""

import heapq

class PriorityHeap:
    def __init__(self):
        self._heap = []

    def push(self, task):
        # Defect: orders with min-heap on priority (lower priority popped first)
        heapq.heappush(self._heap, (task.priority, task.next_run_epoch, task))

    def pop_ready(self, now: float):
        if not self._heap:
            return None
        # Defect: does not verify next_run_epoch <= now
        _, _, task = heapq.heappop(self._heap)
        return task
