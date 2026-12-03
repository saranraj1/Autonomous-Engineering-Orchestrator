"""AEO Stage 0.6.26.3 - Windows Clock Statistical Verification Suite.

Verifies:
1. Mathematical correctness of zero-delta ratio calculations.
2. Positive-only sample isolation vs all-sample populations.
3. All-sample median correctly includes zero-delta samples (yielding 0.0 for heavily quantized populations).
4. Percentile calculation methods are documented, deterministic, and bounded.
5. Empty positive-only populations (zero positive samples) are handled safely without crash or division by zero.
6. Units and unit conversions are mathematically consistent across ns, us, and ms.
7. Reported total counts match the sum of zero-delta and positive-delta counts.
8. Generated scratch/stage_0_6_26_3_clock_results.json artifact schema, completeness, and values.
"""

import sys
import json
import math
import time
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from experiments.scratch.validate_stage_0_6_26_3_windows_clocks import calculate_detailed_statistics


class TestStage06263ClockStatistics:
    """Verifies statistical rigor, methodology, and artifact consistency for Windows clock timings."""

    def test_01_zero_delta_ratio_mathematically_exact(self) -> None:
        """Verify zero_delta_ratio is exactly zero_count / total_samples."""
        deltas = [0, 0, 0, 0, 100, 200, 0, 0, 0, 0]  # 8 zeros, 2 positives
        stats = calculate_detailed_statistics(deltas, "test methodology")
        
        assert stats["total_samples"] == 10
        assert stats["zero_delta_count"] == 8
        assert stats["positive_delta_count"] == 2
        assert stats["zero_delta_ratio"] == 0.8
        assert stats["total_samples"] == stats["zero_delta_count"] + stats["positive_delta_count"]

    def test_02_positive_only_isolation_and_all_sample_median(self) -> None:
        """Verify that positive-only median does NOT equal all-sample median when zeros dominate."""
        # Population simulating Windows monotonic on sub-millisecond tasks:
        # 99 zeros, 1 sample of 16,000,000 ns (16 ms)
        deltas = [0] * 99 + [16_000_000]
        stats = calculate_detailed_statistics(deltas, "quantization test")

        assert stats["total_samples"] == 100
        assert stats["zero_delta_count"] == 99
        assert stats["positive_delta_count"] == 1
        assert stats["zero_delta_ratio"] == 0.99

        # All-sample median must be 0
        assert stats["all_sample_median_ns"] == 0
        assert stats["all_sample_median_ms"] == 0.0

        # Positive-only median must be 16 ms
        assert stats["positive_only"]["median_ns"] == 16_000_000
        assert stats["positive_only"]["median_ms"] == 16.0

        # They must strictly diverge
        assert stats["all_sample_median_ns"] != stats["positive_only"]["median_ns"]

    def test_03_percentile_ordering_and_monotonicity(self) -> None:
        """Verify that sorted percentile calculation preserves p50 <= p90 <= p95 <= p99 <= max."""
        deltas = [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
        stats = calculate_detailed_statistics(deltas, "percentile test")

        assert stats["min_ns"] <= stats["p50_ns"]
        assert stats["p50_ns"] <= stats["p90_ns"]
        assert stats["p90_ns"] <= stats["p95_ns"]
        assert stats["p95_ns"] <= stats["p99_ns"]
        assert stats["p99_ns"] <= stats["max_ns"]

    def test_04_empty_positive_population_handled_safely(self) -> None:
        """Verify that 100% zero-delta populations produce safe None values for positive-only stats."""
        deltas = [0] * 1000  # 100% zeros
        stats = calculate_detailed_statistics(deltas, "all zeros")

        assert stats["total_samples"] == 1000
        assert stats["zero_delta_count"] == 1000
        assert stats["zero_delta_ratio"] == 1.0
        assert stats["positive_delta_count"] == 0

        # All-sample stats must be valid 0s
        assert stats["all_sample_median_ns"] == 0
        assert stats["mean_ns"] == 0.0
        assert stats["stddev_ns"] == 0.0

        # Positive-only stats must be None, not crash or division by zero
        assert stats["positive_only"]["count"] == 0
        assert stats["positive_only"]["median_ns"] is None
        assert stats["positive_only"]["mean_ns"] is None
        assert stats["positive_only"]["stddev_ns"] is None

    def test_05_unit_conversions_consistent(self) -> None:
        """Verify mathematical identity across ns, us, and ms fields."""
        deltas = [1_500_000, 3_000_000, 4_500_000]
        stats = calculate_detailed_statistics(deltas, "units test")

        # 1,500,000 ns = 1,500 us = 1.5 ms
        assert stats["min_ns"] == 1_500_000
        assert stats["min_us"] == 1500.0
        assert stats["min_ms"] == 1.5

        # Median = 3,000,000 ns = 3,000 us = 3.0 ms
        assert stats["all_sample_median_ns"] == 3_000_000
        assert stats["all_sample_median_us"] == 3000.0
        assert stats["all_sample_median_ms"] == 3.0

    def test_06_benchmark_artifact_validity_and_completeness(self) -> None:
        """Verify that experiments/scratch/stage_0_6_26_3_clock_results.json exists and satisfies all schema rules."""
        results_file = ROOT / "experiments" / "scratch" / "stage_0_6_26_3_clock_results.json"
        assert results_file.exists(), "Clock results JSON file must exist"

        data = json.loads(results_file.read_text(encoding="utf-8"))
        assert "metadata" in data
        assert "workloads" in data
        assert "analysis_and_characterization" in data

        # Check required workloads
        required_workloads = [
            "idle_sampling",
            "cpu_load_sampling",
            "cryptographic_workload",
            "loopback_ipc_workload",
        ]
        for w in required_workloads:
            assert w in data["workloads"], f"Missing workload: {w}"
            wdata = data["workloads"][w]
            assert "monotonic" in wdata
            assert "perf_counter" in wdata

            m = wdata["monotonic"]
            p = wdata["perf_counter"]

            # Sample count must be >= 100,000
            assert m["total_samples"] >= 100_000
            assert p["total_samples"] >= 100_000

            # Total samples = zeros + positives
            assert m["total_samples"] == m["zero_delta_count"] + m["positive_delta_count"]
            assert p["total_samples"] == p["zero_delta_count"] + p["positive_delta_count"]

            # For monotonic on fast workloads, zero ratio is >= 95%
            assert m["zero_delta_ratio"] >= 0.95
            # For monotonic on fast workloads, all-sample median is 0.0 ms
            assert m["all_sample_median_ms"] == 0.0

            # If there are positive samples, positive-only median is >= 10 ms (Windows timer tick interval)
            if m["positive_delta_count"] > 0:
                assert m["positive_only"]["median_ms"] >= 10.0

            # For perf_counter, zero ratio is < 1% (continuous hardware timer)
            assert p["zero_delta_ratio"] < 0.01
            assert p["all_sample_median_ms"] > 0.0

    def test_07_clock_info_hardware_attributes(self) -> None:
        """Verify CPython clock attributes on Windows."""
        m_info = time.get_clock_info("monotonic")
        p_info = time.get_clock_info("perf_counter")

        assert m_info.implementation == "GetTickCount64()"
        assert p_info.implementation == "QueryPerformanceCounter()"
        assert m_info.monotonic is True
        assert p_info.monotonic is True
        assert m_info.adjustable is False
        assert p_info.adjustable is False
        assert p_info.resolution < 1e-6  # Sub-microsecond
        assert m_info.resolution >= 1e-4  # Coarse millisecond range
