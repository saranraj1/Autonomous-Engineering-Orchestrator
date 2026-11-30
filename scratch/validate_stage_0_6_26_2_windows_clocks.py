"""AEO Stage 0.6.26.2 - Windows Clock Accuracy and Quantization Investigation

This script empirically characterizes time.monotonic_ns() vs time.perf_counter_ns()
on the actual Windows 11 host (CPython 3.11.5).

Measures:
- Clock metadata (get_clock_info)
- >= 100,000 consecutive timestamp samples across 5 scenarios:
  1. Idle loop
  2. Moderate CPU load
  3. Active subprocess execution
  4. Repeated loopback IPC exchanges
  5. Short-duration function timing (HMAC computation)
- Computes min positive delta, median, p95, p99, max, zero-delta count, and distribution.
- Exports results to scratch/stage_0_6_26_2_clock_results.json.
"""

import sys
import platform
import time
import json
import os
import subprocess
import socket
import hmac
import hashlib
from typing import Dict, Any, List

def compute_percentiles(values: List[int]) -> Dict[str, Any]:
    if not values:
        return {
            "count": 0,
            "min_ns": None,
            "median_ns": None,
            "p95_ns": None,
            "p99_ns": None,
            "max_ns": None,
            "min_us": None,
            "median_us": None,
            "p95_us": None,
            "p99_us": None,
            "max_us": None,
            "min_ms": None,
            "median_ms": None,
            "p95_ms": None,
            "p99_ms": None,
            "max_ms": None,
        }
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    min_v = sorted_vals[0]
    max_v = sorted_vals[-1]
    med_v = sorted_vals[int(n * 0.50)]
    p95_v = sorted_vals[int(n * 0.95)]
    p99_v = sorted_vals[int(n * 0.99)]
    
    return {
        "count": n,
        "min_ns": min_v,
        "median_ns": med_v,
        "p95_ns": p95_v,
        "p99_ns": p99_v,
        "max_ns": max_v,
        "min_us": round(min_v / 1_000.0, 3),
        "median_us": round(med_v / 1_000.0, 3),
        "p95_us": round(p95_v / 1_000.0, 3),
        "p99_us": round(p99_v / 1_000.0, 3),
        "max_us": round(max_v / 1_000.0, 3),
        "min_ms": round(min_v / 1_000_000.0, 6),
        "median_ms": round(med_v / 1_000_000.0, 6),
        "p95_ms": round(p95_v / 1_000_000.0, 6),
        "p99_ms": round(p99_v / 1_000_000.0, 6),
        "max_ms": round(max_v / 1_000_000.0, 6),
    }

def analyze_clock_run(deltas: List[int]) -> Dict[str, Any]:
    zero_deltas = [d for d in deltas if d == 0]
    positive_deltas = [d for d in deltas if d > 0]
    total_samples = len(deltas)
    zero_count = len(zero_deltas)
    zero_ratio = zero_count / total_samples if total_samples > 0 else 0.0
    
    pos_stats = compute_percentiles(positive_deltas)
    all_stats = compute_percentiles(deltas)
    
    return {
        "total_samples": total_samples,
        "zero_delta_count": zero_count,
        "zero_delta_ratio": round(zero_ratio, 4),
        "positive_delta_count": len(positive_deltas),
        "positive_stats": pos_stats,
        "all_stats": all_stats,
    }

def run_idle_benchmark(n_samples: int = 100_000) -> Dict[str, Any]:
    print(f"[*] Running Idle Loop Benchmark ({n_samples} samples)...")
    
    # Monotonic
    mono_deltas = [0] * n_samples
    m_clk = time.monotonic_ns
    for i in range(n_samples):
        t0 = m_clk()
        t1 = m_clk()
        mono_deltas[i] = t1 - t0
        
    # Perf counter
    perf_deltas = [0] * n_samples
    p_clk = time.perf_counter_ns
    for i in range(n_samples):
        t0 = p_clk()
        t1 = p_clk()
        perf_deltas[i] = t1 - t0
        
    return {
        "monotonic": analyze_clock_run(mono_deltas),
        "perf_counter": analyze_clock_run(perf_deltas),
    }

def run_cpu_load_benchmark(n_samples: int = 100_000) -> Dict[str, Any]:
    print(f"[*] Running Moderate CPU Load Benchmark ({n_samples} samples)...")
    data = b"benchmark moderate workload salt"
    
    mono_deltas = [0] * n_samples
    m_clk = time.monotonic_ns
    for i in range(n_samples):
        t0 = m_clk()
        _ = hashlib.sha256(data).digest()
        t1 = m_clk()
        mono_deltas[i] = t1 - t0
        
    perf_deltas = [0] * n_samples
    p_clk = time.perf_counter_ns
    for i in range(n_samples):
        t0 = p_clk()
        _ = hashlib.sha256(data).digest()
        t1 = p_clk()
        perf_deltas[i] = t1 - t0
        
    return {
        "monotonic": analyze_clock_run(mono_deltas),
        "perf_counter": analyze_clock_run(perf_deltas),
    }

def run_subprocess_benchmark(n_samples: int = 100_000) -> Dict[str, Any]:
    print(f"[*] Running Concurrent Subprocess Benchmark ({n_samples} samples)...")
    # Launch a CPU busy subprocess in background
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time, hashlib; end=time.time()+5; [hashlib.sha256(b'x').digest() for _ in iter(lambda: time.time() > end, True)]"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )
    try:
        mono_deltas = [0] * n_samples
        m_clk = time.monotonic_ns
        for i in range(n_samples):
            t0 = m_clk()
            t1 = m_clk()
            mono_deltas[i] = t1 - t0
            
        perf_deltas = [0] * n_samples
        p_clk = time.perf_counter_ns
        for i in range(n_samples):
            t0 = p_clk()
            t1 = p_clk()
            perf_deltas[i] = t1 - t0
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        
    return {
        "monotonic": analyze_clock_run(mono_deltas),
        "perf_counter": analyze_clock_run(perf_deltas),
    }

def run_loopback_ipc_benchmark(n_samples: int = 20_000) -> Dict[str, Any]:
    print(f"[*] Running Loopback IPC Benchmark ({n_samples} exchanges)...")
    # Setup loopback server and client
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    
    cli = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    cli.connect(("127.0.0.1", port))
    conn, _ = srv.accept()
    
    payload = b"PING\n"
    ack = b"PONG\n"
    
    mono_deltas = [0] * n_samples
    perf_deltas = [0] * n_samples
    
    try:
        # Half with mono, half with perf
        half = n_samples // 2
        m_clk = time.monotonic_ns
        p_clk = time.perf_counter_ns
        
        for i in range(half):
            t0 = m_clk()
            cli.sendall(payload)
            req = conn.recv(5)
            conn.sendall(ack)
            resp = cli.recv(5)
            t1 = m_clk()
            mono_deltas[i] = t1 - t0
            
        for i in range(half):
            t0 = p_clk()
            cli.sendall(payload)
            req = conn.recv(5)
            conn.sendall(ack)
            resp = cli.recv(5)
            t1 = p_clk()
            perf_deltas[i] = t1 - t0
    finally:
        cli.close()
        conn.close()
        srv.close()
        
    return {
        "monotonic": analyze_clock_run(mono_deltas[:half]),
        "perf_counter": analyze_clock_run(perf_deltas[:half]),
    }

def run_short_function_benchmark(n_samples: int = 100_000) -> Dict[str, Any]:
    print(f"[*] Running Short-Duration Function (HMAC-SHA256) Benchmark ({n_samples} samples)...")
    key = b"secret-key-for-test"
    msg = b"session_1234:challenge_5678:timestamp_9999"
    
    def typical_crypto_function():
        h = hmac.new(key, msg, hashlib.sha256).digest()
        return hmac.compare_digest(h, h)

    mono_deltas = [0] * n_samples
    m_clk = time.monotonic_ns
    for i in range(n_samples):
        t0 = m_clk()
        typical_crypto_function()
        t1 = m_clk()
        mono_deltas[i] = t1 - t0
        
    perf_deltas = [0] * n_samples
    p_clk = time.perf_counter_ns
    for i in range(n_samples):
        t0 = p_clk()
        typical_crypto_function()
        t1 = p_clk()
        perf_deltas[i] = t1 - t0
        
    return {
        "monotonic": analyze_clock_run(mono_deltas),
        "perf_counter": analyze_clock_run(perf_deltas),
    }

def main():
    print("=== AEO Stage 0.6.26.2 Windows Clock Empirical Investigation ===")
    
    # 1. Metadata
    mono_info = time.get_clock_info("monotonic")
    perf_info = time.get_clock_info("perf_counter")
    
    metadata = {
        "python_version": sys.version,
        "platform": platform.platform(),
        "processor": platform.processor(),
        "machine": platform.machine(),
        "monotonic_info": {
            "implementation": mono_info.implementation,
            "resolution": mono_info.resolution,
            "monotonic": mono_info.monotonic,
            "adjustable": mono_info.adjustable,
        },
        "perf_counter_info": {
            "implementation": perf_info.implementation,
            "resolution": perf_info.resolution,
            "monotonic": perf_info.monotonic,
            "adjustable": perf_info.adjustable,
        },
    }
    
    print(f"Python: {metadata['python_version']}")
    print(f"Platform: {metadata['platform']}")
    print(f"monotonic info: {metadata['monotonic_info']}")
    print(f"perf_counter info: {metadata['perf_counter_info']}")
    
    # 2. Benchmarks
    results = {
        "metadata": metadata,
        "scenarios": {
            "idle_loop": run_idle_benchmark(100_000),
            "cpu_load": run_cpu_load_benchmark(100_000),
            "concurrent_subprocess": run_subprocess_benchmark(100_000),
            "loopback_ipc": run_loopback_ipc_benchmark(20_000),
            "short_crypto_function": run_short_function_benchmark(100_000),
        },
        "technical_explanation": {
            "stage_0_6_26_root_cause": (
                "In Stage 0.6.26, IPC roundtrip was measured using time.monotonic(). "
                "On Windows, time.monotonic() uses GetTickCount64, which updates at the OS timer interrupt "
                "frequency (typically 64 Hz / 15.625 ms, or ~1.0 ms when a high-resolution multimedia timer is active). "
                "Fast operations completing in < 1 ms have a high probability of executing entirely between timer ticks, "
                "yielding delta = 0.0 ms. Hence the p50 reported as 0.0 ms was an artifact of clock quantization, not 0 latency."
            ),
            "os_mechanism_difference": (
                "time.monotonic() maps to GetTickCount64() (coarse interrupt-based clock, ~1-15.6 ms resolution). "
                "time.perf_counter() maps to QueryPerformanceCounter() / QueryPerformanceFrequency() (hardware TSC or HPET, sub-microsecond resolution)."
            ),
            "usage_recommendation": (
                "time.perf_counter_ns() is required for micro-benchmarks, crypto timings, and sub-millisecond IPC metrics. "
                "time.monotonic() is suitable for coarse timeouts, heartbeats, and watchdog intervals (> 100 ms)."
            )
        }
    }
    
    out_path = "scratch/stage_0_6_26_2_clock_results.json"
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
        
    print(f"\n[+] Results successfully written to {out_path}")
    
    # Print brief summary table
    print("\n--- Summary: Positive Deltas & Zero Ratio ---")
    for name, scen in results["scenarios"].items():
        m_zero = scen["monotonic"]["zero_delta_ratio"]
        p_zero = scen["perf_counter"]["zero_delta_ratio"]
        m_med = scen["monotonic"]["positive_stats"]["median_us"]
        p_med = scen["perf_counter"]["positive_stats"]["median_us"]
        print(f"Scenario: {name}")
        print(f"  monotonic   : zero_ratio={m_zero*100:.1f}%, pos_median={m_med} µs")
        print(f"  perf_counter: zero_ratio={p_zero*100:.1f}%, pos_median={p_med} µs")

if __name__ == "__main__":
    main()
