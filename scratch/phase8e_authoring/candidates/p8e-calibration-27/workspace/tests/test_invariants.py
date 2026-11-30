"""Invariant tests for configuration immutability and frozen state protection."""

import pytest
from src.config_layer import ConfigLayer
from src.frozen_config_facade import FrozenConfigFacade, ConfigFrozenError

def test_set_mutation_raises_config_frozen_error():
    layer = ConfigLayer("base", priority=10, entries={"secret_key": "abc"})
    config = FrozenConfigFacade([layer])

    with pytest.raises(ConfigFrozenError, match="configuration is frozen"):
        config.set("secret_key", "compromised")

def test_immutable_isolation_protects_internal_data():
    layer = ConfigLayer("base", priority=10, entries={"flag": True})
    config = FrozenConfigFacade([layer])

    with pytest.raises(ConfigFrozenError):
        config.set("new_prop", 123)

    assert config.get("new_prop") is None
