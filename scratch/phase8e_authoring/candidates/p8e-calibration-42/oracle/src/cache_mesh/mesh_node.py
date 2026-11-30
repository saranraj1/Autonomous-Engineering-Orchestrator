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
        item = CacheItem(key=key, value=value, version=version, deleted=False)
        self.storage[key] = item
        return item

    def local_delete(self, key: str, version: VersionVector) -> CacheItem:
        item = CacheItem(key=key, value=None, version=version, deleted=True)
        self.storage[key] = item
        return item
