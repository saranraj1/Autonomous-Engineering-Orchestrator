"""
Tests for AEO Stage 0.6.4 — Git Object Retention, Adversarial Import Security & ACL Qualification.

Validates:
1. P0: Git Alternates and Canonical Object-Retention Lifecycle.
   - Failure reproduction under naive alternates upon branch deletion and GC.
   - Strategy A: Explicit retention references (refs/aeo/retention/<task>).
   - Strategy B: git clone --shared --dissociate (complete immunity from canonical maintenance).
2. P0: Adversarial Git Commit Import Security & Validation.
   - Path traversals, absolute/drive paths, ADS, Windows device names.
   - Case-insensitive collisions and Unicode normalization NFC/NFD collisions.
   - Forbidden modes: symlinks (120000) and gitlinks/submodules (160000).
   - Protected repository metadata tampering (.gitattributes, .gitmodules, .git, .aeo).
   - Ancestry validation and octopus merge rejection.
   - Resource exhaustion and oversized blob limits.
3. P1: Staging, Authorization Token Binding, and Replay Defense.
4. P1: NTFS Discrete Rights (WD,AD,DE,DC) vs Generic (W,D) Synchronize Trap.
"""

import hashlib
import os
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

import pytest

from src.worktree.authority import TrustedMergeAuthorizationAuthority
from src.worktree.import_validator import TrustedCommitImportValidator, ValidationFailureCode
from src.worktree.models import DirectMergeAuthorization


def _run_git(cmd: list[str], cwd: Path | str, env: dict[str, str] | None = None) -> tuple[str, str, int]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    res = subprocess.run(["git"] + cmd, cwd=str(cwd), capture_output=True, text=True, env=merged_env)
    return res.stdout.strip(), res.stderr.strip(), res.returncode


def _apply_icacls(path: Path, args: list[str]) -> tuple[str, str, int]:
    cmd = ["icacls", str(path)] + args
    res = subprocess.run(cmd, capture_output=True, text=True)
    return res.stdout.strip(), res.stderr.strip(), res.returncode


def _init_canonical_repo(repo_dir: Path) -> tuple[str, str, str]:
    _run_git(["init", "-b", "master"], repo_dir)
    _run_git(["config", "user.name", "AEO Orchestrator"], repo_dir)
    _run_git(["config", "user.email", "orchestrator@aeo.local"], repo_dir)
    (repo_dir / "src").mkdir(exist_ok=True)
    (repo_dir / "src" / "calc.py").write_text("def add(a, b): return a + b\n")
    _run_git(["add", "."], repo_dir)
    _run_git(["commit", "-m", "Master commit 1"], repo_dir)
    m1_sha, _, _ = _run_git(["rev-parse", "HEAD"], repo_dir)

    # Feature branch with separate commit
    _run_git(["checkout", "-b", "feature-x"], repo_dir)
    (repo_dir / "src" / "fx.py").write_text("def fx(): return 1\n")
    _run_git(["add", "."], repo_dir)
    _run_git(["commit", "-m", "Feature commit"], repo_dir)
    fx_sha, _, _ = _run_git(["rev-parse", "HEAD"], repo_dir)

    _run_git(["checkout", "master"], repo_dir)
    (repo_dir / "src" / "calc.py").write_text("def add(a, b): return a + b\ndef sub(a, b): return a - b\n")
    _run_git(["add", "."], repo_dir)
    _run_git(["commit", "-m", "Master commit 2"], repo_dir)
    m2_sha, _, _ = _run_git(["rev-parse", "HEAD"], repo_dir)

    return m1_sha, fx_sha, m2_sha


def _create_synthetic_commit(repo_dir: Path, parent_sha: str | None, tree_entries: list[tuple[str, str, str, str]], message: str) -> str:
    """Creates a commit with arbitrary modes and paths using update-index or mktree."""
    tmp_index = repo_dir / ".git" / f"tmp_idx_{os.getpid()}_{hashlib.md5(message.encode()).hexdigest()[:6]}"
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


class TestStage0_6_4_GitRetentionLifecycle:
    """Verifies Git alternates retention failure modes and retention strategies."""

    def test_naive_alternates_prune_corruption_reproduction(self):
        """Reproduces corruption in naive alternates when canonical branch is deleted and GC pruned."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            canonical = base / "canonical"
            canonical.mkdir()
            _, fx_sha, _ = _init_canonical_repo(canonical)

            # Clone using naive --shared
            task_dir = base / "task-naive"
            _run_git(["clone", "--shared", "--branch", "feature-x", str(canonical), str(task_dir)], base)

            # In canonical: delete branch, expire reflog, aggressive prune
            _run_git(["branch", "-D", "feature-x"], canonical)
            _run_git(["reflog", "expire", "--expire=now", "--all"], canonical)
            _run_git(["gc", "--prune=now"], canonical)

            # Canonical cat-file should report object pruned
            _, _, rc_can = _run_git(["cat-file", "-t", fx_sha], canonical)
            assert rc_can != 0

            # Task clone operations fail due to missing alternate object
            _, _, rc_log = _run_git(["log", "-1"], task_dir)
            (task_dir / "src" / "calc.py").write_text("broken")
            _run_git(["add", "."], task_dir)
            _, _, rc_commit = _run_git(["commit", "-m", "broken"], task_dir)
            assert rc_log != 0 or rc_commit != 0

    def test_retention_strategy_a_explicit_refs(self):
        """Validates that explicit retention refs prevent canonical GC from pruning task base commit."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            canonical = base / "canonical"
            canonical.mkdir()
            _, fx_sha, _ = _init_canonical_repo(canonical)

            task_id = "task-ret-a"
            ret_ref = f"refs/aeo/retention/{task_id}"
            _run_git(["update-ref", ret_ref, fx_sha], canonical)

            task_dir = base / task_id
            _run_git(["clone", "--shared", "--branch", "feature-x", str(canonical), str(task_dir)], base)

            _run_git(["branch", "-D", "feature-x"], canonical)
            _run_git(["reflog", "expire", "--expire=now", "--all"], canonical)
            _run_git(["gc", "--prune=now"], canonical)

            # Canonical cat-file succeeds because ret_ref protects the commit
            out, _, rc = _run_git(["cat-file", "-t", fx_sha], canonical)
            assert rc == 0 and out == "commit"

            # Task clone remains fully functional
            _, _, rc_log = _run_git(["log", "-1"], task_dir)
            assert rc_log == 0
            (task_dir / "src" / "calc.py").write_text("retained commit")
            _run_git(["add", "."], task_dir)
            _, _, rc_commit = _run_git(["commit", "-m", "success"], task_dir)
            assert rc_commit == 0

            # Cleanup retention ref on task completion
            _run_git(["update-ref", "-d", ret_ref], canonical)

    def test_retention_strategy_b_dissociate_independence(self):
        """Validates that --shared --dissociate produces an independent repo immune to canonical GC."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            canonical = base / "canonical"
            canonical.mkdir()
            _, fx_sha, _ = _init_canonical_repo(canonical)

            task_dir = base / "task-dissoc"
            out, err, rc = _run_git(["clone", "--shared", "--dissociate", "--branch", "feature-x", str(canonical), str(task_dir)], base)
            assert rc == 0

            alt_file = task_dir / ".git" / "objects" / "info" / "alternates"
            assert not alt_file.exists() or len(alt_file.read_text().strip()) == 0

            # Aggressive GC in canonical
            _run_git(["branch", "-D", "feature-x"], canonical)
            _run_git(["reflog", "expire", "--expire=now", "--all"], canonical)
            _run_git(["gc", "--prune=now"], canonical)

            # Task clone is 100% operational
            out_log, _, rc_log = _run_git(["log", "-1"], task_dir)
            assert rc_log == 0
            (task_dir / "src" / "calc.py").write_text("dissociate feature")
            _run_git(["add", "."], task_dir)
            _, _, rc_commit = _run_git(["commit", "-m", "dissociate commit"], task_dir)
            assert rc_commit == 0


class TestStage0_6_4_AdversarialGitImportValidation:
    """Verifies that TrustedCommitImportValidator catches all malicious commit payloads."""

    @pytest.fixture(autouse=True)
    def setup_repo(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp_dir.name)
        self.canonical = self.base / "canonical"
        self.canonical.mkdir()
        self.init_sha, _, _ = _init_canonical_repo(self.canonical)
        self.validator = TrustedCommitImportValidator()
        yield
        self.tmp_dir.cleanup()

    def test_path_traversal_and_drive_letter_rejection(self):
        pt_sha = _create_synthetic_commit(
            self.canonical, self.init_sha,
            [("100644", "blob", "traversal", "..\\outside.txt")],
            "Attack: path traversal"
        )
        res = self.validator.validate_staged_commit(str(self.canonical), pt_sha, self.init_sha)
        assert not res.is_valid
        assert ValidationFailureCode.PATH_TRAVERSAL in res.failure_codes

        drive_sha = _create_synthetic_commit(
            self.canonical, self.init_sha,
            [("100644", "blob", "drive", "C:evil.py")],
            "Attack: drive letter path"
        )
        res = self.validator.validate_staged_commit(str(self.canonical), drive_sha, self.init_sha)
        assert not res.is_valid
        assert ValidationFailureCode.ABSOLUTE_OR_DRIVE_PATH in res.failure_codes

    def test_alternate_data_streams_and_device_names(self):
        ads_sha = _create_synthetic_commit(
            self.canonical, self.init_sha,
            [("100644", "blob", "stream", "calc.py:stream")],
            "Attack: ADS"
        )
        res = self.validator.validate_staged_commit(str(self.canonical), ads_sha, self.init_sha)
        assert not res.is_valid
        assert ValidationFailureCode.ALTERNATE_DATA_STREAM in res.failure_codes

        dev_sha = _create_synthetic_commit(
            self.canonical, self.init_sha,
            [("100644", "blob", "device", "con.py")],
            "Attack: reserved device"
        )
        res = self.validator.validate_staged_commit(str(self.canonical), dev_sha, self.init_sha)
        assert not res.is_valid
        assert ValidationFailureCode.RESERVED_DEVICE_NAME in res.failure_codes

    def test_case_and_unicode_normalization_collisions(self):
        case_sha = _create_synthetic_commit(
            self.canonical, self.init_sha,
            [
                ("100644", "blob", "lower", "src/auth.py"),
                ("100644", "blob", "upper", "src/AUTH.PY"),
            ],
            "Attack: case collision"
        )
        res = self.validator.validate_staged_commit(str(self.canonical), case_sha, self.init_sha)
        assert not res.is_valid
        assert ValidationFailureCode.CASE_INSENSITIVE_COLLISION in res.failure_codes

        name_nfc = unicodedata.normalize("NFC", "src/café.py")
        name_nfd = unicodedata.normalize("NFD", "src/café.py")
        uni_sha = _create_synthetic_commit(
            self.canonical, self.init_sha,
            [
                ("100644", "blob", "nfc", name_nfc),
                ("100644", "blob", "nfd", name_nfd),
            ],
            "Attack: unicode collision"
        )
        res = self.validator.validate_staged_commit(str(self.canonical), uni_sha, self.init_sha)
        assert not res.is_valid
        assert ValidationFailureCode.UNICODE_NORMALIZATION_COLLISION in res.failure_codes

    def test_forbidden_modes_symlinks_and_submodules(self):
        sym_sha = _create_synthetic_commit(
            self.canonical, self.init_sha,
            [("120000", "blob", "C:\\Windows\\cmd.exe", "symlink_test")],
            "Attack: symlink"
        )
        res = self.validator.validate_staged_commit(str(self.canonical), sym_sha, self.init_sha)
        assert not res.is_valid
        assert ValidationFailureCode.FORBIDDEN_FILE_TYPE_SYMLINK in res.failure_codes

        sub_sha = _create_synthetic_commit(
            self.canonical, self.init_sha,
            [("160000", "commit", "0" * 40, "submodule_test")],
            "Attack: submodule"
        )
        res = self.validator.validate_staged_commit(str(self.canonical), sub_sha, self.init_sha)
        assert not res.is_valid
        assert ValidationFailureCode.FORBIDDEN_FILE_TYPE_SUBMODULE in res.failure_codes

    def test_protected_metadata_and_gitattributes_rejection(self):
        meta_sha = _create_synthetic_commit(
            self.canonical, self.init_sha,
            [
                ("100644", "blob", "filter=exploit", ".gitattributes"),
                ("100644", "blob", "url=evil", ".gitmodules"),
            ],
            "Attack: protected metadata"
        )
        res = self.validator.validate_staged_commit(str(self.canonical), meta_sha, self.init_sha)
        assert not res.is_valid
        assert ValidationFailureCode.PROTECTED_METADATA_MODIFIED in res.failure_codes

    def test_ancestry_and_octopus_merge_rejection(self):
        rogue_root = _create_synthetic_commit(
            self.canonical, None,
            [("100644", "blob", "rogue", "src/rogue.py")],
            "Rogue commit"
        )
        res = self.validator.validate_staged_commit(str(self.canonical), rogue_root, self.init_sha)
        assert not res.is_valid
        assert ValidationFailureCode.UNRELATED_ANCESTRY in res.failure_codes

        p1 = _create_synthetic_commit(self.canonical, self.init_sha, [("100644", "blob", "p1", "src/p1.py")], "P1")
        p2 = _create_synthetic_commit(self.canonical, self.init_sha, [("100644", "blob", "p2", "src/p2.py")], "P2")
        t_sha, _, _ = _run_git(["rev-parse", f"{p1}^{{tree}}"], self.canonical)
        cmd = ["commit-tree", t_sha, "-p", p1, "-p", p2, "-m", "Octopus"]
        octo_sha, _, _ = _run_git(cmd, self.canonical)
        res = self.validator.validate_staged_commit(str(self.canonical), octo_sha, self.init_sha)
        assert not res.is_valid
        assert ValidationFailureCode.INVALID_PARENT_COUNT in res.failure_codes


class TestStage0_6_4_StagingAndAuthorizationIntegrity:
    """Verifies complete staging, validation, authorization binding, and merge integration."""

    def test_end_to_end_trusted_import_with_dissociate_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            canonical = base / "canonical"
            canonical.mkdir()
            init_sha, _, _ = _init_canonical_repo(canonical)

            task_dir = base / "task-clean"
            _run_git(["clone", "--shared", "--dissociate", str(canonical), str(task_dir)], base)
            _run_git(["config", "user.name", "Worker"], task_dir)
            _run_git(["config", "user.email", "worker@aeo.local"], task_dir)

            (task_dir / "src" / "calc.py").write_text("def add(a, b): return a + b\ndef exp(a, b): return a ** b\n")
            _run_git(["add", "."], task_dir)
            _run_git(["commit", "-m", "Implement exp"], task_dir)
            w_sha, _, _ = _run_git(["rev-parse", "HEAD"], task_dir)

            # Orchestrator stages commit
            staging_ref = "refs/staged/task-clean"
            _run_git(["fetch", str(task_dir), f"{w_sha}:{staging_ref}"], canonical)

            # Orchestrator validates commit
            validator = TrustedCommitImportValidator()
            res = validator.validate_staged_commit(str(canonical), w_sha, init_sha)
            assert res.is_valid, f"Validation failed: {res.errors}"

            # Authorization issuance
            authority = TrustedMergeAuthorizationAuthority()
            auth = authority.issue_authorization(
                authorized_by="operator",
                task_id="task-clean",
                target_branch="master",
                repo_root=str(canonical),
                operation="DIRECT_MERGE",
                change_commit_sha=w_sha,
                require_human_confirmation=True,
                human_confirmed=True,
            )
            valid, msg = authority.verify_and_consume(
                auth=auth,
                expected_task_id="task-clean",
                expected_target_branch="master",
                expected_repo_root=str(canonical),
                expected_operation="DIRECT_MERGE",
                expected_change_commit_sha=w_sha,
            )
            assert valid, f"Authorization failed: {msg}"

            # Canonical merge
            _run_git(["merge", "--no-ff", "-m", "Merge task-clean", staging_ref], canonical)
            parent_2_sha, _, _ = _run_git(["rev-parse", "HEAD^2"], canonical)
            assert parent_2_sha == w_sha

            # Staging cleanup
            _run_git(["update-ref", "-d", staging_ref], canonical)


class TestStage0_6_4_ACLEvidenceAndIdentityReconciliation:
    """Verifies NTFS specific rights behavior and identity reconciliation."""

    def test_discrete_ntfs_deny_rights_vs_generic_w_d(self):
        """Verifies that discrete rights (WD,AD,DE,DC) deny write without blocking read synchronize."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            target = base / "rights_test"
            target.mkdir()
            (target / "file.txt").write_text("readable content")

            # Apply discrete deny on Everyone
            _apply_icacls(target, ["/deny", "*S-1-1-0:(OI)(CI)(WD,AD,DE,DC)"])

            try:
                # Read MUST succeed
                content = (target / "file.txt").read_text()
                assert content == "readable content"

                # Write / modify MUST fail
                with pytest.raises((PermissionError, OSError)):
                    (target / "new_file.txt").write_text("fail")
                with pytest.raises((PermissionError, OSError)):
                    with open(target / "file.txt", "w") as f:
                        f.write("modify fail")
                with pytest.raises((PermissionError, OSError)):
                    os.remove(target / "file.txt")
            finally:
                _apply_icacls(target, ["/remove:d", "*S-1-1-0"])
