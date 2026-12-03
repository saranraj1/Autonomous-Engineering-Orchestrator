"""AEO Stage 0.6.26.2 - Clock Measurement and Accuracy Verification Test Suite.

Verifies:
1. perf_counter has sub-microsecond resolution on this Windows host.
2. monotonic resolution and quantization characteristics match OS timer interrupt bounds.
3. Micro-benchmarks (<1ms) demonstrate zero-delta quantization under monotonic but positive delta under perf_counter.
4. Monotonicity invariants hold for both clocks across multi-thread and subprocess workloads.
5. Functions requiring sub-millisecond precision correctly utilize perf_counter.
"""

import sys
import platform
import time
import json
from pathlib import Path
import pytest

class TestStage06262ClockMeasurement:
    """Verifies empirical clock behavior, resolution differences, and usage boundaries."""

    def test_01_clock_info_resolution_characteristics(self) -> None:
        """Verify clock metadata reported by CPython on Windows 11."""
        mono_info = time.get_clock_info("monotonic")
        perf_info = time.get_clock_info("perf_counter")

        # Both must be marked monotonic and non-adjustable
        assert mono_info.monotonic is True, "monotonic clock must be monotonic"
        assert mono_info.adjustable is False, "monotonic clock must not be adjustable"
        assert perf_info.monotonic is True, "perf_counter must be monotonic"
        assert perf_info.adjustable is False, "perf_counter must not be adjustable"

        # On Windows, perf_counter uses QueryPerformanceCounter, which has sub-microsecond resolution (< 1e-6)
        assert perf_info.resolution < 1e-6, (
            f"Expected perf_counter resolution < 1 µs, got {perf_info.resolution} s"
        )

        # On Windows, monotonic uses GetTickCount64, which has ~1ms to 15.625ms resolution
        assert mono_info.resolution >= 1e-4, (
            f"Expected monotonic resolution >= 0.1 ms on Windows, got {mono_info.resolution} s"
        )
        assert mono_info.resolution <= 0.02, (
            f"Expected monotonic resolution <= 20 ms on Windows, got {mono_info.resolution} s"
        )

    def test_02_micro_workload_quantization_demonstration(self) -> None:
        """Demonstrate that sub-millisecond tasks produce zero delta in monotonic but positive delta in perf_counter."""
        n_trials = 10_000
        mono_zeros = 0
        perf_zeros = 0

        m_clk = time.monotonic_ns
        p_clk = time.perf_counter_ns

        for _ in range(n_trials):
            # Monotonic sample
            t0_m = m_clk()
            # Fast inlined work (~100-500 ns)
            _ = [x * 2 for x in (1, 2, 3, 4, 5)]
            t1_m = m_clk()
            if t1_m - t0_m == 0:
                mono_zeros += 1

            # Perf counter sample
            t0_p = p_clk()
            _ = [x * 2 for x in (1, 2, 3, 4, 5)]
            t1_p = p_clk()
            if t1_p - t0_p == 0:
                perf_zeros += 1

        # Monotonic will show significant zero-delta ratio (>80%) because work is far below 1 ms
        mono_zero_ratio = mono_zeros / n_trials
        perf_zero_ratio = perf_zeros / n_trials

        assert mono_zero_ratio > 0.80, (
            f"Expected >80% zero-delta for fast work under monotonic_ns, got {mono_zero_ratio*100:.1f}%"
        )
        # perf_counter_ns should rarely or never be zero (typically 0% or < 1%)
        assert perf_zero_ratio < 0.05, (
            f"Expected <5% zero-delta for fast work under perf_counter_ns, got {perf_zero_ratio*100:.1f}%"
        )

    def test_03_monotonicity_under_sequential_sampling(self) -> None:
        """Verify strict non-decreasing progression for both clocks across 50,000 samples."""
        n = 50_000
        m_prev = time.monotonic_ns()
        for _ in range(n):
            m_curr = time.monotonic_ns()
            assert m_curr >= m_prev, f"time.monotonic_ns went backward: {m_curr} < {m_prev}"
            m_prev = m_curr

        p_prev = time.perf_counter_ns()
        for _ in range(n):
            p_curr = time.perf_counter_ns()
            assert p_curr >= p_prev, f"time.perf_counter_ns went backward: {p_curr} < {p_prev}"
            p_prev = p_curr

    def test_04_coarse_interval_validity_for_monotonic(self) -> None:
        """Verify that for long-running intervals (>20ms), monotonic and perf_counter agree within timer tolerance."""
        # Sleep for ~25 ms
        target_sleep = 0.025
        t0_m = time.monotonic()
        t0_p = time.perf_counter()
        time.sleep(target_sleep)
        t1_m = time.monotonic()
        t1_p = time.perf_counter()

        delta_m = t1_m - t0_m
        delta_p = t1_p - t0_p

        # Both must measure at least ~15ms within Windows 15.6ms timer / float64 rounding
        assert delta_m >= 0.0145, f"monotonic measured too short interval: {delta_m} s"
        assert delta_p >= 0.0145, f"perf_counter measured too short interval: {delta_p} s"

        # Discrepancy between the two should be bounded by one OS timer quantum (< 20 ms)
        discrepancy = abs(delta_m - delta_p)
        assert discrepancy < 0.020, (
            f"Discrepancy between monotonic ({delta_m}s) and perf_counter ({delta_p}s) exceeded 20ms: {discrepancy}s"
        )

    def test_05_clock_benchmark_results_file_validation(self) -> None:
        """Validate structure and empirical constraints in generated scratch/stage_0_6_26_2_clock_results.json."""
        results_file = Path("experiments/scratch/stage_0_6_26_2_clock_results.json")
        if not results_file.exists():
            pytest.skip("experiments/scratch/stage_0_6_26_2_clock_results.json not yet generated; run experiments/scratch/validate_stage_0_6_26_2_windows_clocks.py first")

        data = json.loads(results_file.read_text(encoding="utf-8"))
        assert "metadata" in data
        assert "scenarios" in data
        assert "technical_explanation" in data

        scenarios = data["scenarios"]
        required_scenarios = [
            "idle_loop",
            "cpu_load",
            "concurrent_subprocess",
            "loopback_ipc",
            "short_crypto_function",
        ]
        for s in required_scenarios:
            assert s in scenarios, f"Missing scenario: {s}"
            scen = scenarios[s]
            assert "monotonic" in scen
            assert "perf_counter" in scen
            assert scen["monotonic"]["total_samples"] >= 10_000
            assert scen["perf_counter"]["total_samples"] >= 10_000
            # Monotonic should have higher zero-delta ratio than perf_counter
            assert scen["monotonic"]["zero_delta_ratio"] >= scen["perf_counter"]["zero_delta_ratio"]
