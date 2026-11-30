"""Standalone Multi-Process Demonstration Script for Stage 0.6.23 Operational Worker Bridge.

Demonstrates:
  1. Starting AEO Control Plane on local loopback IPC (127.0.0.1).
  2. Spawning an independent Worker OS process via subprocess.
  3. Verifying distinct Process IDs (PID_ControlPlane != PID_Worker).
  4. Performing HELLO / HELLO_ACK handshake across 24-byte binary wire frames.
  5. Submitting an engineering objective and creating persistent task in SQLite.
  6. Dispatching task with durable attempt ID and dispatch ID.
  7. Transmitting TASK_SUBMIT frame over IPC.
  8. Worker acknowledging task (TASK_ACCEPTED) and streaming progress events.
  9. Worker chunking and transmitting synthetic binary artifacts over IPC.
  10. Control plane reassembling chunks in staging location and verifying SHA-256 digests.
  11. Control plane validating task binding and schema using ResultCollector.
  12. Persisting completion state and durable attempt outcome in SQLite.
  13. Generating operator-facing morning engineering status report.
  14. Restarting control plane to demonstrate crash recovery and persistence.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.orchestration.control_plane import AEOControlPlane
from src.tasks.lifecycle import ControlPlaneTaskStatus


def print_banner(text: str) -> None:
    print("\n" + "=" * 80)
    print(f"  {text}")
    print("=" * 80)


def run_multi_process_demonstration():
    print_banner("AEO STAGE 0.6.23: MULTI-PROCESS OPERATIONAL WORKER BRIDGE DEMO")

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
        db_path = tf.name

    staging_dir = Path("scratch/staging/demo_0_6_23")
    staging_dir.mkdir(parents=True, exist_ok=True)

    control_plane_pid = os.getpid()
    print(f"\n[Environment Identification]")
    print(f"   -> Control Plane Process ID: {control_plane_pid}")
    print(f"   -> Operating System: Windows 11 Home (AMD64)")
    print(f"   -> Python Runtime: {sys.version.split()[0]}")

    cp = AEOControlPlane(db_path=db_path, staging_root=str(staging_dir))

    try:
        # Step 1: Start local loopback IPC server
        print(f"\n1. Starting Loopback IPC Server (127.0.0.1)...")
        ipc_port = cp.start_ipc_server(port=0)
        print(f"   -> Transport Endpoint: 127.0.0.1:{ipc_port} (TCP Loopback)")

        # Step 2: Spawn independent worker OS process
        print(f"\n2. Spawning Independent Worker OS Process...")
        worker_proc = cp.spawn_worker_process(
            worker_id="worker-proc-alpha",
            mode="SUCCESS",
            oneshot=True,
        )
        worker_pid = worker_proc.pid
        print(f"   -> Worker Process Spawned. PID: {worker_pid}")
        assert worker_pid != control_plane_pid, "Control plane and worker must have different PIDs!"
        print(f"   -> Process Separation Confirmed: CP PID ({control_plane_pid}) != Worker PID ({worker_pid})")

        # Step 3: Worker Handshake over IPC
        print(f"\n3. Performing Handshake over 24-byte Bridge Frames...")
        worker_id = cp.wait_for_worker_registration(timeout=10.0)
        print(f"   -> Handshake Complete. Registered Worker ID: '{worker_id}' (Reported PID: {cp.active_worker_pid})")

        # Step 4: Submit Engineering Objective
        obj = "Implement multi-process tensor contraction with strict bounds"
        print(f"\n4. Submitting Engineering Objective:\n   Objective: '{obj}'")
        task = cp.submit_objective(obj, metadata={"domain": "math", "tier": "integration"})
        print(f"   -> Registered Task ID: {task.task_id} (Status: {task.status.value})")

        # Step 5: Dispatch Task to Worker Process over IPC
        print(f"\n5. Dispatching Task over IPC to Worker Process (PID {worker_pid})...")
        print("   -> Transmitting TASK_SUBMIT frame...")
        res = cp.dispatch_task_to_worker_process(task.task_id, timeout_seconds=20.0)

        # Step 6: Verify Receipt & Chunk Reassembly
        print(f"\n6. Reconstructing Artifact Chunks & Validating Digests...")
        print(f"   -> Result Validation Status: {res.validation_status.value}")
        print(f"   -> Assigned Evidence Level: {res.evidence_level.value}")
        print(f"   -> Staged Artifacts Manifest:")
        for path, sha in res.artifact_manifest.items():
            print(f"      * {path} -> SHA-256: {sha[:20]}...")

        staged_file = staging_dir / task.task_id / "1" / "src" / "patch.py"
        assert staged_file.exists(), f"Staged artifact file not found at {staged_file}"
        print(f"   -> Reconstructed File on Disk: {staged_file} ({staged_file.stat().st_size} bytes)")

        # Step 7: Verify Durable SQLite Task & Attempt Records
        print(f"\n7. Verifying Durable Persistence in Control Plane SQLite...")
        persisted_task = cp.store.get_task(task.task_id)
        assert persisted_task is not None
        assert persisted_task.status == ControlPlaneTaskStatus.COMPLETED
        print(f"   -> Task Status in DB: {persisted_task.status.value}")
        print(f"   -> Result Reference: {persisted_task.result_reference}")

        attempts = cp.store.get_attempts_for_task(task.task_id)
        assert len(attempts) == 1
        att = attempts[0]
        print(f"   -> Durable Attempt Record: ID={att.attempt_id}, Number={att.attempt_number}")
        print(f"   -> Bound Dispatch ID: {att.dispatch_id}")
        print(f"   -> Bound Worker ID: {att.worker_id}")
        print(f"   -> Attempt Status: {att.status.value}")
        print(f"   -> Acknowledged At: {att.acknowledged_at}")
        print(f"   -> Completed At: {att.completed_at}")

        # Step 8: Generate Morning Status Report
        print(f"\n8. Generating Operator Morning Status Report...")
        morning_report = cp.generate_morning_report()
        report_preview = "\n".join(morning_report.splitlines()[:25])
        print("   " + "\n   ".join(report_preview.splitlines()))
        print("   ... [truncated for display]")

        # Step 9: Worker Process Termination
        print(f"\n9. Monitoring Worker Process Exit...")
        worker_proc.wait(timeout=5.0)
        print(f"   -> Worker Process (PID {worker_pid}) exited cleanly with returncode: {worker_proc.returncode}")

        # Step 10: Control Plane Restart Simulation
        print(f"\n10. Simulating Control Plane Restart...")
        cp.close_ipc()
        del cp

        cp_restarted = AEOControlPlane(db_path=db_path, staging_root=str(staging_dir))
        recovered_records = cp_restarted.startup()
        print(f"   -> Control Plane restarted on DB. Recovered in-flight tasks: {len(recovered_records)}")
        restored = cp_restarted.store.get_task(task.task_id)
        assert restored is not None
        assert restored.status == ControlPlaneTaskStatus.COMPLETED
        print(f"   -> Restored Task Status: {restored.status.value}")

        print_banner("STAGE 0.6.23 MULTI-PROCESS DEMONSTRATION SUCCEEDED WITH 100% PASS")

    finally:
        if os.path.exists(db_path):
            try:
                os.remove(db_path)
            except OSError:
                pass


if __name__ == "__main__":
    run_multi_process_demonstration()
