"""Invariant tests for cutover safety and concurrent write precedence."""

import pytest
from src.table_schema import TableSchema
from src.migration_coordinator import MigrationCoordinator, MigrationSafetyError

def test_cutover_rejected_if_backfill_incomplete():
    schema = TableSchema("users")
    coord = MigrationCoordinator(schema)
    coord.writer.insert(1, {"id": 1, "email": "user1@domain.com"})
    coord.start_shadow_writing("email", "email_clean")
    
    # Skipping backfill must fail cutover
    with pytest.raises(MigrationSafetyError, match="Cannot cutover before completing backfill"):
        coord.cutover("email", "email_clean")

def test_concurrent_update_takes_precedence_over_backfill():
    schema = TableSchema("users")
    coord = MigrationCoordinator(schema)
    coord.writer.insert(1, {"id": 1, "email": "old@domain.com"})
    coord.start_shadow_writing("email", "email_clean")
    
    # Live update sets new email
    coord.writer.update(1, {"email": " New@Domain.COM "})
    assert coord.writer.get_row(1)["email_clean"] == "new@domain.com"
    
    # Backfill should NOT overwrite the fresh update with stale data
    coord.cursor.run_backfill_batch("email", "email_clean")
    assert coord.writer.get_row(1)["email_clean"] == "new@domain.com"
