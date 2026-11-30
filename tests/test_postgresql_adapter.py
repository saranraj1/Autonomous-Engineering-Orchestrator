"""Unit and integration tests for PostgreSQL remote adapter and storage abstraction."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch
import pytest

from src.persistence.backend import BaseDatabaseBackend, SQLiteBackend
from src.persistence.postgres_backend import (
    PostgreSQLBackend,
    PostgresConnectionWrapper,
    PostgresCursorWrapper,
)
from src.persistence.factory import create_database_backend
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.tasks.models import Task, TaskStatus, TaskPriority, utc_now_iso


class TestSQLTranslationAndCursor:
    """Verifies parameter translation and cursor wrapping."""

    def test_query_placeholder_translation(self):
        raw_cur = MagicMock()
        cur_wrapper = PostgresCursorWrapper(raw_cur)

        sql = "SELECT * FROM tasks WHERE status = ? AND priority = ? AND project_id = ?"
        cur_wrapper.execute(sql, ("READY", "HIGH", "PRJ-001"))

        expected_sql = "SELECT * FROM tasks WHERE status = %s AND priority = %s AND project_id = %s"
        raw_cur.execute.assert_called_once_with(expected_sql, ("READY", "HIGH", "PRJ-001"))

    def test_param_formatting_for_json(self):
        raw_cur = MagicMock()
        cur_wrapper = PostgresCursorWrapper(raw_cur)

        meta = {"tags": ["backend", "api"], "retries": 2}
        cur_wrapper.execute("INSERT INTO tasks (metadata_json) VALUES (?)", (meta,))

        raw_cur.execute.assert_called_once_with(
            "INSERT INTO tasks (metadata_json) VALUES (%s)",
            (json.dumps(meta),),
        )


class TestPostgreSQLBackendUnit:
    """Verifies PostgreSQLBackend initialization, pooling, transactions, and SKIP LOCKED leasing."""

    def test_backend_dialect_and_properties(self):
        mock_pool = MagicMock()
        backend = PostgreSQLBackend(
            connection_url="postgresql://user:secret@db.internal:5432/aeo_prod",
            connection_pool=mock_pool,
            auto_migrate=False,
        )

        assert backend.dialect == "postgresql"
        assert backend.translate_sql("SELECT ?") == "SELECT %s"

    def test_connection_checkout_and_pool_return(self):
        mock_pool = MagicMock()
        mock_raw_conn = MagicMock()
        mock_pool.getconn.return_value = mock_raw_conn

        backend = PostgreSQLBackend(
            connection_url="postgresql://user:secret@db.internal:5432/aeo_prod",
            connection_pool=mock_pool,
            auto_migrate=False,
        )

        conn = backend.get_connection()
        assert isinstance(conn, PostgresConnectionWrapper)
        assert conn.raw_connection == mock_raw_conn

        # Closing connection wrapper returns it to pool
        conn.close()
        mock_pool.putconn.assert_called_once_with(mock_raw_conn)

    def test_transaction_commit_on_success(self):
        mock_pool = MagicMock()
        mock_raw_conn = MagicMock()
        mock_pool.getconn.return_value = mock_raw_conn

        backend = PostgreSQLBackend(
            connection_url="postgresql://user:secret@db.internal:5432/aeo_prod",
            connection_pool=mock_pool,
            auto_migrate=False,
        )

        with backend.transaction() as conn:
            cur = conn.cursor()
            cur.execute("UPDATE tasks SET status = ?", ("RUNNING",))

        mock_raw_conn.commit.assert_called_once()
        mock_pool.putconn.assert_called_once_with(mock_raw_conn)

    def test_transaction_rollback_on_error(self):
        mock_pool = MagicMock()
        mock_raw_conn = MagicMock()
        mock_pool.getconn.return_value = mock_raw_conn

        backend = PostgreSQLBackend(
            connection_url="postgresql://user:secret@db.internal:5432/aeo_prod",
            connection_pool=mock_pool,
            auto_migrate=False,
        )

        with pytest.raises(ValueError, match="Simulated execution crash"):
            with backend.transaction() as conn:
                raise ValueError("Simulated execution crash")

        mock_raw_conn.rollback.assert_called_once()
        mock_pool.putconn.assert_called_once_with(mock_raw_conn)

    def test_claim_next_task_skip_locked_query(self):
        mock_pool = MagicMock()
        mock_raw_conn = MagicMock()
        mock_cur = MagicMock()
        mock_raw_conn.cursor.return_value = mock_cur
        mock_pool.getconn.return_value = mock_raw_conn

        # Mock row returned from RETURNING clause
        mock_cur.fetchone.return_value = {
            "id": "TASK-101",
            "title": "Build distributed adapter",
            "project_id": "PRJ-999",
        }

        backend = PostgreSQLBackend(
            connection_url="postgresql://user:secret@db.internal:5432/aeo_prod",
            connection_pool=mock_pool,
            auto_migrate=False,
        )

        result = backend.claim_next_task(worker_id="worker-node-01", lease_duration_seconds=120)

        assert result is not None
        assert result["id"] == "TASK-101"
        assert result["worker_id"] == "worker-node-01"

        # Check that executed query contained FOR UPDATE SKIP LOCKED
        called_args = mock_cur.execute.call_args
        executed_query = called_args[0][0]
        assert "FOR UPDATE SKIP LOCKED" in executed_query
        assert "worker-node-01" in called_args[0][1]


class TestStorageBackendFactory:
    """Verifies factory routing between SQLite and PostgreSQL."""

    def test_factory_creates_sqlite_by_default(self, tmp_path):
        db_file = str(tmp_path / "test_factory.db")
        backend = create_database_backend(target=db_file)
        assert isinstance(backend, SQLiteBackend)
        assert backend.dialect == "sqlite"
        backend.close()

    def test_factory_creates_postgres_when_url_provided(self):
        with patch("psycopg2.pool.ThreadedConnectionPool") as mock_pool:
            backend = create_database_backend(
                target="postgresql://remote-host:5432/aeo_cloud",
                auto_migrate=False,
            )
            assert isinstance(backend, PostgreSQLBackend)
            assert backend.dialect == "postgresql"


class TestSQLiteBackendAtomicLeasingParity:
    """Empirically tests atomic task claiming parity on real SQLite backend."""

    def test_sqlite_priority_task_claiming(self):
        backend = SQLiteBackend(":memory:")
        repo = PersistenceRepository(backend)

        # 1. Create a project
        now = utc_now_iso()
        project = Project(
            id="PRJ-LEASE-TEST",
            name="Lease Testing Project",
            root_path=".",
            specification="Testing atomic task leasing",
            created_at=now,
            updated_at=now,
        )
        repo.create_project(project)

        # 2. Insert 3 tasks with different priorities: LOW, CRITICAL, HIGH
        t_low = Task(
            id="T-LOW",
            project_id="PRJ-LEASE-TEST",
            graph_version=1,
            title="Low priority cleanup",
            description="desc",
            status=TaskStatus.READY,
            priority=TaskPriority.LOW,
            created_at="2026-11-21T00:00:01Z",
            updated_at="2026-11-21T00:00:01Z",
        )
        t_crit = Task(
            id="T-CRIT",
            project_id="PRJ-LEASE-TEST",
            graph_version=1,
            title="Critical hotfix",
            description="desc",
            status=TaskStatus.READY,
            priority=TaskPriority.CRITICAL,
            created_at="2026-11-21T00:00:02Z",
            updated_at="2026-11-21T00:00:02Z",
        )
        t_high = Task(
            id="T-HIGH",
            project_id="PRJ-LEASE-TEST",
            graph_version=1,
            title="High priority feature",
            description="desc",
            status=TaskStatus.READY,
            priority=TaskPriority.HIGH,
            created_at="2026-11-21T00:00:03Z",
            updated_at="2026-11-21T00:00:03Z",
        )
        repo.create_task(t_low)
        repo.create_task(t_crit)
        repo.create_task(t_high)

        # Worker 1 claims: must receive T-CRIT first
        claim1 = repo.claim_next_task(worker_id="worker-01", lease_duration_seconds=30)
        assert claim1 is not None
        assert claim1["id"] == "T-CRIT"
        assert claim1["worker_id"] == "worker-01"

        # Worker 2 claims: must receive T-HIGH next
        claim2 = repo.claim_next_task(worker_id="worker-02", lease_duration_seconds=30)
        assert claim2 is not None
        assert claim2["id"] == "T-HIGH"
        assert claim2["worker_id"] == "worker-02"

        # Worker 3 claims: receives T-LOW
        claim3 = repo.claim_next_task(worker_id="worker-03", lease_duration_seconds=30)
        assert claim3 is not None
        assert claim3["id"] == "T-LOW"

        # No more READY tasks: returns None
        claim4 = repo.claim_next_task(worker_id="worker-04")
        assert claim4 is None

        # Verify task statuses in DB are now RUNNING
        t1_db = repo.get_task("T-CRIT")
        assert t1_db.status == TaskStatus.RUNNING
        assert t1_db.metadata.get("lease", {}).get("worker_id") == "worker-01"

        backend.close()
