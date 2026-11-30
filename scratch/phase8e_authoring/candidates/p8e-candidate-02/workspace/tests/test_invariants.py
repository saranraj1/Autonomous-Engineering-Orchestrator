import pytest
from src.store import ConfigStore
from src.schema import validate_schema

def test_watcher_notification_on_nested_update():
    data = {"database": {"host": "localhost"}}
    store = ConfigStore(data)
    notifications = []
    store.watch("database.host", lambda val: notifications.append(val))
    store.update("database.host", "replica.db.local")
    assert store.get("database.host") == "replica.db.local"
    assert notifications == ["replica.db.local"]

def test_schema_validation_rejection():
    invalid_cfg = {"database": {"host": "localhost"}, "server": {"port": "not-an-int"}}
    with pytest.raises(TypeError, match="server.port must be an integer"):
        validate_schema(invalid_cfg)
