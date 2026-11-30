"""Abstract base class and protocol for AEO persistence storage backends."""

from __future__ import annotations

from abc import ABC, abstractmethod
from contextlib import contextmanager
import os
import re
import sqlite3
import uuid
from typing import Any, Dict, Generator, Optional, Tuple

from src.persistence.durability import (
    apply_sqlite_durability,
    check_sqlite_integrity,
    checkpoint_wal,
    inspect_sqlite_pragmas,
    safe_existing_db_preflight,
    verify_sqlite_file_header,
)
from src.persistence.migrations import apply_migrations


class BaseDatabaseBackend(ABC):
    """Abstract interface defining the storage backend contract for AEO."""

    @property
    @abstractmethod
    def dialect(self) -> str:
        """Returns the database dialect: 'sqlite' or 'postgresql'."""
        raise NotImplementedError

    @abstractmethod
    def get_connection(self) -> Any:
        """Acquires a database connection or checkout from pool."""
        raise NotImplementedError

    @abstractmethod
    @contextmanager
    def transaction(self) -> Generator[Any, None, None]:
        """Provides an atomic transaction context manager."""
        raise NotImplementedError

    @abstractmethod
    def verify_integrity(self) -> None:
        """Performs a fail-closed health/integrity check."""
        raise NotImplementedError

    @abstractmethod
    def checkpoint_wal(self, mode: str = "TRUNCATE") -> Tuple[int, int, int]:
        """Checkpoints WAL journal if applicable."""
        raise NotImplementedError

    @abstractmethod
    def get_durability_status(self) -> Dict[str, Any]:
        """Returns storage durability parameters."""
        raise NotImplementedError

    @abstractmethod
    def claim_next_task(
        self,
        worker_id: str,
        lease_duration_seconds: int = 60,
        project_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Atomically claims the highest priority READY task for a worker using lock-free leasing."""
        raise NotImplementedError

    def translate_sql(self, sql: str) -> str:
        """Translates standard parameter placeholders (default: identity)."""
        return sql


class SQLiteBackend(BaseDatabaseBackend):
    """SQLite implementation supporting local disk WAL mode and in-memory databases."""

    def __init__(self, db_path: str = ":memory:"):
        self.is_memory = (db_path == ":memory:")
        if self.is_memory:
            self.uri = f"file:mem_{uuid.uuid4().hex}?mode=memory&cache=shared"
            self.db_path = self.uri
            self._keepalive_conn = sqlite3.connect(self.uri, uri=True)
            apply_sqlite_durability(self._keepalive_conn, is_memory=True)
        else:
            self.db_path = db_path
            self._keepalive_conn = None
            parent_dir = os.path.dirname(os.path.abspath(self.db_path))
            if parent_dir:
                os.makedirs(parent_dir, exist_ok=True)
            verify_sqlite_file_header(self.db_path)

        self._initialize_schema()

    @property
    def dialect(self) -> str:
        return "sqlite"

    def get_connection(self) -> sqlite3.Connection:
        if self.is_memory:
            conn = sqlite3.connect(self.db_path, uri=True)
        else:
            conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        apply_sqlite_durability(conn, is_memory=self.is_memory)
        return conn

    def _initialize_schema(self) -> None:
        conn = self.get_connection()
        try:
            if not self.is_memory:
                safe_existing_db_preflight(
                    self.db_path,
                    conn,
                    version_table="schema_versions",
                    min_table_version=1,
                )
            with conn:
                apply_migrations(conn)
            check_sqlite_integrity(conn)
        finally:
            conn.close()

    def verify_integrity(self) -> None:
        conn = self.get_connection()
        try:
            check_sqlite_integrity(conn)
        finally:
            conn.close()

    def checkpoint_wal(self, mode: str = "TRUNCATE") -> Tuple[int, int, int]:
        conn = self.get_connection()
        try:
            return checkpoint_wal(conn, mode=mode)
        finally:
            conn.close()

    def get_durability_status(self) -> Dict[str, Any]:
        conn = self.get_connection()
        try:
            return inspect_sqlite_pragmas(conn)
        finally:
            conn.close()

    def get_schema_version(self) -> int:
        """Returns the current applied schema version."""
        conn = self.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT MAX(version) FROM schema_versions")
            row = cur.fetchone()
            return row[0] if row and row[0] is not None else 0
        finally:
            conn.close()

    def close(self) -> None:
        """Closes any underlying keepalive connections."""
        if self._keepalive_conn:
            self._keepalive_conn.close()
            self._keepalive_conn = None

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection, None, None]:
        conn = self.get_connection()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def claim_next_task(
        self,
        worker_id: str,
        lease_duration_seconds: int = 60,
        project_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Atomically claims the next READY task in SQLite under an IMMEDIATE transaction."""
        import datetime
        now = datetime.datetime.now(datetime.timezone.utc)
        expires_at = (now + datetime.timedelta(seconds=lease_duration_seconds)).isoformat()
        now_iso = now.isoformat()

        conn = self.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("BEGIN IMMEDIATE")
            
            query = """
                SELECT id, title, priority, project_id, metadata_json
                FROM tasks
                WHERE status = 'READY'
            """
            params: list[Any] = []
            if project_id:
                query += " AND project_id = ?"
                params.append(project_id)

            query += """
                ORDER BY CASE priority 
                    WHEN 'CRITICAL' THEN 1 
                    WHEN 'HIGH' THEN 2 
                    WHEN 'MEDIUM' THEN 3
                    WHEN 'NORMAL' THEN 3 
                    WHEN 'LOW' THEN 4 
                    ELSE 5 END ASC, 
                    created_at ASC
                LIMIT 1
            """
            cur.execute(query, params)
            row = cur.fetchone()
            if not row:
                conn.commit()
                return None

            task_id = row["id"]
            import json
            meta = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
            meta["lease"] = {
                "worker_id": worker_id,
                "leased_at": now_iso,
                "expires_at": expires_at,
            }

            cur.execute(
                """
                UPDATE tasks
                SET status = 'RUNNING',
                    updated_at = ?,
                    metadata_json = ?
                WHERE id = ? AND status = 'READY'
                """,
                (now_iso, json.dumps(meta), task_id),
            )
            if cur.rowcount == 0:
                conn.rollback()
                return None

            conn.commit()
            return {
                "id": task_id,
                "title": row["title"],
                "project_id": row["project_id"],
                "worker_id": worker_id,
                "leased_at": now_iso,
                "expires_at": expires_at,
            }
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
