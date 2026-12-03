"""Capability sandbox policy enforcing least-privilege checks."""
class CapabilityDeniedError(PermissionError):
    pass

class SandboxPolicy:
    def __init__(self, system_allowed: set):
        self.system_allowed = system_allowed

    def verify_capability(self, plugin, requested_cap: str):
        if requested_cap not in plugin.capabilities:
            raise CapabilityDeniedError(f"Plugin '{plugin.name}' did not declare capability '{requested_cap}'.")
        if requested_cap not in self.system_allowed:
            raise CapabilityDeniedError(f"System policy denies capability '{requested_cap}' for '{plugin.name}'.")
