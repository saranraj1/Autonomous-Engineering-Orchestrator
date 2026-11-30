"""
Isolated Git Import Quarantine for Autonomous Engineering Orchestrator (AEO).

Guarantees:
1. Untrusted Git objects are ingested strictly into an isolated temporary quarantine
   repository outside canonical Git storage.
2. Quota enforcement: explicit limits on object count, payload byte size, and execution timeout.
3. Strict integrity and structure validation: git fsck --full --strict, tree validation,
   path sanitization, Windows ADS/device-name protection, single-parent ancestry check.
4. Cryptographic authorization gate: untrusted objects cannot enter canonical storage
   or references until a verified DirectMergeAuthorization token is consumed.
5. Fail-closed cleanup: any rejection or interruption cleans up quarantine storage immediately,
   leaving canonical object database and references 100% untouched.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import uuid
import hashlib
import sys
from pathlib import Path
from typing import Any, Tuple

from src.policies.confinement import get_sanitized_git_env
from src.policies.job_object import WindowsJobObject
from src.worktree.authority import TrustedMergeAuthorizationAuthority
from src.worktree.import_validator import TrustedCommitImportValidator, ValidationFailureCode
from src.worktree.models import DirectMergeAuthorization


def safe_rmtree(target_path: Path | str) -> None:
    """Removes a directory tree safely on Windows by stripping read-only attributes on Git objects."""
    def _handle_remove_readonly(func, path, exc_info):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except Exception:
            pass

    if os.path.exists(target_path):
        shutil.rmtree(target_path, onerror=_handle_remove_readonly)


def is_symlink_or_reparse(path: Path | str) -> bool:
    """Detects whether a path is a symbolic link or Windows reparse point (junction)."""
    p = Path(path)
    if p.is_symlink():
        return True
    if sys.platform == "win32":
        try:
            st = os.lstat(str(p))
            if getattr(st, "st_file_attributes", 0) & 0x00000400:  # FILE_ATTRIBUTE_REPARSE_POINT
                return True
        except Exception:
            pass
    return False


def get_worker_objects_dir(worker_repo: str | Path) -> Path | None:
    """Locates the .git/objects directory of a worker repository if present."""
    w = Path(worker_repo).resolve()
    candidates = [
        w / ".git" / "objects",
        w / "objects",
    ]
    gitfile = w / ".git"
    if gitfile.is_file():
        try:
            content = gitfile.read_text(encoding="utf-8").strip()
            if content.startswith("gitdir:"):
                raw_g = content.split("gitdir:", 1)[1].strip()
                g = (w / raw_g).resolve()
                candidates.insert(0, g / "objects")
                c = g / "commondir"
                if c.exists():
                    raw_c = c.read_text(encoding="utf-8").strip()
                    candidates.insert(0, (g / raw_c).resolve() / "objects")
        except Exception:
            pass
    for cand in candidates:
        if cand.exists() and cand.is_dir():
            return cand
    return None


def get_worker_alternates_path(worker_repo: str | Path) -> Path | None:
    """Locates the .git/objects/info/alternates file of a worker repository if present."""
    w = Path(worker_repo).resolve()
    candidates = [
        w / ".git" / "objects" / "info" / "alternates",
        w / "objects" / "info" / "alternates",
    ]
    gitfile = w / ".git"
    if gitfile.is_file():
        try:
            content = gitfile.read_text(encoding="utf-8").strip()
            if content.startswith("gitdir:"):
                raw_g = content.split("gitdir:", 1)[1].strip()
                g = (w / raw_g).resolve()
                candidates.insert(0, g / "objects" / "info" / "alternates")
                c = g / "commondir"
                if c.exists():
                    raw_c = c.read_text(encoding="utf-8").strip()
                    candidates.insert(0, (g / raw_c).resolve() / "objects" / "info" / "alternates")
        except Exception:
            pass

    for cand in candidates:
        if cand.exists():
            return cand
    return None


def validate_source_repository_alternates(
    source_repo: str | Path,
    authorized_canonical_repo: str | Path,
) -> tuple[bool, str, list[str]]:
    """Strict pre-ingestion validation of a worker repository's alternate-object configuration.
    
    Guarantees:
    1. Inspection occurs strictly BEFORE any Git command is executed against the worker repository.
    2. Rejects unexpected absolute or relative alternate paths.
    3. Rejects UNC/network paths and drive letter mismatches.
    4. Rejects traversal components (..).
    5. Disallows nested or chained alternates references.
    6. Verifies that permitted paths resolve exclusively to the authorized canonical object store.
    7. Accepts self-contained repositories with zero alternates.
    """
    source_path = Path(source_repo).resolve()
    canonical_path = Path(authorized_canonical_repo).resolve()

    alts_file = get_worker_alternates_path(source_path)
    if alts_file is None:
        return True, "Source repository is self-contained with no alternate object store references.", []

    # Check file size limit
    try:
        fsize = alts_file.stat().st_size
        if fsize > 4096:
            return False, f"Source alternates file exceeds maximum allowed size (4096 bytes): {fsize} bytes", []
    except OSError as e:
        return False, f"Failed to stat source alternates file: {e}", []

    # Read and parse file
    try:
        raw_bytes = alts_file.read_bytes()
        if b"\x00" in raw_bytes:
            return False, "Source alternates file contains invalid null byte (malformed/binary)", []
        content = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return False, "Source alternates file contains invalid non-UTF-8 bytes (malformed)", []
    except Exception as e:
        return False, f"Failed to read source alternates file: {e}", []

    # Resolve authorized canonical object stores
    authorized_canonical_objs = [
        (canonical_path / ".git" / "objects").resolve(),
        (canonical_path / "objects").resolve(),
    ]
    canonical_git = canonical_path / ".git"
    if canonical_git.exists() and canonical_git.is_file():
        try:
            c_content = canonical_git.read_text(encoding="utf-8").strip()
            if c_content.startswith("gitdir:"):
                c_gitdir = (canonical_path / c_content.split("gitdir:", 1)[1].strip()).resolve()
                authorized_canonical_objs.append((c_gitdir / "objects").resolve())
                c_common = c_gitdir / "commondir"
                if c_common.exists():
                    c_cpath = (c_gitdir / c_common.read_text(encoding="utf-8").strip()).resolve()
                    authorized_canonical_objs.append((c_cpath / "objects").resolve())
        except Exception:
            pass

    authorized_canon_realpaths = {os.path.realpath(str(p)).lower() for p in authorized_canonical_objs}

    # Verify canonical object store itself has NO alternates (no chaining/nesting)
    for auth_obj in authorized_canonical_objs:
        nested_alts = auth_obj / "info" / "alternates"
        if nested_alts.exists():
            return False, f"Canonical object store '{auth_obj}' contains a nested alternates file; chained alternates strictly prohibited.", []

    discovered_paths: list[str] = []
    lines = [l.strip() for l in content.splitlines() if l.strip() and not l.strip().startswith("#")]

    if not lines:
        return True, "Source alternates file is empty (no active alternates).", []

    for line in lines:
        discovered_paths.append(line)
        # Check for forbidden patterns
        # 1. UNC / network paths
        if line.startswith(("\\\\", "//", "\\?\\UNC\\")):
            return False, f"Pre-fetch rejection: UNC or network alternate path prohibited: '{line}'", discovered_paths
        
        # 2. Check for traversal tokens '..'
        norm_forward = line.replace("\\", "/")
        if ".." in norm_forward.split("/"):
            return False, f"Pre-fetch rejection: Directory traversal in alternate path prohibited: '{line}'", discovered_paths

        # 3. Resolve path against source repository object dir
        try:
            line_path = Path(line)
            if not line_path.is_absolute():
                resolved_target = (alts_file.parent.parent / line_path).resolve()
            else:
                resolved_target = line_path.resolve()
        except Exception as e:
            return False, f"Pre-fetch rejection: Failed to resolve alternate path '{line}': {e}", discovered_paths

        resolved_target_realpath = os.path.realpath(str(resolved_target)).lower()

        # 4. Strict match against authorized canonical object directories
        if resolved_target_realpath not in authorized_canon_realpaths:
            return False, f"Pre-fetch rejection: Untrusted external alternate detected: '{line}' (resolves to '{resolved_target}')", discovered_paths

        # 5. Check if the alternate target has its OWN nested alternates file
        sub_alts = resolved_target / "info" / "alternates"
        if sub_alts.exists():
            return False, f"Pre-fetch rejection: Nested alternate reference detected inside '{resolved_target}'", discovered_paths

    return True, "Source repository alternates verified strictly authorized.", discovered_paths


class IsolatedGitImportQuarantine:
    """Manages isolated import quarantine storage and multi-stage validation."""

    def __init__(
        self,
        canonical_repo: str | Path,
        task_id: str,
        quota_bytes: int = 50 * 1024 * 1024,  # 50 MB total quota
        max_object_count: int = 500,          # max 500 objects
        command_timeout_seconds: float = 20.0,
        quarantine_root: str | Path | None = None,
        max_job_memory_bytes: int = 512 * 1024 * 1024,
        max_active_processes: int = 16,
    ):
        self.canonical_repo = Path(canonical_repo).resolve()
        self.task_id = task_id
        self.quota_bytes = quota_bytes
        self.max_object_count = max_object_count
        self.command_timeout = command_timeout_seconds
        self.quarantine_root = Path(quarantine_root).resolve() if quarantine_root else None
        self.max_job_memory_bytes = max_job_memory_bytes
        self.max_active_processes = max_active_processes
        
        self._temp_dir: tempfile.TemporaryDirectory | None = None
        self.quarantine_dir: Path | None = None
        self._cleaned_up = False
        self._job: WindowsJobObject | None = None
        self.last_metrics: dict[str, Any] = {}

    @property
    def job_object(self) -> WindowsJobObject | None:
        """Provides access to the Win32 Job Object containment controller."""
        if self._job is None and sys.platform == "win32":
            self._job = WindowsJobObject(
                kill_on_close=True,
                max_memory_bytes=self.max_job_memory_bytes,
                active_process_limit=self.max_active_processes,
            )
        return self._job

    def __enter__(self) -> "IsolatedGitImportQuarantine":
        self.initialize()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.cleanup()

    def initialize(self) -> Path:
        """Initializes the isolated bare quarantine repository with read-only alternates to canonical."""
        if sys.platform == "win32" and self._job is None:
            self._job = WindowsJobObject(
                kill_on_close=True,
                max_memory_bytes=self.max_job_memory_bytes,
                active_process_limit=self.max_active_processes,
            )

        if self.quarantine_root:
            q_id = f"quarantine_{self.task_id}_{uuid.uuid4().hex[:8]}"
            self.quarantine_dir = self.quarantine_root / q_id
            self.quarantine_dir.mkdir(parents=True, exist_ok=True)
        else:
            self._temp_dir = tempfile.TemporaryDirectory(prefix=f"aeo_quarantine_{self.task_id}_")
            self.quarantine_dir = Path(self._temp_dir.name)

        # Initialize bare repository
        self._run_git(["init", "--bare"], cwd=self.quarantine_dir)

        # Configure read-only alternates to canonical object store
        # This allows quarantine to resolve base commits without copying canonical history,
        # while canonical repository has ZERO knowledge of or reference to quarantine.
        canonical_objects = self.canonical_repo / ".git" / "objects"
        if not canonical_objects.exists():
            canonical_objects = self.canonical_repo / "objects"

        if canonical_objects.exists():
            alts_file = self.quarantine_dir / "objects" / "info" / "alternates"
            alts_file.parent.mkdir(parents=True, exist_ok=True)
            # Use forward slashes for Git alternates file
            alts_file.write_text(str(canonical_objects).replace("\\", "/") + "\n", encoding="utf-8")

        self._cleaned_up = False
        return self.quarantine_dir

    def _run_git(self, cmd: list[str], cwd: Path) -> tuple[str, str, int]:
        env = get_sanitized_git_env()
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_CONFIG_GLOBAL"] = os.devnull
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GIT_ASKPASS"] = "echo"
        env["GIT_SSH_COMMAND"] = "false"
        env["GIT_ALLOW_PROTOCOL"] = "file"
        for forbidden_var in (
            "GIT_DIR",
            "GIT_WORK_TREE",
            "GIT_INDEX_FILE",
            "GIT_OBJECT_DIRECTORY",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES",
            "GIT_EXTERNAL_DIFF",
            "GIT_EXEC_PATH",
        ):
            env.pop(forbidden_var, None)

        hardened_flags = [
            "-c", "core.hooksPath=/dev/null",
            "-c", "credential.helper=",
            "-c", "core.fsmonitor=false",
            "-c", "uploadpack.packObjectsHook=",
            "-c", "filter.lfs.smudge=",
            "-c", "filter.lfs.clean=",
            "-c", "filter.lfs.process=",
            "-c", "filter.lfs.required=false",
            "-c", "diff.external=",
            "-c", "protocol.file.allow=always",
            "-c", "core.pager=cat",
            "-c", "core.editor=true",
        ]
        proc = None
        creationflags = 0
        if self._job and sys.platform == "win32":
            creationflags = 0x00000004  # CREATE_SUSPENDED
        try:
            proc = subprocess.Popen(
                ["git"] + hardened_flags + cmd,
                cwd=str(cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
                creationflags=creationflags,
            )
            if self._job and sys.platform == "win32" and proc and hasattr(proc, "_handle"):
                h_proc = int(proc._handle)
                self._job.assign_handle(h_proc)
                self._job.resume_process(h_proc)
            elif self._job and proc.pid:
                self._job.assign_pid(proc.pid)

            out, err = proc.communicate(timeout=self.command_timeout)

            if self._job:
                acct = self._job.query_accounting_info()
                if acct:
                    self.last_metrics.update(acct)

            return out.strip(), err.strip(), proc.returncode
        except subprocess.TimeoutExpired:
            if proc:
                try:
                    proc.kill()
                except Exception:
                    pass
            if self._job:
                self._job.terminate_all(124)
            return "", f"Git command timed out after {self.command_timeout}s", 124
        except Exception as e:
            if proc:
                try:
                    proc.kill()
                except Exception:
                    pass
            if self._job:
                self._job.terminate_all(1)
            return "", f"Git execution error: {e}", 1

    def _check_quarantine_quota(self) -> tuple[bool, str]:
        """Calculates total loose and packed objects and disk size in quarantine storage."""
        if not self.quarantine_dir or not self.quarantine_dir.exists():
            return False, "Quarantine directory does not exist"

        objects_dir = self.quarantine_dir / "objects"
        if not objects_dir.exists():
            return True, "No objects yet"

        total_bytes = 0
        total_objects = 0

        # Scan quarantine objects excluding the alternates file
        for root, dirs, files in os.walk(objects_dir):
            for f in files:
                fpath = Path(root) / f
                if f == "alternates":
                    continue
                try:
                    total_bytes += fpath.stat().st_size
                    total_objects += 1
                except OSError:
                    pass

        # Also count packed objects if present
        out, _, code = self._run_git(["count-objects", "-v"], cwd=self.quarantine_dir)
        if code == 0:
            for line in out.splitlines():
                if line.startswith("in-pack:"):
                    try:
                        total_objects += int(line.split(":", 1)[1].strip())
                    except ValueError:
                        pass

        if total_bytes > self.quota_bytes:
            return False, f"Quarantine disk quota exceeded: {total_bytes} bytes > {self.quota_bytes} bytes limit"

        if total_objects > self.max_object_count:
            return False, f"Quarantine object count limit exceeded: {total_objects} objects > {self.max_object_count} limit"

        return True, "Quota verified"

    def _create_immutable_staging_source(
        self,
        worker_path: Path,
        worker_commit_sha: str,
    ) -> tuple[Path, tempfile.TemporaryDirectory]:
        """Creates a private, immutable staging snapshot of the worker repository objects.

        Guarantees that git upload-pack runs against an orchestrator-controlled staging
        repository with a strictly enforced canonical alternates file, completely immune
        to concurrent replacement-and-restore or symlink race attacks against the worker repo.
        """
        staging_temp = tempfile.TemporaryDirectory(prefix=f"aeo_src_stage_{self.task_id}_")
        staging_path = Path(staging_temp.name)

        # 1. Initialize bare repository for staging
        self._run_git(["init", "--bare"], cwd=staging_path)

        # 2. Write trusted alternates pointing ONLY to canonical repository objects (LF only)
        canonical_objects = self.canonical_repo / ".git" / "objects"
        if not canonical_objects.exists():
            canonical_objects = self.canonical_repo / "objects"

        if canonical_objects.exists():
            alts_file = staging_path / "objects" / "info" / "alternates"
            alts_file.parent.mkdir(parents=True, exist_ok=True)
            alts_content = (str(canonical_objects).replace("\\", "/") + "\n").encode("utf-8")
            alts_file.write_bytes(alts_content)

        # 3. Locate worker objects directory
        worker_objs = get_worker_objects_dir(worker_path)
        if worker_objs and worker_objs.exists():
            if is_symlink_or_reparse(worker_objs):
                staging_temp.cleanup()
                raise PermissionError("Worker objects directory is a symbolic link or reparse point.")

            for item in worker_objs.iterdir():
                if is_symlink_or_reparse(item):
                    staging_temp.cleanup()
                    raise PermissionError(f"Symlink or reparse point detected in worker objects: {item.name}")

                if item.is_dir():
                    # Strictly DO NOT copy worker info directory or alternates!
                    if item.name == "info":
                        continue
                    elif item.name == "pack":
                        target_pack = staging_path / "objects" / "pack"
                        target_pack.mkdir(parents=True, exist_ok=True)
                        for pf in item.iterdir():
                            if is_symlink_or_reparse(pf):
                                staging_temp.cleanup()
                                raise PermissionError(f"Symlink or reparse point detected in pack dir: {pf.name}")
                            shutil.copy2(pf, target_pack / pf.name)
                    elif len(item.name) == 2 and all(c in "0123456789abcdefABCDEF" for c in item.name):
                        target_loose = staging_path / "objects" / item.name
                        target_loose.mkdir(parents=True, exist_ok=True)
                        for lf in item.iterdir():
                            if is_symlink_or_reparse(lf):
                                staging_temp.cleanup()
                                raise PermissionError(f"Symlink or reparse point detected in loose object: {lf.name}")
                            shutil.copy2(lf, target_loose / lf.name)

        # 4. Point a staging reference to worker_commit_sha
        ref_file = staging_path / "refs" / "heads" / "worker_submission"
        ref_file.parent.mkdir(parents=True, exist_ok=True)
        ref_file.write_bytes((worker_commit_sha + "\n").encode("utf-8"))

        return staging_path, staging_temp

    def fetch_untrusted_submission(
        self,
        worker_repo: str | Path,
        worker_commit_sha: str,
    ) -> tuple[bool, str]:
        """Fetches worker commit strictly into quarantine storage outside canonical repository."""
        if not self.quarantine_dir or not self.quarantine_dir.exists():
            return False, "Quarantine storage not initialized"

        worker_path = Path(worker_repo).resolve()
        if not worker_path.exists():
            return False, f"Worker repository '{worker_repo}' not found"

        # 0. STRICT PRE-FETCH SOURCE ALTERNATES VALIDATION
        # Inspection happens strictly BEFORE any Git command is executed against the worker repository.
        ok_alts, alts_msg, _ = validate_source_repository_alternates(worker_path, self.canonical_repo)
        if not ok_alts:
            self.cleanup()
            return False, f"Submission rejected by pre-fetch alternates check: {alts_msg}"

        # Capture alternates file pre-hash to detect race tampering during ingestion
        worker_alts_path = get_worker_alternates_path(worker_path)
        pre_alts_hash = None
        if worker_alts_path and worker_alts_path.exists():
            try:
                pre_alts_hash = hashlib.sha256(worker_alts_path.read_bytes()).hexdigest()
            except Exception:
                pass

        # 0a. Ingest from an immutable staging snapshot of the source repository (Approach 1)
        # This completely decouples Git upload-pack from worker_path's alternates file.
        staging_temp: tempfile.TemporaryDirectory | None = None
        try:
            staging_path, staging_temp = self._create_immutable_staging_source(worker_path, worker_commit_sha)
            # Fetch candidate commit from the immutable staging repository into quarantine
            out, err, code = self._run_git(["fetch", str(staging_path), worker_commit_sha], cwd=self.quarantine_dir)
        except Exception as e:
            if staging_temp:
                try:
                    staging_temp.cleanup()
                except Exception:
                    pass
            self.cleanup()
            return False, f"Failed to stage source repository for ingestion: {e}"
        finally:
            if staging_temp:
                try:
                    staging_temp.cleanup()
                except Exception:
                    pass

        if code != 0:
            self.cleanup()
            return False, f"Failed to fetch commit into quarantine: {err or out}"

        # 0b. Post-fetch tampering detection: ensure worker alternates was not modified during ingestion
        if worker_alts_path is not None:
            if not worker_alts_path.exists():
                self.cleanup()
                return False, "Submission rejected: Worker alternates file was removed during ingestion (tampering detected)."
            try:
                post_alts_hash = hashlib.sha256(worker_alts_path.read_bytes()).hexdigest()
                if post_alts_hash != pre_alts_hash:
                    self.cleanup()
                    return False, "Submission rejected: Worker alternates file was modified during ingestion (tampering detected)."
            except Exception as e:
                self.cleanup()
                return False, f"Failed to verify post-fetch alternates integrity: {e}"
        else:
            # Alternates file was absent before fetch: ensure it wasn't created during fetch
            check_created = get_worker_alternates_path(worker_path)
            if check_created and check_created.exists():
                self.cleanup()
                return False, "Submission rejected: Worker alternates file was introduced during ingestion (tampering detected)."

        # 1. Enforce quota limits immediately after fetch
        quota_ok, quota_msg = self._check_quarantine_quota()
        if not quota_ok:
            self.cleanup()
            return False, f"Submission rejected by quarantine quota: {quota_msg}"

        # 2. Strict Git object integrity verification (git fsck)
        fsck_out, fsck_err, fsck_code = self._run_git(["fsck", "--full", "--strict"], cwd=self.quarantine_dir)
        if fsck_code != 0:
            self.cleanup()
            return False, f"Corrupt or malformed Git object detected in quarantine: {fsck_err or fsck_out}"

        # 3. Verify quarantine alternates file has not been tampered with or appended to
        alts_file = self.quarantine_dir / "objects" / "info" / "alternates"
        canonical_objects = self.canonical_repo / ".git" / "objects"
        if not canonical_objects.exists():
            canonical_objects = self.canonical_repo / "objects"
        canonical_objects_str = str(canonical_objects).replace("\\", "/")
        if alts_file.exists():
            try:
                lines = [l.strip() for l in alts_file.read_text(encoding="utf-8").splitlines() if l.strip()]
                for line in lines:
                    norm_line = line.replace("\\", "/")
                    if norm_line != canonical_objects_str:
                        self.cleanup()
                        return False, f"Untrusted alternate object reference detected in quarantine: '{line}'"
            except Exception as e:
                self.cleanup()
                return False, f"Failed to verify quarantine alternates file: {e}"

        return True, "Untrusted submission successfully quarantined and object integrity verified."

    def validate_quarantine_submission(
        self,
        worker_commit_sha: str,
        expected_base_sha: str,
        max_blob_size: int = 10 * 1024 * 1024,
        max_tree_depth: int = 32,
    ) -> tuple[bool, str, ValidationFailureCode | None]:
        """Validates commit tree, paths, modes, collisions, and ancestry entirely inside quarantine."""
        if not self.quarantine_dir or not self.quarantine_dir.exists():
            return False, "Quarantine storage not initialized", ValidationFailureCode.COMMIT_NOT_FOUND

        validator = TrustedCommitImportValidator(
            max_blob_bytes=max_blob_size,
            max_tree_depth=max_tree_depth,
        )

        val_res = validator.validate_staged_commit(
            repo_root=str(self.quarantine_dir),
            staged_commit_sha=worker_commit_sha,
            expected_base_sha=expected_base_sha,
        )

        if not val_res.is_valid:
            err_msg = "; ".join(val_res.errors) if val_res.errors else "Validation failed"
            fail_code = val_res.failure_codes[0] if val_res.failure_codes else None
            return False, err_msg, fail_code

        # Verify ancestry explicitly against expected_base_sha
        if expected_base_sha:
            _, _, anc_code = self._run_git(
                ["merge-base", "--is-ancestor", expected_base_sha, worker_commit_sha],
                cwd=self.quarantine_dir,
            )
            if anc_code != 0:
                return (
                    False,
                    f"Commit '{worker_commit_sha}' does not descend from authorized base '{expected_base_sha}'",
                    ValidationFailureCode.UNRELATED_ANCESTRY,
                )

        return True, "Commit validation passed in quarantine", None

    def import_to_canonical(
        self,
        worker_commit_sha: str,
        target_staging_ref: str,
        authorization: DirectMergeAuthorization,
        authority: TrustedMergeAuthorizationAuthority,
        expected_target_branch: str = "master",
        expected_base_sha: str = "",
        expected_target_head: str = "",
        expected_policy_version: str = "1.0",
    ) -> tuple[bool, str]:
        """Imports the validated commit into canonical storage ONLY upon verified cryptographic authorization."""
        if not self.quarantine_dir or not self.quarantine_dir.exists():
            return False, "Quarantine storage not initialized"

        # 1. Cryptographically verify and consume authorization token FIRST
        valid_auth, auth_reason = authority.verify_and_consume(
            auth=authorization,
            expected_task_id=self.task_id,
            expected_target_branch=expected_target_branch,
            expected_repo_root=str(self.canonical_repo),
            expected_operation="DIRECT_MERGE",
            expected_change_commit_sha=worker_commit_sha,
            expected_base_commit_sha=expected_base_sha,
            expected_target_head=expected_target_head,
            expected_policy_version=expected_policy_version,
        )

        if not valid_auth:
            return False, f"Import rejected: {auth_reason}"

        # 2. Only after authorization is proven valid: fetch from quarantine into canonical
        refspec = f"{worker_commit_sha}:{target_staging_ref}"
        out, err, code = self._run_git(
            ["fetch", str(self.quarantine_dir), refspec],
            cwd=self.canonical_repo,
        )

        if code != 0:
            return False, f"Canonical import fetch failed: {err or out}"

        return True, f"Commit {worker_commit_sha} successfully imported to canonical staging reference '{target_staging_ref}'."

    def cleanup(self) -> None:
        """Destroys quarantine directory and removes temporary storage."""
        if self._cleaned_up:
            return
        if self._job:
            try:
                self._job.close()
            except Exception:
                pass
            self._job = None
        if self.quarantine_dir and self.quarantine_dir.exists():
            safe_rmtree(self.quarantine_dir)
        if self._temp_dir:
            try:
                self._temp_dir.cleanup()
            except Exception:
                pass
            self._temp_dir = None
        self._cleaned_up = True
