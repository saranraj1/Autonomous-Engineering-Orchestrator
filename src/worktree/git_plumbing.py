"""Isolated Git Quarantine Plumbing & Ingestion Engine (Stage 0.6.24).

Implements safe, disconnected Git object ingestion for verified candidate artifacts:
1. Pure plumbing operations: git hash-object -w, git mktree -z, git commit-tree.
2. ZERO worktree checkout: operations take place strictly inside a bare quarantine repository (git init --bare).
3. Canonical repository protection: canonical Git storage (.git/objects) and references (refs/heads/*)
   are NEVER accessed, mutated, or promoted by quarantine operations.
4. Structural verification: validates blob hashes, constructs hierarchical trees bottom-up,
   and verifies repository integrity via `git fsck --full --strict`.
5. Environment confinement: runs git commands with stripped environments
   (GIT_CONFIG_NOSYSTEM=1, GIT_CONFIG_GLOBAL='', stripped hooks).
"""

from __future__ import annotations

import collections
import hashlib
import os
import shutil
import stat
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from src.policies.confinement import get_sanitized_git_env


# --- Error Hierarchy ---

class QuarantineGitError(Exception):
    """Base exception for Git quarantine plumbing failures."""


class MalformedObjectError(QuarantineGitError):
    """Raised when an object hash, header, or payload is corrupt."""


class MissingReferencedObjectError(QuarantineGitError):
    """Raised when a tree or commit references an object missing from quarantine."""


class InvalidTreeStructureError(QuarantineGitError):
    """Raised when duplicate paths or invalid modes are encountered during tree synthesis."""


class QuarantineFsckError(QuarantineGitError):
    """Raised when git fsck detects repository corruption or dangling invariant failures."""


class CanonicalIsolationViolationError(QuarantineGitError):
    """Raised if an operation attempts to touch the canonical Git repository."""


@dataclass
class QuarantineImportResult:
    """Detailed result of isolated quarantine Git ingestion."""
    quarantine_repo_path: Path
    task_id: str
    attempt_id: str | int
    tree_sha: str
    commit_sha: str
    blob_manifest: dict[str, str]  # rel_path -> blob_sha
    is_valid: bool
    fsck_output: str
    parent_commit: Optional[str] = None


class QuarantineGitImporter:
    """Manages isolated Git quarantine repositories and pure plumbing object ingestion."""

    def __init__(self, quarantine_base_dir: Path | str):
        self.quarantine_base_dir = Path(quarantine_base_dir).resolve()
        self.quarantine_base_dir.mkdir(parents=True, exist_ok=True)

    def _get_clean_env(self, git_dir: Path) -> dict[str, str]:
        """Constructs a hardened, isolated environment for Git plumbing commands."""
        base_env = get_sanitized_git_env()
        # Use '.' combined with cwd=repo_path so GIT_DIR never exceeds Windows env/git path limits
        base_env["GIT_DIR"] = "."
        base_env["GIT_CONFIG_NOSYSTEM"] = "1"
        base_env["GIT_CONFIG_GLOBAL"] = os.devnull
        base_env["GIT_CONFIG_SYSTEM"] = os.devnull
        base_env["GIT_AUTHOR_NAME"] = "AEO Quarantine Importer"
        base_env["GIT_AUTHOR_EMAIL"] = "quarantine@aeo.local"
        base_env["GIT_COMMITTER_NAME"] = "AEO Quarantine Importer"
        base_env["GIT_COMMITTER_EMAIL"] = "quarantine@aeo.local"
        # Prevent any worktree interaction
        base_env.pop("GIT_WORK_TREE", None)
        return base_env

    def init_quarantine_repo(self, task_id: str, attempt_id: Optional[str | int] = None) -> Path:
        """Initializes an isolated bare Git repository for a specific task (and optional attempt)."""
        suffix = f"_att_{attempt_id}" if attempt_id is not None else ""
        repo_path = self.quarantine_base_dir / f"quarantine_{task_id}{suffix}.git"
        if os.name == "nt" and len(str(repo_path)) > 175:
            short_digest = hashlib.sha256(f"{task_id}{suffix}".encode("utf-8")).hexdigest()[:12]
            repo_path = self.quarantine_base_dir / f"q_{short_digest}.git"
        if repo_path.exists():
            self._safe_rmtree(repo_path)

        repo_path.mkdir(parents=True, exist_ok=True)
        env = self._get_clean_env(repo_path)

        cmd = ["git", "-c", "core.longpaths=true", "init", "--bare", "."]
        proc = subprocess.run(cmd, cwd=str(repo_path), env=env, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise QuarantineGitError(f"Failed to initialize bare quarantine repository: {proc.stderr}")

        subprocess.run(
            ["git", "config", "core.longpaths", "true"],
            cwd=str(repo_path),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        return repo_path

    def import_blob_bytes(self, repo_path: Path, data: bytes) -> str:
        """Writes raw artifact bytes as a Git blob object into the quarantine repository."""
        env = self._get_clean_env(repo_path)
        cmd = ["git", "-c", "core.longpaths=true", "hash-object", "-w", "--stdin"]

        proc = subprocess.run(cmd, cwd=str(repo_path), env=env, input=data, capture_output=True, check=False)
        if proc.returncode != 0:
            raise MalformedObjectError(f"Failed to write blob object: {proc.stderr.decode('utf-8', errors='replace')}")

        blob_sha = proc.stdout.decode("utf-8").strip()
        if len(blob_sha) != 40:
            raise MalformedObjectError(f"Invalid blob SHA returned by git hash-object: '{blob_sha}'")

        # Validate computed Git SHA-1
        expected_sha = hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\x00" + data).hexdigest()
        if blob_sha.lower() != expected_sha.lower():
            raise MalformedObjectError(
                f"Blob SHA mismatch: git produced {blob_sha}, expected {expected_sha}"
            )

        return blob_sha

    def _synthesize_tree_node(
        self,
        repo_path: Path,
        tree_node: dict,
    ) -> str:
        """Recursively writes subtrees and returns the root tree SHA."""
        mktree_lines = []

        # 1. Process subtrees first (bottom-up recursion)
        subdirs = tree_node.get("_dirs", {})
        for dirname, subtree_content in subdirs.items():
            subtree_sha = self._synthesize_tree_node(repo_path, subtree_content)
            mktree_lines.append(f"040000 tree {subtree_sha}\t{dirname}\0")

        # 2. Process file blobs
        files = tree_node.get("_files", {})
        for filename, blob_sha in files.items():
            mktree_lines.append(f"100644 blob {blob_sha}\t{filename}\0")

        raw_input = "".join(mktree_lines).encode("utf-8")
        env = self._get_clean_env(repo_path)

        cmd = ["git", "-c", "core.longpaths=true", "mktree", "-z"]
        proc = subprocess.run(cmd, cwd=str(repo_path), env=env, input=raw_input, capture_output=True, check=False)
        if proc.returncode != 0:
            raise InvalidTreeStructureError(
                f"Failed to synthesize Git tree via mktree -z: {proc.stderr.decode('utf-8', errors='replace')}"
            )

        tree_sha = proc.stdout.decode("utf-8").strip()
        if len(tree_sha) != 40:
            raise InvalidTreeStructureError(f"Invalid tree SHA returned by git mktree: '{tree_sha}'")

        return tree_sha

    def synthesize_directory_tree(
        self,
        repo_path: Path,
        blob_manifest: dict[str, str],  # rel_path -> blob_sha
    ) -> str:
        """Constructs a hierarchical Git tree bottom-up from a manifest of relative paths and blob SHAs."""
        if not blob_manifest:
            # Empty tree
            env = self._get_clean_env(repo_path)
            proc = subprocess.run(["git", "-c", "core.longpaths=true", "mktree", "-z"], cwd=str(repo_path), env=env, input=b"", capture_output=True, check=True)
            return proc.stdout.decode("utf-8").strip()

        # Build in-memory trie structure
        root_node: dict = {"_dirs": {}, "_files": {}}

        for rel_path, blob_sha in blob_manifest.items():
            # Normalize path separators
            parts = rel_path.replace("\\", "/").strip("/").split("/")
            curr = root_node
            for p in parts[:-1]:
                if p not in curr["_dirs"]:
                    curr["_dirs"][p] = {"_dirs": {}, "_files": {}}
                curr = curr["_dirs"][p]
            filename = parts[-1]
            if filename in curr["_files"]:
                raise InvalidTreeStructureError(f"Duplicate file entry in Git tree: '{rel_path}'")
            curr["_files"][filename] = blob_sha

        return self._synthesize_tree_node(repo_path, root_node)

    def create_candidate_commit(
        self,
        repo_path: Path,
        tree_sha: str,
        commit_message: str,
        parent_commit: Optional[str] = None,
    ) -> str:
        """Creates an isolated commit object in the quarantine repository without updating references."""
        env = self._get_clean_env(repo_path)
        cmd = ["git", "-c", "core.longpaths=true", "commit-tree", tree_sha, "-m", commit_message]
        if parent_commit:
            cmd.extend(["-p", parent_commit])

        proc = subprocess.run(cmd, cwd=str(repo_path), env=env, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise QuarantineGitError(f"Failed to create candidate commit: {proc.stderr}")

        commit_sha = proc.stdout.strip()
        if len(commit_sha) != 40:
            raise QuarantineGitError(f"Invalid commit SHA returned: '{commit_sha}'")

        return commit_sha

    def verify_quarantine_integrity(self, repo_path: Path) -> str:
        """Runs git fsck --full --strict on the quarantine repository."""
        env = self._get_clean_env(repo_path)
        cmd = ["git", "-c", "core.longpaths=true", "fsck", "--full", "--strict"]
        proc = subprocess.run(cmd, cwd=str(repo_path), env=env, capture_output=True, text=True, check=False)
        # Note: git fsck prints dangling commits/blobs on stdout and exits 0 for normal unreferenced objects
        if proc.returncode != 0:
            raise QuarantineFsckError(f"Git quarantine fsck failed (exit {proc.returncode}): {proc.stderr}")
        return proc.stdout.strip()

    def ingest_staged_artifacts(
        self,
        task_id: str,
        attempt_id: str | int,
        staged_files: dict[str, Path | bytes],
        commit_message: str = "AEO Candidate Execution Artifacts",
        parent_commit: Optional[str] = None,
    ) -> QuarantineImportResult:
        """Orchestrates end-to-end isolated ingestion of staged artifacts into a quarantine repository."""
        repo_path = self.init_quarantine_repo(task_id, attempt_id=attempt_id)
        blob_manifest: dict[str, str] = {}

        # 1. Ingest all artifact files into blobs
        for rel_path, file_or_bytes in staged_files.items():
            if isinstance(file_or_bytes, Path):
                if not file_or_bytes.exists():
                    raise MalformedObjectError(f"Staged artifact file not found: {file_or_bytes}")
                raw_bytes = file_or_bytes.read_bytes()
            elif isinstance(file_or_bytes, bytes):
                raw_bytes = file_or_bytes
            else:
                raise TypeError(f"Expected Path or bytes for artifact '{rel_path}', got {type(file_or_bytes)}")

            blob_sha = self.import_blob_bytes(repo_path, raw_bytes)
            blob_manifest[rel_path] = blob_sha

        # 2. Synthesize hierarchical tree bottom-up
        tree_sha = self.synthesize_directory_tree(repo_path, blob_manifest)

        # 3. Create isolated candidate commit
        commit_sha = self.create_candidate_commit(
            repo_path=repo_path,
            tree_sha=tree_sha,
            commit_message=commit_message,
            parent_commit=parent_commit,
        )

        # 4. Run fsck validation
        fsck_out = self.verify_quarantine_integrity(repo_path)

        return QuarantineImportResult(
            quarantine_repo_path=repo_path,
            task_id=task_id,
            attempt_id=attempt_id,
            tree_sha=tree_sha,
            commit_sha=commit_sha,
            blob_manifest=blob_manifest,
            is_valid=True,
            fsck_output=fsck_out,
            parent_commit=parent_commit,
        )

    @staticmethod
    def _safe_rmtree(target_path: Path) -> None:
        """Safely removes directory tree, handling read-only Git objects on Windows."""
        def _handle_readonly(func, path, exc_info):
            try:
                os.chmod(path, stat.S_IWRITE)
                func(path)
            except Exception:
                pass

        if target_path.exists():
            shutil.rmtree(str(target_path), onerror=_handle_readonly)
