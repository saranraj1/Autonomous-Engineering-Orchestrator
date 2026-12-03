"""Version vector tracking and item definitions."""

from dataclasses import dataclass, field


@dataclass
class VersionVector:
    clocks: dict[str, int] = field(default_factory=dict)

    def increment(self, node_id: str) -> "VersionVector":
        new_clocks = dict(self.clocks)
        new_clocks[node_id] = new_clocks.get(node_id, 0) + 1
        return VersionVector(new_clocks)

    def dominates(self, other: "VersionVector") -> bool:
        all_keys = set(self.clocks.keys()) | set(other.clocks.keys())
        greater_in_at_least_one = False
        for k in all_keys:
            v_self = self.clocks.get(k, 0)
            v_other = other.clocks.get(k, 0)
            if v_self < v_other:
                return False
            if v_self > v_other:
                greater_in_at_least_one = True
        return greater_in_at_least_one

    def merge(self, other: "VersionVector") -> "VersionVector":
        merged = dict(self.clocks)
        for nid, val in other.clocks.items():
            merged[nid] = max(merged.get(nid, 0), val)
        return VersionVector(merged)


@dataclass
class CacheItem:
    key: str
    value: any
    version: VersionVector
    deleted: bool = False
