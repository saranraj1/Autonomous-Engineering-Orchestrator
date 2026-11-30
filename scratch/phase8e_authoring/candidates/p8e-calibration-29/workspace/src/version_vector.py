"""Version vector causality tracker."""

class VersionVector:
    def __init__(self, clocks: dict[str, int] = None):
        self.clocks = dict(clocks or {})

    def increment(self, node_id: str):
        self.clocks[node_id] = self.clocks.get(node_id, 0) + 1

    def dominates(self, other) -> bool:
        # Defect: always returns True, failing to detect concurrent write conflicts
        return True

    def clone(self):
        return VersionVector(self.clocks)
