"""
Prototype for isolated Git import quarantine.
Verifies that rejected submissions write ZERO objects to canonical storage.
"""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

def run_git(cmd: list[str], cwd: Path) -> tuple[str, str, int]:
    res = subprocess.run(["git"] + cmd, cwd=str(cwd), capture_output=True, text=True)
    return res.stdout.strip(), res.stderr.strip(), res.returncode

def get_canonical_object_count(canonical: Path) -> int:
    # Count loose objects and packed objects
    out, _, _ = run_git(["count-objects", "-v"], canonical)
    # count: X, size: Y, in-pack: Z
    counts = {}
    for line in out.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            counts[k.strip()] = int(v.strip())
    return counts.get("count", 0) + counts.get("in-pack", 0)

def safe_rmtree(target_path: Path | str):
    import stat
    def _handle_remove_readonly(func, path, exc_info):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except Exception:
            pass
    if os.path.exists(target_path):
        shutil.rmtree(target_path, onerror=_handle_remove_readonly)

def test_quarantine_rejection_zero_canonical_write():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        canonical = base / "canonical"
        canonical.mkdir()
        run_git(["init", "-b", "master"], canonical)
        run_git(["config", "user.name", "Orchestrator"], canonical)
        run_git(["config", "user.email", "orch@aeo.local"], canonical)
        (canonical / "main.py").write_text("print('hello')\n")
        run_git(["add", "."], canonical)
        run_git(["commit", "-m", "Base commit"], canonical)
        base_sha, _, _ = run_git(["rev-parse", "HEAD"], canonical)

        # Record initial canonical objects and refs
        init_obj_count = get_canonical_object_count(canonical)
        init_refs, _, _ = run_git(["show-ref"], canonical)

        # Create worker task clone (shared dissociate)
        worker_clone = base / "worker_clone"
        run_git(["clone", "--shared", "--dissociate", str(canonical), str(worker_clone)], base)
        run_git(["config", "user.name", "Worker"], worker_clone)
        run_git(["config", "user.email", "worker@aeo.local"], worker_clone)

        # Worker creates a malicious / oversized commit
        (worker_clone / "exploit.txt").write_text("evil payload\n")
        # Add 100 loose files to simulate object flooding
        for i in range(50):
            (worker_clone / f"flood_{i}.dat").write_text(f"spam {i}\n" * 100)
        run_git(["add", "."], worker_clone)
        run_git(["commit", "-m", "Malicious flood commit"], worker_clone)
        malicious_sha, _, _ = run_git(["rev-parse", "HEAD"], worker_clone)

        # --- QUARANTINE IMPORT WORKFLOW ---
        quarantine_dir = base / "quarantine_repo"
        quarantine_dir.mkdir()
        run_git(["init", "--bare"], quarantine_dir)

        # Set read-only alternate to canonical so quarantine has access to base objects
        alts_file = quarantine_dir / "objects" / "info" / "alternates"
        alts_file.parent.mkdir(parents=True, exist_ok=True)
        alts_file.write_text(str(canonical / ".git" / "objects").replace("\\", "/") + "\n")

        # Fetch worker commit INTO quarantine (NOT canonical)
        out, err, code = run_git(["fetch", str(worker_clone), malicious_sha], quarantine_dir)
        assert code == 0, f"Quarantine fetch failed: {err}"

        # Verify quarantine received the objects
        q_count = get_canonical_object_count(quarantine_dir)
        print(f"Quarantine objects count: {q_count}")
        assert q_count > 0, "Quarantine must have received worker objects"

        # CANONICAL MUST BE UNCHANGED
        post_fetch_canonical_count = get_canonical_object_count(canonical)
        post_fetch_canonical_refs, _, _ = run_git(["show-ref"], canonical)

        print(f"Canonical initial objects: {init_obj_count}, post-quarantine-fetch: {post_fetch_canonical_count}")
        assert post_fetch_canonical_count == init_obj_count, "Canonical object count MUST NOT CHANGE during quarantine fetch!"
        assert post_fetch_canonical_refs == init_refs, "Canonical refs MUST NOT CHANGE during quarantine fetch!"

        # Simulate Validation Failure in Quarantine
        validation_passed = False # e.g. path traversal or oversized payload
        if not validation_passed:
            print("Validation FAILED in quarantine -> Destroying quarantine directory...")
            safe_rmtree(quarantine_dir)
            assert not quarantine_dir.exists()

        # Final check: Canonical is 100% clean
        final_canonical_count = get_canonical_object_count(canonical)
        final_canonical_refs, _, _ = run_git(["show-ref"], canonical)
        assert final_canonical_count == init_obj_count
        assert final_canonical_refs == init_refs
        print("SUCCESS: 0 untrusted objects reached canonical repository!")

if __name__ == "__main__":
    test_quarantine_rejection_zero_canonical_write()
