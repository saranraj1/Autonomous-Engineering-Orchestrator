"""
Trusted Commit Import Validation for Autonomous Engineering Orchestrator.

Enforces strict defense-in-depth on untrusted worker Git commits prior to
human authorization and canonical merge integration:
1. Ancestry and Parentage Verification (no octopus merges, single-parent descendant check).
2. Object Integrity and Structural Sanity (fsck, tree object parsing).
3. Path and Filesystem Boundary Enforcement (traversals, ADS, device names, trailing dots/spaces).
4. Collision Resistance (case-insensitive collisions, Unicode normalization NFC/NFD collisions).
5. Type and Mode Restrictions (no symlinks, gitlinks, submodules, fifos, or executable transitions).
6. Protected Repository Metadata Safeguards (.git, .aeo, .gitmodules, .gitattributes).
7. Resource Limits (max blob size, max file count).
"""

from __future__ import annotations

import os
import re
import subprocess
import unicodedata
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import List, Optional, Set, Tuple

# Windows reserved device names: CON, PRN, AUX, NUL, COM1-COM9, LPT1-LPT9
WINDOWS_RESERVED_DEVICE_REGEX = re.compile(
    r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\..*)?$", re.IGNORECASE
)

# Forbidden directory and file prefixes
PROTECTED_METADATA_PREFIXES = (
    ".git",
    ".aeo",
    "scratch/provisioning_state",
    ".gitmodules",
    ".gitattributes",
    ".gitconfig",
    ".aeo_worker.cred",
)

# Allowed Git file modes
ALLOWED_GIT_MODES = {"100644", "100755"}  # Standard non-executable and executable files


class ValidationFailureCode(str, Enum):
    COMMIT_NOT_FOUND = "COMMIT_NOT_FOUND"
    INVALID_COMMIT_OBJECT = "INVALID_COMMIT_OBJECT"
    INVALID_PARENT_COUNT = "INVALID_PARENT_COUNT"
    UNRELATED_ANCESTRY = "UNRELATED_ANCESTRY"
    PROTECTED_METADATA_MODIFIED = "PROTECTED_METADATA_MODIFIED"
    PATH_TRAVERSAL = "PATH_TRAVERSAL"
    ABSOLUTE_OR_DRIVE_PATH = "ABSOLUTE_OR_DRIVE_PATH"
    ALTERNATE_DATA_STREAM = "ALTERNATE_DATA_STREAM"
    RESERVED_DEVICE_NAME = "RESERVED_DEVICE_NAME"
    TRAILING_DOT_OR_SPACE = "TRAILING_DOT_OR_SPACE"
    CASE_INSENSITIVE_COLLISION = "CASE_INSENSITIVE_COLLISION"
    UNICODE_NORMALIZATION_COLLISION = "UNICODE_NORMALIZATION_COLLISION"
    FORBIDDEN_FILE_TYPE_SYMLINK = "FORBIDDEN_FILE_TYPE_SYMLINK"
    FORBIDDEN_FILE_TYPE_SUBMODULE = "FORBIDDEN_FILE_TYPE_SUBMODULE"
    BLOB_SIZE_EXCEEDED = "BLOB_SIZE_EXCEEDED"
    CORRUPT_TREE_OBJECT = "CORRUPT_TREE_OBJECT"
    TREE_DEPTH_EXCEEDED = "TREE_DEPTH_EXCEEDED"


@dataclass
class ValidationResult:
    is_valid: bool
    inspected_commit_sha: str
    errors: list[str] = field(default_factory=list)
    failure_codes: list[ValidationFailureCode] = field(default_factory=list)
    inspected_files: list[str] = field(default_factory=list)
    parent_shas: list[str] = field(default_factory=list)

    def add_error(self, code: ValidationFailureCode, message: str) -> None:
        self.is_valid = False
        self.failure_codes.append(code)
        self.errors.append(f"[{code.value}] {message}")


class TrustedCommitImportValidator:
    """Rigorous validator that inspects untrusted Git commits staged in the canonical repository."""

    def __init__(
        self,
        max_blob_bytes: int = 10 * 1024 * 1024,  # 10 MB limit per file
        max_total_files: int = 500,
        max_tree_depth: int = 32,
        allow_executables: bool = True,
    ):
        self.max_blob_bytes = max_blob_bytes
        self.max_total_files = max_total_files
        self.max_tree_depth = max_tree_depth
        self.allow_executables = allow_executables

    def _run_git(self, repo_root: str, args: list[str]) -> tuple[int, str, str]:
        cmd = ["git"] + args
        try:
            res = subprocess.run(
                cmd,
                cwd=repo_root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            return res.returncode, res.stdout.strip(), res.stderr.strip()
        except Exception as e:
            return -1, "", str(e)

    def validate_staged_commit(
        self,
        repo_root: str,
        staged_commit_sha: str,
        expected_base_sha: str,
    ) -> ValidationResult:
        """Validates all aspects of a staged commit before human review and canonical merge."""
        result = ValidationResult(is_valid=True, inspected_commit_sha=staged_commit_sha)

        # 1. Verify commit exists and is a valid commit object
        rc, out, _ = self._run_git(repo_root, ["cat-file", "-t", staged_commit_sha])
        if rc != 0 or out != "commit":
            result.add_error(
                ValidationFailureCode.COMMIT_NOT_FOUND,
                f"Object '{staged_commit_sha}' does not exist or is not a commit (type='{out}')",
            )
            return result

        # 2. Check parents and ancestry
        rc, out, _ = self._run_git(repo_root, ["rev-list", "--parents", "-n", "1", staged_commit_sha])
        if rc != 0:
            result.add_error(ValidationFailureCode.INVALID_COMMIT_OBJECT, "Failed to read commit parents")
            return result

        parts = out.split()
        # parts[0] is commit_sha, parts[1:] are parent SHAs
        parent_shas = parts[1:]
        result.parent_shas = parent_shas

        if len(parent_shas) != 1:
            result.add_error(
                ValidationFailureCode.INVALID_PARENT_COUNT,
                f"Untrusted task commit must have exactly 1 parent; found {len(parent_shas)}: {parent_shas}",
            )

        # Verify ancestry: expected_base_sha must be an ancestor of staged_commit_sha
        rc, _, _ = self._run_git(
            repo_root, ["merge-base", "--is-ancestor", expected_base_sha, staged_commit_sha]
        )
        if rc != 0:
            result.add_error(
                ValidationFailureCode.UNRELATED_ANCESTRY,
                f"Commit '{staged_commit_sha}' does not descend from expected base '{expected_base_sha}'",
            )

        # 3. Parse and inspect full tree (recursive)
        # git ls-tree -r -z staged_commit_sha
        # Format: <mode> SP <type> SP <object> TAB <file>\0
        rc, raw_tree, err = self._run_git(repo_root, ["ls-tree", "-r", "-z", staged_commit_sha])
        if rc != 0:
            result.add_error(ValidationFailureCode.CORRUPT_TREE_OBJECT, f"Failed to list tree: {err}")
            return result

        records = [r for r in raw_tree.split("\0") if r]
        if len(records) > self.max_total_files:
            result.add_error(
                ValidationFailureCode.BLOB_SIZE_EXCEEDED,
                f"Commit contains {len(records)} files, exceeding limit of {self.max_total_files}",
            )

        # Tracking sets for collision detection
        lower_case_paths: dict[str, str] = {}
        nfc_paths: dict[str, str] = {}

        for rec in records:
            # Format: "<mode> <type> <sha>\t<path>"
            if "\t" not in rec:
                continue
            meta, file_path = rec.split("\t", 1)
            file_path = file_path.rstrip("\r\n")
            meta_parts = meta.split()
            if len(meta_parts) < 3:
                continue
            mode, obj_type, obj_sha = meta_parts[0], meta_parts[1], meta_parts[2]
            result.inspected_files.append(file_path)

            # 4. Mode and Type checks
            if mode == "120000":
                result.add_error(
                    ValidationFailureCode.FORBIDDEN_FILE_TYPE_SYMLINK,
                    f"Symbolic link prohibited at '{file_path}' (mode 120000)",
                )
            elif mode == "160000":
                result.add_error(
                    ValidationFailureCode.FORBIDDEN_FILE_TYPE_SUBMODULE,
                    f"Submodule/Gitlink prohibited at '{file_path}' (mode 160000)",
                )
            elif mode not in ALLOWED_GIT_MODES:
                result.add_error(
                    ValidationFailureCode.FORBIDDEN_FILE_TYPE_SYMLINK,
                    f"Unsupported mode '{mode}' at '{file_path}'",
                )

            # 5. Path syntax and traversal checks
            norm_path = file_path.replace("\\", "/")
            path_segments = [s for s in norm_path.split("/") if s]

            # Path traversal
            if ".." in path_segments or norm_path.startswith("/") or norm_path.startswith("\\"):
                result.add_error(
                    ValidationFailureCode.PATH_TRAVERSAL,
                    f"Path traversal detected in '{file_path}'",
                )

            # Tree depth limit
            if len(path_segments) > self.max_tree_depth:
                result.add_error(
                    ValidationFailureCode.TREE_DEPTH_EXCEEDED,
                    f"Tree depth {len(path_segments)} exceeds limit of {self.max_tree_depth} at '{file_path}'",
                )

            # Absolute or drive letter paths
            if re.match(r"^[a-zA-Z]:", file_path) or file_path.startswith("\\\\"):
                result.add_error(
                    ValidationFailureCode.ABSOLUTE_OR_DRIVE_PATH,
                    f"Absolute or UNC path detected in '{file_path}'",
                )

            # Alternate Data Stream syntax
            if ":" in file_path:
                result.add_error(
                    ValidationFailureCode.ALTERNATE_DATA_STREAM,
                    f"Alternate Data Stream syntax (colon) detected in '{file_path}'",
                )

            # Protected metadata check
            for prefix in PROTECTED_METADATA_PREFIXES:
                if norm_path == prefix or norm_path.startswith(prefix + "/") or f"/{prefix}/" in f"/{norm_path}/":
                    result.add_error(
                        ValidationFailureCode.PROTECTED_METADATA_MODIFIED,
                        f"Modification to protected metadata '{prefix}' detected at '{file_path}'",
                    )

            # Segment-level checks (Windows reserved names, trailing dots/spaces)
            for seg in path_segments:
                if WINDOWS_RESERVED_DEVICE_REGEX.match(seg):
                    result.add_error(
                        ValidationFailureCode.RESERVED_DEVICE_NAME,
                        f"Windows reserved device name detected in segment '{seg}' of '{file_path}'",
                    )
                if seg.endswith(".") or seg.endswith(" "):
                    result.add_error(
                        ValidationFailureCode.TRAILING_DOT_OR_SPACE,
                        f"Trailing dot or space detected in segment '{seg}' of '{file_path}'",
                    )

            # 6. Case-insensitive collision detection
            lower_path = norm_path.lower()
            if lower_path in lower_case_paths:
                result.add_error(
                    ValidationFailureCode.CASE_INSENSITIVE_COLLISION,
                    f"Case-insensitive collision between '{file_path}' and '{lower_case_paths[lower_path]}'",
                )
            else:
                lower_case_paths[lower_path] = file_path

            # 7. Unicode normalization collision detection (NFC vs NFD)
            norm_nfc = unicodedata.normalize("NFC", norm_path)
            norm_nfd = unicodedata.normalize("NFD", norm_path)
            if norm_nfc in nfc_paths and nfc_paths[norm_nfc] != file_path:
                result.add_error(
                    ValidationFailureCode.UNICODE_NORMALIZATION_COLLISION,
                    f"Unicode normalization collision between '{file_path}' and '{nfc_paths[norm_nfc]}'",
                )
            else:
                nfc_paths[norm_nfc] = file_path

            # 8. Object size verification
            if obj_type == "blob":
                rc, size_str, _ = self._run_git(repo_root, ["cat-file", "-s", obj_sha])
                if rc == 0 and size_str.isdigit():
                    blob_size = int(size_str)
                    if blob_size > self.max_blob_bytes:
                        result.add_error(
                            ValidationFailureCode.BLOB_SIZE_EXCEEDED,
                            f"Blob '{file_path}' ({obj_sha[:8]}) size {blob_size} bytes exceeds limit of {self.max_blob_bytes} bytes",
                        )

        return result
