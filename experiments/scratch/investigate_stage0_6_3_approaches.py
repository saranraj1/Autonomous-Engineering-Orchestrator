"""
AEO Stage 0.6.3 Investigation: Git Object Database & Worktree Metadata Isolation
Empirical testing of Approaches A, B, and C in disposable environments.
"""
import os
import sys
import shutil
import tempfile
import subprocess
from pathlib import Path

def run_git(cmd, cwd, env=None):
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    res = subprocess.run(["git"] + cmd, cwd=cwd, capture_output=True, text=True, env=merged_env)
    return res.stdout.strip(), res.stderr.strip(), res.returncode

def init_canonical_repo(repo_dir: Path):
    run_git(["init", "-b", "master"], str(repo_dir))
    run_git(["config", "user.name", "AEO Orchestrator"], str(repo_dir))
    run_git(["config", "user.email", "orchestrator@aeo.local"], str(repo_dir))
    (repo_dir / "src").mkdir()
    (repo_dir / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    (repo_dir / "tests").mkdir()
    (repo_dir / "tests" / "test_calc.py").write_text("from src.calc import add\ndef test_add():\n    assert add(1, 2) == 3\n")
    run_git(["add", "."], str(repo_dir))
    run_git(["commit", "-m", "Initial commit"], str(repo_dir))
    out, _, _ = run_git(["rev-parse", "HEAD"], str(repo_dir))
    return out

def test_approach_a_task_specific_object_db():
    print("\n=======================================================")
    print("TESTING APPROACH A: Task-Specific Object DB (Alternates / Env)")
    print("=======================================================")
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        canonical_dir = tmp_path / "canonical"
        canonical_dir.mkdir()
        initial_sha = init_canonical_repo(canonical_dir)
        print("Canonical initialized at:", initial_sha)
        
        # Create worktree
        wt_dir = tmp_path / "worktrees" / "task-A"
        wt_dir.parent.mkdir(parents=True, exist_ok=True)
        out, err, code = run_git(["worktree", "add", "--detach", str(wt_dir), "master"], str(canonical_dir))
        assert code == 0, f"Worktree add failed: {err}"
        
        # Set up a task-specific object directory
        task_objects_dir = wt_dir / ".git_task_objects"
        task_objects_dir.mkdir()
        canonical_objects = canonical_dir / ".git" / "objects"
        
        # Test using GIT_OBJECT_DIRECTORY and GIT_ALTERNATE_OBJECT_DIRECTORIES
        # Worker tries to edit files and commit
        (wt_dir / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\ndef sub(a, b):\n    return a - b\n")
        
        worker_env = {
            "GIT_OBJECT_DIRECTORY": str(task_objects_dir),
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(canonical_objects)
        }
        
        out, err, code = run_git(["add", "."], str(wt_dir), env=worker_env)
        print("Approach A git add code:", code, "err:", err)
        
        out, err, code = run_git(["commit", "-m", "Task A subtract"], str(wt_dir), env=worker_env)
        print("Approach A git commit code:", code, "stdout:", out, "err:", err)
        
        worker_sha, _, _ = run_git(["rev-parse", "HEAD"], str(wt_dir), env=worker_env)
        print("Task A worker commit SHA:", worker_sha)
        
        # Check where objects were written:
        task_objs = list(task_objects_dir.glob("**/*"))
        task_objs = [p for p in task_objs if p.is_file()]
        print(f"Task private object dir file count: {len(task_objs)}")
        for f in task_objs:
            print("  task obj:", f.relative_to(task_objects_dir))
            
        # Check canonical objects
        canonical_pre_objs = list(canonical_objects.glob("??/*"))
        print(f"Canonical object dir file count: {len(canonical_pre_objs)}")
        
        # Now verify if canonical repo can see / fetch the commit:
        # If canonical repo doesn't know about task_objects_dir, can it read worker_sha?
        out, err, code = run_git(["cat-file", "-t", worker_sha], str(canonical_dir))
        print("Canonical cat-file worker_sha WITHOUT alternates code:", code, "err:", err)
        
        # With alternates or fetch:
        fetch_env = {"GIT_ALTERNATE_OBJECT_DIRECTORIES": str(task_objects_dir)}
        out, err, code = run_git(["cat-file", "-t", worker_sha], str(canonical_dir), env=fetch_env)
        print("Canonical cat-file worker_sha WITH alternates code:", code, "type:", out)
        
        return code == 0

def test_approach_b_separate_task_clone():
    print("\n=======================================================")
    print("TESTING APPROACH B: Separate Task Clone / Shared Repo")
    print("=======================================================")
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        canonical_dir = tmp_path / "canonical"
        canonical_dir.mkdir()
        initial_sha = init_canonical_repo(canonical_dir)
        print("Canonical initialized at:", initial_sha)
        
        # Orchestrator creates task clone with --shared or standard local clone
        # git clone --shared uses alternates internally under .git/objects/info/alternates
        # Let's test standard local clone vs --shared clone:
        task_clone_dir = tmp_path / "worktrees" / "task-B"
        task_clone_dir.parent.mkdir(parents=True, exist_ok=True)
        
        out, err, code = run_git(["clone", "--shared", str(canonical_dir), str(task_clone_dir)], str(tmp_path))
        print("Clone --shared code:", code, "err:", err)
        assert code == 0
        
        # Configure worker identity in task clone
        run_git(["config", "user.name", "AEO Task Worker"], str(task_clone_dir))
        run_git(["config", "user.email", "worker@aeo.local"], str(task_clone_dir))
        
        # Check alternates in task clone
        alt_file = task_clone_dir / ".git" / "objects" / "info" / "alternates"
        if alt_file.exists():
            print("Alternates file in task clone contains:\n ", alt_file.read_text().strip())
            
        # Worker implements feature
        (task_clone_dir / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\ndef mul(a, b):\n    return a * b\n")
        out, err, code = run_git(["add", "."], str(task_clone_dir))
        out, err, code = run_git(["commit", "-m", "Implement multiply in task clone"], str(task_clone_dir))
        print("Task clone commit code:", code, "stdout:", out)
        
        worker_sha, _, _ = run_git(["rev-parse", "HEAD"], str(task_clone_dir))
        print("Worker commit SHA:", worker_sha)
        
        # Check where new objects were stored:
        worker_objs = list((task_clone_dir / ".git" / "objects").glob("??/*"))
        print(f"Task clone local objects count: {len(worker_objs)}")
        for f in worker_objs:
            print("  clone obj:", f.relative_to(task_clone_dir / ".git" / "objects"))
            
        # Verify canonical repo objects were NOT modified
        canonical_objs = list((canonical_dir / ".git" / "objects").glob("??/*"))
        print(f"Canonical objects count: {len(canonical_objs)}")
        
        # Now Orchestrator imports commit from task clone:
        # Can orchestrator fetch from task_clone_dir?
        out, err, code = run_git(["fetch", str(task_clone_dir), worker_sha], str(canonical_dir))
        print("Orchestrator git fetch worker_sha code:", code, "out:", out, "err:", err)
        
        # Verify commit now exists in canonical repo!
        out, err, code = run_git(["cat-file", "-t", worker_sha], str(canonical_dir))
        print("Canonical cat-file after fetch code:", code, "type:", out)
        
        # Verify orchestrator can inspect diff
        out, err, code = run_git(["diff", f"{initial_sha}..{worker_sha}"], str(canonical_dir))
        print("Diff in canonical:\n", out)
        
        # Verify orchestrator can merge
        out, err, code = run_git(["merge", "--no-ff", "-m", "Merge task B", worker_sha], str(canonical_dir))
        print("Merge code:", code, "out:", out)
        
        return code == 0

def test_approach_c_git_quarantine():
    print("\n=======================================================")
    print("TESTING APPROACH C: Git Quarantine / Git Bundle")
    print("=======================================================")
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        canonical_dir = tmp_path / "canonical"
        canonical_dir.mkdir()
        initial_sha = init_canonical_repo(canonical_dir)
        
        # In git bundle approach:
        # Worker has an isolated workspace or clone, creates a bundle file
        task_clone_dir = tmp_path / "worktrees" / "task-C"
        run_git(["clone", "--shared", str(canonical_dir), str(task_clone_dir)], str(tmp_path))
        (task_clone_dir / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\ndef div(a, b):\n    return a / b\n")
        run_git(["add", "."], str(task_clone_dir))
        run_git(["commit", "-m", "Implement div"], str(task_clone_dir))
        worker_sha, _, _ = run_git(["rev-parse", "HEAD"], str(task_clone_dir))
        
        bundle_file = tmp_path / "task-c.bundle"
        out, err, code = run_git(["bundle", "create", str(bundle_file), f"{initial_sha}..HEAD"], str(task_clone_dir))
        print("Bundle create code:", code, "err:", err)
        
        # Orchestrator verifies bundle
        out, err, code = run_git(["bundle", "verify", str(bundle_file)], str(canonical_dir))
        print("Bundle verify code:", code, "out:", out)
        
        # Orchestrator fetches from bundle
        out, err, code = run_git(["fetch", str(bundle_file), f"HEAD:refs/staged/task-c"], str(canonical_dir))
        print("Fetch bundle code:", code, "out:", out, "err:", err)
        
        out, _, _ = run_git(["cat-file", "-t", worker_sha], str(canonical_dir))
        print("Canonical cat-file from bundle:", out)
        return code == 0

if __name__ == "__main__":
    res_a = test_approach_a_task_specific_object_db()
    res_b = test_approach_b_separate_task_clone()
    res_c = test_approach_c_git_quarantine()
    print("\nSummary:")
    print("Approach A:", res_a)
    print("Approach B:", res_b)
    print("Approach C:", res_c)
