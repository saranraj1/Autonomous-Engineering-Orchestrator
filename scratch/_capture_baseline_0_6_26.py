import ctypes
import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.orchestration.secure_staging import SecureStagingManager
from src.runtime.worker_process import WorkerExecutionLedger
from src.tasks.lifecycle import TaskLifecycleStore


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def inspect_conn(conn: sqlite3.Connection) -> dict:
    pragmas = {
        k: conn.execute(f"PRAGMA {k}").fetchone()[0]
        for k in ("journal_mode", "synchronous", "busy_timeout", "foreign_keys", "user_version")
    }
    ddl = {
        name: sql
        for name, sql in conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall()
    }
    return {"pragmas": pragmas, "tables": list(ddl.keys()), "ddl": ddl}


def main() -> None:
    git_head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    porcelain = subprocess.check_output(["git", "status", "--porcelain"], text=True).splitlines()
    tracked_mods = {}
    untracked = []
    for line in porcelain:
        st, rel = line[:2], line[3:].strip().strip('"')
        p = Path(rel)
        if st.strip() == "M" and p.is_file():
            tracked_mods[rel] = sha256_file(p)
        elif st == "??":
            untracked.append(rel)

    src_hashes = {}
    for d in [
        "src/bridge",
        "src/runtime",
        "src/orchestration",
        "src/tasks",
        "src/verification",
        "src/reporting",
        "src/persistence",
        "src/worktree",
    ]:
        for p in sorted(Path(d).rglob("*.py")):
            if "__pycache__" not in p.parts:
                src_hashes[p.as_posix()] = sha256_file(p)
    for p in sorted(Path("tests").glob("test_stage0_6_*.py")):
        src_hashes[p.as_posix()] = sha256_file(p)

    with tempfile.TemporaryDirectory() as td:
        tp = Path(td)
        tl_conn = sqlite3.connect(str(tp / "cp.db"))
        tl = TaskLifecycleStore(tl_conn)
        cp_info = inspect_conn(tl_conn)
        tl_conn.close()

        wl = WorkerExecutionLedger(tp / "wl.db")
        wl_info = inspect_conn(wl._conn)
        wl.close()

        sm = SecureStagingManager(tp / "st")
        sm_conn = sqlite3.connect(str(tp / "st" / ".aeo_staging_quotas.db"))
        sm_info = inspect_conn(sm_conn)
        sm_conn.close()
        sm.close()

    net_res = subprocess.run(["net", "user", "aeo-worker"], capture_output=True, text=True)
    sc_res = subprocess.run(["sc.exe", "query", "seclogon"], capture_output=True, text=True)

    manifest = {
        "stage": "0.6.26-baseline",
        "git_head": git_head,
        "tracked_modifications_count": len(tracked_mods),
        "tracked_modifications_sha256": tracked_mods,
        "untracked_count": len(untracked),
        "untracked_files": untracked,
        "relevant_source_hashes": src_hashes,
        "databases": {
            "TaskLifecycleStore": cp_info,
            "WorkerExecutionLedger": wl_info,
            "SecureStagingManager": sm_info,
        },
        "host_invariants": {
            "is_admin": bool(ctypes.windll.shell32.IsUserAnAdmin()),
            "net_user_aeo_worker_rc": net_res.returncode,
            "seclogon_state": [
                l.strip() for l in sc_res.stdout.splitlines() if "STATE" in l or "START_TYPE" in l
            ],
        },
    }
    out = Path("scratch/stage_0_6_26_baseline_manifest.json")
    out.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"BASELINE_OK tracked={len(tracked_mods)} untracked={len(untracked)} src_hashes={len(src_hashes)}")
    print("CP_PRAGMAS:", cp_info["pragmas"], "tables:", cp_info["tables"])
    print("WL_PRAGMAS:", wl_info["pragmas"], "tables:", wl_info["tables"])
    print("SM_PRAGMAS:", sm_info["pragmas"], "tables:", sm_info["tables"])
    print("HOST:", json.dumps(manifest["host_invariants"]))


if __name__ == "__main__":
    main()
