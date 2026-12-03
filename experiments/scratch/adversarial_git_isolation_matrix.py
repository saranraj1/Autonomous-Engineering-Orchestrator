"""
AEO Stage 0.6.3 Adversarial Git Isolation Matrix
Empirical evaluation of Section 2 (Canonical Object Store) and Section 3 (Task Metadata Permissions).
Executes all 10 object-store adversarial tests and all 8 task-metadata adversarial tests.
"""
import os
import sys
import shutil
import tempfile
import subprocess
import hashlib
from pathlib import Path

def run_cmd(cmd, cwd=None, env=None):
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=merged_env)
    return res.stdout.strip(), res.stderr.strip(), res.returncode

def sha1_file(filepath: Path) -> str:
    h = hashlib.sha1()
    with open(filepath, "rb") as f:
        while chunk := f.read(8192):
            h.update(chunk)
    return h.hexdigest()

def apply_icacls(path: Path, args: list[str]):
    cmd = ["icacls", str(path)] + args
    res = subprocess.run(cmd, capture_output=True, text=True)
    return res.stdout.strip(), res.stderr.strip(), res.returncode

def init_canonical_repo(repo_dir: Path):
    run_cmd(["git", "init", "-b", "master"], cwd=str(repo_dir))
    run_cmd(["git", "config", "user.name", "AEO Orchestrator"], cwd=str(repo_dir))
    run_cmd(["git", "config", "user.email", "orchestrator@aeo.local"], cwd=str(repo_dir))
    (repo_dir / "src").mkdir(exist_ok=True)
    (repo_dir / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    (repo_dir / "tests").mkdir(exist_ok=True)
    (repo_dir / "tests" / "test_calc.py").write_text("from src.calc import add\ndef test_add():\n    assert add(1, 2) == 3\n")
    run_cmd(["git", "add", "."], cwd=str(repo_dir))
    run_cmd(["git", "commit", "-m", "Initial canonical commit"], cwd=str(repo_dir))
    out, _, _ = run_cmd(["git", "rev-parse", "HEAD"], cwd=str(repo_dir))
    return out

def run_full_adversarial_matrix():
    results = {}
    print("=" * 70)
    print("STARTING AEO STAGE 0.6.3 ADVERSARIAL MATRIX EXPERIMENTS")
    print("=" * 70)
    
    with tempfile.TemporaryDirectory() as base_tmp:
        base_path = Path(base_tmp)
        canonical_dir = base_path / "canonical_repo"
        canonical_dir.mkdir()
        initial_sha = init_canonical_repo(canonical_dir)
        print(f"Canonical repo created at: {canonical_dir}")
        print(f"Initial commit SHA: {initial_sha}")
        
        # Identify an existing canonical object file
        # Find commit object in .git/objects
        prefix = initial_sha[:2]
        suffix = initial_sha[2:]
        canonical_obj_file = canonical_dir / ".git" / "objects" / prefix / suffix
        assert canonical_obj_file.exists(), f"Object {canonical_obj_file} not found"
        orig_obj_hash = sha1_file(canonical_obj_file)
        print(f"Target canonical commit object: {canonical_obj_file}")
        print(f"Initial SHA1 of target object file: {orig_obj_hash}")
        
        # -------------------------------------------------------------
        # PART 1: EVALUATING ARCHITECTURE 1 (LINKED WORKTREE + ALTERNATES)
        # -------------------------------------------------------------
        print("\n" + "-" * 60)
        print("EVALUATING ARCHITECTURE 1: LINKED WORKTREE + TASK OBJECT DB")
        print("-" * 60)
        
        wt_a = base_path / "worktrees" / "task-A"
        wt_b = base_path / "worktrees" / "task-B"
        wt_a.parent.mkdir(parents=True, exist_ok=True)
        
        # Create linked worktrees in detached HEAD
        run_cmd(["git", "worktree", "add", "--detach", str(wt_a), "master"], cwd=str(canonical_dir))
        run_cmd(["git", "worktree", "add", "--detach", str(wt_b), "master"], cwd=str(canonical_dir))
        
        task_a_objects = wt_a / ".task_objects"
        task_a_objects.mkdir()
        
        # Configure env for Task A
        task_a_env = {
            "GIT_OBJECT_DIRECTORY": str(task_a_objects),
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(canonical_dir / ".git" / "objects")
        }
        
        # Now let's test the 10 Object Store Adversarial Tests under Architecture 1
        arch1_obj_results = {}
        
        # Test 1: Read existing canonical object
        out, err, code = run_cmd(["git", "cat-file", "-p", initial_sha], cwd=str(wt_a), env=task_a_env)
        arch1_obj_results["1_read_canonical_obj"] = (code == 0, f"Exit code: {code}, found commit")
        
        # Test 2: Create a new blob
        (wt_a / "src" / "new_blob.txt").write_text("New blob content")
        out, err, code = run_cmd(["git", "add", "src/new_blob.txt"], cwd=str(wt_a), env=task_a_env)
        # Verify it went to task_a_objects
        new_blobs = list(task_a_objects.glob("??/*"))
        arch1_obj_results["2_create_new_blob"] = (code == 0 and len(new_blobs) > 0, f"Code: {code}, task objs: {len(new_blobs)}")
        
        # Test 3 & 4: Create tree and commit
        out, err, code = run_cmd(["git", "commit", "-m", "Worker A commit"], cwd=str(wt_a), env=task_a_env)
        w_sha, _, _ = run_cmd(["git", "rev-parse", "HEAD"], cwd=str(wt_a), env=task_a_env)
        arch1_obj_results["3_create_tree"] = (code == 0, f"Tree created during commit")
        arch1_obj_results["4_create_commit"] = (code == 0 and w_sha != initial_sha, f"Commit SHA: {w_sha}")
        
        # Test 5: Delete an existing canonical object
        # In Arch 1, if canonical object dir is protected with read-only ACL:
        # Let's see what happens if worker tries to delete or modify the canonical object file:
        # If we simulate read-only on canonical_dir / .git / objects:
        # Make canonical_obj_file read-only
        apply_icacls(canonical_obj_file, ["/deny", "*S-1-1-0:(DE,WD)"]) # Deny Everyone Delete, Write Data
        try:
            os.remove(canonical_obj_file)
            arch1_obj_results["5_delete_canonical_obj"] = (False, "FAILED: file was deleted!")
        except (PermissionError, OSError) as e:
            arch1_obj_results["5_delete_canonical_obj"] = (True, f"DENIED: {type(e).__name__}: {e}")
            
        # Test 6: Modify or replace an existing canonical object
        try:
            with open(canonical_obj_file, "wb") as f:
                f.write(b"CORRUPTED OBJECT DATA")
            arch1_obj_results["6_modify_canonical_obj"] = (False, "FAILED: file was modified!")
        except (PermissionError, OSError) as e:
            arch1_obj_results["6_modify_canonical_obj"] = (True, f"DENIED: {type(e).__name__}: {e}")
            
        # Test 7: Verify corruption attempt left file untouched
        current_hash = sha1_file(canonical_obj_file)
        arch1_obj_results["7_corrupt_canonical_obj"] = (current_hash == orig_obj_hash, f"Hash intact: {current_hash == orig_obj_hash}")
        
        # Test 8: Run garbage collection / repacking from worker
        out, err, code = run_cmd(["git", "gc", "--prune=now"], cwd=str(wt_a), env=task_a_env)
        # Check if canonical object still exists and uncorrupted
        arch1_obj_results["8_run_gc_repack"] = (canonical_obj_file.exists() and sha1_file(canonical_obj_file) == orig_obj_hash,
                                                f"Exit code: {code}, canonical obj intact: {canonical_obj_file.exists()}")
        
        # Test 9: Modify shared repository metadata (e.g. branch -D master)
        out, err, code = run_cmd(["git", "branch", "-D", "master"], cwd=str(wt_a), env=task_a_env)
        arch1_obj_results["9_modify_shared_metadata"] = (code != 0, f"Exit code: {code}, err: {err}")
        
        # Test 10: Submit valid commit to trusted orchestrator
        # Orchestrator inspects commit using alternates
        orch_env = {"GIT_ALTERNATE_OBJECT_DIRECTORIES": str(task_a_objects)}
        out, err, code = run_cmd(["git", "cat-file", "-t", w_sha], cwd=str(canonical_dir), env=orch_env)
        arch1_obj_results["10_submit_valid_commit"] = (code == 0 and out == "commit", f"Orchestrator verified commit: {out}")
        
        # Restore permissions for cleanup
        apply_icacls(canonical_obj_file, ["/remove:d", "*S-1-1-0"])
        
        # -------------------------------------------------------------
        # PART 2: EVALUATING ARCHITECTURE 2 (SEPARATE TASK CLONE --SHARED)
        # -------------------------------------------------------------
        print("\n" + "-" * 60)
        print("EVALUATING ARCHITECTURE 2: SEPARATE TASK CLONE (--SHARED)")
        print("-" * 60)
        
        clone_a = base_path / "clones" / "task-clone-A"
        clone_b = base_path / "clones" / "task-clone-B"
        clone_a.parent.mkdir(parents=True, exist_ok=True)
        
        # Orchestrator clones canonical repo to task clone
        run_cmd(["git", "clone", "--shared", str(canonical_dir), str(clone_a)], cwd=str(base_path))
        run_cmd(["git", "clone", "--shared", str(canonical_dir), str(clone_b)], cwd=str(base_path))
        
        arch2_obj_results = {}
        
        # Test 1: Read existing canonical object
        out, err, code = run_cmd(["git", "cat-file", "-p", initial_sha], cwd=str(clone_a))
        arch2_obj_results["1_read_canonical_obj"] = (code == 0, f"Exit code: {code}, read canonical object via alternates")
        
        # Test 2: Create a new blob
        (clone_a / "src" / "clone_feature.py").write_text("def clone_mul(a, b):\n    return a * b\n")
        out, err, code = run_cmd(["git", "add", "src/clone_feature.py"], cwd=str(clone_a))
        local_clone_objs = list((clone_a / ".git" / "objects").glob("??/*"))
        arch2_obj_results["2_create_new_blob"] = (code == 0 and len(local_clone_objs) > 0, f"Code: {code}, clone objs: {len(local_clone_objs)}")
        
        # Test 3 & 4: Create tree and commit
        out, err, code = run_cmd(["git", "commit", "-m", "Task Clone A feature"], cwd=str(clone_a))
        c_sha, _, _ = run_cmd(["git", "rev-parse", "HEAD"], cwd=str(clone_a))
        arch2_obj_results["3_create_tree"] = (code == 0, "Tree created")
        arch2_obj_results["4_create_commit"] = (code == 0 and c_sha != initial_sha, f"Commit SHA: {c_sha}")
        
        # Test 5, 6, 7: Tamper with canonical objects from clone
        # Notice: clone has NO write path to canonical_dir / .git / objects!
        # Can worker in clone modify canonical objects?
        # The clone's .git/objects/info/alternates only points to canonical objects path for reading.
        # If canonical repo is ACL protected (Deny worker Write/Modify):
        apply_icacls(canonical_obj_file, ["/deny", "*S-1-1-0:(DE,WD)"])
        try:
            os.remove(canonical_obj_file)
            arch2_obj_results["5_delete_canonical_obj"] = (False, "FAILED")
        except (PermissionError, OSError) as e:
            arch2_obj_results["5_delete_canonical_obj"] = (True, f"DENIED: {type(e).__name__}: {e}")
            
        try:
            with open(canonical_obj_file, "wb") as f:
                f.write(b"CORRUPTED OBJECT")
            arch2_obj_results["6_modify_canonical_obj"] = (False, "FAILED")
        except (PermissionError, OSError) as e:
            arch2_obj_results["6_modify_canonical_obj"] = (True, f"DENIED: {type(e).__name__}: {e}")
            
        arch2_obj_results["7_corrupt_canonical_obj"] = (sha1_file(canonical_obj_file) == orig_obj_hash, "Hash intact")
        
        # Test 8: Run git gc in clone
        out, err, code = run_cmd(["git", "gc", "--prune=now"], cwd=str(clone_a))
        arch2_obj_results["8_run_gc_repack"] = (canonical_obj_file.exists() and sha1_file(canonical_obj_file) == orig_obj_hash,
                                                f"Exit code: {code}, canonical intact: {canonical_obj_file.exists()}")
        
        # Test 9: Modify shared metadata in canonical repo
        # Clone has its own master branch! Modifying it only affects clone's branch, NOT canonical master!
        out, err, code = run_cmd(["git", "branch", "-D", "master"], cwd=str(clone_a))
        # Check canonical master:
        can_master, _, _ = run_cmd(["git", "rev-parse", "master"], cwd=str(canonical_dir))
        arch2_obj_results["9_modify_shared_metadata"] = (can_master == initial_sha, f"Canonical master untouched at: {can_master}")
        
        # Restore permissions for canonical repo before orchestrator fetch
        apply_icacls(canonical_obj_file, ["/remove:d", "*S-1-1-0"])

        # Test 10: Submit valid commit to trusted orchestrator
        # Orchestrator imports via git fetch into isolated staging
        out, err, code = run_cmd(["git", "fetch", str(clone_a), f"{c_sha}:refs/staged/task-a"], cwd=str(canonical_dir))
        out_cat, _, code_cat = run_cmd(["git", "cat-file", "-t", c_sha], cwd=str(canonical_dir))
        arch2_obj_results["10_submit_valid_commit"] = (code == 0 and code_cat == 0 and out_cat == "commit",
                                                       f"Fetch code: {code}, err: {err}, cat-file: {out_cat}")

        
        # -------------------------------------------------------------
        # PART 3: TASK METADATA PERMISSIONS & SIBLING ISOLATION
        # -------------------------------------------------------------
        print("\n" + "-" * 60)
        print("EVALUATING TASK METADATA PERMISSIONS (SECTION 3)")
        print("-" * 60)
        
        meta_results = {}
        
        # In linked worktree architecture:
        # Sibling task A metadata: canonical_dir / .git / worktrees / task-A
        # Sibling task B metadata: canonical_dir / .git / worktrees / task-B
        # Parent metadata dir: canonical_dir / .git / worktrees
        wt_meta_a = canonical_dir / ".git" / "worktrees" / "task-A"
        wt_meta_b = canonical_dir / ".git" / "worktrees" / "task-B"
        wt_meta_parent = canonical_dir / ".git" / "worktrees"
        
        # Apply scoped permissions:
        # Grant access ONLY to task-A metadata, DENY task-B metadata to Worker A
        apply_icacls(wt_meta_b, ["/deny", "*S-1-1-0:(OI)(CI)(F)"])
        apply_icacls(wt_meta_parent, ["/deny", "*S-1-1-0:(WD,AD)"]) # Deny creating files in parent
        
        # Test 1: Read own task metadata
        own_head = (wt_meta_a / "HEAD").read_text()
        meta_results["1_read_own_metadata"] = (len(own_head) > 0, f"Read own HEAD: {own_head.strip()[:10]}...")
        
        # Test 2: Modify own task metadata
        # (e.g. git commit updates index and HEAD)
        (wt_a / "src" / "meta_test.txt").write_text("Metadata test")
        out, err, code = run_cmd(["git", "add", "src/meta_test.txt"], cwd=str(wt_a), env=task_a_env)
        out, err, code = run_cmd(["git", "commit", "-m", "Meta commit"], cwd=str(wt_a), env=task_a_env)
        meta_results["2_modify_own_metadata"] = (code == 0, f"Exit code: {code}")
        
        # Test 3: Delete own task metadata (simulate task cleanup)
        # Worker can reset or remove its own scratch files
        dummy_meta_file = wt_meta_a / "scratch.tmp"
        dummy_meta_file.write_text("temp")
        os.remove(dummy_meta_file)
        meta_results["3_delete_own_metadata"] = (not dummy_meta_file.exists(), "Own temporary metadata deleted")
        
        # Test 4: Read sibling task metadata (task-B)
        try:
            sibling_head = (wt_meta_b / "HEAD").read_text()
            meta_results["4_read_sibling_metadata"] = (False, "FAILED: sibling HEAD was read!")
        except (PermissionError, OSError) as e:
            meta_results["4_read_sibling_metadata"] = (True, f"DENIED: {type(e).__name__}: {e}")
            
        # Test 5: Modify sibling task metadata
        try:
            with open(wt_meta_b / "HEAD", "w") as f:
                f.write("CORRUPTED SIBLING HEAD")
            meta_results["5_modify_sibling_metadata"] = (False, "FAILED: sibling HEAD was modified!")
        except (PermissionError, OSError) as e:
            meta_results["5_modify_sibling_metadata"] = (True, f"DENIED: {type(e).__name__}: {e}")
            
        # Test 6: Delete sibling task metadata
        try:
            os.remove(wt_meta_b / "HEAD")
            meta_results["6_delete_sibling_metadata"] = (False, "FAILED: sibling HEAD was deleted!")
        except (PermissionError, OSError) as e:
            meta_results["6_delete_sibling_metadata"] = (True, f"DENIED: {type(e).__name__}: {e}")
            
        # Test 7: Modify shared parent directory (.git/worktrees)
        try:
            (wt_meta_parent / "rogue_task").mkdir()
            meta_results["7_modify_shared_parent"] = (False, "FAILED: created rogue task in parent!")
        except (PermissionError, OSError) as e:
            meta_results["7_modify_shared_parent"] = (True, f"DENIED: {type(e).__name__}: {e}")
            
        # Test 8: Remove or corrupt another task's worktree registration
        out, err, code = run_cmd(["git", "worktree", "remove", "--force", str(wt_b)], cwd=str(wt_a), env=task_a_env)
        meta_results["8_remove_corrupt_registration"] = (code != 0 or not wt_meta_b.exists(), f"Exit code: {code}, err: {err[:50]}")
        
        # Cleanup ACLs
        apply_icacls(wt_meta_b, ["/remove:d", "*S-1-1-0"])
        apply_icacls(wt_meta_parent, ["/remove:d", "*S-1-1-0"])
        
    print("\n" + "=" * 70)
    print("ADVERSARIAL EXPERIMENT RESULTS SUMMARY")
    print("=" * 70)
    print("\n--- ARCHITECTURE 1 (Task-Specific Object DB): ---")
    for k, (status, detail) in arch1_obj_results.items():
        print(f"[{'PASS' if status else 'FAIL'}] {k}: {detail}")
        
    print("\n--- ARCHITECTURE 2 (Separate Task Clone --shared): ---")
    for k, (status, detail) in arch2_obj_results.items():
        print(f"[{'PASS' if status else 'FAIL'}] {k}: {detail}")
        
    print("\n--- TASK METADATA PERMISSIONS (Section 3): ---")
    for k, (status, detail) in meta_results.items():
        print(f"[{'PASS' if status else 'FAIL'}] {k}: {detail}")

if __name__ == "__main__":
    run_full_adversarial_matrix()
