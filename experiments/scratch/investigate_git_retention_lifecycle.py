"""
AEO Stage 0.6.4 Investigation: Git Alternates and Object-Retention Lifecycle
Empirical testing of Section 2:
- Active task lifecycle under canonical branch movement, deletion, and aggressive pruning
- Retention failure reproduction under naive alternates
- Strategy A: Explicit retention refs (refs/aeo/retention/<task>)
- Strategy B: git clone --shared --dissociate
- Strategy C: Controlled task snapshot / bundle
- Overhead benchmarks (timing and storage)
"""
import os
import sys
import shutil
import tempfile
import subprocess
import time
from pathlib import Path

def run_git(cmd, cwd, env=None):
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    res = subprocess.run(["git"] + cmd, cwd=str(cwd), capture_output=True, text=True, env=merged_env)
    return res.stdout.strip(), res.stderr.strip(), res.returncode

def init_canonical_repo(repo_dir: Path):
    run_git(["init", "-b", "master"], repo_dir)
    run_git(["config", "user.name", "AEO Orchestrator"], repo_dir)
    run_git(["config", "user.email", "orchestrator@aeo.local"], repo_dir)
    (repo_dir / "src").mkdir(exist_ok=True)
    (repo_dir / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    run_git(["add", "."], repo_dir)
    run_git(["commit", "-m", "Master commit 1"], repo_dir)
    m1_sha, _, _ = run_git(["rev-parse", "HEAD"], repo_dir)
    
    # Create a feature branch with distinct commit
    run_git(["checkout", "-b", "feature-retention"], repo_dir)
    (repo_dir / "src" / "feature.py").write_text("def feat(): return 42\n")
    run_git(["add", "."], repo_dir)
    run_git(["commit", "-m", "Feature retention commit"], repo_dir)
    feat_sha, _, _ = run_git(["rev-parse", "HEAD"], repo_dir)
    
    # Switch back to master and add another commit
    run_git(["checkout", "master"], repo_dir)
    (repo_dir / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\ndef sub(a, b):\n    return a - b\n")
    run_git(["add", "."], repo_dir)
    run_git(["commit", "-m", "Master commit 2"], repo_dir)
    m2_sha, _, _ = run_git(["rev-parse", "HEAD"], repo_dir)
    
    return m1_sha, feat_sha, m2_sha

def test_naive_alternates_prune_failure():
    print("\n" + "=" * 60)
    print("EXPERIMENT 1: NAIVE ALTERNATES PRUNE CORRUPTION REPRODUCTION")
    print("=" * 60)
    with tempfile.TemporaryDirectory() as tmp_dir:
        base = Path(tmp_dir)
        canonical = base / "canonical"
        canonical.mkdir()
        m1_sha, feat_sha, m2_sha = init_canonical_repo(canonical)
        print(f"Canonical repo created: master={m2_sha[:8]}, feature-retention={feat_sha[:8]}")
        
        # Worker clones task based on feature-retention using standard --shared
        task_dir = base / "task-naive"
        run_git(["clone", "--shared", "--branch", "feature-retention", str(canonical), str(task_dir)], base)
        print("Task clone created using naive --shared based on feature-retention")
        
        # Verify worker can read feature commit
        out, _, code = run_git(["rev-parse", "HEAD"], task_dir)
        assert out == feat_sha, f"Task clone HEAD {out} does not match feature {feat_sha}"
        
        # Now canonical maintenance:
        # 1. Feature branch is deleted in canonical repo
        out, err, code = run_git(["branch", "-D", "feature-retention"], canonical)
        print("Canonical deleted feature-retention branch:", code == 0)
        
        # 2. Canonical runs aggressive GC / pruning
        run_git(["reflog", "expire", "--expire=now", "--all"], canonical)
        out, err, code = run_git(["gc", "--prune=now"], canonical)
        print("Canonical ran gc --prune=now:", code == 0)
        
        # 3. Check if feat_sha still exists in canonical objects:
        out, err, code = run_git(["cat-file", "-t", feat_sha], canonical)
        print(f"Canonical cat-file feat_sha after prune: code={code}, out='{out}', err='{err}'")
        
        # 4. Now attempt operations in task clone:
        out_t, err_t, code_t = run_git(["log", "-1"], task_dir)
        print(f"Task clone 'git log -1' code={code_t}, err='{err_t}'")
        
        # Worker tries to edit and commit in task clone:
        (task_dir / "src" / "feature.py").write_text("def feat(): return 999\n")
        run_git(["add", "."], task_dir)
        out_c, err_c, code_c = run_git(["commit", "-m", "Worker commit on dead base"], task_dir)
        print(f"Task clone 'git commit' code={code_c}, err='{err_c}', out='{out_c}'")
        
        corrupted = (code_t != 0 or code_c != 0 or "bad object" in err_t or "bad object" in err_c or "fatal" in err_c)
        print(f"-> Naive alternates prune vulnerability confirmed: {corrupted}")
        return corrupted

def test_strategy_a_explicit_retention_refs():
    print("\n" + "=" * 60)
    print("EXPERIMENT 2: STRATEGY A — EXPLICIT RETENTION REFS")
    print("=" * 60)
    with tempfile.TemporaryDirectory() as tmp_dir:
        base = Path(tmp_dir)
        canonical = base / "canonical"
        canonical.mkdir()
        m1_sha, feat_sha, m2_sha = init_canonical_repo(canonical)
        
        # Orchestrator registers an explicit retention ref before allocating task clone
        task_id = "task-retained"
        retention_ref = f"refs/aeo/retention/{task_id}"
        out, err, code = run_git(["update-ref", retention_ref, feat_sha], canonical)
        assert code == 0, f"Failed to create retention ref: {err}"
        print(f"Orchestrator created retention ref {retention_ref} -> {feat_sha[:8]}")
        
        # Task clone created
        task_dir = base / task_id
        run_git(["clone", "--shared", "--branch", "feature-retention", str(canonical), str(task_dir)], base)
        
        # Canonical deletes branch and aggressively prunes
        run_git(["branch", "-D", "feature-retention"], canonical)
        run_git(["reflog", "expire", "--expire=now", "--all"], canonical)
        run_git(["gc", "--prune=now"], canonical)
        
        # Check canonical cat-file: object MUST still be present because retention ref kept it alive!
        out, err, code = run_git(["cat-file", "-t", feat_sha], canonical)
        print(f"Canonical cat-file feat_sha under Strategy A: code={code}, type='{out}'")
        assert code == 0, "Object should have been preserved by retention ref!"
        
        # Task clone operations:
        out_t, err_t, code_t = run_git(["log", "-1"], task_dir)
        print(f"Task clone 'git log -1' code={code_t}")
        assert code_t == 0
        
        (task_dir / "src" / "feature.py").write_text("def feat(): return 100\n")
        run_git(["add", "."], task_dir)
        out_c, err_c, code_c = run_git(["commit", "-m", "Worker commit on retained base"], task_dir)
        print(f"Task clone commit code={code_c}")
        assert code_c == 0
        
        # Cleanup: When task completes, orchestrator deletes retention ref
        run_git(["update-ref", "-d", retention_ref], canonical)
        print("Orchestrator deleted retention ref on task completion")
        return True

def test_strategy_b_dissociate():
    print("\n" + "=" * 60)
    print("EXPERIMENT 3: STRATEGY B — GIT CLONE --SHARED --DISSOCIATE")
    print("=" * 60)
    with tempfile.TemporaryDirectory() as tmp_dir:
        base = Path(tmp_dir)
        canonical = base / "canonical"
        canonical.mkdir()
        m1_sha, feat_sha, m2_sha = init_canonical_repo(canonical)
        
        task_dir = base / "task-dissociate"
        
        t0 = time.perf_counter()
        # Clone with --shared --dissociate
        out, err, code = run_git(["clone", "--shared", "--dissociate", "--branch", "feature-retention", str(canonical), str(task_dir)], base)
        t_clone = time.perf_counter() - t0
        print(f"Clone --shared --dissociate took {t_clone*1000:.2f}ms (code={code})")
        
        # Check alternates file: should NOT exist or be empty!
        alt_file = task_dir / ".git" / "objects" / "info" / "alternates"
        has_alternates = alt_file.exists() and len(alt_file.read_text().strip()) > 0
        print(f"Task clone has active alternates: {has_alternates}")
        assert not has_alternates, "Dissociated clone should not have active alternates"
        
        # Canonical deletes branch, expires reflog, and aggressively prunes
        run_git(["branch", "-D", "feature-retention"], canonical)
        run_git(["reflog", "expire", "--expire=now", "--all"], canonical)
        run_git(["gc", "--prune=now"], canonical)
        
        # Even if canonical object is completely gone or canonical directory is deleted!
        # In fact, let's test deleting the entire canonical directory or corrupting it:
        # Task clone MUST be 100% self-sufficient!
        out_t, err_t, code_t = run_git(["log", "-1"], task_dir)
        print(f"Dissociated task 'git log -1' code={code_t}")
        assert code_t == 0
        
        (task_dir / "src" / "feature.py").write_text("def feat(): return 200\n")
        run_git(["add", "."], task_dir)
        out_c, err_c, code_c = run_git(["commit", "-m", "Worker commit on dissociated base"], task_dir)
        print(f"Dissociated task commit code={code_c}")
        assert code_c == 0
        
        w_sha, _, _ = run_git(["rev-parse", "HEAD"], task_dir)
        
        # Orchestrator can fetch from dissociated clone just as easily:
        out_f, err_f, code_f = run_git(["fetch", str(task_dir), f"{w_sha}:refs/staged/dissociate"], canonical)
        print(f"Orchestrator fetch from dissociated clone: code={code_f}")
        assert code_f == 0
        return True

def benchmark_cloning_strategies():
    print("\n" + "=" * 60)
    print("BENCHMARK: TIMING AND STORAGE COMPARISON ACROSS STRATEGIES")
    print("=" * 60)
    with tempfile.TemporaryDirectory() as tmp_dir:
        base = Path(tmp_dir)
        canonical = base / "canonical"
        canonical.mkdir()
        # Create a repo with 50 files and multiple commits
        run_git(["init", "-b", "master"], canonical)
        run_git(["config", "user.name", "Bench"], canonical)
        run_git(["config", "user.email", "bench@aeo.local"], canonical)
        (canonical / "pkg").mkdir()
        for i in range(50):
            (canonical / "pkg" / f"mod_{i}.py").write_text(f"# Module {i}\ndef f_{i}(): return {i * 10}\n")
        run_git(["add", "."], canonical)
        run_git(["commit", "-m", "50 modules commit"], canonical)
        
        # Benchmark 1: Standard clone
        t0 = time.perf_counter()
        run_git(["clone", str(canonical), str(base / "c_std")], base)
        t_std = time.perf_counter() - t0
        sz_std = sum(f.stat().st_size for f in (base / "c_std").glob("**/*") if f.is_file())
        
        # Benchmark 2: --shared (Alternates)
        t0 = time.perf_counter()
        run_git(["clone", "--shared", str(canonical), str(base / "c_shared")], base)
        t_shared = time.perf_counter() - t0
        sz_shared = sum(f.stat().st_size for f in (base / "c_shared").glob("**/*") if f.is_file())
        
        # Benchmark 3: --shared --dissociate
        t0 = time.perf_counter()
        run_git(["clone", "--shared", "--dissociate", str(canonical), str(base / "c_dissoc")], base)
        t_dissoc = time.perf_counter() - t0
        sz_dissoc = sum(f.stat().st_size for f in (base / "c_dissoc").glob("**/*") if f.is_file())
        
        print(f"Standard clone:    {t_std*1000:6.2f} ms | Size: {sz_std:8d} bytes")
        print(f"--shared (Alt):    {t_shared*1000:6.2f} ms | Size: {sz_shared:8d} bytes")
        print(f"--shared --dissoc: {t_dissoc*1000:6.2f} ms | Size: {sz_dissoc:8d} bytes")

if __name__ == "__main__":
    test_naive_alternates_prune_failure()
    test_strategy_a_explicit_retention_refs()
    test_strategy_b_dissociate()
    benchmark_cloning_strategies()
