"""Extension lifecycle manager enforcing dependency order and leak guards."""
from src.resource_tracker import ResourceLeakError

class CyclicDependencyError(RuntimeError):
    pass

class MissingDependencyError(RuntimeError):
    pass

class ExtensionManager:
    def __init__(self, runtime):
        self.runtime = runtime
        self.plugins = {}  # name -> plugin
        self.init_order = []

    def register(self, plugin):
        for dep in plugin.dependencies:
            if dep not in self.plugins:
                raise MissingDependencyError(f"Plugin '{plugin.name}' requires unregistered dependency '{dep}'.")
        
        self.plugins[plugin.name] = plugin
        plugin.initialize({})
        self.init_order.append(plugin.name)

    def unload(self, plugin_name: str):
        if plugin_name not in self.plugins:
            return
        plugin = self.plugins.pop(plugin_name)
        if plugin_name in self.init_order:
            self.init_order.remove(plugin_name)

        plugin.teardown()
        leaks = self.runtime.tracker.get_leaked_handles(plugin_name)
        self.runtime.tracker.clear(plugin_name)
        if leaks:
            raise ResourceLeakError(f"Plugin '{plugin_name}' leaked open handles: {leaks}")
