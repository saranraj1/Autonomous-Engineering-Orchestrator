"""Acceptance tests for priority dispatch and exponential retry backoff."""

from src.task_envelope import TaskEnvelope
from src.queue_dispatcher import QueueDispatcher

def test_priority_ordered_dispatch():
    dispatcher = QueueDispatcher()
    t1 = TaskEnvelope("t1", priority=10, payload={"action": "email"})
    t2 = TaskEnvelope("t2", priority=50, payload={"action": "billing"})
    t3 = TaskEnvelope("t3", priority=30, payload={"action": "report"})

    dispatcher.enqueue(t1, now=1.0)
    dispatcher.enqueue(t2, now=1.0)
    dispatcher.enqueue(t3, now=1.0)

    # Highest priority t2 (50) -> t3 (30) -> t1 (10)
    assert dispatcher.dispatch_next(now=1.0).task_id == "t2"
    assert dispatcher.dispatch_next(now=1.0).task_id == "t3"
    assert dispatcher.dispatch_next(now=1.0).task_id == "t1"

def test_exponential_retry_backoff_scheduling():
    dispatcher = QueueDispatcher()
    t = TaskEnvelope("t_fail", priority=20, payload={}, max_retries=3)
    dispatcher.enqueue(t, now=10.0)

    dispatched = dispatcher.dispatch_next(now=10.0)
    assert dispatched.task_id == "t_fail"

    # Attempt 1 failure -> delay = 1.0s -> next epoch = 11.0s
    dispatcher.handle_task_failure(dispatched, now=10.0)
    assert dispatcher.dispatch_next(now=10.5) is None  # Not ready
    ready = dispatcher.dispatch_next(now=11.0)
    assert ready.task_id == "t_fail"
    assert ready.attempts == 1
