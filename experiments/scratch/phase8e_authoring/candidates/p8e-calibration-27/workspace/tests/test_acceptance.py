"""Acceptance tests for layered configuration precedence and retrieval."""

from src.config_layer import ConfigLayer
from src.frozen_config_facade import FrozenConfigFacade

def test_multi_layer_precedence_resolution():
    layer_defaults = ConfigLayer("default", priority=10, entries={"timeout": 30, "debug": False, "host": "localhost"})
    layer_env = ConfigLayer("env", priority=50, entries={"timeout": 60, "host": "10.0.0.1"})
    layer_override = ConfigLayer("cli", priority=100, entries={"timeout": 90})

    config = FrozenConfigFacade([layer_defaults, layer_env, layer_override])
    
    # Priority: cli (100) > env (50) > default (10)
    assert config.get("timeout") == 90
    assert config.get("host") == "10.0.0.1"
    assert config.get("debug") is False
    assert config.get("missing", "fallback") == "fallback"

def test_typed_int_accessor_coercion():
    layer = ConfigLayer("raw", priority=1, entries={"port": "8080"})
    config = FrozenConfigFacade([layer])
    assert config.get_int("port") == 8080
