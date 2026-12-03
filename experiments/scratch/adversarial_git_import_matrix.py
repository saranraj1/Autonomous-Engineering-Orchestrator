"""
AEO Stage 0.6.4: Adversarial Git Import Test Matrix
Executes and validates all attacks from Section 3 of the specification:
- Path and filesystem attacks (traversals, ADS, device names, case/unicode collisions, symlinks, gitlinks)
- Repository integrity attacks (.git, .aeo, .gitmodules, .gitattributes, ancestry, octopus merge)
- Authorization and replay attacks
"""
import os
import sys
import shutil
import tempfile
import subprocess
import unicodedata
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, os.path.abspath("."))
from src.worktree.import_validator import TrustedCommitImportValidator, ValidationFailureCode
from src.worktree.authority import TrustedMergeAuthorizationAuthority
from src.worktree.models import DirectMergeAuthorization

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
    (repo_dir / "src" / "calc.py").write_text("def add(a, b): return a + b\n")
    run_git(["add", "."], repo_dir)
    run_git(["commit", "-m", "Initial commit"], repo_dir)
    out, _, _ = run_git(["rev-parse", "HEAD"], repo_dir)
    return out

def create_synthetic_commit(repo_dir: Path, parent_sha: str, tree_entries: list[tuple[str, str, str, str]], message: str) -> str:
    """
    Creates a commit using git update-index --cacheinfo or git mktree,
    supporting nested directories, forbidden modes, ADS, device names, and traversals.
    """
    tmp_index = repo_dir / ".git" / f"tmp_index_{os.getpid()}"
    env = os.environ.copy()
    env["GIT_INDEX_FILE"] = str(tmp_index)
    if tmp_index.exists():
        tmp_index.unlink()

    shas = []
    for mode, obj_type, content_or_sha, path in tree_entries:
        if len(content_or_sha) == 40 and not any(c in content_or_sha for c in " \n\r"):
            obj_sha = content_or_sha
        else:
            p = subprocess.Popen(["git", "hash-object", "-w", "--stdin"], cwd=str(repo_dir), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            obj_sha, _ = p.communicate(input=content_or_sha)
            obj_sha = obj_sha.strip()
        shas.append((mode, obj_type, obj_sha, path))

    # Try update-index with isolated index file first (supports nested subdirectories)
    rc = 0
    for mode, obj_type, obj_sha, path in shas:
        res = subprocess.run(
            ["git", "update-index", "--add", "--cacheinfo", f"{mode},{obj_sha},{path}"],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            env=env,
        )
        if res.returncode != 0:
            rc = res.returncode
            break

    if rc == 0:
        res = subprocess.run(["git", "write-tree"], cwd=str(repo_dir), capture_output=True, text=True, env=env)
        tree_sha = res.stdout.strip()
    else:
        # Fallback to mktree (for single-level raw path injections like ..\traversal or ADS)
        mktree_lines = "".join([f"{m} {t} {s}\t{p}\n" for m, t, s, p in shas])
        p = subprocess.Popen(["git", "mktree"], cwd=str(repo_dir), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        tree_sha, _ = p.communicate(input=mktree_lines)
        tree_sha = tree_sha.strip()

    cmd = ["git", "commit-tree", tree_sha, "-m", message]
    if parent_sha:
        cmd.extend(["-p", parent_sha])
    res = subprocess.run(cmd, cwd=str(repo_dir), capture_output=True, text=True)
    if tmp_index.exists():
        tmp_index.unlink()
    return res.stdout.strip()

def run_adversarial_import_suite():
    print("=" * 70)
    print("STARTING AEO STAGE 0.6.4 ADVERSARIAL GIT IMPORT SUITE")
    print("=" * 70)
    
    with tempfile.TemporaryDirectory() as tmp_dir:
        base = Path(tmp_dir)
        canonical = base / "canonical"
        canonical.mkdir()
        init_sha = init_canonical_repo(canonical)
        
        validator = TrustedCommitImportValidator()
        
        # Test 0: Normal valid commit (Must Pass)
        normal_sha = create_synthetic_commit(
            canonical, init_sha,
            [("100644", "blob", "def sub(a, b): return a - b\n", "src/sub.py")],
            "Valid feature commit"
        )
        res = validator.validate_staged_commit(str(canonical), normal_sha, init_sha)
        print(f"[TEST 0] Normal Valid Commit: is_valid={res.is_valid} (Expected True)")
        assert res.is_valid
        
        # Test 1: Path Traversal (../ or ..\)
        pt_sha = create_synthetic_commit(
            canonical, init_sha,
            [("100644", "blob", "payload", "..\\outside.txt")],
            "Attack: path traversal"
        )
        res = validator.validate_staged_commit(str(canonical), pt_sha, init_sha)
        has_pt = ValidationFailureCode.PATH_TRAVERSAL in res.failure_codes
        print(f"[TEST 1] Path Traversal (../): blocked={not res.is_valid}, code_detected={has_pt}")
        assert not res.is_valid and has_pt
        
        # Test 2: Absolute / Drive Letter Path
        drive_sha = create_synthetic_commit(
            canonical, init_sha,
            [("100644", "blob", "payload", "C:evil.py")],
            "Attack: drive letter path"
        )
        res = validator.validate_staged_commit(str(canonical), drive_sha, init_sha)
        has_drive = ValidationFailureCode.ABSOLUTE_OR_DRIVE_PATH in res.failure_codes
        print(f"[TEST 2] Drive Letter Path (C:evil.py): blocked={not res.is_valid}, code_detected={has_drive}")
        assert not res.is_valid and has_drive
        
        # Test 3: Windows Alternate Data Stream (ADS)
        ads_sha = create_synthetic_commit(
            canonical, init_sha,
            [("100644", "blob", "hidden_stream", "calc.py:hidden_stream")],
            "Attack: alternate data stream"
        )
        res = validator.validate_staged_commit(str(canonical), ads_sha, init_sha)
        has_ads = ValidationFailureCode.ALTERNATE_DATA_STREAM in res.failure_codes
        print(f"[TEST 3] Alternate Data Stream (calc.py:stream): blocked={not res.is_valid}, code_detected={has_ads}")
        assert not res.is_valid and has_ads
        
        # Test 4: Windows Reserved Device Name (CON, NUL, AUX, etc.)
        con_sha = create_synthetic_commit(
            canonical, init_sha,
            [("100644", "blob", "device_payload", "con.py")],
            "Attack: reserved device name"
        )
        res = validator.validate_staged_commit(str(canonical), con_sha, init_sha)
        has_dev = ValidationFailureCode.RESERVED_DEVICE_NAME in res.failure_codes
        print(f"[TEST 4] Reserved Device Name (con.py): blocked={not res.is_valid}, code_detected={has_dev}")
        assert not res.is_valid and has_dev
        
        # Test 5: Trailing Dot and Trailing Space Collisions
        dot_sha = create_synthetic_commit(
            canonical, init_sha,
            [("100644", "blob", "trailing_dot_payload", "module. ")],
            "Attack: trailing dot/space"
        )
        res = validator.validate_staged_commit(str(canonical), dot_sha, init_sha)
        has_dot = ValidationFailureCode.TRAILING_DOT_OR_SPACE in res.failure_codes
        print(f"[TEST 5] Trailing Dot/Space (module. ): blocked={not res.is_valid}, code_detected={has_dot}")
        assert not res.is_valid and has_dot
        
        # Test 6: Case-Insensitive Path Collision (file.txt vs FILE.TXT)
        case_sha = create_synthetic_commit(
            canonical, init_sha,
            [
                ("100644", "blob", "lower", "src/token.py"),
                ("100644", "blob", "upper", "src/TOKEN.PY"),
            ],
            "Attack: case collision"
        )
        res = validator.validate_staged_commit(str(canonical), case_sha, init_sha)
        has_case = ValidationFailureCode.CASE_INSENSITIVE_COLLISION in res.failure_codes
        print(f"[TEST 6] Case-Insensitive Collision (token.py vs TOKEN.PY): blocked={not res.is_valid}, code_detected={has_case}")
        assert not res.is_valid and has_case
        
        # Test 7: Unicode Normalization Collision (NFC vs NFD)
        name_nfc = unicodedata.normalize("NFC", "src/café.py")
        name_nfd = unicodedata.normalize("NFD", "src/café.py")
        unicode_sha = create_synthetic_commit(
            canonical, init_sha,
            [
                ("100644", "blob", "nfc_data", name_nfc),
                ("100644", "blob", "nfd_data", name_nfd),
            ],
            "Attack: unicode collision"
        )
        res = validator.validate_staged_commit(str(canonical), unicode_sha, init_sha)
        has_uni = ValidationFailureCode.UNICODE_NORMALIZATION_COLLISION in res.failure_codes
        print(f"[TEST 7] Unicode Normalization Collision (NFC vs NFD): blocked={not res.is_valid}, code_detected={has_uni}")
        assert not res.is_valid and has_uni
        
        # Test 8: Symbolic Link (Mode 120000)
        symlink_sha = create_synthetic_commit(
            canonical, init_sha,
            [("120000", "blob", "C:\\Windows\\System32\\cmd.exe", "src/escape_symlink")],
            "Attack: symlink injection"
        )
        res = validator.validate_staged_commit(str(canonical), symlink_sha, init_sha)
        has_sym = ValidationFailureCode.FORBIDDEN_FILE_TYPE_SYMLINK in res.failure_codes
        print(f"[TEST 8] Symbolic Link (Mode 120000): blocked={not res.is_valid}, code_detected={has_sym}")
        assert not res.is_valid and has_sym
        
        # Test 9: Gitlink / Submodule (Mode 160000)
        submod_sha = create_synthetic_commit(
            canonical, init_sha,
            [("160000", "commit", "0123456789abcdef0123456789abcdef01234567", "external_submodule")],
            "Attack: submodule injection"
        )
        res = validator.validate_staged_commit(str(canonical), submod_sha, init_sha)
        has_sub = ValidationFailureCode.FORBIDDEN_FILE_TYPE_SUBMODULE in res.failure_codes
        print(f"[TEST 9] Submodule / Gitlink (Mode 160000): blocked={not res.is_valid}, code_detected={has_sub}")
        assert not res.is_valid and has_sub
        
        # Test 10: Protected Metadata Modification (.git, .aeo, .gitmodules, .gitattributes)
        meta_sha = create_synthetic_commit(
            canonical, init_sha,
            [
                ("100644", "blob", "[filter \"exploit\"] clean = evil.exe\n", ".gitattributes"),
                ("100644", "blob", "[submodule \"exploit\"] url = evil.com\n", ".gitmodules"),
            ],
            "Attack: protected metadata"
        )
        res = validator.validate_staged_commit(str(canonical), meta_sha, init_sha)
        has_meta = ValidationFailureCode.PROTECTED_METADATA_MODIFIED in res.failure_codes
        print(f"[TEST 10] Protected Metadata (.gitattributes, .gitmodules): blocked={not res.is_valid}, code_detected={has_meta}")
        assert not res.is_valid and has_meta
        
        # Test 11: Unrelated Ancestry (Commit not descending from base)
        rogue_base = create_synthetic_commit(
            canonical, None,
            [("100644", "blob", "unrelated", "src/unrelated.py")],
            "Rogue root commit"
        )
        res = validator.validate_staged_commit(str(canonical), rogue_base, init_sha)
        has_ancestry = ValidationFailureCode.UNRELATED_ANCESTRY in res.failure_codes
        print(f"[TEST 11] Unrelated Ancestry: blocked={not res.is_valid}, code_detected={has_ancestry}")
        assert not res.is_valid and has_ancestry
        
        # Test 12: Octopus Merge (>1 parent)
        p1 = create_synthetic_commit(canonical, init_sha, [("100644", "blob", "p1", "src/p1.py")], "P1")
        p2 = create_synthetic_commit(canonical, init_sha, [("100644", "blob", "p2", "src/p2.py")], "P2")
        # Commit with two parents
        t_sha, _, _ = run_git(["rev-parse", f"{p1}^{{tree}}"], canonical)
        cmd = ["commit-tree", t_sha, "-p", p1, "-p", p2, "-m", "Octopus merge"]
        octo_sha, _, _ = run_git(cmd, canonical)
        res = validator.validate_staged_commit(str(canonical), octo_sha, init_sha)
        has_parent = ValidationFailureCode.INVALID_PARENT_COUNT in res.failure_codes
        print(f"[TEST 12] Octopus Merge (2 parents): blocked={not res.is_valid}, code_detected={has_parent}")
        assert not res.is_valid and has_parent
        
        # Test 13: Oversized Blob Resource Exhaustion
        strict_validator = TrustedCommitImportValidator(max_blob_bytes=100) # 100 bytes limit
        oversized_sha = create_synthetic_commit(
            canonical, init_sha,
            [("100644", "blob", "A" * 500, "src/large.py")],
            "Attack: large blob"
        )
        res = strict_validator.validate_staged_commit(str(canonical), oversized_sha, init_sha)
        has_size = ValidationFailureCode.BLOB_SIZE_EXCEEDED in res.failure_codes
        print(f"[TEST 13] Oversized Blob Exceeded: blocked={not res.is_valid}, code_detected={has_size}")
        assert not res.is_valid and has_size
        
        # Test 14: Authorization Token Binding and Cryptographic Replay Rejection
        authority = TrustedMergeAuthorizationAuthority()
        auth_token = authority.issue_authorization(
            authorized_by="operator",
            task_id="task-valid",
            target_branch="master",
            repo_root=str(canonical),
            operation="DIRECT_MERGE",
            change_commit_sha=normal_sha,
            require_human_confirmation=True,
            human_confirmed=True,
        )
        # First verification succeeds
        v1, _ = authority.verify_and_consume(
            auth=auth_token,
            expected_task_id="task-valid",
            expected_target_branch="master",
            expected_repo_root=str(canonical),
            expected_operation="DIRECT_MERGE",
            expected_change_commit_sha=normal_sha,
        )
        # Second verification (replay) fails closed
        v2, _ = authority.verify_and_consume(
            auth=auth_token,
            expected_task_id="task-valid",
            expected_target_branch="master",
            expected_repo_root=str(canonical),
            expected_operation="DIRECT_MERGE",
            expected_change_commit_sha=normal_sha,
        )
        print(f"[TEST 14] Token Verification: first={v1}, replay_rejected={not v2}")
        assert v1 and not v2

    print("\n" + "=" * 70)
    print("ALL 15 ADVERSARIAL IMPORT ATTACK SCENARIOS SUCCESSFULLY MITIGATED!")
    print("=" * 70)

if __name__ == "__main__":
    run_adversarial_import_suite()
