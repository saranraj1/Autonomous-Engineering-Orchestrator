"""Invariant tests for dead-letter isolation and schedule enforcement."""

from src.task_envelope import TaskEnvelope, TaskState
from src.queue_dispatcher import QueueDispatcher

def test_exhausted_tasks_routed_to_dead_letter_queue():
    dispatcher = QueueDispatcher()
    t = TaskEnvelope("poison_pill", priority=10, payload={"data": "bad"}, max_retries=2)
    dispatcher.enqueue(t, now=1.0)

    t1 = dispatcher.dispatch_next(now=1.0)
    dispatcher.handle_task_failure(t1, now=1.0) # attempt 1
    t2 = dispatcher.dispatch_next(now=2.0)
    dispatcher.handle_task_failure(t2, now=2.0) # attempt 2 -> exhausted!

    assert dispatcher.dispatch_next(now=10.0) is None
    assert len(dispatcher.dead_letter_queue) == 1
    dl_task = dispatcher.dead_letter_queue[0]
    assert dl_task.task_id == "poison_pill"
    assert dl_task.state == TaskState.DEAD_LETTER

def test_future_scheduled_task_never_dispatched():
    dispatcher = QueueDispatcher()
    t = TaskEnvelope("t_future", priority=100, payload={})
    dispatcher.enqueue(t, now=50.0)
    
    # Querying at now=40.0 must yield None
    assert dispatcher.dispatch_next(now=40.0) is None
