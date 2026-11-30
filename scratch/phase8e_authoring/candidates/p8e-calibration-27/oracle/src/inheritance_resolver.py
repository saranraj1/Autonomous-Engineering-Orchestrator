"""Merge engine resolving configuration layer cascades."""

class InheritanceResolver:
    @staticmethod
    def resolve_cascade(layers: list) -> dict:
        # High priority layers override lower priority layers
        merged = {}
        for layer in sorted(layers, key=lambda l: l.priority):
            merged.update(layer.entries)
        return merged
