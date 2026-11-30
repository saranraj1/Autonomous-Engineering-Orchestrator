"""Secure Artifact Staging & Hardened Filesystem Containment Engine (Stage 0.6.24).

Implements adversarial Windows filesystem security controls for artifact ingestion:
1. Complete path sanitization rejecting directory traversal (../, ..\\), UNC paths (\\\\),
   device namespace paths (\\\\.\\, \\\\?\\), NT namespace paths (\\??\\), Alternate Data Streams (:),
   reserved DOS device names (CON, PRN, AUX, NUL, COM1..9, LPT1..9), trailing spaces/dots,
   short 8.3 aliases (~1), and Unicode normalization collisions.
2. Reparse-point, junction, and symbolic link detection preventing filesystem escapes.
3. Strict attempt isolation: <staging_root>/<task_id>/<attempt_id>/<relative_path>.
4. Atomic staging writes via temporary partial files (.partial_<uuid>) with SHA-256 and size verification.
5. Safe non-following recursive directory cleanup protecting against junction traversal attacks.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import os
import re
import sqlite3
import stat
import sys
import threading
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from src.bridge.fault_injection import PersistenceFaultCheckpoint


# --- Security Exception Hierarchy ---

class StagingError(Exception):
    """Base exception for all staging containment and validation failures."""


class PathTraversalError(StagingError):
    """Raised when path attempts directory traversal or root escape."""


class ReservedDeviceNameError(StagingError):
    """Raised when path contains a Windows DOS device reserved name."""


class InvalidPathComponentError(StagingError):
    """Raised when path component contains forbidden characters, 8.3 aliases, or empty elements."""


class AlternateDataStreamError(StagingError):
    """Raised when path targets a Windows NTFS Alternate Data Stream (:)."""


class ReparsePointDetectedError(StagingError):
    """Raised when a directory junction, symlink, or mount point is detected in staging hierarchy."""


class StagingEscapeError(StagingError):
    """Raised when resolved path escapes designated attempt staging directory."""


class CaseCollisionError(StagingError):
    """Raised when two staged files collide under case-insensitive comparison on Windows."""


class ResourceQuotaExceededError(StagingError):
    """Raised before allocation when an artifact transfer violates configured resource bounds."""

    def __init__(self, limit_name: str, detail: str) -> None:
        self.limit_name = limit_name
        super().__init__(f"Artifact resource limit exceeded ({limit_name}): {detail}")


@dataclasses.dataclass
class ArtifactResourceLimits:
    """Bounded resource limits for pre-allocation artifact transfer protection (Workstream F)."""

    max_chunk_size_bytes: int = 1 * 1024 * 1024        # 1. Per-chunk decoded byte cap
    max_chunks_per_artifact: int = 4096               # 2. Chunk count cap per artifact
    max_artifact_size_bytes: int = 16 * 1024 * 1024   # 3. Single artifact size cap
    max_artifacts_per_attempt: int = 128              # 4. Artifact file count cap per attempt
    max_total_bytes_per_attempt: int = 64 * 1024 * 1024   # 5. Aggregate byte cap per attempt
    max_total_bytes_across_staging: int = 256 * 1024 * 1024  # 6. Global staging quota across attempts
    max_concurrent_partial_transfers: int = 32        # 7. Max simultaneous incomplete transfers
    max_transfer_lifetime_seconds: float = 300.0      # 8. Max wall/monotonic age of a partial transfer


class UnicodeCollisionError(StagingError):
    """Raised when a filename collides or contains invalid Unicode sequences."""


# --- Constants & Patterns ---

# Standard Windows DOS device names (case-insensitive)
RESERVED_DEVICE_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}

# Unicode superscript variants that NTFS normalizes to DOS devices
SUPERSCRIPT_MAP = {
    "\u00B9": "1",  # ¹
    "\u00B2": "2",  # ²
    "\u00B3": "3",  # ³
}

# Invalid characters for Windows file and directory names
# < > : " / \ | ? * and ASCII control characters (0-31)
FORBIDDEN_CHARS_PATTERN = re.compile(r'[\x00-\x1f<>:"/\\|?*]')

# Pattern matching Windows 8.3 short filename aliases (e.g. PROGRA~1, TEST~1)
SHORT_NAME_ALIAS_PATTERN = re.compile(r'~[0-9]')

# Windows NTFS Reparse Point attribute flag
FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400


def is_reparse_point(path: Path | str) -> bool:
    """Detects whether a path is a symbolic link or Windows reparse point (junction).

    Crucial: follow_symlinks=False is mandatory to inspect the target directory entry itself.
    """
    p = Path(path)
    if p.is_symlink():
        return True
    try:
        st = os.lstat(str(p))
        if hasattr(st, "st_file_attributes"):
            if st.st_file_attributes & FILE_ATTRIBUTE_REPARSE_POINT:
                return True
    except (OSError, ValueError):
        pass
    return False


def normalize_device_name(name: str) -> str:
    """Translates superscript digits to standard ASCII digits for device check."""
    for super_char, standard_char in SUPERSCRIPT_MAP.items():
        name = name.replace(super_char, standard_char)
    return name.upper()


def sanitize_artifact_path(raw_path: str) -> str:
    """Sanitizes and strictly validates a relative artifact path for Windows staging.

    Returns the normalized relative path with forward slashes on success.
    Raises a specific StagingError subclass upon any security violation.
    """
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise InvalidPathComponentError("Artifact path must be a non-empty string")

    # 1. Reject NULL bytes immediately
    if "\x00" in raw_path:
        raise InvalidPathComponentError("Artifact path contains NULL bytes")

    # 2. Unicode normalization to NFC (do NOT strip() raw_path as that hides trailing spaces on the leaf)
    norm_path = unicodedata.normalize("NFC", raw_path)

    # 3. Reject Absolute Paths, Drive Letters, UNC paths, and Device Namespaces
    if norm_path.startswith(("/", "\\")):
        raise PathTraversalError(f"Absolute paths forbidden: {raw_path}")
    if re.match(r"^[a-zA-Z]:", norm_path):
        raise PathTraversalError(f"Drive letter prefixes forbidden: {raw_path}")
    if norm_path.startswith(("\\\\", "//")):
        raise PathTraversalError(f"UNC paths forbidden: {raw_path}")
    if norm_path.startswith(("\\\\.\\", "\\\\?\\", "\\??\\", "/??/")):
        raise PathTraversalError(f"Device namespace paths forbidden: {raw_path}")

    # 4. Reject Alternate Data Streams (colon anywhere in path)
    if ":" in norm_path:
        raise AlternateDataStreamError(f"NTFS Alternate Data Stream syntax forbidden: {raw_path}")

    # 5. Split by separators (both / and \ are treated as separators)
    components = re.split(r"[/\\]+", norm_path)

    clean_components = []
    for comp in components:
        if not comp or comp == ".":
            raise InvalidPathComponentError(f"Empty or redundant path component in '{raw_path}'")

        # Traversal check must precede trailing dot check so '..' raises PathTraversalError
        if comp == "..":
            raise PathTraversalError(f"Directory traversal ('..') forbidden in '{raw_path}'")

        # Trailing or leading dot/space check (MUST occur before stripping to prevent Windows aliasing)
        if comp.endswith(".") or comp.endswith(" ") or comp.startswith(" "):
            raise InvalidPathComponentError(
                f"Path component '{comp}' cannot start or end with a dot or space: '{raw_path}'"
            )

        # Forbidden characters check
        if FORBIDDEN_CHARS_PATTERN.search(comp):
            raise InvalidPathComponentError(
                f"Path component '{comp}' contains forbidden characters in '{raw_path}'"
            )

        # Trailing dot or space check (Windows auto-strips these, creating dangerous aliasing)
        if comp.endswith(".") or comp.endswith(" "):
            raise InvalidPathComponentError(
                f"Path component '{comp}' cannot end with a dot or space: '{raw_path}'"
            )

        # 8.3 Short Name Alias check (prevents ~1 alias collisions)
        if SHORT_NAME_ALIAS_PATTERN.search(comp):
            raise InvalidPathComponentError(
                f"Path component '{comp}' contains 8.3 short filename alias pattern ('~[0-9]') in '{raw_path}'"
            )

        # Reserved DOS device names check (stem and full component)
        # Handles cases like CON, con.txt, aux.py, nul.tar.gz
        base_stem = comp.split(".")[0]
        norm_stem = normalize_device_name(base_stem)
        norm_comp = normalize_device_name(comp)

        if norm_stem in RESERVED_DEVICE_NAMES or norm_comp in RESERVED_DEVICE_NAMES:
            raise ReservedDeviceNameError(
                f"Path component '{comp}' matches reserved Windows device name: '{raw_path}'"
            )

        clean_components.append(comp)

    return "/".join(clean_components)


_QUOTA_REGISTRY_LOCK = threading.Lock()
_QUOTA_PATH_LOCKS: dict[str, threading.RLock] = {}


def _get_quota_path_lock(db_path_key: str) -> threading.RLock:
    with _QUOTA_REGISTRY_LOCK:
        lk = _QUOTA_PATH_LOCKS.get(db_path_key)
        if lk is None:
            lk = threading.RLock()
            _QUOTA_PATH_LOCKS[db_path_key] = lk
        return lk


class SecureStagingManager:
    """Manages attempt-isolated, junction-safe, atomic SQLite-quota-bounded artifact staging."""

    def __init__(
        self,
        staging_root: Path | str,
        limits: Optional[ArtifactResourceLimits] = None,
        *,
        quota_db_path: Optional[Path | str] = None,
        fault_injector: Optional[Any] = None,
    ):
        self.staging_root = Path(staging_root).resolve()
        self.limits = limits or ArtifactResourceLimits()
        self.fault_injector = fault_injector
        # Verify staging root itself is not a reparse point
        if self.staging_root.exists() and is_reparse_point(self.staging_root):
            raise ReparsePointDetectedError(f"Staging root is a reparse point / junction: {self.staging_root}")
        self.staging_root.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(str(self.staging_root).encode("utf-8")).hexdigest()[:12]
        default_db = self.staging_root.parent / f".aeo_staging_quotas_{digest}.db"
        self.quota_db_path = Path(quota_db_path).resolve() if quota_db_path else default_db
        self.quota_db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = _get_quota_path_lock(str(self.quota_db_path))
        self._instance_id = uuid.uuid4().hex
        # Track registered paths per (task_id, attempt_id) for case collision detection
        self._registered_paths: dict[tuple[str, str], set[str]] = {}
        from src.persistence.durability import verify_sqlite_file_header
        verify_sqlite_file_header(self.quota_db_path)
        self._init_quota_schema()

    def close(self) -> None:
        """No persistent SQLite handles held open between transactions (safe on Windows)."""
        return None

    def __enter__(self) -> SecureStagingManager:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    @contextlib.contextmanager
    def _quota_tx(self) -> Iterator[sqlite3.Connection]:
        """Acquires per-path RLock and executes a SQLite BEGIN IMMEDIATE transaction cleanly."""
        from src.persistence.durability import apply_sqlite_durability
        with self._lock:
            conn = sqlite3.connect(
                str(self.quota_db_path),
                timeout=30.0,
                isolation_level=None,
            )
            conn.row_factory = sqlite3.Row
            apply_sqlite_durability(
                conn,
                journal_mode="WAL",
                synchronous="FULL",
                busy_timeout_ms=30000,
                foreign_keys=False,
                wal_autocheckpoint=100,
            )
            try:
                conn.execute("BEGIN IMMEDIATE")
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            finally:
                conn.close()

    def verify_quota_db_integrity(self) -> None:
        from src.persistence.durability import check_sqlite_integrity, verify_sqlite_file_header
        verify_sqlite_file_header(self.quota_db_path)
        with self._lock:
            conn = sqlite3.connect(str(self.quota_db_path), timeout=30.0)
            try:
                check_sqlite_integrity(conn)
            finally:
                conn.close()

    def get_durability_status(self) -> Dict[str, Any]:
        """Returns effective SQLite PRAGMA durability state for the staging quota database."""
        from src.persistence.durability import inspect_sqlite_pragmas
        with self._quota_tx() as conn:
            return inspect_sqlite_pragmas(conn)

    def _init_quota_schema(self) -> None:
        from src.persistence.durability import check_sqlite_integrity
        with self._quota_tx() as conn:
            check_sqlite_integrity(conn)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS artifact_quota_reservations (
                    task_id TEXT NOT NULL,
                    attempt_id TEXT NOT NULL,
                    artifact_key TEXT NOT NULL,
                    expected_size INTEGER NOT NULL,
                    total_chunks INTEGER NOT NULL,
                    started_mono REAL NOT NULL,
                    started_wall REAL NOT NULL,
                    uses_synthetic_mono INTEGER NOT NULL DEFAULT 0,
                    instance_id TEXT NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (task_id, attempt_id, artifact_key)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS artifact_attempt_committed (
                    task_id TEXT NOT NULL,
                    attempt_id TEXT NOT NULL,
                    artifact_key TEXT NOT NULL,
                    byte_size INTEGER NOT NULL,
                    committed_at REAL NOT NULL,
                    PRIMARY KEY (task_id, attempt_id, artifact_key)
                )
                """
            )

    def _scan_committed_disk_map(self) -> dict[tuple[str, str], dict[str, int]]:
        """Safely walks committed files under <staging_root>/<task_id>/<attempt_id>/..."""
        by_attempt: dict[tuple[str, str], dict[str, int]] = {}
        try:
            with os.scandir(str(self.staging_root)) as task_it:
                for task_entry in task_it:
                    tp = Path(task_entry.path)
                    if task_entry.name.startswith(".aeo_staging_quotas") or is_reparse_point(tp):
                        continue
                    if not task_entry.is_dir(follow_symlinks=False):
                        continue
                    with os.scandir(str(tp)) as att_it:
                        for att_entry in att_it:
                            ap = Path(att_entry.path)
                            if is_reparse_point(ap) or not att_entry.is_dir(follow_symlinks=False):
                                continue
                            att_key = (task_entry.name, att_entry.name)
                            file_map = by_attempt.setdefault(att_key, {})

                            def _walk_att(directory: Path) -> None:
                                try:
                                    with os.scandir(str(directory)) as it:
                                        for entry in it:
                                            ep = Path(entry.path)
                                            if is_reparse_point(ep):
                                                continue
                                            if entry.is_dir(follow_symlinks=False):
                                                _walk_att(ep)
                                            elif entry.is_file(follow_symlinks=False):
                                                if ".partial_" in entry.name or entry.name.startswith(".aeo_staging_quotas"):
                                                    continue
                                                try:
                                                    sz = entry.stat(follow_symlinks=False).st_size
                                                except OSError:
                                                    sz = 0
                                                rel = ep.relative_to(ap).as_posix()
                                                file_map[rel] = sz
                                except OSError:
                                    pass

                            _walk_att(ap)
        except OSError:
            pass
        return by_attempt

    def _merged_committed_for_attempt_locked(
        self, conn: sqlite3.Connection, task_id: str, attempt_id: str, disk_map: dict[tuple[str, str], dict[str, int]]
    ) -> dict[str, int]:
        merged = dict(disk_map.get((task_id, attempt_id), {}))
        rows = conn.execute(
            """
            SELECT artifact_key, byte_size FROM artifact_attempt_committed
            WHERE task_id = ? AND attempt_id = ?
            """,
            (task_id, attempt_id),
        ).fetchall()
        for r in rows:
            k = str(r["artifact_key"])
            if k not in merged:
                merged[k] = int(r["byte_size"])
        return merged

    def _merged_committed_global_bytes_locked(
        self, conn: sqlite3.Connection, disk_map: dict[tuple[str, str], dict[str, int]]
    ) -> int:
        disk_total = sum(sz for fmap in disk_map.values() for sz in fmap.values())
        rows = conn.execute(
            "SELECT task_id, attempt_id, artifact_key, byte_size FROM artifact_attempt_committed"
        ).fetchall()
        db_only = 0
        for r in rows:
            att_files = disk_map.get((str(r["task_id"]), str(r["attempt_id"])), {})
            if str(r["artifact_key"]) not in att_files:
                db_only += int(r["byte_size"])
        return disk_total + db_only

    def _reservation_age(
        self,
        row: sqlite3.Row,
        *,
        mono: float,
        wall: float,
        using_synthetic_mono: bool,
    ) -> Optional[float]:
        row_syn = bool(int(row["uses_synthetic_mono"]))
        if using_synthetic_mono or row_syn:
            if using_synthetic_mono and row_syn:
                return mono - float(row["started_mono"])
            return None
        if str(row["instance_id"]) == self._instance_id:
            return mono - float(row["started_mono"])
        return wall - float(row["started_wall"])

    def compute_staging_usage(self) -> dict[str, int]:
        """Safely walks staging_root (without following links) returning committed vs partial byte counts."""
        committed_bytes = 0
        partial_bytes = 0
        committed_files = 0
        partial_files = 0

        def _walk(directory: Path) -> None:
            nonlocal committed_bytes, partial_bytes, committed_files, partial_files
            try:
                with os.scandir(str(directory)) as it:
                    for entry in it:
                        p = Path(entry.path)
                        if entry.name.startswith(".aeo_staging_quotas") or is_reparse_point(p):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            _walk(p)
                        elif entry.is_file(follow_symlinks=False):
                            try:
                                sz = entry.stat(follow_symlinks=False).st_size
                            except OSError:
                                sz = 0
                            if ".partial_" in entry.name:
                                partial_bytes += sz
                                partial_files += 1
                            else:
                                committed_bytes += sz
                                committed_files += 1
            except OSError:
                pass

        _walk(self.staging_root)
        return {
            "committed_bytes": committed_bytes,
            "partial_bytes": partial_bytes,
            "total_bytes": committed_bytes + partial_bytes,
            "committed_files": committed_files,
            "partial_files": partial_files,
        }

    def validate_transfer_declaration(
        self,
        *,
        task_id: str,
        attempt_id: str | int,
        artifact_key: str,
        expected_size: int,
        total_chunks: int,
        chunk_size: int,
        now_mono: Optional[float] = None,
    ) -> None:
        """Atomically enforces all 8 resource limits under lock + SQLite BEGIN IMMEDIATE."""
        using_synthetic_mono = now_mono is not None
        mono = time.monotonic() if now_mono is None else float(now_mono)
        wall = time.time()
        lim = self.limits
        s_task = str(task_id)
        s_att = str(attempt_id)
        s_key = str(artifact_key)

        if expected_size < 0 or chunk_size < 0 or total_chunks < 1:
            raise ResourceQuotaExceededError("invalid_dimensions", "Negative size or invalid chunk count")

        # 1. Max chunk size
        if chunk_size > lim.max_chunk_size_bytes:
            raise ResourceQuotaExceededError(
                "max_chunk_size_bytes",
                f"chunk_size {chunk_size} > limit {lim.max_chunk_size_bytes}",
            )

        # 2. Max chunks per artifact
        if total_chunks > lim.max_chunks_per_artifact:
            raise ResourceQuotaExceededError(
                "max_chunks_per_artifact",
                f"total_chunks {total_chunks} > limit {lim.max_chunks_per_artifact}",
            )

        # 3. Max single artifact size
        if expected_size > lim.max_artifact_size_bytes:
            raise ResourceQuotaExceededError(
                "max_artifact_size_bytes",
                f"artifact expected_size {expected_size} > limit {lim.max_artifact_size_bytes}",
            )

        expired_detail: Optional[str] = None
        with self._quota_tx() as conn:
            # Check if this transfer reservation already exists (Limit #8: transfer lifetime)
            existing = conn.execute(
                """
                SELECT * FROM artifact_quota_reservations
                WHERE task_id = ? AND attempt_id = ? AND artifact_key = ?
                """,
                (s_task, s_att, s_key),
            ).fetchone()
            if existing is not None:
                age = self._reservation_age(
                    existing, mono=mono, wall=wall, using_synthetic_mono=using_synthetic_mono
                )
                if age is not None and age > lim.max_transfer_lifetime_seconds:
                    # Release expired reservation deterministically before failing
                    conn.execute(
                        """
                        DELETE FROM artifact_quota_reservations
                        WHERE task_id = ? AND attempt_id = ? AND artifact_key = ?
                        """,
                        (s_task, s_att, s_key),
                    )
                    expired_detail = f"transfer age {age:.2f}s > limit {lim.max_transfer_lifetime_seconds:.2f}s"
                else:
                    return

            if expired_detail is None:
                # Reclaim any OTHER expired reservations before evaluating headroom
                other_rows = conn.execute("SELECT * FROM artifact_quota_reservations").fetchall()
                for row in other_rows:
                    other_age = self._reservation_age(
                        row, mono=mono, wall=wall, using_synthetic_mono=using_synthetic_mono
                    )
                    if other_age is not None and other_age > lim.max_transfer_lifetime_seconds:
                        conn.execute(
                            """
                            DELETE FROM artifact_quota_reservations
                            WHERE task_id = ? AND attempt_id = ? AND artifact_key = ?
                            """,
                            (row["task_id"], row["attempt_id"], row["artifact_key"]),
                        )

                # 7. Max concurrent partial transfers
                all_active = conn.execute("SELECT * FROM artifact_quota_reservations").fetchall()
                if len(all_active) >= lim.max_concurrent_partial_transfers:
                    raise ResourceQuotaExceededError(
                        "max_concurrent_partial_transfers",
                        f"active partials {len(all_active)} >= limit {lim.max_concurrent_partial_transfers}",
                    )

                disk_map = self._scan_committed_disk_map()
                att_committed = self._merged_committed_for_attempt_locked(conn, s_task, s_att, disk_map)

                # 4. Max artifacts per attempt (committed + active partial for this attempt)
                active_for_att = [
                    r for r in all_active if str(r["task_id"]) == s_task and str(r["attempt_id"]) == s_att
                ]
                committed_count = len(att_committed)
                if (committed_count + len(active_for_att) + 1) > lim.max_artifacts_per_attempt:
                    raise ResourceQuotaExceededError(
                        "max_artifacts_per_attempt",
                        f"attempt artifacts {committed_count + len(active_for_att) + 1} > limit {lim.max_artifacts_per_attempt}",
                    )

                # 5. Max total bytes per attempt
                committed_att_bytes = sum(att_committed.values())
                active_att_bytes = sum(int(r["expected_size"]) for r in active_for_att)
                if (committed_att_bytes + active_att_bytes + expected_size) > lim.max_total_bytes_per_attempt:
                    raise ResourceQuotaExceededError(
                        "max_total_bytes_per_attempt",
                        f"attempt projected bytes {committed_att_bytes + active_att_bytes + expected_size} > limit {lim.max_total_bytes_per_attempt}",
                    )

                # 6. Global staging root quota (committed disk+DB + active/partial + incoming expected_size)
                usage = self.compute_staging_usage()
                effective_committed = self._merged_committed_global_bytes_locked(conn, disk_map)
                reserved_active = sum(int(r["expected_size"]) for r in all_active)
                projected_global = (
                    max(
                        effective_committed + usage["partial_bytes"],
                        effective_committed + reserved_active,
                    )
                    + expected_size
                )
                if projected_global > lim.max_total_bytes_across_staging:
                    raise ResourceQuotaExceededError(
                        "max_total_bytes_across_staging",
                        f"global projected staging bytes {projected_global} > limit {lim.max_total_bytes_across_staging}",
                    )

                # Atomically insert reservation within BEGIN IMMEDIATE transaction
                conn.execute(
                    """
                    INSERT INTO artifact_quota_reservations (
                        task_id, attempt_id, artifact_key, expected_size, total_chunks,
                        started_mono, started_wall, uses_synthetic_mono, instance_id, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        s_task,
                        s_att,
                        s_key,
                        int(expected_size),
                        int(total_chunks),
                        mono,
                        wall,
                        1 if using_synthetic_mono else 0,
                        self._instance_id,
                        wall,
                    ),
                )
                if self.fault_injector is not None:
                    self.fault_injector.maybe_trigger(
                        PersistenceFaultCheckpoint.QUOTA_RESERVATION,
                        {"task_id": s_task, "attempt_id": s_att, "artifact_key": s_key, "expected_size": int(expected_size)},
                    )

        if expired_detail is not None:
            raise ResourceQuotaExceededError("max_transfer_lifetime_seconds", expired_detail)

    def release_active_transfer(
        self,
        task_id: str,
        attempt_id: str | int,
        artifact_key: str,
        *,
        committed_bytes: Optional[int] = None,
    ) -> None:
        """Atomically and idempotently releases active partial reservation; records commit if provided."""
        s_task = str(task_id)
        s_att = str(attempt_id)
        s_key = str(artifact_key)
        now_wall = time.time()
        with self._quota_tx() as conn:
            conn.execute(
                """
                DELETE FROM artifact_quota_reservations
                WHERE task_id = ? AND attempt_id = ? AND artifact_key = ?
                """,
                (s_task, s_att, s_key),
            )
            if self.fault_injector is not None:
                self.fault_injector.maybe_trigger(
                    PersistenceFaultCheckpoint.QUOTA_RELEASE,
                    {"task_id": s_task, "attempt_id": s_att, "artifact_key": s_key},
                )
            if committed_bytes is not None:
                conn.execute(
                    """
                    INSERT INTO artifact_attempt_committed (
                        task_id, attempt_id, artifact_key, byte_size, committed_at
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(task_id, attempt_id, artifact_key)
                    DO UPDATE SET byte_size = excluded.byte_size, committed_at = excluded.committed_at
                    """,
                    (s_task, s_att, s_key, int(committed_bytes), now_wall),
                )

    def release_expired_transfers(
        self, *, now_mono: Optional[float] = None, now_wall: Optional[float] = None
    ) -> int:
        """Deterministically releases all reservations exceeding `max_transfer_lifetime_seconds`."""
        using_synthetic_mono = now_mono is not None
        mono = time.monotonic() if now_mono is None else float(now_mono)
        wall = time.time() if now_wall is None else float(now_wall)
        lim = self.limits
        released = 0
        with self._quota_tx() as conn:
            rows = conn.execute("SELECT * FROM artifact_quota_reservations").fetchall()
            for r in rows:
                age = self._reservation_age(
                    r, mono=mono, wall=wall, using_synthetic_mono=using_synthetic_mono
                )
                if age is not None and age > lim.max_transfer_lifetime_seconds:
                    conn.execute(
                        """
                        DELETE FROM artifact_quota_reservations
                        WHERE task_id = ? AND attempt_id = ? AND artifact_key = ?
                        """,
                        (r["task_id"], r["attempt_id"], r["artifact_key"]),
                    )
                    released += 1
        return released

    def release_attempt_reservations(
        self, task_id: Optional[str] = None, attempt_id: Optional[str | int] = None
    ) -> int:
        """Releases all active reservations matching task/attempt scope (e.g., disconnect or abort)."""
        with self._quota_tx() as conn:
            if task_id is not None and attempt_id is not None:
                cur = conn.execute(
                    "DELETE FROM artifact_quota_reservations WHERE task_id = ? AND attempt_id = ?",
                    (str(task_id), str(attempt_id)),
                )
            elif task_id is not None:
                cur = conn.execute(
                    "DELETE FROM artifact_quota_reservations WHERE task_id = ?",
                    (str(task_id),),
                )
            else:
                cur = conn.execute("DELETE FROM artifact_quota_reservations")
            return int(cur.rowcount)

    def get_quota_snapshot(
        self, *, task_id: Optional[str] = None, attempt_id: Optional[str | int] = None
    ) -> dict[str, Any]:
        """Returns transactional snapshot of active reservations and committed usage."""
        with self._quota_tx() as conn:
            res_rows = conn.execute(
                "SELECT task_id, attempt_id, artifact_key, expected_size, total_chunks FROM artifact_quota_reservations"
            ).fetchall()
            disk_map = self._scan_committed_disk_map()
            global_committed = self._merged_committed_global_bytes_locked(conn, disk_map)
            snapshot: dict[str, Any] = {
                "active_reservation_count": len(res_rows),
                "active_reserved_bytes": sum(int(r["expected_size"]) for r in res_rows),
                "global_committed_bytes": global_committed,
                "active_keys": [(r["task_id"], r["attempt_id"], r["artifact_key"]) for r in res_rows],
            }
            if task_id is not None and attempt_id is not None:
                att_c = self._merged_committed_for_attempt_locked(conn, str(task_id), str(attempt_id), disk_map)
                att_res = [
                    r for r in res_rows
                    if str(r["task_id"]) == str(task_id) and str(r["attempt_id"]) == str(attempt_id)
                ]
                snapshot["attempt_committed_count"] = len(att_c)
                snapshot["attempt_committed_bytes"] = sum(att_c.values())
                snapshot["attempt_reserved_count"] = len(att_res)
                snapshot["attempt_reserved_bytes"] = sum(int(r["expected_size"]) for r in att_res)
            return snapshot

    def rollback_registered_path(self, task_id: str, attempt_id: str | int, rel_path: str) -> None:
        """Allows cleaning case registration when a transfer aborts or fails validation before commit."""
        with self._lock:
            att_key = (str(task_id), str(attempt_id))
            if att_key in self._registered_paths:
                self._registered_paths[att_key].discard(sanitize_artifact_path(rel_path).lower())

    def cleanup_partial_files(
        self,
        *,
        task_id: Optional[str] = None,
        attempt_id: Optional[str | int] = None,
        max_age_seconds: Optional[float] = None,
        preserve_committed: bool = True,
    ) -> dict[str, int]:
        """Safely deletes orphaned `.partial_*` temp files and releases orphaned SQLite reservations."""
        with self._lock:
            removed_files = 0
            freed_bytes = 0
            preserved_files = 0
            now = time.time()

            if task_id is not None and attempt_id is not None:
                search_root = self.staging_root / str(task_id) / str(attempt_id)
            elif task_id is not None:
                search_root = self.staging_root / str(task_id)
            else:
                search_root = self.staging_root

            if search_root.exists() and not is_reparse_point(search_root):
                def _sweep(directory: Path) -> None:
                    nonlocal removed_files, freed_bytes, preserved_files
                    try:
                        with os.scandir(str(directory)) as it:
                            for entry in it:
                                p = Path(entry.path)
                                if entry.name.startswith(".aeo_staging_quotas") or is_reparse_point(p):
                                    continue
                                if entry.is_dir(follow_symlinks=False):
                                    _sweep(p)
                                elif entry.is_file(follow_symlinks=False):
                                    if ".partial_" in entry.name:
                                        try:
                                            st = entry.stat(follow_symlinks=False)
                                            if max_age_seconds is not None and (now - st.st_mtime) < max_age_seconds:
                                                continue
                                            freed_bytes += st.st_size
                                            self._safe_unlink(p)
                                            removed_files += 1
                                        except OSError:
                                            pass
                                    elif preserve_committed:
                                        preserved_files += 1
                    except OSError:
                        pass

                _sweep(search_root)

            # Deterministically clear matching orphaned reservations even if .partial_ wasn't yet flushed
            with self._quota_tx() as conn:
                if task_id is not None and attempt_id is not None:
                    cur = conn.execute(
                        "DELETE FROM artifact_quota_reservations WHERE task_id = ? AND attempt_id = ?",
                        (str(task_id), str(attempt_id)),
                    )
                elif task_id is not None:
                    cur = conn.execute(
                        "DELETE FROM artifact_quota_reservations WHERE task_id = ?",
                        (str(task_id),),
                    )
                else:
                    cur = conn.execute("DELETE FROM artifact_quota_reservations")
                released_reservations = int(cur.rowcount)

            return {
                "removed_files": removed_files,
                "freed_bytes": freed_bytes,
                "preserved_files": preserved_files,
                "released_reservations": released_reservations,
            }

    def get_attempt_dir(self, task_id: str, attempt_id: str | int) -> Path:
        """Computes and validates the attempt staging directory."""
        if not re.match(r"^[a-zA-Z0-9_\-]+$", str(task_id)):
            raise InvalidPathComponentError(f"Invalid task_id format: '{task_id}'")
        if not re.match(r"^[a-zA-Z0-9_\-]+$", str(attempt_id)):
            raise InvalidPathComponentError(f"Invalid attempt_id format: '{attempt_id}'")

        raw_task_dir = self.staging_root / task_id
        raw_attempt_dir = raw_task_dir / str(attempt_id)

        # Check intermediate components BEFORE resolving so junctions/symlinks raise ReparsePointDetectedError
        for check_path in (raw_task_dir, raw_attempt_dir):
            if check_path.exists() and is_reparse_point(check_path):
                raise ReparsePointDetectedError(f"Reparse point detected in path hierarchy: {check_path}")

        attempt_dir = raw_attempt_dir.resolve()

        # Ensure attempt_dir is inside staging_root
        if not str(attempt_dir).startswith(str(self.staging_root)):
            raise StagingEscapeError(f"Attempt dir '{attempt_dir}' escapes staging root '{self.staging_root}'")

        # Verify no intermediate reparse points post-resolve
        current = attempt_dir
        while current != self.staging_root and current.exists():
            if is_reparse_point(current):
                raise ReparsePointDetectedError(f"Reparse point detected in path hierarchy: {current}")
            current = current.parent

        attempt_dir.mkdir(parents=True, exist_ok=True)
        return attempt_dir

    def prepare_artifact_paths(
        self,
        task_id: str,
        attempt_id: str | int,
        rel_path: str,
    ) -> tuple[Path, Path]:
        """Validates path, checks case collision, and returns (final_target_path, temp_partial_path)."""
        clean_rel = sanitize_artifact_path(rel_path)

        # Check case collision within this attempt
        key = (str(task_id), str(attempt_id))
        if key not in self._registered_paths:
            self._registered_paths[key] = set()

        case_folded = clean_rel.lower()
        if case_folded in self._registered_paths[key]:
            raise CaseCollisionError(
                f"Case collision detected in attempt: '{clean_rel}' collides with previously staged path"
            )
        self._registered_paths[key].add(case_folded)

        attempt_dir = self.get_attempt_dir(task_id, attempt_id)

        # Check every prefix of clean_rel BEFORE resolving so junctions raise ReparsePointDetectedError
        probe = attempt_dir
        for part in clean_rel.split("/"):
            probe = probe / part
            if probe.exists() and is_reparse_point(probe):
                raise ReparsePointDetectedError(f"Reparse point detected in artifact path: {probe}")

        target_path = (attempt_dir / clean_rel).resolve()

        # Verify no escape from attempt dir
        if not str(target_path).startswith(str(attempt_dir)):
            raise StagingEscapeError(
                f"Artifact path '{clean_rel}' resolves to '{target_path}', escaping attempt dir '{attempt_dir}'"
            )

        # Ensure parent directories exist safely without junctions
        current = target_path.parent
        dirs_to_create = []
        while current != attempt_dir and not current.exists():
            dirs_to_create.append(current)
            current = current.parent

        if current.exists() and is_reparse_point(current):
            raise ReparsePointDetectedError(f"Ancestor directory is a reparse point: {current}")

        for d in reversed(dirs_to_create):
            d.mkdir(exist_ok=True)
            if is_reparse_point(d):
                raise ReparsePointDetectedError(f"Created directory is a reparse point: {d}")

        # Unique partial write file in parent directory
        temp_partial_path = target_path.parent / f".{target_path.name}.partial_{uuid.uuid4().hex[:8]}"
        return target_path, temp_partial_path

    def _release_by_target_path(
        self, target_path: Path, *, committed_bytes: Optional[int] = None
    ) -> None:
        try:
            rel = target_path.resolve().relative_to(self.staging_root.resolve())
        except ValueError:
            return
        parts = rel.parts
        if len(parts) >= 3:
            task_id = parts[0]
            attempt_id = parts[1][len("attempt_"):] if parts[1].startswith("attempt_") else parts[1]
            artifact_key = "/".join(parts[2:])
            self.release_active_transfer(
                task_id,
                attempt_id,
                artifact_key,
                committed_bytes=committed_bytes,
            )

    def commit_artifact(
        self,
        partial_path: Path,
        target_path: Path,
        expected_sha256: str,
        expected_size: int,
    ) -> str:
        """Verifies partial file integrity and atomically moves it into target_path."""
        if not partial_path.exists():
            self._release_by_target_path(target_path, committed_bytes=None)
            raise StagingError(f"Partial artifact file missing: {partial_path}")

        if is_reparse_point(partial_path):
            self._release_by_target_path(target_path, committed_bytes=None)
            raise ReparsePointDetectedError(f"Partial file is a reparse point: {partial_path}")

        # Verify size
        actual_size = partial_path.stat().st_size
        if actual_size != expected_size:
            self._safe_unlink(partial_path)
            self._release_by_target_path(target_path, committed_bytes=None)
            raise StagingError(
                f"Artifact size mismatch for '{target_path.name}': expected {expected_size} bytes, got {actual_size}"
            )

        # Verify SHA-256
        sha256 = hashlib.sha256()
        with open(partial_path, "rb") as f:
            while chunk := f.read(65536):
                sha256.update(chunk)
        computed_sha = sha256.hexdigest()

        if computed_sha.lower() != expected_sha256.lower():
            self._safe_unlink(partial_path)
            self._release_by_target_path(target_path, committed_bytes=None)
            raise StagingError(
                f"SHA-256 digest mismatch for '{target_path.name}': "
                f"expected {expected_sha256}, computed {computed_sha}"
            )

        # Atomic replacement
        try:
            os.replace(str(partial_path), str(target_path))
        except OSError as e:
            self._safe_unlink(partial_path)
            self._release_by_target_path(target_path, committed_bytes=None)
            raise StagingError(f"Failed to atomically commit artifact '{target_path.name}': {e}") from e

        # Post-commit check: target must not be a reparse point
        if is_reparse_point(target_path):
            self._safe_unlink(target_path)
            self._release_by_target_path(target_path, committed_bytes=None)
            raise ReparsePointDetectedError(f"Committed target became a reparse point: {target_path}")

        self._release_by_target_path(target_path, committed_bytes=actual_size)
        return computed_sha

    def cleanup_attempt(self, task_id: str, attempt_id: str | int) -> None:
        """Safely cleans up an attempt staging directory and its quota/reservation records."""
        try:
            with self._quota_tx() as conn:
                conn.execute(
                    "DELETE FROM artifact_quota_reservations WHERE task_id = ? AND attempt_id = ?",
                    (str(task_id), str(attempt_id)),
                )
                conn.execute(
                    "DELETE FROM artifact_attempt_committed WHERE task_id = ? AND attempt_id = ?",
                    (str(task_id), str(attempt_id)),
                )
            with self._lock:
                self._registered_paths.pop((str(task_id), str(attempt_id)), None)
            attempt_dir = self.get_attempt_dir(task_id, attempt_id)
            if attempt_dir.exists():
                self.safe_non_following_cleanup(attempt_dir)
        except Exception:
            pass

    @staticmethod
    def _safe_unlink(file_path: Path | str) -> None:
        """Unlinks a file safely, stripping read-only attribute if needed."""
        p = Path(file_path)
        try:
            if p.exists() or p.is_symlink():
                os.chmod(str(p), stat.S_IWRITE)
                p.unlink(missing_ok=True)
        except Exception:
            pass

    @classmethod
    def safe_non_following_cleanup(cls, target_dir: Path | str) -> None:
        """Recursively cleans up directory contents WITHOUT traversing through junctions or symlinks.

        If a directory entry is a symlink or junction, it is unlinked directly.
        """
        target = Path(target_dir)
        if not target.exists():
            return

        # If target itself is a junction/link, delete it directly without traversal
        if is_reparse_point(target):
            try:
                os.chmod(str(target), stat.S_IWRITE)
                os.rmdir(str(target))
            except OSError:
                try:
                    os.unlink(str(target))
                except OSError:
                    pass
            return

        try:
            with os.scandir(str(target)) as it:
                for entry in it:
                    entry_path = Path(entry.path)
                    try:
                        # Inspect directory entry without following links
                        if is_reparse_point(entry_path):
                            # Unlink junction/link directly
                            os.chmod(str(entry_path), stat.S_IWRITE)
                            if entry.is_dir(follow_symlinks=False):
                                os.rmdir(str(entry_path))
                            else:
                                os.unlink(str(entry_path))
                        elif entry.is_dir(follow_symlinks=False):
                            cls.safe_non_following_cleanup(entry_path)
                        else:
                            os.chmod(str(entry_path), stat.S_IWRITE)
                            os.unlink(str(entry_path))
                    except Exception:
                        pass
            # Remove the now empty directory
            try:
                os.chmod(str(target), stat.S_IWRITE)
                os.rmdir(str(target))
            except Exception:
                pass
        except OSError:
            pass
