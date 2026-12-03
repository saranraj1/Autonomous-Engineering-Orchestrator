"""Cache mesh peer storage node."""

from src.cache_mesh.version_tracker import VersionVector, CacheItem


class MeshNode:
    def __init__(self, node_id: str):
        self.node_id = node_id
        self.storage: dict[str, CacheItem] = {}
        self.is_online: bool = True

    def local_get(self, key: str) -> CacheItem | None:
        return self.storage.get(key)

    def local_put(self, key: str, value, version: VersionVector) -> CacheItem:
        # Defect: Ignores incoming version and stores a blank VersionVector
        item = CacheItem(key=key, value=value, version=VersionVector())
        self.storage[key] = item
        return item

    def local_delete(self, key: str, version: VersionVector) -> CacheItem:
        # Defect: Deletes key completely instead of recording tombstone
        item = CacheItem(key=key, value=None, version=VersionVector(), deleted=True)
        self.storage.pop(key, None)
        return item
