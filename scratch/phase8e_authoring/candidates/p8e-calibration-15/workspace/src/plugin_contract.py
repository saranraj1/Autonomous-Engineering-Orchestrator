"""Plugin contract interface."""
class IPlugin:
    def __init__(self, name: str):
        self.name = name
        # Defect: missing dependencies and declared_capabilities

    def initialize(self, context: dict):
        pass

    def execute(self, payload: dict) -> dict:
        return payload

    def teardown(self):
        # Defect: empty pass
        pass
