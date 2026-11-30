"""Invariant tests for WorkDeque LIFO/FIFO semantics and victim selection."""

import pytest
from src.stealing_scheduler.work_deque import WorkDeque
from src.stealing_scheduler.thief_arbiter import ThiefArbiter


def test_deque_lifo_owner_and_fifo_thief_invariants():
    deque = WorkDeque()
    deque.push_bottom("task_1")
    deque.push_bottom("task_2")
    deque.push_bottom("task_3")

    # Thief steals from top (FIFO): gets task_1
    stolen = deque.steal_top()
    assert stolen == "task_1"

    # Owner pops from bottom (LIFO): gets task_3
    popped = deque.pop_bottom()
    assert popped == "task_3"

    # Remaining item is task_2
    assert deque.pop_bottom() == "task_2"
    assert deque.pop_bottom() is None
    assert deque.steal_top() is None


def test_arbiter_victim_selection_excludes_self():
    arbiter = ThiefArbiter(seed=123)
    # Total workers = 3, thief_id = 1
    for _ in range(20):
        victim = arbiter.select_victim(thief_id=1, total_workers=3)
        assert victim in (0, 2)
        assert victim != 1

    # Single worker cannot steal
    assert arbiter.select_victim(thief_id=0, total_workers=1) is None
