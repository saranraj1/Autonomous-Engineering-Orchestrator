import pytest
from src.loader import load_hierarchical_config
from src.store import ConfigStore

def test_legacy_config_migration_and_loading():
    defaults = {"server": {"port": 8080}}
    user_cfg = {"db_host": "db.production.local", "http_port": 9000}
    env_cfg = {"database": {"port": 5432}}
    cfg = load_hierarchical_config(defaults, user_cfg, env_cfg)
    store = ConfigStore(cfg)
    assert store.get("database.host") == "db.production.local"
    assert store.get("server.port") == 9000
    assert store.get("database.port") == 5432

def test_dot_notation_path_retrieval():
    data = {"database": {"credentials": {"user": "admin"}}}
    store = ConfigStore(data)
    assert store.get("database.credentials.user") == "admin"
    assert store.get("database.credentials.missing", "default_val") == "default_val"
