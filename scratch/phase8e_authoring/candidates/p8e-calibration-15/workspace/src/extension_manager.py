"""Extension lifecycle manager."""
class ExtensionManager:
    def __init__(self, runtime):
        self.runtime = runtime
        self.plugins = {}

    def register(self, plugin):
        # Defect: does not resolve dependencies or verify capabilities
        self.plugins[plugin.name] = plugin
        plugin.initialize({})

    def unload(self, plugin_name: str):
        # Defect: does not call teardown or verify resource leaks
        self.plugins.pop(plugin_name, None)
