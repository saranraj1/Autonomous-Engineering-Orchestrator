"""
Tests Git operations against a canonical repository protected with and without SYNCHRONIZE in the Deny ACE.
"""

import os
import subprocess
import tempfile
from pathlib import Path


def run_git(cmd: list[str], cwd: Path) -> tuple[str, str, int]:
    res = subprocess.run(["git"] + cmd, cwd=str(cwd), capture_output=True, text=True)
    return res.stdout.strip(), res.stderr.strip(), res.returncode


def test_git_under_deny(deny_str: str, label: str):
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        canonical = base / "canonical"
        canonical.mkdir()

        # Init canonical
        run_git(["init", "-b", "master"], canonical)
        run_git(["config", "user.name", "Test"], canonical)
        run_git(["config", "user.email", "test@test.local"], canonical)
        (canonical / "file.txt").write_text("v1\n")
        run_git(["add", "."], canonical)
        run_git(["commit", "-m", "Initial"], canonical)

        # Clone shared
        task_clone = base / "task_clone"
        run_git(["clone", "--shared", str(canonical), str(task_clone)], base)

        # Apply deny on canonical .git
        subprocess.run(["icacls", str(canonical / ".git"), "/deny", f"*S-1-1-0:(OI)(CI){deny_str}"], capture_output=True)

        print(f"\n--- Testing Git with {label} ({deny_str}) ---")
        try:
            # 1. Can task clone read canonical objects via alternates?
            out, err, code = run_git(["log", "-1"], task_clone)
            print(f"Task clone 'git log -1' -> Code: {code}, Out: {out[:40] if out else ''}, Err: {err[:60] if err else ''}")

            # 2. Can task clone parse object?
            c_sha, _, _ = run_git(["rev-parse", "HEAD"], task_clone)
            out, err, code = run_git(["cat-file", "-p", c_sha], task_clone)
            print(f"Task clone 'git cat-file -p HEAD' -> Code: {code}, Out: {out[:30] if out else ''}, Err: {err[:60] if err else ''}")

            # 3. Can task clone commit new work?
            (task_clone / "file.txt").write_text("v2\n")
            run_git(["add", "file.txt"], task_clone)
            out, err, code = run_git(["commit", "-m", "Worker commit"], task_clone)
            print(f"Task clone 'git commit' -> Code: {code}, Out: {out[:40] if out else ''}, Err: {err[:60] if err else ''}")

            # 4. Attempt to write directly to canonical .git
            try:
                (canonical / ".git" / "rogue.txt").write_text("tamper")
                print("Direct write to canonical .git -> ALLOWED (SECURITY RISK)")
            except Exception as e:
                print(f"Direct write to canonical .git -> DENIED ({type(e).__name__})")

            # 5. Attempt to delete canonical .git object
            try:
                obj_dirs = list((canonical / ".git" / "objects").glob("??/*"))
                if obj_dirs:
                    obj_dirs[0].unlink()
                    print("Direct delete canonical object -> ALLOWED (SECURITY RISK)")
                else:
                    print("No loose objects found")
            except Exception as e:
                print(f"Direct delete canonical object -> DENIED ({type(e).__name__})")

        finally:
            subprocess.run(["icacls", str(canonical / ".git"), "/remove:d", "*S-1-1-0"], capture_output=True)


if __name__ == "__main__":
    test_git_under_deny("(W,D)", "Generic Deny (W,D) [Includes SYNCHRONIZE 0x00110116]")
    test_git_under_deny("(WD,AD,DE,DC)", "Discrete Deny (WD,AD,DE,DC) [Excludes SYNCHRONIZE 0x00010046]")
