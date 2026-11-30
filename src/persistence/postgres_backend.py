"""PostgreSQL remote storage backend with connection pooling and atomic queue leasing."""

from __future__ import annotations

from contextlib import contextmanager
import datetime
import json
import logging
import re

logger = logging.getLogger(__name__)
from typing import Any, Dict, Generator, Optional, Tuple
from urllib.parse import urlparse

try:
    import psycopg2
    from psycopg2 import pool, extras
except ImportError:
    psycopg2 = None  # type: ignore[assignment]
    pool = None  # type: ignore[assignment]
    extras = None  # type: ignore[assignment]

from src.persistence.backend import BaseDatabaseBackend
from src.persistence.postgres_migrations import apply_postgres_migrations


class PostgresConnectionWrapper:
    """Wraps a psycopg2 connection to ensure parameter translation and RealDictCursor defaults."""

    def __init__(self, raw_conn: Any, pool_ref: Any | None = None):
        self._conn = raw_conn
        self._pool_ref = pool_ref

    @property
    def raw_connection(self) -> Any:
        return self._conn

    def cursor(self, *args, **kwargs) -> Any:
        if "cursor_factory" not in kwargs:
            kwargs["cursor_factory"] = extras.RealDictCursor
        raw_cur = self._conn.cursor(*args, **kwargs)
        return PostgresCursorWrapper(raw_cur)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        if self._pool_ref is not None:
            self._pool_ref.putconn(self._conn)
            self._pool_ref = None
        else:
            self._conn.close()

    def __enter__(self) -> PostgresConnectionWrapper:
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if exc_type is not None:
            self.rollback()
        else:
            self.commit()
        self.close()


class PostgresCursorWrapper:
    """Wraps psycopg2 cursor to translate '?' placeholders to '%s' and format JSON objects."""

    def __init__(self, raw_cursor: Any):
        self._cursor = raw_cursor

    def execute(self, query: str, params: Any = None) -> Any:
        # Translate SQLite '?' parameter placeholders to PostgreSQL '%s'
        translated_query = re.sub(r"\?", "%s", query)
        
        if params is not None:
            formatted_params = []
            for p in params:
                if isinstance(p, (dict, list)):
                    formatted_params.append(json.dumps(p))
                elif isinstance(p, bool):
                    formatted_params.append(p)
                else:
                    formatted_params.append(p)
            return self._cursor.execute(translated_query, tuple(formatted_params))
        return self._cursor.execute(translated_query)

    def executemany(self, query: str, param_seq: Any) -> Any:
        translated_query = re.sub(r"\?", "%s", query)
        return self._cursor.executemany(translated_query, param_seq)

    def fetchone(self) -> Any:
        return self._cursor.fetchone()

    def fetchall(self) -> Any:
        return self._cursor.fetchall()

    def fetchmany(self, size: int = 1) -> Any:
        return self._cursor.fetchmany(size)

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount

    @property
    def description(self) -> Any:
        return self._cursor.description

    def close(self) -> None:
        self._cursor.close()

    def __enter__(self) -> PostgresCursorWrapper:
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()


class PostgreSQLBackend(BaseDatabaseBackend):
    """Production PostgreSQL backend with connection pooling and atomic SKIP LOCKED leasing."""

    def __init__(
        self,
        connection_url: str,
        min_conn: int = 1,
        max_conn: int = 10,
        auto_migrate: bool = True,
        connection_pool: Any | None = None,
    ):
        self.connection_url = connection_url
        self.min_conn = min_conn
        self.max_conn = max_conn
        self._parsed_url = urlparse(connection_url)

        if connection_pool is not None:
            self._pool = connection_pool
        else:
            if psycopg2 is None or pool is None:
                raise ImportError(
                    "psycopg2 is required for PostgreSQLBackend. Install with `pip install autonomous-engineering-orchestrator[postgres]`."
                )
            self._pool = pool.ThreadedConnectionPool(
                minconn=self.min_conn,
                maxconn=self.max_conn,
                dsn=self.connection_url,
            )

        if auto_migrate:
            self._initialize_schema()

    @property
    def dialect(self) -> str:
        return "postgresql"

    def translate_sql(self, sql: str) -> str:
        return re.sub(r"\?", "%s", sql)

    def get_connection(self) -> PostgresConnectionWrapper:
        raw_conn = self._pool.getconn()
        return PostgresConnectionWrapper(raw_conn, pool_ref=self._pool)

    def release_connection(self, conn_wrapper: PostgresConnectionWrapper) -> None:
        conn_wrapper.close()

    def _initialize_schema(self) -> None:
        """Initializes tables and indexes via PostgreSQL migrations."""
        conn = self.get_connection()
        try:
            apply_postgres_migrations(conn.raw_connection)
        finally:
            conn.close()

    def verify_integrity(self) -> None:
        conn = self.get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS health_check;")
                res = cur.fetchone()
                if not res or res["health_check"] != 1:
                    raise RuntimeError("PostgreSQL health check failed.")
        finally:
            conn.close()

    def checkpoint_wal(self, mode: str = "TRUNCATE") -> Tuple[int, int, int]:
        """Runs a PostgreSQL checkpoint if authorized."""
        conn = self.get_connection()
        try:
            with conn.cursor() as cur:
                try:
                    cur.execute("CHECKPOINT;")
                    conn.commit()
                except Exception:
                    conn.rollback()
            return (0, 0, 0)
        finally:
            conn.close()

    def get_durability_status(self) -> Dict[str, Any]:
        """Returns PostgreSQL durability and WAL parameters."""
        status: Dict[str, Any] = {"dialect": "postgresql"}
        conn = self.get_connection()
        try:
            with conn.cursor() as cur:
                for param in ("synchronous_commit", "wal_level", "max_connections", "shared_buffers"):
                    try:
                        cur.execute(f"SHOW {param};")
                        row = cur.fetchone()
                        if row:
                            status[param] = list(row.values())[0]
                    except Exception as exc:
                        logger.debug("PostgreSQL durability query SHOW %s skipped: %s", param, exc)
        finally:
            conn.close()
        return status

    @contextmanager
    def transaction(self) -> Generator[PostgresConnectionWrapper, None, None]:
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
        """Atomically leases the highest priority READY task using SELECT ... FOR UPDATE SKIP LOCKED."""
        now = datetime.datetime.now(datetime.timezone.utc)
        expires_at = (now + datetime.timedelta(seconds=lease_duration_seconds)).isoformat()
        now_iso = now.isoformat()

        proj_filter = "AND tasks.project_id = %s" if project_id else ""
        query = f"""
            WITH next_task AS (
                SELECT id FROM tasks
                WHERE status = 'READY'
                {proj_filter}
                ORDER BY CASE priority 
                    WHEN 'CRITICAL' THEN 1 
                    WHEN 'HIGH' THEN 2 
                    WHEN 'MEDIUM' THEN 3
                    WHEN 'NORMAL' THEN 3 
                    WHEN 'LOW' THEN 4 
                    ELSE 5 END ASC, 
                    created_at ASC
                LIMIT 1
                FOR UPDATE SKIP LOCKED
            )
            UPDATE tasks
            SET status = 'RUNNING',
                metadata_json = jsonb_set(
                    COALESCE(metadata_json, '{{}}'::jsonb),
                    '{{lease}}',
                    jsonb_build_object(
                        'worker_id', %s::text,
                        'leased_at', %s::text,
                        'expires_at', %s::text
                    )
                ),
                updated_at = %s
            FROM next_task
            WHERE tasks.id = next_task.id
            RETURNING tasks.id, tasks.title, tasks.project_id;
        """

        conn = self.get_connection()
        try:
            with conn.cursor() as cur:
                params: list[Any] = []
                if project_id:
                    params.append(project_id)
                params.extend([worker_id, now_iso, expires_at, now_iso])

                cur.execute(query, tuple(params))
                row = cur.fetchone()
                if not row:
                    conn.commit()
                    return None

                conn.commit()
                return {
                    "id": row["id"],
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

    def close(self) -> None:
        """Closes all connections in the pool."""
        if self._pool is not None and not self._pool.closed:
            self._pool.closeall()
