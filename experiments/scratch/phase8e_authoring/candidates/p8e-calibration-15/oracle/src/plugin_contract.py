"""Plugin contract interface with capabilities and dependencies."""
class IPlugin:
    def __init__(self, name: str, capabilities: set = None, dependencies: list = None):
        self.name = name
        self.capabilities = capabilities or set()
        self.dependencies = dependencies or []

    def initialize(self, context: dict):
        pass

    def execute(self, payload: dict, tracker=None) -> dict:
        return payload

    def teardown(self):
        pass
