"""Immutable configuration facade with dot notation lookup."""

from src.inheritance_resolver import InheritanceResolver

class ConfigFrozenError(Exception):
    pass

class FrozenConfigFacade:
    def __init__(self, layers: list):
        self._data = InheritanceResolver.resolve_cascade(layers)

    def get(self, key: str, default=None):
        return self._data.get(key, default)

    def set(self, key: str, value):
        # Defect: allows in-place mutation, violating immutability contract
        self._data[key] = value
