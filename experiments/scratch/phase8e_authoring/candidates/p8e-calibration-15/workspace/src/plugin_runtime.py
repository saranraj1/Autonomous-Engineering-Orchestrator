"""Plugin invocation runtime."""
class PluginRuntime:
    def __init__(self, policy, tracker):
        self.policy = policy
        self.tracker = tracker

    def invoke(self, plugin, payload: dict) -> dict:
        # Defect: invokes directly without checking policy or tracking
        return plugin.execute(payload)
