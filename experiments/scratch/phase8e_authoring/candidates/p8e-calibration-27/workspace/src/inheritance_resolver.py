"""Merge engine resolving configuration layer cascades."""

class InheritanceResolver:
    @staticmethod
    def resolve_cascade(layers: list) -> dict:
        # Defect: applies lower priority layers on top of higher priority layers (reversed precedence)
        merged = {}
        for layer in sorted(layers, key=lambda l: -l.priority):
            merged.update(layer.entries)
        return merged
