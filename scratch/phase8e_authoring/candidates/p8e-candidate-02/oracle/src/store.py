"""Runtime configuration store with recursive dot-notation lookup."""
class ConfigStore:
    def __init__(self, data: dict):
        self._data = data
        self._watchers = {}

    def get(self, path: str, default=None):
        parts = path.split(".")
        curr = self._data
        for p in parts:
            if isinstance(curr, dict) and p in curr:
                curr = curr[p]
            else:
                return default
        return curr

    def watch(self, path: str, callback):
        if path not in self._watchers:
            self._watchers[path] = []
        self._watchers[path].append(callback)

    def update(self, path: str, value):
        parts = path.split(".")
        curr = self._data
        for p in parts[:-1]:
            if p not in curr or not isinstance(curr[p], dict):
                curr[p] = {}
            curr = curr[p]
        curr[parts[-1]] = value
        for cb in self._watchers.get(path, []):
            cb(value)
