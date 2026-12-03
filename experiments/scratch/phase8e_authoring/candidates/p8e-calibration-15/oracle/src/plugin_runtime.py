"""Plugin invocation runtime enforcing sandbox policies and tracking resources."""
class PluginRuntime:
    def __init__(self, policy, tracker):
        self.policy = policy
        self.tracker = tracker

    def invoke(self, plugin, payload: dict, required_cap: str = None) -> dict:
        if required_cap:
            self.policy.verify_capability(plugin, required_cap)
        return plugin.execute(payload, tracker=self.tracker)
