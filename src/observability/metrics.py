"""Operational Metrics & Performance Telemetry (Stage 0.6.26 — Workstream D).

Enforces:
- Monotonic clocks (`time.monotonic` / `time.perf_counter`) for all elapsed durations and intervals.
- Strictly bounded label cardinality (no raw task_id, dispatch_id, attempt_id, or session_id labels).
- Windows process RSS / CPU measurement via Win32 ctypes (`PROCESS_MEMORY_COUNTERS` & `GetProcessTimes`),
  failing honestly to `None` / `[MISSING_DATA]` when unavailable rather than fabricating figures.
"""

from __future__ import annotations

import collections
import contextlib
import ctypes
from ctypes import wintypes
import dataclasses
import enum
import math
import os
import threading
import time
from typing import Any, Deque, Dict, Iterator, List, Optional, Tuple


MAX_OBSERVATIONS_PER_SERIES = 2000

FORBIDDEN_UNBOUNDED_LABELS = frozenset(
    {"task_id", "dispatch_id", "attempt_id", "session_id", "result_id", "artifact_id", "worker_id"}
)


class MetricKind(str, enum.Enum):
    COUNTER = "counter"
    GAUGE = "gauge"
    HISTOGRAM = "histogram"
    EVENT = "event"


@dataclasses.dataclass(frozen=True)
class MetricDefinition:
    name: str
    kind: MetricKind
    unit: str
    meaning: str
    collection_point: str
    allowed_labels: Tuple[str, ...]
    persistence_policy: str


METRIC_DEFINITIONS: Dict[str, MetricDefinition] = {
    # 1. Control Plane metrics
    "cp_startup_duration_ms": MetricDefinition(
        name="cp_startup_duration_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Control Plane startup() and recovery sweep wall-monotonic duration",
        collection_point="AEOControlPlane.startup",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "cp_task_creation_latency_ms": MetricDefinition(
        name="cp_task_creation_latency_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="SQLite objective & task creation transaction latency",
        collection_point="AEOControlPlane.submit_objective",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "cp_planning_latency_ms": MetricDefinition(
        name="cp_planning_latency_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Scope A dispatch planning and digest computation latency",
        collection_point="AEOControlPlane.dispatch_task_to_worker_process",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "cp_dispatch_latency_ms": MetricDefinition(
        name="cp_dispatch_latency_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Time from dispatch intent persistence through worker TASK_ACCEPTED acknowledgement",
        collection_point="AEOControlPlane.dispatch_task_to_worker_process",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "cp_recovery_duration_ms": MetricDefinition(
        name="cp_recovery_duration_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Control Plane recovery sweep & staging partial cleanup duration",
        collection_point="AEOControlPlane.startup / recover_and_cleanup_partial_transfers",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "cp_reconciliation_duration_ms": MetricDefinition(
        name="cp_reconciliation_duration_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="WORKER_STATE_QUERY roundtrip and reconciliation duration",
        collection_point="AEOControlPlane.reconcile_with_worker",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "cp_result_processing_latency_ms": MetricDefinition(
        name="cp_result_processing_latency_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Structured result validation, verification staging, and DB persistence duration",
        collection_point="AEOControlPlane.process_result_payload",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "cp_db_transaction_duration_ms": MetricDefinition(
        name="cp_db_transaction_duration_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="SQLite write transaction commit duration on Control Plane store",
        collection_point="TaskLifecycleStore write operations",
        allowed_labels=("operation",),
        persistence_policy="in-memory summary -> morning report",
    ),
    # 2. Worker metrics
    "worker_startup_latency_ms": MetricDefinition(
        name="worker_startup_latency_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Subprocess launch to worker handshake completion latency",
        collection_point="AEOControlPlane.spawn_worker_process / wait_for_worker_registration",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "worker_registration_latency_ms": MetricDefinition(
        name="worker_registration_latency_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="IPC accept + challenge-response handshake verification duration",
        collection_point="AEOControlPlane.wait_for_worker_registration",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "worker_dispatch_acceptance_latency_ms": MetricDefinition(
        name="worker_dispatch_acceptance_latency_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Socket send of TASK_SUBMIT until TASK_ACCEPTED receipt",
        collection_point="AEOControlPlane.dispatch_task_to_worker_process",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "worker_execution_duration_ms": MetricDefinition(
        name="worker_execution_duration_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Elapsed monotonic time from TASK_ACCEPTED through final TASK_RESULT or error",
        collection_point="AEOControlPlane.dispatch_task_to_worker_process",
        allowed_labels=("status",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "worker_heartbeat_interval_ms": MetricDefinition(
        name="worker_heartbeat_interval_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Observed monotonic interval between consecutive worker heartbeats",
        collection_point="AEOControlPlane._handle_incoming_heartbeat",
        allowed_labels=(),
        persistence_policy="in-memory summary -> morning report",
    ),
    "worker_cancellation_response_latency_ms": MetricDefinition(
        name="worker_cancellation_response_latency_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Elapsed time from TASK_CANCEL dispatch until confirmed cancellation/completion",
        collection_point="AEOControlPlane.cancel_task",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "worker_result_transmission_duration_ms": MetricDefinition(
        name="worker_result_transmission_duration_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Elapsed worker-to-CP artifact stream + TASK_RESULT receive duration",
        collection_point="AEOControlPlane.dispatch_task_to_worker_process",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    # 3. Artifact pipeline metrics
    "artifact_size_bytes": MetricDefinition(
        name="artifact_size_bytes",
        kind=MetricKind.HISTOGRAM,
        unit="bytes",
        meaning="Committed staged artifact byte sizes",
        collection_point="AEOControlPlane.dispatch_task_to_worker_process",
        allowed_labels=(),
        persistence_policy="in-memory summary -> morning report",
    ),
    "artifact_chunk_count": MetricDefinition(
        name="artifact_chunk_count",
        kind=MetricKind.HISTOGRAM,
        unit="chunks",
        meaning="Total chunks per transferred artifact",
        collection_point="AEOControlPlane.dispatch_task_to_worker_process",
        allowed_labels=(),
        persistence_policy="in-memory summary -> morning report",
    ),
    "artifact_transfer_duration_ms": MetricDefinition(
        name="artifact_transfer_duration_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="First chunk to final chunk arrival duration per artifact",
        collection_point="AEOControlPlane.dispatch_task_to_worker_process",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "artifact_hash_verification_duration_ms": MetricDefinition(
        name="artifact_hash_verification_duration_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="SHA-256 verification duration prior to staging commit",
        collection_point="SecureStagingManager.commit_artifact",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "artifact_staging_commit_duration_ms": MetricDefinition(
        name="artifact_staging_commit_duration_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Atomic rename + quota commit duration in staging manager",
        collection_point="SecureStagingManager.commit_artifact",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "artifact_quarantine_import_duration_ms": MetricDefinition(
        name="artifact_quarantine_import_duration_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Git object hash/mktree/commit-tree import duration in quarantine repo",
        collection_point="AEOControlPlane.prepare_git_quarantine",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "artifact_failed_transfers_total": MetricDefinition(
        name="artifact_failed_transfers_total",
        kind=MetricKind.COUNTER,
        unit="count",
        meaning="Count of failed, corrupted, or interrupted artifact transfers",
        collection_point="AEOControlPlane artifact ingest",
        allowed_labels=("reason",),
        persistence_policy="operational_events + counter",
    ),
    "artifact_quota_rejections_total": MetricDefinition(
        name="artifact_quota_rejections_total",
        kind=MetricKind.COUNTER,
        unit="count",
        meaning="Count of artifact transfer rejections due to byte/file/transfer quotas",
        collection_point="SecureStagingManager quota checks",
        allowed_labels=(),
        persistence_policy="operational_events + counter",
    ),
    # 4. Reliability & security counters
    "ipc_disconnects_total": MetricDefinition(
        name="ipc_disconnects_total",
        kind=MetricKind.COUNTER,
        unit="count",
        meaning="Observed IPC socket closures / disconnects",
        collection_point="AEOControlPlane transport handlers",
        allowed_labels=("phase",),
        persistence_policy="operational_events + counter",
    ),
    "heartbeat_timeouts_total": MetricDefinition(
        name="heartbeat_timeouts_total",
        kind=MetricKind.COUNTER,
        unit="count",
        meaning="Transitions of worker health to HEARTBEAT_STALE",
        collection_point="AEOControlPlane._on_worker_health_change",
        allowed_labels=(),
        persistence_policy="operational_events + counter",
    ),
    "reconnect_attempts_total": MetricDefinition(
        name="reconnect_attempts_total",
        kind=MetricKind.COUNTER,
        unit="count",
        meaning="Worker IPC reconnect handshakes processed by Control Plane",
        collection_point="AEOControlPlane.wait_for_worker_registration",
        allowed_labels=("outcome",),
        persistence_policy="operational_events + counter",
    ),
    "unknown_outcomes_total": MetricDefinition(
        name="unknown_outcomes_total",
        kind=MetricKind.COUNTER,
        unit="count",
        meaning="Transitions to OUTCOME_UNKNOWN or CANCEL_OUTCOME_UNKNOWN",
        collection_point="AEOControlPlane recovery/cancel/disconnect paths",
        allowed_labels=("kind",),
        persistence_policy="operational_events + counter",
    ),
    "recovery_attempts_total": MetricDefinition(
        name="recovery_attempts_total",
        kind=MetricKind.COUNTER,
        unit="count",
        meaning="Startup recovery sweeps executed",
        collection_point="AEOControlPlane.startup",
        allowed_labels=("outcome",),
        persistence_policy="operational_events + counter",
    ),
    "duplicate_results_total": MetricDefinition(
        name="duplicate_results_total",
        kind=MetricKind.COUNTER,
        unit="count",
        meaning="Idempotent duplicate result submissions suppressed cleanly",
        collection_point="AEOControlPlane.process_result_payload",
        allowed_labels=(),
        persistence_policy="operational_events + counter",
    ),
    "conflicting_results_total": MetricDefinition(
        name="conflicting_results_total",
        kind=MetricKind.COUNTER,
        unit="count",
        meaning="Conflicting/stale result submissions rejected cleanly",
        collection_point="AEOControlPlane.process_result_payload",
        allowed_labels=(),
        persistence_policy="operational_events + counter",
    ),
    "failed_auth_attempts_total": MetricDefinition(
        name="failed_auth_attempts_total",
        kind=MetricKind.COUNTER,
        unit="count",
        meaning="Failed IPC session authentication or authorization checks",
        collection_point="AEOControlPlane handshake & _receive_and_authorize_frame",
        allowed_labels=("error_code",),
        persistence_policy="operational_events + counter",
    ),
    "ledger_compaction_horizon_failures_total": MetricDefinition(
        name="ledger_compaction_horizon_failures_total",
        kind=MetricKind.COUNTER,
        unit="count",
        meaning="Reconciliations hitting worker retention horizon and failing closed",
        collection_point="AEOControlPlane.reconcile_with_worker",
        allowed_labels=(),
        persistence_policy="operational_events + counter",
    ),
    "provenance_events_recorded_total": MetricDefinition(
        name="provenance_events_recorded_total",
        kind=MetricKind.COUNTER,
        unit="count",
        meaning="Hash-linked provenance events appended to provenance_events",
        collection_point="ProvenanceChainStore.append_event",
        allowed_labels=("entity_type",),
        persistence_policy="provenance_events + counter",
    ),
    "ipc_crypto_handshake_compute_ms": MetricDefinition(
        name="ipc_crypto_handshake_compute_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Pure cryptographic challenge-response computation duration (HMAC generation/proof/verify)",
        collection_point="SessionAuthorizer / crypto handshake functions",
        allowed_labels=(),
        persistence_policy="in-memory summary -> morning report",
    ),
    "ipc_crypto_handshake_ms": MetricDefinition(
        name="ipc_crypto_handshake_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Backwards-compatible alias for ipc_crypto_handshake_compute_ms",
        collection_point="SessionAuthorizer / crypto handshake functions",
        allowed_labels=(),
        persistence_policy="in-memory summary -> morning report",
    ),
    "ipc_auth_protocol_roundtrip_ms": MetricDefinition(
        name="ipc_auth_protocol_roundtrip_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Full loopback authentication protocol exchange duration over socket (excluding process spawn)",
        collection_point="AEOControlPlane.wait_for_worker_registration / IPC auth exchange",
        allowed_labels=(),
        persistence_policy="in-memory summary -> morning report",
    ),
    "ipc_handshake_roundtrip_ms": MetricDefinition(
        name="ipc_handshake_roundtrip_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Backwards-compatible alias for ipc_auth_protocol_roundtrip_ms",
        collection_point="AEOControlPlane.wait_for_worker_registration / IPC auth exchange",
        allowed_labels=(),
        persistence_policy="in-memory summary -> morning report",
    ),
    "worker_process_startup_ms": MetricDefinition(
        name="worker_process_startup_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="End-to-end worker process launch from Popen through runtime boot and auth completion",
        collection_point="AEOControlPlane.spawn_worker_process / ready",
        allowed_labels=("outcome",),
        persistence_policy="in-memory summary -> morning report",
    ),
    "ipc_auth_handshake_latency_ms": MetricDefinition(
        name="ipc_auth_handshake_latency_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Cryptographic challenge-response handshake duration (QPC monotonic)",
        collection_point="AEOControlPlane.wait_for_worker_registration / auth handshake",
        allowed_labels=(),
        persistence_policy="in-memory summary -> morning report",
    ),
    "ipc_frame_roundtrip_latency_ms": MetricDefinition(
        name="ipc_frame_roundtrip_latency_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="IPC ping-pong or query frame roundtrip latency (QPC monotonic)",
        collection_point="AEOControlPlane IPC communication",
        allowed_labels=(),
        persistence_policy="in-memory summary -> morning report",
    ),
    "provenance_event_append_latency_ms": MetricDefinition(
        name="provenance_event_append_latency_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Hash-linked provenance event append duration (QPC monotonic)",
        collection_point="ProvenanceChainStore.append_event",
        allowed_labels=(),
        persistence_policy="in-memory summary -> morning report",
    ),
    "provenance_verify_chain_latency_ms": MetricDefinition(
        name="provenance_verify_chain_latency_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Full hash-linked chain verification duration (QPC monotonic)",
        collection_point="ProvenanceChainStore.verify_chain",
        allowed_labels=(),
        persistence_policy="in-memory summary -> morning report",
    ),
    "morning_report_generation_latency_ms": MetricDefinition(
        name="morning_report_generation_latency_ms",
        kind=MetricKind.HISTOGRAM,
        unit="ms",
        meaning="Morning report markdown generation duration (QPC monotonic)",
        collection_point="AEOControlPlane.generate_morning_report",
        allowed_labels=(),
        persistence_policy="in-memory summary -> morning report",
    ),
}


METRIC_ALIASES: Dict[str, str] = {
    "ipc_crypto_handshake_ms": "ipc_crypto_handshake_compute_ms",
    "ipc_crypto_handshake_compute_ms": "ipc_crypto_handshake_ms",
    "ipc_handshake_roundtrip_ms": "ipc_auth_protocol_roundtrip_ms",
    "ipc_auth_protocol_roundtrip_ms": "ipc_handshake_roundtrip_ms",
    "worker_startup_latency_ms": "worker_process_startup_ms",
    "worker_process_startup_ms": "worker_startup_latency_ms",
}


def percentile(samples: List[float], pct: float) -> Optional[float]:
    """Computes nearest-rank/linear percentile for monotonic latency samples."""
    if not samples:
        return None
    s = sorted(samples)
    if len(s) == 1:
        return float(s[0])
    k = (len(s) - 1) * (float(pct) / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return float(s[int(k)])
    return float(s[f] + (s[c] - s[f]) * (k - f))


class _PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


def get_process_resource_usage() -> Dict[str, Any]:
    """Measures current OS process RSS / peak RSS / CPU times on Windows (no estimation)."""
    if os.name != "nt":
        return {"supported": False, "rss_bytes": None, "peak_rss_bytes": None, "cpu_seconds": None}
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_PROCESS_MEMORY_COUNTERS_EX),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        kernel32.GetProcessTimes.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_FILETIME),
            ctypes.POINTER(_FILETIME),
            ctypes.POINTER(_FILETIME),
            ctypes.POINTER(_FILETIME),
        ]
        kernel32.GetProcessTimes.restype = wintypes.BOOL
        h_proc = kernel32.GetCurrentProcess()
        pmc = _PROCESS_MEMORY_COUNTERS_EX()
        pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS_EX)
        rss = None
        peak_rss = None
        if psapi.GetProcessMemoryInfo(h_proc, ctypes.byref(pmc), pmc.cb):
            rss = int(pmc.WorkingSetSize)
            peak_rss = int(pmc.PeakWorkingSetSize)

        ct, et, kt, ut = _FILETIME(), _FILETIME(), _FILETIME(), _FILETIME()
        cpu_s = None
        if kernel32.GetProcessTimes(h_proc, ctypes.byref(ct), ctypes.byref(et), ctypes.byref(kt), ctypes.byref(ut)):
            k100ns = (kt.dwHighDateTime << 32) | kt.dwLowDateTime
            u100ns = (ut.dwHighDateTime << 32) | ut.dwLowDateTime
            cpu_s = (k100ns + u100ns) / 10_000_000.0

        return {
            "supported": True,
            "pid": os.getpid(),
            "rss_bytes": rss,
            "peak_rss_bytes": peak_rss,
            "cpu_seconds": round(cpu_s, 6) if cpu_s is not None else None,
        }
    except Exception:
        return {"supported": False, "rss_bytes": None, "peak_rss_bytes": None, "cpu_seconds": None}


class OperationalMetricsRegistry:
    """Thread-safe bounded-cardinality telemetry collector using monotonic clocks."""

    def __init__(self, *, max_samples: int = MAX_OBSERVATIONS_PER_SERIES) -> None:
        self._lock = threading.RLock()
        self._max_samples = max(50, int(max_samples))
        self._counters: Dict[Tuple[str, Tuple[Tuple[str, str], ...]], int] = {}
        self._gauges: Dict[Tuple[str, Tuple[Tuple[str, str], ...]], float] = {}
        self._histograms: Dict[Tuple[str, Tuple[Tuple[str, str], ...]], Deque[float]] = {}
        self._total_hist_counts: Dict[Tuple[str, Tuple[Tuple[str, str], ...]], int] = {}
        self._last_heartbeat_mono_by_worker: Dict[str, float] = {}

    @staticmethod
    def _sanitize_labels(name: str, labels: Optional[Dict[str, Any]]) -> Tuple[Tuple[str, str], ...]:
        if not labels:
            return ()
        defn = METRIC_DEFINITIONS.get(name)
        allowed = set(defn.allowed_labels) if defn else None
        cleaned: list[Tuple[str, str]] = []
        for k in sorted(labels.keys()):
            sk = str(k)
            if sk in FORBIDDEN_UNBOUNDED_LABELS:
                raise ValueError(f"Forbidden high-cardinality label '{sk}' on metric '{name}'")
            if allowed is not None and sk not in allowed:
                raise ValueError(f"Undeclared label '{sk}' for metric '{name}' (allowed={sorted(allowed)})")
            cleaned.append((sk, str(labels[k])[:64]))
        return tuple(cleaned)

    def inc_counter(self, name: str, amount: int = 1, *, labels: Optional[Dict[str, Any]] = None) -> int:
        key = (name, self._sanitize_labels(name, labels))
        with self._lock:
            self._counters[key] = self._counters.get(key, 0) + int(amount)
            return self._counters[key]

    def set_gauge(self, name: str, value: float, *, labels: Optional[Dict[str, Any]] = None) -> None:
        key = (name, self._sanitize_labels(name, labels))
        with self._lock:
            self._gauges[key] = float(value)

    def observe(
        self,
        name: str,
        value: float,
        *,
        labels: Optional[Dict[str, Any]] = None,
        _propagate_alias: bool = True,
    ) -> None:
        key = (name, self._sanitize_labels(name, labels))
        with self._lock:
            dq = self._histograms.get(key)
            if dq is None:
                dq = collections.deque(maxlen=self._max_samples)
                self._histograms[key] = dq
            dq.append(float(value))
            self._total_hist_counts[key] = self._total_hist_counts.get(key, 0) + 1

        if _propagate_alias:
            alias = METRIC_ALIASES.get(name)
            if alias:
                self.observe(alias, value, labels=labels, _propagate_alias=False)

    def record_worker_heartbeat_tick(self, worker_id: str, now_mono: Optional[float] = None) -> Optional[float]:
        """Tracks monotonic interval between heartbeats without storing worker_id as metric label."""
        ts = time.monotonic() if now_mono is None else float(now_mono)
        with self._lock:
            prev = self._last_heartbeat_mono_by_worker.get(worker_id)
            self._last_heartbeat_mono_by_worker[worker_id] = ts
            if prev is not None:
                delta_ms = max(0.0, (ts - prev) * 1000.0)
                self.observe("worker_heartbeat_interval_ms", delta_ms)
                return delta_ms
        return None

    @contextlib.contextmanager
    def measure_ms(self, name: str, *, labels: Optional[Dict[str, Any]] = None) -> Iterator[None]:
        t0 = time.perf_counter_ns()
        try:
            yield
        finally:
            elapsed_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
            self.observe(name, elapsed_ms, labels=labels)

    def get_counter_total(self, name: str) -> int:
        with self._lock:
            return sum(v for (mname, _), v in self._counters.items() if mname == name)

    def summarize(self) -> Dict[str, Any]:
        """Returns aggregated counters, gauges, and histogram percentiles (bounded cardinality)."""
        with self._lock:
            counters_out: Dict[str, Dict[str, int]] = {}
            for (name, lbls), val in sorted(self._counters.items()):
                lkey = ",".join(f"{k}={v}" for k, v in lbls) or "_total"
                counters_out.setdefault(name, {})[lkey] = val

            gauges_out: Dict[str, Dict[str, float]] = {}
            for (name, lbls), val in sorted(self._gauges.items()):
                lkey = ",".join(f"{k}={v}" for k, v in lbls) or "_value"
                gauges_out.setdefault(name, {})[lkey] = val

            hist_out: Dict[str, Dict[str, Any]] = {}
            by_metric: Dict[str, List[float]] = {}
            for (name, lbls), dq in sorted(self._histograms.items()):
                samples = list(dq)
                by_metric.setdefault(name, []).extend(samples)
                lkey = ",".join(f"{k}={v}" for k, v in lbls) or "_all"
                hist_out.setdefault(name, {})[lkey] = {
                    "count": self._total_hist_counts.get((name, lbls), len(samples)),
                    "retained": len(samples),
                    "min": round(min(samples), 3) if samples else None,
                    "p50": round(percentile(samples, 50.0) or 0.0, 3) if samples else None,
                    "p95": round(percentile(samples, 95.0) or 0.0, 3) if samples else None,
                    "p99": round(percentile(samples, 99.0) or 0.0, 3) if samples else None,
                    "max": round(max(samples), 3) if samples else None,
                }

            return {
                "clock_source": "time.monotonic_ns",
                "counters": counters_out,
                "gauges": gauges_out,
                "histograms": hist_out,
                "process_resources": get_process_resource_usage(),
                "defined_metrics_count": len(METRIC_DEFINITIONS),
            }
