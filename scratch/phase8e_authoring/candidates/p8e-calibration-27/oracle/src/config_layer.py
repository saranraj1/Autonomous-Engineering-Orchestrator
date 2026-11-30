"""Typed configuration layer dictionary with priority weighting."""

class ConfigLayer:
    def __init__(self, name: str, priority: int, entries: dict):
        self.name = name
        self.priority = priority
        self.entries = dict(entries)

    def get_typed(self, key: str, expected_type):
        val = self.entries.get(key)
        if val is None:
            return None
        if expected_type is int and isinstance(val, str):
            return int(val)
        if expected_type is bool and isinstance(val, str):
            return val.lower() in ("true", "1", "yes")
        if not isinstance(val, expected_type):
            raise TypeError(f"Key {key} expected type {expected_type.__name__}, got {type(val).__name__}")
        return val
