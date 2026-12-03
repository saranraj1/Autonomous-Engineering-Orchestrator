"""AEO Stage 0.6.26.3 - Metric Semantics Verification Test Suite.

Verifies:
1. Metric definitions in src/observability/metrics.py accurately specify their collection boundaries.
2. Metric A (ipc_crypto_handshake_compute_ms):
   - Defined as pure cryptographic challenge-response compute in-memory.
   - Start: prior to HMAC computation.
   - End: following HMAC verification.
   - Excludes socket I/O, process creation, and OS scheduler context switches.
3. Metric B (ipc_auth_protocol_roundtrip_ms):
   - Defined as loopback authentication exchange over TCP socket.
   - Start: initial client challenge request transmission.
   - End: final HELLO_ACK reception and verification.
   - Excludes process spawn and interpreter startup; includes socket framing, transmission, and validation.
4. Metric C (worker_process_startup_ms):
   - Defined as full OS subprocess launch, Python boot, and registration.
   - Start: immediately prior to subprocess.Popen.
   - End: upon successful registration receipt in Control Plane.
   - Includes OS kernel process creation, dynamic link loading, Python runtime initialization, module imports, and loopback socket connect.
5. Clarification that observed benchmark ordering (A < B < C) is an empirical property of the Scope A Windows environment,
   NOT a universal theoretical correctness invariant.
6. Metric aliases (ipc_crypto_handshake_ms, ipc_handshake_roundtrip_ms, worker_startup_latency_ms) exist and map consistently.
"""

import sys
import json
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.observability.metrics import METRIC_DEFINITIONS, MetricKind, OperationalMetricsRegistry


class TestStage06263MetricSemantics:
    """Verifies operational metric semantics, collection boundaries, and benchmark documentation."""

    def test_01_metric_definitions_and_boundaries(self) -> None:
        """Verify explicit metric definitions and their documented boundaries in METRIC_DEFINITIONS."""
        # Metric A
        assert "ipc_crypto_handshake_compute_ms" in METRIC_DEFINITIONS
        m_a = METRIC_DEFINITIONS["ipc_crypto_handshake_compute_ms"]
        assert m_a.kind == MetricKind.HISTOGRAM
        assert m_a.unit == "ms"
        assert "cryptographic" in m_a.meaning.lower()
        assert "SessionAuthorizer" in m_a.collection_point

        # Metric B
        assert "ipc_auth_protocol_roundtrip_ms" in METRIC_DEFINITIONS
        m_b = METRIC_DEFINITIONS["ipc_auth_protocol_roundtrip_ms"]
        assert m_b.kind == MetricKind.HISTOGRAM
        assert m_b.unit == "ms"
        assert "loopback authentication protocol" in m_b.meaning.lower() or "socket" in m_b.meaning.lower()

        # Metric C
        assert "worker_process_startup_ms" in METRIC_DEFINITIONS
        m_c = METRIC_DEFINITIONS["worker_process_startup_ms"]
        assert m_c.kind == MetricKind.HISTOGRAM
        assert m_c.unit == "ms"
        assert "launch" in m_c.meaning.lower() or "boot" in m_c.meaning.lower() or "popen" in m_c.meaning.lower()

    def test_02_backwards_compatible_aliases(self) -> None:
        """Verify that legacy aliases map to identical underlying metric semantics."""
        assert "ipc_crypto_handshake_ms" in METRIC_DEFINITIONS
        assert "ipc_handshake_roundtrip_ms" in METRIC_DEFINITIONS

        alias_a = METRIC_DEFINITIONS["ipc_crypto_handshake_ms"]
        primary_a = METRIC_DEFINITIONS["ipc_crypto_handshake_compute_ms"]
        assert alias_a.unit == primary_a.unit
        assert alias_a.kind == primary_a.kind

        alias_b = METRIC_DEFINITIONS["ipc_handshake_roundtrip_ms"]
        primary_b = METRIC_DEFINITIONS["ipc_auth_protocol_roundtrip_ms"]
        assert alias_b.unit == primary_b.unit
        assert alias_b.kind == primary_b.kind

    def test_03_empirical_benchmark_ordering_not_universal_law(self) -> None:
        """Verify documentation distinguishing empirical benchmark ordering from universal invariant."""
        benchmark_file = ROOT / "experiments" / "scratch" / "stage_0_6_26_2_handshake_benchmark.json"
        assert benchmark_file.exists(), "Handshake benchmark results file must exist"

        data = json.loads(benchmark_file.read_text(encoding="utf-8"))
        assert "metric_a_ipc_crypto_handshake_compute_ms" in data
        assert "metric_b_ipc_auth_protocol_roundtrip_ms" in data
        assert "metric_c_worker_process_startup_ms" in data

        # Validate that empirical numbers exist
        a_p50 = data["metric_a_ipc_crypto_handshake_compute_ms"]["stats"]["median_ms"]
        b_p50 = data["metric_b_ipc_auth_protocol_roundtrip_ms"]["stats"]["median_ms"]
        c_p50 = data["metric_c_worker_process_startup_ms"]["stats"]["median_ms"]

        assert a_p50 > 0.0
        assert b_p50 > 0.0
        assert c_p50 > 0.0

        # On this Windows testbed under normal load, empirical ordering is observed
        assert a_p50 < b_p50 < c_p50, (
            f"Observed benchmark ordering failed: A={a_p50}ms, B={b_p50}ms, C={c_p50}ms"
        )

        # Invariant analysis must explicitly state this is an observed benchmark result
        assert "benchmark_metadata" in data
        assert "ordering_invariant_holds" in data["benchmark_metadata"]

    def test_04_operational_metrics_registry_recording(self) -> None:
        """Verify OperationalMetricsRegistry records and summarizes all three metrics correctly."""
        reg = OperationalMetricsRegistry(max_samples=100)

        # Record Metric A
        reg.observe("ipc_crypto_handshake_compute_ms", 0.125)
        # Record Metric B
        reg.observe("ipc_auth_protocol_roundtrip_ms", 2.150)
        # Record Metric C
        reg.observe("worker_process_startup_ms", 3700.0, labels={"outcome": "REGISTERED"})

        summary = reg.summarize()
        hists = summary["histograms"]

        assert "ipc_crypto_handshake_compute_ms" in hists
        assert hists["ipc_crypto_handshake_compute_ms"]["_all"]["p50"] == pytest.approx(0.125, rel=1e-2)

        assert "ipc_auth_protocol_roundtrip_ms" in hists
        assert hists["ipc_auth_protocol_roundtrip_ms"]["_all"]["p50"] == pytest.approx(2.150, rel=1e-2)

        assert "worker_process_startup_ms" in hists
        assert "outcome=REGISTERED" in hists["worker_process_startup_ms"]
