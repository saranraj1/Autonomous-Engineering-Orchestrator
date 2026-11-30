code_39_40 = '''
# =============================================================================
# CANDIDATE 39 (Tier 2: FAM-T2-01)
# =============================================================================

def build_candidate_39() -> CandidateTaskPackage:
    """Tier 2: Circuit Breaker with Half-Open Probing & Failure Rate Sliding Window (4 files)."""
    task_id = "p8e-calibration-39"
    tier = "Tier 2"
    domain_family = "Fault Tolerance & Resilience Engineering"

    breaker_init = \'\'\'"""Circuit breaker execution wrapper."""

from src.circuit.state_manager import StateManager, CircuitState
from src.circuit.canary_probe import CanaryProbe
from src.circuit.failure_window import FailureWindow


class CircuitOpenError(Exception):
    """Raised when call is attempted on an open circuit."""
    pass


class CircuitBreaker:
    """Wraps callable executions with state-managed circuit breaking."""

    def __init__(self, failure_threshold: float = 0.5, recovery_timeout: float = 2.0, window_size: float = 10.0):
        self.state_mgr = StateManager(failure_threshold=failure_threshold, recovery_timeout=recovery_timeout, window_size=window_size)

    def execute(self, func, *args, **kwargs):
        # Defect: Does not check circuit state before executing function
        try:
            res = func(*args, **kwargs)
            self.state_mgr.record_success()
            return res
        except Exception as e:
            # Defect: Swallows error and does not re-raise
            self.state_mgr.record_failure()
            return None

    @property
    def state(self) -> CircuitState:
        return self.state_mgr.current_state
\'\'\'

    state_init = \'\'\'"""Circuit breaker state management and transitions."""

import time
from enum import Enum
from src.circuit.failure_window import FailureWindow
from src.circuit.canary_probe import CanaryProbe


class CircuitState(str, Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class StateManager:
    """Manages CLOSED, OPEN, and HALF_OPEN state machine transitions."""

    def __init__(self, failure_threshold: float = 0.5, recovery_timeout: float = 2.0, window_size: float = 10.0):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.current_state = CircuitState.CLOSED
        self.window = FailureWindow(window_size_seconds=window_size)
        self.canary = CanaryProbe(max_probes=3)
        self.last_transition_time = time.time()

    def before_call(self, now: float | None = None) -> bool:
        ts = now if now is not None else time.time()
        # Defect: Never transitions from OPEN to HALF_OPEN
        if self.current_state == CircuitState.OPEN:
            return False
        return True

    def record_success(self, now: float | None = None) -> None:
        ts = now if now is not None else time.time()
        self.window.record(is_failure=False, timestamp=ts)
        # Defect: Does not notify canary in HALF_OPEN

    def record_failure(self, now: float | None = None) -> None:
        ts = now if now is not None else time.time()
        self.window.record(is_failure=True, timestamp=ts)
        # Defect: Only checks window size rather than failure rate
        if self.window.total_events() >= 5:
            self.current_state = CircuitState.OPEN
\'\'\'

    window_init = \'\'\'"""Sliding window tracking call failure statistics."""


class FailureWindow:
    """Tracks successes and failures within a sliding time window."""

    def __init__(self, window_size_seconds: float = 10.0):
        self.window_size = window_size_seconds
        self._events: list[tuple[float, bool]] = []

    def record(self, is_failure: bool, timestamp: float) -> None:
        self._events.append((timestamp, is_failure))

    def failure_rate(self, now: float) -> float:
        # Defect: Divides failures by window size instead of total calls
        failures = sum(1 for ts, is_fail in self._events if is_fail)
        if self.window_size <= 0:
            return 0.0
        return failures / self.window_size

    def total_events(self) -> int:
        return len(self._events)
\'\'\'

    canary_init = \'\'\'"""Canary trial probe coordinator for half-open recovery."""


class CanaryProbe:
    """Controls trial requests during HALF_OPEN circuit state."""

    def __init__(self, max_probes: int = 3, success_threshold: int = 2):
        self.max_probes = max_probes
        self.success_threshold = success_threshold
        self.probes_in_flight = 0
        self.consecutive_successes = 0

    def can_probe(self) -> bool:
        # Defect: Unbounded canary executions allowed
        return True

    def record_success(self) -> bool:
        # Defect: Decrements counter incorrectly
        self.consecutive_successes += 1
        return self.consecutive_successes >= self.success_threshold

    def record_failure(self) -> None:
        self.consecutive_successes = 0
\'\'\'

    breaker_ref = \'\'\'"""Circuit breaker execution wrapper."""

from src.circuit.state_manager import StateManager, CircuitState
from src.circuit.canary_probe import CanaryProbe
from src.circuit.failure_window import FailureWindow


class CircuitOpenError(Exception):
    """Raised when call is attempted on an open circuit."""
    pass


class CircuitBreaker:
    """Wraps callable executions with state-managed circuit breaking."""

    def __init__(self, failure_threshold: float = 0.5, recovery_timeout: float = 2.0, window_size: float = 10.0, min_calls: int = 4):
        self.state_mgr = StateManager(
            failure_threshold=failure_threshold,
            recovery_timeout=recovery_timeout,
            window_size=window_size,
            min_calls=min_calls
        )

    def execute(self, func, *args, **kwargs):
        if not self.state_mgr.before_call():
            raise CircuitOpenError("Circuit is OPEN: request rejected")

        try:
            res = func(*args, **kwargs)
            self.state_mgr.record_success()
            return res
        except Exception:
            self.state_mgr.record_failure()
            raise

    @property
    def state(self) -> CircuitState:
        return self.state_mgr.current_state
\'\'\'

    state_ref = \'\'\'"""Circuit breaker state management and transitions."""

import time
from enum import Enum
from src.circuit.failure_window import FailureWindow
from src.circuit.canary_probe import CanaryProbe


class CircuitState(str, Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class StateManager:
    """Manages CLOSED, OPEN, and HALF_OPEN state machine transitions."""

    def __init__(self, failure_threshold: float = 0.5, recovery_timeout: float = 2.0, window_size: float = 10.0, min_calls: int = 4):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.min_calls = min_calls
        self.current_state = CircuitState.CLOSED
        self.window = FailureWindow(window_size_seconds=window_size)
        self.canary = CanaryProbe(max_probes=3, success_threshold=2)
        self.last_transition_time = time.time()

    def before_call(self, now: float | None = None) -> bool:
        ts = now if now is not None else time.time()
        if self.current_state == CircuitState.OPEN:
            if ts - self.last_transition_time >= self.recovery_timeout:
                self.current_state = CircuitState.HALF_OPEN
                self.last_transition_time = ts
                self.canary.reset()
                return self.canary.can_probe()
            return False

        if self.current_state == CircuitState.HALF_OPEN:
            return self.canary.can_probe()

        return True

    def record_success(self, now: float | None = None) -> None:
        ts = now if now is not None else time.time()
        if self.current_state == CircuitState.HALF_OPEN:
            recovered = self.canary.record_success()
            if recovered:
                self.current_state = CircuitState.CLOSED
                self.last_transition_time = ts
                self.window.clear()
        else:
            self.window.record(is_failure=False, timestamp=ts)

    def record_failure(self, now: float | None = None) -> None:
        ts = now if now is not None else time.time()
        if self.current_state == CircuitState.HALF_OPEN:
            # Immediate trip back to OPEN on probe failure
            self.current_state = CircuitState.OPEN
            self.last_transition_time = ts
            self.canary.record_failure()
        else:
            self.window.record(is_failure=True, timestamp=ts)
            if self.window.total_events(ts) >= self.min_calls:
                rate = self.window.failure_rate(ts)
                if rate >= self.failure_threshold:
                    self.current_state = CircuitState.OPEN
                    self.last_transition_time = ts
\'\'\'

    window_ref = \'\'\'"""Sliding window tracking call failure statistics."""


class FailureWindow:
    """Tracks successes and failures within a sliding time window."""

    def __init__(self, window_size_seconds: float = 10.0):
        self.window_size = window_size_seconds
        self._events: list[tuple[float, bool]] = []

    def record(self, is_failure: bool, timestamp: float) -> None:
        self._events.append((timestamp, is_failure))

    def _prune(self, now: float) -> None:
        cutoff = now - self.window_size
        self._events = [(ts, is_fail) for ts, is_fail in self._events if ts >= cutoff]

    def failure_rate(self, now: float) -> float:
        self._prune(now)
        if not self._events:
            return 0.0
        failures = sum(1 for _, is_fail in self._events if is_fail)
        return failures / len(self._events)

    def total_events(self, now: float) -> int:
        self._prune(now)
        return len(self._events)

    def clear(self) -> None:
        self._events.clear()
\'\'\'

    canary_ref = \'\'\'"""Canary trial probe coordinator for half-open recovery."""


class CanaryProbe:
    """Controls trial requests during HALF_OPEN circuit state."""

    def __init__(self, max_probes: int = 3, success_threshold: int = 2):
        self.max_probes = max_probes
        self.success_threshold = success_threshold
        self.probes_used = 0
        self.consecutive_successes = 0

    def can_probe(self) -> bool:
        return self.probes_used < self.max_probes

    def record_success(self) -> bool:
        self.probes_used += 1
        self.consecutive_successes += 1
        return self.consecutive_successes >= self.success_threshold

    def record_failure(self) -> None:
        self.probes_used += 1
        self.consecutive_successes = 0

    def reset(self) -> None:
        self.probes_used = 0
        self.consecutive_successes = 0
\'\'\'

    test_acceptance = \'\'\'"""Acceptance tests for circuit breaker state transitions and execution wrapping."""

import pytest
import time
from src.circuit.circuit_breaker import CircuitBreaker, CircuitOpenError
from src.circuit.state_manager import CircuitState


def test_circuit_normal_execution_and_trip():
    cb = CircuitBreaker(failure_threshold=0.5, recovery_timeout=0.2, window_size=5.0, min_calls=4)
    assert cb.state == CircuitState.CLOSED

    # 2 successes
    assert cb.execute(lambda: 42) == 42
    assert cb.execute(lambda: 100) == 100

    # 2 failures -> 2/4 = 50% >= threshold 0.5 -> trips to OPEN
    def bad_call():
        raise RuntimeError("Service failure")

    with pytest.raises(RuntimeError):
        cb.execute(bad_call)
    with pytest.raises(RuntimeError):
        cb.execute(bad_call)

    assert cb.state == CircuitState.OPEN

    # Next call rejected immediately
    with pytest.raises(CircuitOpenError):
        cb.execute(lambda: 999)


def test_circuit_recovery_to_closed():
    cb = CircuitBreaker(failure_threshold=0.5, recovery_timeout=0.1, window_size=5.0, min_calls=2)

    def fail():
        raise ValueError("Boom")

    with pytest.raises(ValueError):
        cb.execute(fail)
    with pytest.raises(ValueError):
        cb.execute(fail)

    assert cb.state == CircuitState.OPEN

    # Wait for recovery timeout
    time.sleep(0.15)

    # First call in HALF_OPEN succeeds
    assert cb.execute(lambda: "recovered1") == "recovered1"
    assert cb.state == CircuitState.HALF_OPEN

    # Second call succeeds -> meets success threshold (2) -> transitions to CLOSED
    assert cb.execute(lambda: "recovered2") == "recovered2"
    assert cb.state == CircuitState.CLOSED
\'\'\'

    test_invariants = \'\'\'"""Invariant tests for sliding window error rate and canary trial bounds."""

import pytest
import time
from src.circuit.failure_window import FailureWindow
from src.circuit.canary_probe import CanaryProbe


def test_failure_window_pruning_and_ratio():
    fw = FailureWindow(window_size_seconds=1.0)
    t0 = 1000.0
    fw.record(False, t0)
    fw.record(True, t0 + 0.1)
    assert fw.total_events(t0 + 0.2) == 2
    assert fw.failure_rate(t0 + 0.2) == 0.5

    # After 1.5 seconds, older events pruned
    assert fw.total_events(t0 + 1.5) == 0
    assert fw.failure_rate(t0 + 1.5) == 0.0


def test_canary_probe_limits():
    probe = CanaryProbe(max_probes=2, success_threshold=2)
    assert probe.can_probe() is True
    rec = probe.record_success()
    assert rec is False
    assert probe.can_probe() is True
    rec2 = probe.record_success()
    assert rec2 is True
    assert probe.can_probe() is False
\'\'\'

    difficulty = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=4,
        relevant_modules_count=4,
        dependency_graph_characteristics="Hierarchical resilience pipeline (breaker -> state_manager -> failure_window & canary_probe)",
        cross_boundary_contracts="Typed state machine enum and sliding window statistics protocol across 4 modules",
        state_concurrency_requirements="Time-sensitive state transitions with timeout progression and sliding bucket pruning",
        expected_reasoning_horizon="Four-module coordinated state transitions (CLOSED, OPEN, HALF_OPEN) with probe tracking",
        expected_non_local_failure_modes="Patching state manager alone fails window pruning or canary limit invariance",
        why_int5_alone_insufficient="Local traceback does not expose state transition timing or trial limit leakage",
        why_not_merely_more_tokens="Requires rigorous time-window math and multi-state machine invariants across 4 files",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Circuit Breaker with Half-Open Probing & Failure Rate Sliding Window",
        tier=tier,
        domain_family=domain_family,
        description="Implement a fault-tolerant circuit breaker with sliding window error rates, half-open trial probing, and recovery timers across 4 files.",
        acceptance_criteria=(
            "Circuit transitions from CLOSED to OPEN when error rate exceeds threshold over min calls.",
            "OPEN circuit rejects calls immediately with CircuitOpenError without executing wrapped function.",
            "Circuit transitions to HALF_OPEN after recovery timeout and closes upon consecutive canary successes.",
        ),
        invariant_criteria=(
            "Sliding window prunes outdated events past window size and calculates exact failure ratios.",
            "Canary probe strictly limits trials in HALF_OPEN to max_probes and detects health threshold.",
            "Circuit breaker re-raises underlying functional exceptions while updating state metrics.",
        ),
        initial_files={
            "src/circuit/circuit_breaker.py": breaker_init,
            "src/circuit/state_manager.py": state_init,
            "src/circuit/failure_window.py": window_init,
            "src/circuit/canary_probe.py": canary_init,
        },
        reference_solution={
            "src/circuit/circuit_breaker.py": breaker_ref,
            "src/circuit/state_manager.py": state_ref,
            "src/circuit/failure_window.py": window_ref,
            "src/circuit/canary_probe.py": canary_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=difficulty,
        expected_files=[
            "src/circuit/circuit_breaker.py",
            "src/circuit/state_manager.py",
            "src/circuit/failure_window.py",
            "src/circuit/canary_probe.py",
        ],
    )


# =============================================================================
# CANDIDATE 40 (Tier 2: FAM-T2-02)
# =============================================================================

def build_candidate_40() -> CandidateTaskPackage:
    """Tier 2: Bounded Work-Stealing Task Scheduler with Thief Contention Arbitration (4 files)."""
    task_id = "p8e-calibration-40"
    tier = "Tier 2"
    domain_family = "Concurrent Scheduling & Work-Stealing"

    sched_init = \'\'\'"""Work-stealing scheduler facade."""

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
        # Defect: Always dumps tasks into worker 0 instead of balancing
        self.workers[0].local_deque.push_bottom((task_id, func, args))

    def start(self) -> None:
        for w in self.workers:
            w.start()

    def shutdown(self, timeout: float = 2.0) -> None:
        for w in self.workers:
            w.stop()
        for w in self.workers:
            # Defect: Joins without stopping other workers
            w.join(timeout=timeout)

    def get_executed_tasks(self) -> list[str]:
        executed = []
        for w in self.workers:
            executed.extend(w.get_completed())
        return executed
\'\'\'

    worker_init = \'\'\'"""Worker thread executing local deque and stealing on idle."""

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
\'\'\'

    deque_init = \'\'\'"""Work deque with bottom push/pop and top steal."""

import threading
from collections import deque


class WorkDeque:
    """Double-ended work queue: owner uses bottom (LIFO), thieves steal top (FIFO)."""

    def __init__(self):
        self._items = deque()
        self._lock = threading.Lock()

    def push_bottom(self, task) -> None:
        with self._lock:
            self._items.append(task)

    def pop_bottom(self):
        with self._lock:
            # Defect: Pops top (FIFO) instead of bottom (LIFO)
            if self._items:
                return self._items.popleft()
            return None

    def steal_top(self):
        # Defect: Pops from bottom instead of top
        with self._lock:
            if self._items:
                return self._items.pop()
            return None

    def size(self) -> int:
        with self._lock:
            return len(self._items)
\'\'\'

    arbiter_init = \'\'\'"""Arbiter selecting steal victims and backoff contention."""

import random
import time


class ThiefArbiter:
    """Manages victim selection and contention backoff."""

    def __init__(self, seed: int = 42):
        self._rng = random.Random(seed)

    def select_victim(self, thief_id: int, total_workers: int) -> int | None:
        if total_workers <= 1:
            return None
        # Defect: May select thief_id itself as victim
        return self._rng.randint(0, total_workers - 1)

    def backoff(self) -> None:
        # Defect: No backoff delay
        pass
\'\'\'

    sched_ref = \'\'\'"""Work-stealing scheduler facade."""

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
\'\'\'

    worker_ref = \'\'\'"""Worker thread executing local deque and stealing on idle."""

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
\'\'\'

    deque_ref = \'\'\'"""Work deque with bottom push/pop and top steal."""

import threading
from collections import deque


class WorkDeque:
    """Double-ended work queue: owner uses bottom (LIFO), thieves steal top (FIFO)."""

    def __init__(self):
        self._items = deque()
        self._lock = threading.Lock()

    def push_bottom(self, task) -> None:
        with self._lock:
            self._items.append(task)

    def pop_bottom(self):
        with self._lock:
            if self._items:
                return self._items.pop()
            return None

    def steal_top(self):
        with self._lock:
            if self._items:
                return self._items.popleft()
            return None

    def size(self) -> int:
        with self._lock:
            return len(self._items)
\'\'\'

    arbiter_ref = \'\'\'"""Arbiter selecting steal victims and backoff contention."""

import random
import time


class ThiefArbiter:
    """Manages victim selection and contention backoff."""

    def __init__(self, seed: int = 42):
        self._rng = random.Random(seed)

    def select_victim(self, thief_id: int, total_workers: int) -> int | None:
        if total_workers <= 1:
            return None
        candidates = [i for i in range(total_workers) if i != thief_id]
        return self._rng.choice(candidates)

    def backoff(self) -> None:
        time.sleep(0.005)
\'\'\'

    test_acceptance = \'\'\'"""Acceptance tests for work-stealing scheduler execution and load balancing."""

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
\'\'\'

    test_invariants = \'\'\'"""Invariant tests for WorkDeque LIFO/FIFO semantics and victim selection."""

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
\'\'\'

    difficulty = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=4,
        relevant_modules_count=4,
        dependency_graph_characteristics="Concurrent thread network (scheduler -> worker -> work_deque & thief_arbiter)",
        cross_boundary_contracts="Chase-Lev work deque protocol and thread-safe steal contract across 4 modules",
        state_concurrency_requirements="Multi-threaded LIFO owner pop versus FIFO thief steal without duplicate execution",
        expected_reasoning_horizon="Thread synchronization and load-balancing coordination across 4 distinct modules",
        expected_non_local_failure_modes="Single-file patch to deque or arbiter fails victim exclusion or duplicate task prevention",
        why_int5_alone_insufficient="Local trace does not expose concurrency races or idle thread steal starvation",
        why_not_merely_more_tokens="Requires coordinated work-stealing concurrency primitives across 4 coupled files",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Bounded Work-Stealing Task Scheduler with Thief Contention Arbitration",
        tier=tier,
        domain_family=domain_family,
        description="Implement a multi-worker work-stealing scheduler with thread-safe deque LIFO/FIFO semantics and peer victim arbitration across 4 files.",
        acceptance_criteria=(
            "Scheduler completes all submitted tasks across worker pool without dropping jobs.",
            "Work-stealing distributes tasks across idle workers when one worker's deque is exhausted.",
            "Scheduler shuts down cleanly without thread leaks or unhandled exception crashes.",
        ),
        invariant_criteria=(
            "WorkDeque enforces LIFO owner pop and FIFO thief steal under concurrent access.",
            "Thief arbiter strictly excludes the requesting thief ID from candidate victim selection.",
            "Tasks execute exactly once with zero duplicate task completions across all workers.",
        ),
        initial_files={
            "src/stealing_scheduler/scheduler.py": sched_init,
            "src/stealing_scheduler/worker_thread.py": worker_init,
            "src/stealing_scheduler/work_deque.py": deque_init,
            "src/stealing_scheduler/thief_arbiter.py": arbiter_init,
        },
        reference_solution={
            "src/stealing_scheduler/scheduler.py": sched_ref,
            "src/stealing_scheduler/worker_thread.py": worker_ref,
            "src/stealing_scheduler/work_deque.py": deque_ref,
            "src/stealing_scheduler/thief_arbiter.py": arbiter_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=difficulty,
        expected_files=[
            "src/stealing_scheduler/scheduler.py",
            "src/stealing_scheduler/worker_thread.py",
            "src/stealing_scheduler/work_deque.py",
            "src/stealing_scheduler/thief_arbiter.py",
        ],
    )
'''

with open('scratch/phase8e_authoring/build_batch7_candidates.py', 'a', encoding='utf-8') as f:
    f.write(code_39_40)

print("Appended candidate 39 and candidate 40 successfully!")
