"""Acceptance tests for zero-downtime online schema migration and cutover."""

from src.table_schema import TableSchema
from src.migration_coordinator import MigrationCoordinator

def test_full_online_migration_lifecycle():
    schema = TableSchema("users")
    coord = MigrationCoordinator(schema)
    
    # Pre-populate legacy rows
    coord.writer.insert(1, {"id": 1, "email": " Alice@Example.COM "})
    coord.writer.insert(2, {"id": 2, "email": "BOB@DOMAIN.ORG"})
    
    # 1. Start shadow writing
    coord.start_shadow_writing("email", "email_clean")
    assert coord.phase == "SHADOW_WRITE"
    
    # Concurrent write during migration
    coord.writer.insert(3, {"id": 3, "email": " Charlie@Test.IO "})
    assert coord.writer.get_row(3)["email_clean"] == "charlie@test.io"
    
    # 2. Run backfill
    coord.execute_backfill("email", "email_clean")
    assert coord.phase == "BACKFILL"
    
    # 3. Cutover
    coord.cutover("email", "email_clean")
    assert coord.phase == "CUTOVER"
    
    # Effective read reflects cleaned email
    assert coord.read_effective_column(1, "email") == "alice@example.com"
    assert coord.read_effective_column(2, "email") == "bob@domain.org"
    assert coord.read_effective_column(3, "email") == "charlie@test.io"

def test_shadow_writer_maintains_updates_on_source_column():
    schema = TableSchema("users")
    coord = MigrationCoordinator(schema)
    coord.writer.insert(1, {"id": 1, "email": "initial@domain.com"})
    
    coord.start_shadow_writing("email", "email_clean")
    coord.writer.update(1, {"email": " Updated@Domain.COM "})
    
    assert coord.writer.get_row(1)["email_clean"] == "updated@domain.com"
