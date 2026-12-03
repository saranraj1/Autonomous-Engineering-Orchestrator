"""Typed configuration layer dictionary with priority weighting."""

class ConfigLayer:
    def __init__(self, name: str, priority: int, entries: dict):
        self.name = name
        self.priority = priority
        self.entries = entries

    def get_typed(self, key: str, expected_type):
        # Defect: returns raw entry without type validation or coercion
        return self.entries.get(key)
