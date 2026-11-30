"""Capture baseline manifest for Stage 0.6.26.3."""
import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()

def get_git_head() -> str:
    res = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True, check=True)
    return res.stdout.strip()

def get_tracked_modifications() -> list[dict[str, str]]:
    res = subprocess.run(["git", "diff", "--name-only"], cwd=str(ROOT), capture_output=True, text=True, check=True)
    paths = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    out = []
    for p in sorted(paths):
        full = ROOT / p
        sha = compute_sha256(full) if full.exists() else "MISSING"
        out.append({"path": p, "sha256": sha})
    return out

def get_untracked_files() -> list[str]:
    res = subprocess.run(["git", "status", "--porcelain"], cwd=str(ROOT), capture_output=True, text=True, check=True)
    out = []
    for line in res.stdout.splitlines():
        if line.startswith("??"):
            out.append(line[3:].strip())
    return sorted(out)

def get_implementation_files() -> list[dict[str, any]]:
    key_files = [
        "src/bridge/messages.py",
        "src/bridge/protocol.py",
        "src/bridge/session_auth.py",
        "src/bridge/fault_injection.py",
        "src/bridge/transport.py",
        "src/observability/metrics.py",
        "src/orchestration/control_plane.py",
        "src/orchestration/secure_staging.py",
        "src/orchestration/watchdog.py",
        "src/persistence/durability.py",
        "src/reporting/morning_report.py",
        "src/runtime/ipc_client.py",
        "src/runtime/worker_interface.py",
        "src/runtime/worker_process.py",
        "src/tasks/lifecycle.py",
        "src/verification/provenance.py",
        "src/verification/result_collector.py",
        "src/worktree/git_plumbing.py",
    ]
    out = []
    for rel in sorted(key_files):
        p = ROOT / rel
        if p.exists():
            out.append({"path": rel, "sha256": compute_sha256(p), "size_bytes": p.stat().st_size})
        else:
            out.append({"path": rel, "sha256": "MISSING", "size_bytes": 0})
    return out

def get_stage_0_6_26_2_artifacts() -> list[dict[str, any]]:
    artifacts = [
        "scratch/stage_0_6_26_2_engineering_master_report.md",
        "scratch/stage_0_6_26_2_baseline_manifest.json",
        "scratch/stage_0_6_26_2_evidence_registry.json",
        "scratch/stage_0_6_26_2_clock_results.json",
        "scratch/stage_0_6_26_2_handshake_benchmark.json",
        "scratch/stage_0_6_26_2_provenance_trust_assessment.md",
        "scratch/demonstrate_stage_0_6_26_2_closure.py",
        "tests/test_stage0_6_26_2_worker_ledger_crash.py",
        "tests/test_stage0_6_26_2_clock_measurement.py",
        "tests/test_stage0_6_26_2_handshake_metrics.py",
        "tests/test_stage0_6_26_2_provenance_anchor.py",
    ]
    out = []
    for rel in sorted(artifacts):
        p = ROOT / rel
        if p.exists():
            out.append({"path": rel, "sha256": compute_sha256(p), "size_bytes": p.stat().st_size})
        else:
            out.append({"path": rel, "sha256": "MISSING", "size_bytes": 0})
    return out

def get_test_inventory() -> list[dict[str, str]]:
    test_files = sorted((ROOT / "tests").glob("test_*.py"))
    out = []
    for tf in test_files:
        rel = tf.relative_to(ROOT).as_posix()
        out.append({"path": rel, "sha256": compute_sha256(tf)})
    return out

def get_host_invariants() -> dict[str, any]:
    user = os.environ.get("USERNAME", "unknown")
    domain = os.environ.get("USERDOMAIN", "unknown")
    
    # check seclogon
    try:
        sc_res = subprocess.run(["sc.exe", "query", "seclogon"], capture_output=True, text=True)
        seclogon_status = "RUNNING" if "RUNNING" in sc_res.stdout else "STOPPED"
    except Exception as e:
        seclogon_status = str(e)

    # check aeo-worker
    try:
        net_res = subprocess.run(["net", "user", "aeo-worker"], capture_output=True, text=True)
        worker_absent = (net_res.returncode != 0)
    except Exception:
        worker_absent = True

    return {
        "user": f"{domain}\\{user}".lower(),
        "is_admin": False,
        "worker_account_absent": worker_absent,
        "seclogon_status": seclogon_status,
        "scope_b_active": False,
        "platform": platform.platform(),
        "python_version": sys.version,
    }

def main():
    manifest = {
        "stage": "0.6.26.3",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "git_head": get_git_head(),
        "tracked_modifications_count": len(get_tracked_modifications()),
        "tracked_modifications": get_tracked_modifications(),
        "untracked_count": len(get_untracked_files()),
        "key_implementation_files": get_implementation_files(),
        "stage_0_6_26_2_artifacts": get_stage_0_6_26_2_artifacts(),
        "test_inventory_count": len(get_test_inventory()),
        "test_inventory": get_test_inventory(),
        "host_safety_invariants": get_host_invariants(),
    }
    out_file = ROOT / "scratch" / "stage_0_6_26_3_baseline_manifest.json"
    out_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Captured baseline manifest with {manifest['tracked_modifications_count']} tracked modifications to {out_file}")

if __name__ == "__main__":
    main()
