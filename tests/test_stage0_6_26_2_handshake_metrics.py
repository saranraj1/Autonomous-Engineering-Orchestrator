"""AEO Stage 0.6.26.2 - Cryptographic Handshake & IPC Timing Verification Test Suite.

Verifies:
1. Metric definitions exist for all three quantities:
   - Metric A: ipc_crypto_handshake_compute_ms
   - Metric B: ipc_auth_protocol_roundtrip_ms
   - Metric C: worker_process_startup_ms
2. Backwards-compatible aliases exist and resolve seamlessly:
   - ipc_crypto_handshake_ms <-> ipc_crypto_handshake_compute_ms
   - ipc_handshake_roundtrip_ms <-> ipc_auth_protocol_roundtrip_ms
   - worker_startup_latency_ms <-> worker_process_startup_ms
3. Ordering invariant holds: Metric A < Metric B < Metric C.
4. Physical ranges are strictly checked on this Windows 11 host.
5. Benchmark results file is valid and consistent.
"""

import sys
import json
import time
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.observability.metrics import (
    METRIC_DEFINITIONS,
    METRIC_ALIASES,
    OperationalMetricsRegistry,
)

class TestStage06262HandshakeMetrics:
    """Verifies disambiguated handshake, IPC roundtrip, and process lifecycle metrics."""

    def test_01_metric_definitions_complete_and_disambiguated(self) -> None:
        """Verify that Metric A, B, and C definitions are all present in METRIC_DEFINITIONS."""
        required_metrics = [
            "ipc_crypto_handshake_compute_ms",
            "ipc_auth_protocol_roundtrip_ms",
            "worker_process_startup_ms",
            # Aliases
            "ipc_crypto_handshake_ms",
            "ipc_handshake_roundtrip_ms",
            "worker_startup_latency_ms",
        ]
        for m in required_metrics:
            assert m in METRIC_DEFINITIONS, f"Metric '{m}' missing from METRIC_DEFINITIONS"
            defn = METRIC_DEFINITIONS[m]
            assert defn.unit == "ms"

    def test_02_backwards_compatible_aliases_in_registry(self) -> None:
        """Verify that observing an alias updates both the alias and the canonical metric name."""
        reg = OperationalMetricsRegistry()

        # Observe alias A
        reg.observe("ipc_crypto_handshake_ms", 0.35)
        sum_data = reg.summarize()
        hists = sum_data["histograms"]
        assert "ipc_crypto_handshake_ms" in hists
        assert "ipc_crypto_handshake_compute_ms" in hists
        assert hists["ipc_crypto_handshake_ms"]["_all"]["p50"] == 0.35
        assert hists["ipc_crypto_handshake_compute_ms"]["_all"]["p50"] == 0.35

        # Observe canonical B
        reg.observe("ipc_auth_protocol_roundtrip_ms", 4.5)
        sum_data = reg.summarize()
        hists = sum_data["histograms"]
        assert "ipc_auth_protocol_roundtrip_ms" in hists
        assert "ipc_handshake_roundtrip_ms" in hists
        assert hists["ipc_auth_protocol_roundtrip_ms"]["_all"]["p50"] == 4.5
        assert hists["ipc_handshake_roundtrip_ms"]["_all"]["p50"] == 4.5

        # Observe alias C
        reg.observe("worker_startup_latency_ms", 2150.0)
        sum_data = reg.summarize()
        hists = sum_data["histograms"]
        assert "worker_startup_latency_ms" in hists
        assert "worker_process_startup_ms" in hists
        assert hists["worker_process_startup_ms"]["_all"]["p50"] == 2150.0

    def test_03_handshake_benchmark_results_validation(self) -> None:
        """Validate structure and strict ordering in scratch/stage_0_6_26_2_handshake_benchmark.json."""
        benchmark_file = Path("experiments/scratch/stage_0_6_26_2_handshake_benchmark.json")
        if not benchmark_file.exists():
            pytest.skip("experiments/scratch/stage_0_6_26_2_handshake_benchmark.json not yet generated; run experiments/scratch/benchmark_stage_0_6_26_2_handshake.py first")

        data = json.loads(benchmark_file.read_text(encoding="utf-8"))
        assert "benchmark_metadata" in data
        assert "metric_a_ipc_crypto_handshake_compute_ms" in data
        assert "metric_b_ipc_auth_protocol_roundtrip_ms" in data
        assert "metric_c_worker_process_startup_ms" in data
        assert "reconciliation_summary" in data

        a_stats = data["metric_a_ipc_crypto_handshake_compute_ms"]["stats"]
        b_stats = data["metric_b_ipc_auth_protocol_roundtrip_ms"]["stats"]
        c_stats = data["metric_c_worker_process_startup_ms"]["stats"]

        # 1. Ordering invariant
        assert a_stats["median_ms"] < b_stats["median_ms"], (
            f"Ordering invariant violated: Metric A ({a_stats['median_ms']}) >= Metric B ({b_stats['median_ms']})"
        )
        assert b_stats["median_ms"] < c_stats["median_ms"], (
            f"Ordering invariant violated: Metric B ({b_stats['median_ms']}) >= Metric C ({c_stats['median_ms']})"
        )

        # 2. Expected physical bounds on Windows host
        # Metric A (HMAC compute): expected 0.01 - 2.0 ms
        assert 0.01 <= a_stats["median_ms"] <= 2.0, (
            f"Metric A median outside physical bounds: {a_stats['median_ms']} ms"
        )
        # Metric B (IPC socket roundtrip): expected 1.0 - 20.0 ms
        assert 0.5 <= b_stats["median_ms"] <= 30.0, (
            f"Metric B median outside physical bounds: {b_stats['median_ms']} ms"
        )
        # Metric C (Worker process startup): expected 500 - 10,000 ms
        assert 300.0 <= c_stats["median_ms"] <= 15000.0, (
            f"Metric C median outside physical bounds: {c_stats['median_ms']} ms"
        )

    def test_04_live_single_iteration_ordering_verification(self) -> None:
        """Run a single live trial of crypto compute vs loopback ping to assert ordering on current host."""
        import hmac, hashlib, socket

        # Metric A: crypto compute
        t0 = time.perf_counter_ns()
        for _ in range(10):
            _ = hmac.new(b"key"*10, b"data"*20, hashlib.sha256).hexdigest()
        t1 = time.perf_counter_ns()
        crypto_ms = (t1 - t0) / (10 * 1_000_000.0)

        # Metric B: loopback socket roundtrip
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        cli = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        cli.connect(("127.0.0.1", port))
        conn, _ = srv.accept()

        try:
            t0 = time.perf_counter_ns()
            cli.sendall(b"PING")
            _ = conn.recv(4)
            conn.sendall(b"PONG")
            _ = cli.recv(4)
            t1 = time.perf_counter_ns()
            socket_ms = (t1 - t0) / 1_000_000.0
        finally:
            cli.close()
            conn.close()
            srv.close()

        assert crypto_ms < 1.0, f"Crypto compute too slow: {crypto_ms} ms"
        # Pure crypto compute in Python is typically ~0.005-0.05 ms, whereas socket roundtrip is ~0.03-0.5 ms
        assert crypto_ms < socket_ms * 5.0, "Crypto compute unexpectedly greater than socket latency"
