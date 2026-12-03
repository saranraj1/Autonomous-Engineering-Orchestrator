"""Capability sandbox policy."""
class SandboxPolicy:
    def __init__(self, allowed_capabilities: set):
        self.allowed_capabilities = allowed_capabilities

    def check_capability(self, plugin, capability: str) -> bool:
        # Defect: blindly returns True without checking plugin declared capabilities
        return True
