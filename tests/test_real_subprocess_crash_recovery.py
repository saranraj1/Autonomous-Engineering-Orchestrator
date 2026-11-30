"""Integration test suite proving true OS process-crash recovery across subprocess restarts.

Validates that:
1. A hard OS-level process crash (simulated via os._exit) leaves durable SQLite and Git state intact.
2. An interrupted/active run is safely reconciled to RunStatus.FAILED on restart.
3. Completed work is preserved and not duplicated (idempotency).
4. A fresh, independent Python OS process can resume from persisted state and complete the project.
"""

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import pytest


def _run_git(cwd: str, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git"] + args,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )


@pytest.fixture
def disposable_repo(tmp_path):
    repo_dir = str(tmp_path / "crash_repo")
    os.makedirs(repo_dir, exist_ok=True)
    _run_git(repo_dir, ["init", "-b", "main"])
    _run_git(repo_dir, ["config", "user.name", "AEO Crash Tester"])
    _run_git(repo_dir, ["config", "user.email", "crash@aeo.internal"])

    calc_file = os.path.join(repo_dir, "calc.py")
    with open(calc_file, "w", encoding="utf-8") as f:
        f.write("def add(a, b):\n    return a - b  # defect\n")

    test_file = os.path.join(repo_dir, "test_calc.py")
    with open(test_file, "w", encoding="utf-8") as f:
        f.write("from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n")

    pytest_ini = os.path.join(repo_dir, "pytest.ini")
    with open(pytest_ini, "w", encoding="utf-8") as f:
        f.write("[pytest]\npython_files = test_*.py\n")

    _run_git(repo_dir, ["add", "."])
    _run_git(repo_dir, ["commit", "-m", "Initial commit"])

    db_path = str(tmp_path / "pilot_crash.db")
    return repo_dir, db_path


def test_subprocess_crash_after_run_creation_and_safe_recovery(disposable_repo):
    """Proves that crashing after run creation leaves state that a fresh OS process reconciles safely."""
    repo_dir, db_path = disposable_repo
    runner_script = os.path.abspath("scratch/crash_recovery_runner.py")

    # 1. Subprocess 1: Initialize and plan project
    proc1 = subprocess.run(
        [sys.executable, runner_script, "--db", db_path, "--workspace", repo_dir, "--mode", "init_and_plan"],
        capture_output=True,
        text=True,
    )
    assert proc1.returncode == 0, f"Init failed: {proc1.stderr}"
    project_id = ""
    for line in proc1.stdout.splitlines():
        if "[INIT_OK]" in line:
            project_id = line.split("project_id=")[1].strip()
    assert project_id != "", "Project ID not found in output"

    # 2. Subprocess 2: Execute with hard crash boundary 'after_run_creation'
    proc2 = subprocess.run(
        [
            sys.executable,
            runner_script,
            "--db",
            db_path,
            "--workspace",
            repo_dir,
            "--project-id",
            project_id,
            "--mode",
            "execute",
            "--crash-boundary",
            "after_run_creation",
        ],
        capture_output=True,
        text=True,
    )
    # The runner process must crash abruptly with code 42
    assert proc2.returncode == 42, f"Expected crash code 42, got {proc2.returncode}. Output: {proc2.stdout}"

    # 3. Direct inspection of persistent SQLite database before restart
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        # Verify an ACTIVE run was recorded before the crash
        cur.execute("SELECT id, status, target_task_id FROM runs WHERE target_task_id = 'TASK-001'")
        crashed_runs = cur.fetchall()
        assert len(crashed_runs) == 1
        assert crashed_runs[0][1] == "ACTIVE", f"Expected ACTIVE run before restart, got {crashed_runs[0][1]}"
        crashed_run_id = crashed_runs[0][0]

        # Verify task is in RUNNING state
        cur.execute("SELECT status FROM tasks WHERE id = 'TASK-001'")
        task_st = cur.fetchone()[0]
        assert task_st == "RUNNING"
    finally:
        conn.close()

    # 4. Subprocess 3: Fresh OS process starts and resumes project
    proc3 = subprocess.run(
        [
            sys.executable,
            runner_script,
            "--db",
            db_path,
            "--workspace",
            repo_dir,
            "--project-id",
            project_id,
            "--mode",
            "resume",
        ],
        capture_output=True,
        text=True,
    )
    assert proc3.returncode == 0, f"Resume failed with code {proc3.returncode}. Stderr: {proc3.stderr}"
    assert "[RESUME_DONE] status=COMPLETED" in proc3.stdout

    # 5. Direct inspection of persistent SQLite database after restart
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        # The crashed run must have been reconciled to FAILED
        cur.execute("SELECT status FROM runs WHERE id = ?", (crashed_run_id,))
        assert cur.fetchone()[0] == "FAILED", "Stale active run must be reconciled to FAILED"

        # A new run must have succeeded
        cur.execute("SELECT id, status FROM runs WHERE target_task_id = 'TASK-001' AND id != ?", (crashed_run_id,))
        recovered_runs = cur.fetchall()
        assert len(recovered_runs) >= 1
        assert any(r[1] == "COMPLETED" for r in recovered_runs)

        # Both tasks must be INTEGRATED / COMPLETED
        cur.execute("SELECT id, status FROM tasks")
        task_states = dict(cur.fetchall())
        assert task_states["TASK-001"] in ("INTEGRATED", "COMPLETED")
        assert task_states["TASK-002"] in ("INTEGRATED", "COMPLETED")
    finally:
        conn.close()

    # 6. Verify primary Git branch now has passing tests
    final_pytest = subprocess.run([sys.executable, "-m", "pytest", "test_calc.py"], cwd=repo_dir, capture_output=True, text=True)
    assert final_pytest.returncode == 0


def test_subprocess_crash_after_task1_completed_and_idempotent_resume(disposable_repo):
    """Proves that a crash after Task 1 completes does NOT re-execute Task 1 upon resume."""
    repo_dir, db_path = disposable_repo
    runner_script = os.path.abspath("scratch/crash_recovery_runner.py")

    # 1. Subprocess 1: Initialize and plan project
    proc1 = subprocess.run(
        [sys.executable, runner_script, "--db", db_path, "--workspace", repo_dir, "--mode", "init_and_plan"],
        capture_output=True,
        text=True,
    )
    assert proc1.returncode == 0
    project_id = ""
    for line in proc1.stdout.splitlines():
        if "[INIT_OK]" in line:
            project_id = line.split("project_id=")[1].strip()

    # 2. Subprocess 2: Crash after TASK-001 completion
    proc2 = subprocess.run(
        [
            sys.executable,
            runner_script,
            "--db",
            db_path,
            "--workspace",
            repo_dir,
            "--project-id",
            project_id,
            "--mode",
            "execute",
            "--crash-boundary",
            "after_task1_completed",
        ],
        capture_output=True,
        text=True,
    )
    assert proc2.returncode == 44, f"Expected crash code 44, got {proc2.returncode}. Output: {proc2.stdout}"

    # 3. Inspect database: TASK-001 must be INTEGRATED, TASK-002 must still be PENDING / READY
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute("SELECT status, attempt_count FROM tasks WHERE id = 'TASK-001'")
        t1_status, t1_attempts = cur.fetchone()
        assert t1_status in ("INTEGRATED", "COMPLETED")
        assert t1_attempts == 1

        cur.execute("SELECT status FROM tasks WHERE id = 'TASK-002'")
        t2_status = cur.fetchone()[0]
        assert t2_status in ("PENDING", "READY")
    finally:
        conn.close()

    # 4. Subprocess 3: Fresh OS process resumes project
    proc3 = subprocess.run(
        [
            sys.executable,
            runner_script,
            "--db",
            db_path,
            "--workspace",
            repo_dir,
            "--project-id",
            project_id,
            "--mode",
            "resume",
        ],
        capture_output=True,
        text=True,
    )
    assert proc3.returncode == 0
    assert "[RESUME_DONE] status=COMPLETED" in proc3.stdout

    # 5. Inspect database after resume: TASK-001 was NOT re-executed (attempt count remained 1)
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute("SELECT status, attempt_count FROM tasks WHERE id = 'TASK-001'")
        t1_status, t1_attempts = cur.fetchone()
        assert t1_status in ("INTEGRATED", "COMPLETED")
        assert t1_attempts == 1, "TASK-001 must NOT be re-executed upon resume (idempotency guarantee)"

        cur.execute("SELECT status FROM tasks WHERE id = 'TASK-002'")
        t2_status = cur.fetchone()[0]
        assert t2_status in ("INTEGRATED", "COMPLETED")
    finally:
        conn.close()

    # Primary branch passes
    final_pytest = subprocess.run([sys.executable, "-m", "pytest", "test_calc.py"], cwd=repo_dir, capture_output=True, text=True)
    assert final_pytest.returncode == 0


def test_subprocess_crash_before_integration_and_safe_recovery(disposable_repo):
    """Proves that a crash right after verification before worktree merge is safely reconciled and integrated on restart."""
    repo_dir, db_path = disposable_repo
    runner_script = os.path.abspath("scratch/crash_recovery_runner.py")

    # 1. Subprocess 1: Initialize and plan project
    proc1 = subprocess.run(
        [sys.executable, runner_script, "--db", db_path, "--workspace", repo_dir, "--mode", "init_and_plan"],
        capture_output=True,
        text=True,
    )
    assert proc1.returncode == 0
    project_id = ""
    for line in proc1.stdout.splitlines():
        if "[INIT_OK]" in line:
            project_id = line.split("project_id=")[1].strip()
    assert project_id != ""

    # 2. Subprocess 2: Execute with hard crash boundary 'before_integration'
    proc2 = subprocess.run(
        [
            sys.executable,
            runner_script,
            "--db",
            db_path,
            "--workspace",
            repo_dir,
            "--project-id",
            project_id,
            "--mode",
            "execute",
            "--crash-boundary",
            "before_integration",
        ],
        capture_output=True,
        text=True,
    )
    assert proc2.returncode == 46, f"Expected crash code 46, got {proc2.returncode}. Output: {proc2.stdout}"

    # 3. Verify main branch still has defect before resume
    with open(os.path.join(repo_dir, "calc.py"), "r", encoding="utf-8") as f:
        content = f.read()
    assert "return a - b  # defect" in content, "Main branch must NOT be modified before integration"

    # 4. Subprocess 3: Fresh OS process resumes project
    proc3 = subprocess.run(
        [
            sys.executable,
            runner_script,
            "--db",
            db_path,
            "--workspace",
            repo_dir,
            "--project-id",
            project_id,
            "--mode",
            "resume",
        ],
        capture_output=True,
        text=True,
    )
    assert proc3.returncode == 0, f"Resume failed: {proc3.stderr}\n{proc3.stdout}"
    assert "[RESUME_DONE] status=COMPLETED" in proc3.stdout

    # 5. Verify main branch is now cleanly integrated and tests pass
    with open(os.path.join(repo_dir, "calc.py"), "r", encoding="utf-8") as f:
        final_content = f.read()
    assert "return a + b" in final_content
    final_pytest = subprocess.run([sys.executable, "-m", "pytest", "test_calc.py"], cwd=repo_dir, capture_output=True, text=True)
    assert final_pytest.returncode == 0


def test_subprocess_crash_after_git_integration_and_safe_recovery(disposable_repo):
    """Proves that a crash immediately after Git integration succeeds but before terminal
    task state is recorded in SQLite is safely reconciled by a fresh orchestrator process
    without duplicate integration, corrupt worktrees, or data loss.
    """
    repo_dir, db_path = disposable_repo
    runner_script = os.path.abspath("scratch/crash_recovery_runner.py")

    # 1. Subprocess 1: Initialize and plan project
    proc1 = subprocess.run(
        [sys.executable, runner_script, "--db", db_path, "--workspace", repo_dir, "--mode", "init_and_plan"],
        capture_output=True,
        text=True,
    )
    assert proc1.returncode == 0, f"Init failed: {proc1.stderr}"
    project_id = ""
    for line in proc1.stdout.splitlines():
        if "[INIT_OK]" in line:
            project_id = line.split("project_id=")[1].strip()
    assert project_id != "", "Project ID not found in output"

    # 2. Subprocess 2: Execute with hard crash boundary 'after_integration_before_terminal_state'
    proc2 = subprocess.run(
        [
            sys.executable,
            runner_script,
            "--db",
            db_path,
            "--workspace",
            repo_dir,
            "--project-id",
            project_id,
            "--mode",
            "execute",
            "--crash-boundary",
            "after_integration_before_terminal_state",
        ],
        capture_output=True,
        text=True,
    )
    # The runner process must crash abruptly with code 47
    assert proc2.returncode == 47, f"Expected crash code 47, got {proc2.returncode}. Output: {proc2.stdout}\nStderr: {proc2.stderr}"

    # 3. Direct inspection of Git repo and SQLite state BEFORE restart
    # (a) Git main branch ALREADY contains the merged TASK-001 changes
    with open(os.path.join(repo_dir, "calc.py"), "r", encoding="utf-8") as f:
        pre_resume_calc = f.read()
    assert "return a + b" in pre_resume_calc, "Git branch must contain merged changes from successful integration"

    # (b) SQLite worktrees table has TASK-001 in INTEGRATED lifecycle state
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute("SELECT lifecycle_state FROM worktrees WHERE task_id = 'TASK-001'")
        wt_state = cur.fetchone()
        assert wt_state is not None, "Worktree record for TASK-001 must exist"
        assert wt_state[0] == "INTEGRATED", f"Expected worktree lifecycle INTEGRATED, got {wt_state[0]}"

        # (c) SQLite tasks table has NOT yet recorded terminal INTEGRATED state
        cur.execute("SELECT status, attempt_count FROM tasks WHERE id = 'TASK-001'")
        t1_status, t1_attempts = cur.fetchone()
        assert t1_status != "INTEGRATED", f"Terminal status must not have been recorded before crash, was {t1_status}"
        assert t1_attempts == 1

        # Check git commit log for TASK-001 merge commits
        git_log = subprocess.run(
            ["git", "log", "--oneline"],
            cwd=repo_dir,
            capture_output=True,
            text=True,
            check=True,
        )
        merge_count_pre = git_log.stdout.count("aeo(merge): integrate task TASK-001")
        assert merge_count_pre == 1, f"Expected exactly 1 merge commit for TASK-001, got: {git_log.stdout}"
    finally:
        conn.close()

    # 4. Subprocess 3: Fresh OS process starts and resumes project
    proc3 = subprocess.run(
        [
            sys.executable,
            runner_script,
            "--db",
            db_path,
            "--workspace",
            repo_dir,
            "--project-id",
            project_id,
            "--mode",
            "resume",
        ],
        capture_output=True,
        text=True,
    )
    assert proc3.returncode == 0, f"Resume failed with code {proc3.returncode}. Stderr: {proc3.stderr}\nStdout: {proc3.stdout}"
    assert "[RESUME_DONE] status=COMPLETED" in proc3.stdout

    # 5. Direct inspection of persistent state AFTER recovery
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        # TASK-001 must now be in INTEGRATED status in SQLite
        cur.execute("SELECT status, attempt_count FROM tasks WHERE id = 'TASK-001'")
        t1_final_status, t1_final_attempts = cur.fetchone()
        assert t1_final_status in ("INTEGRATED", "COMPLETED"), f"TASK-001 must be terminal, got {t1_final_status}"
        assert t1_final_attempts == 1, "TASK-001 must NOT have been re-executed (idempotent resume)"

        # TASK-002 must also be terminal
        cur.execute("SELECT status, attempt_count FROM tasks WHERE id = 'TASK-002'")
        t2_final_status, t2_final_attempts = cur.fetchone()
        assert t2_final_status in ("INTEGRATED", "COMPLETED"), f"TASK-002 must be terminal, got {t2_final_status}"

        # Git commit log must NOT have duplicate merge commits for TASK-001
        git_log_post = subprocess.run(
            ["git", "log", "--oneline"],
            cwd=repo_dir,
            capture_output=True,
            text=True,
            check=True,
        )
        merge_count_post = git_log_post.stdout.count("aeo(merge): integrate task TASK-001")
        assert merge_count_post == 1, f"Duplicate merge commit detected for TASK-001: {git_log_post.stdout}"
    finally:
        conn.close()

    # 6. Primary branch tests pass for both add and multiply
    final_pytest = subprocess.run([sys.executable, "-m", "pytest", "test_calc.py"], cwd=repo_dir, capture_output=True, text=True)
    assert final_pytest.returncode == 0, f"Primary branch tests failed! {final_pytest.stdout}"


