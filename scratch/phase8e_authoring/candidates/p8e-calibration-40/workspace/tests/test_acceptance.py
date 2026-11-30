"""Acceptance tests for work-stealing scheduler execution and load balancing."""

import pytest
import time
from src.stealing_scheduler.scheduler import WorkStealingScheduler


def test_work_stealing_balances_and_executes_all_tasks():
    scheduler = WorkStealingScheduler(num_workers=2)
    scheduler.start()

    # Submit 10 tasks
    results = []
    for i in range(10):
        scheduler.submit(f"task_{i}", lambda idx=i: results.append(idx))

    # Give workers time to execute and steal
    time.sleep(0.2)
    scheduler.shutdown()

    executed = scheduler.get_executed_tasks()
    assert len(executed) == 10
    assert set(executed) == {f"task_{i}" for i in range(10)}

    # Verify both workers executed at least one task (work-stealing / distribution occurred)
    w0_count = len(scheduler.workers[0].get_completed())
    w1_count = len(scheduler.workers[1].get_completed())
    assert w0_count > 0
    assert w1_count > 0
    assert w0_count + w1_count == 10


def test_invalid_worker_count():
    with pytest.raises(ValueError):
        WorkStealingScheduler(num_workers=0)
