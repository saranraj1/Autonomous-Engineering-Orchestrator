"""Version vector causality tracker."""

class VersionVector:
    def __init__(self, clocks: dict[str, int] = None):
        self.clocks = dict(clocks or {})

    def increment(self, node_id: str):
        self.clocks[node_id] = self.clocks.get(node_id, 0) + 1

    def dominates(self, other) -> bool:
        if not isinstance(other, VersionVector):
            return False
        greater_or_equal = True
        strictly_greater = False
        all_nodes = set(self.clocks.keys()) | set(other.clocks.keys())
        for n in all_nodes:
            c1 = self.clocks.get(n, 0)
            c2 = other.clocks.get(n, 0)
            if c1 < c2:
                greater_or_equal = False
            elif c1 > c2:
                strictly_greater = True
        return greater_or_equal and strictly_greater

    def concurrent_with(self, other) -> bool:
        return not self.dominates(other) and not other.dominates(self) and self.clocks != other.clocks

    def clone(self):
        return VersionVector(self.clocks)
