"""Immutable configuration facade with dot notation lookup."""

from src.inheritance_resolver import InheritanceResolver

class ConfigFrozenError(Exception):
    pass

class FrozenConfigFacade:
    def __init__(self, layers: list):
        self._data = dict(InheritanceResolver.resolve_cascade(layers))
        self._frozen = True

    def get(self, key: str, default=None):
        return self._data.get(key, default)

    def get_int(self, key: str, default: int = 0) -> int:
        val = self._data.get(key, default)
        return int(val)

    def set(self, key: str, value):
        raise ConfigFrozenError(f"Cannot mutate key '{key}': configuration is frozen")

    def __getitem__(self, key: str):
        return self._data[key]
