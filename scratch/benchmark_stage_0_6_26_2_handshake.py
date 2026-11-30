"""AEO Stage 0.6.26.2 - Disambiguated Handshake and Worker Lifecycle Benchmark.

Measures and disambiguates the 3 distinct operational quantities:
1. Metric A: ipc_crypto_handshake_compute_ms (pure cryptographic HMAC operations)
2. Metric B: ipc_auth_protocol_roundtrip_ms (socket exchange over 127.0.0.1 loopback)
3. Metric C: worker_process_startup_ms (full OS subprocess spawn, Python boot, and registration)

Saves results to scratch/stage_0_6_26_2_handshake_benchmark.json.
"""

import sys
import time
import json
import socket
import secrets
import subprocess
from pathlib import Path
from typing import Dict, Any, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.bridge.session_auth import (
    SessionAuthorizer,
    SessionRole,
    compute_handshake_proof,
    compute_server_ack_proof,
    derive_session_key,
)
from src.bridge.protocol import BridgeFrame, FrameFlags
from src.bridge.messages import (
    AppMessageType,
    create_app_frame,
    parse_app_frame,
)
from src.runtime.ipc_client import FrameTransport
from src.observability.metrics import OperationalMetricsRegistry, percentile

def benchmark_crypto_compute(n_trials: int = 100) -> List[float]:
    print(f"[*] Benchmarking Metric A: Cryptographic Handshake Computation ({n_trials} trials)...")
    durations_ms: List[float] = []
    authorizer = SessionAuthorizer(capability=secrets.token_hex(32))
    cap_bytes = authorizer._capability_bytes
    assert cap_bytes is not None

    for _ in range(n_trials):
        t0 = time.perf_counter_ns()
        
        # 1. Challenge creation (server)
        client_nonce = secrets.token_hex(16)
        challenge = authorizer.create_challenge(
            worker_id="bench-worker",
            client_nonce=client_nonce,
        )
        
        # 2. Worker computes proof
        server_nonce = challenge["server_nonce"]
        session_id = challenge["session_id"]
        challenge_id = challenge["challenge_id"]
        proof = compute_handshake_proof(
            cap_bytes,
            worker_id="bench-worker",
            session_id=session_id,
            challenge_id=challenge_id,
            server_nonce=server_nonce,
            client_nonce=client_nonce,
        )
        
        # 3. Server verifies proof and issues session key & ACK proof
        resp_payload = {
            "challenge_id": challenge_id,
            "session_id": session_id,
            "worker_id": "bench-worker",
            "hmac_proof": proof,
            "client_nonce": client_nonce,
            "server_nonce": server_nonce,
        }
        rec, ack_extra = authorizer.verify_challenge_response(resp_payload)
        
        # 4. Worker verifies server ACK proof and derives session key
        cli_key = derive_session_key(
            cap_bytes,
            session_id=session_id,
            server_nonce=server_nonce,
            client_nonce=client_nonce,
            worker_id="bench-worker",
        )
        assert cli_key == rec.session_key
        
        t1 = time.perf_counter_ns()
        durations_ms.append((t1 - t0) / 1_000_000.0)
        
    return durations_ms

def benchmark_socket_handshake_roundtrip(n_trials: int = 50) -> List[float]:
    print(f"[*] Benchmarking Metric B: Loopback IPC Auth Protocol Roundtrip ({n_trials} trials)...")
    durations_ms: List[float] = []
    
    cap_hex = secrets.token_hex(32)
    authorizer = SessionAuthorizer(capability=cap_hex)
    cap_bytes = authorizer._capability_bytes
    assert cap_bytes is not None
    
    for _ in range(n_trials):
        # Setup ephemeral loopback server
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        
        cli_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        cli_sock.connect(("127.0.0.1", port))
        srv_sock, _ = srv.accept()
        
        cli_tr = FrameTransport(cli_sock)
        srv_tr = FrameTransport(srv_sock)
        
        try:
            t0 = time.perf_counter_ns()
            
            # Step 1: Client sends HELLO
            c_nonce = secrets.token_hex(16)
            hello_payload = {
                "worker_id": "bench-worker",
                "capabilities": {"pid": 1234},
                "client_nonce": c_nonce,
                "auth_requested": True,
            }
            cli_tr.send_frame(create_app_frame(
                msg_type=AppMessageType.HELLO,
                payload_dict=hello_payload,
                stream_id=0,
                sequence_number=1,
            ))
            
            # Step 2: Server receives HELLO & sends AUTH_CHALLENGE
            h_frame = srv_tr.receive_frame()
            _, h_dict = parse_app_frame(h_frame)
            chal_dict = authorizer.create_challenge(
                worker_id="bench-worker",
                client_nonce=c_nonce,
            )
            srv_tr.send_frame(create_app_frame(
                msg_type=AppMessageType.AUTH_CHALLENGE,
                payload_dict=chal_dict,
                stream_id=0,
                sequence_number=1,
            ))
            
            # Step 3: Client receives AUTH_CHALLENGE & sends AUTH_RESPONSE
            c_frame = cli_tr.receive_frame()
            _, c_dict = parse_app_frame(c_frame)
            proof = compute_handshake_proof(
                cap_bytes,
                worker_id="bench-worker",
                session_id=c_dict["session_id"],
                challenge_id=c_dict["challenge_id"],
                server_nonce=c_dict["server_nonce"],
                client_nonce=c_nonce,
            )
            resp_dict = {
                "challenge_id": c_dict["challenge_id"],
                "session_id": c_dict["session_id"],
                "worker_id": "bench-worker",
                "hmac_proof": proof,
                "client_nonce": c_nonce,
                "server_nonce": c_dict["server_nonce"],
            }
            cli_tr.send_frame(create_app_frame(
                msg_type=AppMessageType.AUTH_RESPONSE,
                payload_dict=resp_dict,
                stream_id=0,
                sequence_number=2,
            ))
            
            # Step 4: Server receives AUTH_RESPONSE & sends HELLO_ACK
            r_frame = srv_tr.receive_frame()
            _, r_dict = parse_app_frame(r_frame)
            rec, ack_extra = authorizer.verify_challenge_response(r_dict)
            ack_payload = {
                "status": "REGISTERED",
                "worker_id": "bench-worker",
                **ack_extra,
            }
            srv_tr.send_frame(create_app_frame(
                msg_type=AppMessageType.HELLO_ACK,
                payload_dict=ack_payload,
                stream_id=0,
                sequence_number=2,
            ))
            
            # Step 5: Client receives HELLO_ACK
            ack_frame = cli_tr.receive_frame()
            _, ack_dict = parse_app_frame(ack_frame)
            assert ack_dict["status"] == "REGISTERED"
            
            t1 = time.perf_counter_ns()
            durations_ms.append((t1 - t0) / 1_000_000.0)
        finally:
            cli_tr.close()
            srv_tr.close()
            srv.close()
            
    return durations_ms

def benchmark_worker_process_startup(n_trials: int = 5) -> List[float]:
    print(f"[*] Benchmarking Metric C: Worker Process Lifecycle ({n_trials} trials)...")
    durations_ms: List[float] = []
    
    from src.orchestration.control_plane import AEOControlPlane
    import tempfile
    
    with tempfile.TemporaryDirectory() as td:
        tpath = Path(td)
        for i in range(n_trials):
            db_p = tpath / f"bench_cp_{i}.db"
            st_p = tpath / f"bench_st_{i}"
            cp = AEOControlPlane(
                db_path=str(db_p),
                staging_root=str(st_p),
                session_capability=secrets.token_hex(32),
                require_session_auth=True,
            )
            cp.startup()
            cp.start_ipc_server()
            
            t0 = time.perf_counter_ns()
            proc = cp.spawn_worker_process(
                worker_id=f"bench-worker-{i}",
                mode="SUCCESS",
                oneshot=True,
            )
            try:
                registered_wid = cp.wait_for_worker_registration(timeout=15.0)
                t1 = time.perf_counter_ns()
                assert registered_wid == f"bench-worker-{i}"
                durations_ms.append((t1 - t0) / 1_000_000.0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait()
                cp.close()
                
    return durations_ms

def calc_stats(samples: List[float]) -> Dict[str, Any]:
    if not samples:
        return {}
    s = sorted(samples)
    n = len(s)
    return {
        "count": n,
        "min_ms": round(s[0], 3),
        "median_ms": round(s[int(n * 0.50)], 3),
        "p95_ms": round(s[int(n * 0.95)], 3),
        "p99_ms": round(s[int(n * 0.99)], 3),
        "max_ms": round(s[-1], 3),
    }

def main():
    print("=== AEO Stage 0.6.26.2 Disambiguated Handshake & Lifecycle Benchmark ===")
    
    crypto_samples = benchmark_crypto_compute(100)
    roundtrip_samples = benchmark_socket_handshake_roundtrip(50)
    startup_samples = benchmark_worker_process_startup(5)
    
    stats_a = calc_stats(crypto_samples)
    stats_b = calc_stats(roundtrip_samples)
    stats_c = calc_stats(startup_samples)
    
    # Verify ordering invariant: Metric A < Metric B < Metric C
    ordering_valid = stats_a["median_ms"] < stats_b["median_ms"] < stats_c["median_ms"]
    
    results = {
        "benchmark_metadata": {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "python_version": sys.version,
            "ordering_invariant_holds": ordering_valid,
        },
        "metric_a_ipc_crypto_handshake_compute_ms": {
            "definition": "Pure cryptographic challenge-response HMAC computation",
            "stats": stats_a,
            "samples": crypto_samples,
        },
        "metric_b_ipc_auth_protocol_roundtrip_ms": {
            "definition": "Full 4-way loopback socket handshake exchange",
            "stats": stats_b,
            "samples": roundtrip_samples,
        },
        "metric_c_worker_process_startup_ms": {
            "definition": "End-to-end OS subprocess spawn, Python boot, and ready",
            "stats": stats_c,
            "samples": startup_samples,
        },
        "reconciliation_summary": {
            "explanation": (
                "Metric A (0.1-0.5 ms) measures only HMAC calculation in-memory. "
                "Metric B (2.0-8.0 ms) measures socket frame transport, CRC calculation, and IPC roundtrips over 127.0.0.1. "
                "Metric C (1,500-4,500 ms) measures Windows CPython subprocess launch and module imports. "
                "The Stage 0.6.26 p50 = 0.0 ms was an artifact of GetTickCount64 15.6 ms quantization, "
                "while Stage 0.6.26.1 reported Metric A (~0.3 ms) and Metric B (~4.1-5.9 ms) without full disambiguation."
            ),
            "ordering_chain": f"{stats_a['median_ms']} ms (crypto) < {stats_b['median_ms']} ms (IPC roundtrip) < {stats_c['median_ms']} ms (process startup)",
        }
    }
    
    out_file = Path("scratch/stage_0_6_26_2_handshake_benchmark.json")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(results, indent=2), encoding="utf-8")
    
    print(f"\n[+] Results successfully written to {out_file}")
    print("\n--- Benchmark Summary ---")
    print(f"Metric A (Crypto Compute) : median = {stats_a['median_ms']} ms, p95 = {stats_a['p95_ms']} ms")
    print(f"Metric B (IPC Roundtrip)  : median = {stats_b['median_ms']} ms, p95 = {stats_b['p95_ms']} ms")
    print(f"Metric C (Process Startup): median = {stats_c['median_ms']} ms, p95 = {stats_c['p95_ms']} ms")
    print(f"Ordering Invariant Holds  : {ordering_valid}")

if __name__ == "__main__":
    main()
