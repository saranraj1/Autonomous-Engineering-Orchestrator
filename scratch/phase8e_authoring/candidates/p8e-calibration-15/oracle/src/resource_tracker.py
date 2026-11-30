"""Resource tracker detecting unclosed handles upon plugin unload."""
class ResourceLeakError(RuntimeError):
    pass

class ResourceTracker:
    def __init__(self):
        self.open_handles = {}  # plugin_name -> set(handle_id)

    def track_open(self, plugin_name: str, handle_id: str):
        self.open_handles.setdefault(plugin_name, set()).add(handle_id)

    def track_close(self, plugin_name: str, handle_id: str):
        if plugin_name in self.open_handles:
            self.open_handles[plugin_name].discard(handle_id)

    def get_leaked_handles(self, plugin_name: str) -> list:
        return sorted(list(self.open_handles.get(plugin_name, set())))

    def clear(self, plugin_name: str):
        self.open_handles.pop(plugin_name, None)
