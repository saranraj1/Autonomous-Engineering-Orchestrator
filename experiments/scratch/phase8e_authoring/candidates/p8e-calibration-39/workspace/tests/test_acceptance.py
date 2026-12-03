"""Acceptance tests for circuit breaker state transitions and execution wrapping."""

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
