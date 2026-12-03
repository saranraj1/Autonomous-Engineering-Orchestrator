"""Runtime configuration store with dot-notation lookup."""
class ConfigStore:
    def __init__(self, data: dict):
        self._data = data
        self._watchers = {}

    def get(self, path: str, default=None):
        # Bug: flat lookup only, does not parse dot-notation paths
        return self._data.get(path, default)

    def watch(self, path: str, callback):
        if path not in self._watchers:
            self._watchers[path] = []
        self._watchers[path].append(callback)

    def update(self, path: str, value):
        self._data[path] = value
        for cb in self._watchers.get(path, []):
            cb(value)
