"""Database connection and transaction manager with foreign key enforcement."""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, Generator, Optional, Tuple

from src.persistence.backend import BaseDatabaseBackend, SQLiteBackend
from src.persistence.postgres_backend import PostgreSQLBackend
from src.persistence.factory import create_database_backend


class DatabaseManager(SQLiteBackend):
    """Manages SQLite database connections, schema migrations, and transactions.
    
    Inherits from SQLiteBackend for backward compatibility with existing tests and services.
    """
    pass


__all__ = [
    "DatabaseManager",
    "BaseDatabaseBackend",
    "SQLiteBackend",
    "PostgreSQLBackend",
    "create_database_backend",
]
