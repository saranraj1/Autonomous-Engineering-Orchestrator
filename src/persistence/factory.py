"""Factory for instantiating the appropriate database storage backend."""

from __future__ import annotations

import os
from typing import Optional

from src.persistence.backend import BaseDatabaseBackend, SQLiteBackend
from src.persistence.postgres_backend import PostgreSQLBackend


def create_database_backend(
    target: Optional[str] = None,
    auto_migrate: bool = True,
    **kwargs,
) -> BaseDatabaseBackend:
    """Instantiates a SQLite or PostgreSQL storage backend based on target URL or environment."""
    resolved_target = (
        target
        or os.environ.get("AEO_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or os.environ.get("AEO_DB_PATH")
        or "orchestrator.db"
    )

    clean_target = resolved_target.strip()
    if clean_target.startswith("postgres://") or clean_target.startswith("postgresql://"):
        return PostgreSQLBackend(
            connection_url=clean_target,
            auto_migrate=auto_migrate,
            **kwargs,
        )

    # Default to SQLite backend
    return SQLiteBackend(db_path=clean_target)
