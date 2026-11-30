"""Invariant tests for sliding window error rate and canary trial bounds."""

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
