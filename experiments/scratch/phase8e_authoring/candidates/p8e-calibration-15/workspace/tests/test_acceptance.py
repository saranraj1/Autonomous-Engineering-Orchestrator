"""Acceptance tests for plugin extension system with capability sandboxing."""
import pytest
from src.plugin_contract import IPlugin
from src.sandbox_policy import SandboxPolicy, CapabilityDeniedError
from src.resource_tracker import ResourceTracker, ResourceLeakError
from src.plugin_runtime import PluginRuntime
from src.extension_manager import ExtensionManager, MissingDependencyError

class CustomPlugin(IPlugin):
    def __init__(self, name, caps=None, deps=None):
        super().__init__(name, caps, deps)
        self.opened_file = None

    def execute(self, payload, tracker=None):
        if tracker:
            self.opened_file = "file_handle_42"
            tracker.track_open(self.name, self.opened_file)
        return {"processed": True}

    def teardown(self):
        pass  # Intentionally don't close file to test leak detection

class CleanPlugin(IPlugin):
    def execute(self, payload, tracker=None):
        if tracker:
            tracker.track_open(self.name, "h1")
            tracker.track_close(self.name, "h1")
        return {"clean": True}

def test_undeclared_capability_rejected_by_sandbox():
    policy = SandboxPolicy(system_allowed={"STORAGE", "NETWORK"})
    tracker = ResourceTracker()
    runtime = PluginRuntime(policy, tracker)
    
    p = CustomPlugin("unauthorized", caps={"STORAGE"})
    # Requesting NETWORK which plugin did not declare
    with pytest.raises(CapabilityDeniedError) as exc_info:
        runtime.invoke(p, {}, required_cap="NETWORK")
    assert "did not declare capability" in str(exc_info.value)

def test_resource_leak_detected_on_unload():
    policy = SandboxPolicy(system_allowed={"STORAGE"})
    tracker = ResourceTracker()
    runtime = PluginRuntime(policy, tracker)
    mgr = ExtensionManager(runtime)
    
    leaky = CustomPlugin("leaky", caps={"STORAGE"})
    mgr.register(leaky)
    runtime.invoke(leaky, {})
    
    with pytest.raises(ResourceLeakError) as exc_info:
        mgr.unload("leaky")
    assert "leaked open handles" in str(exc_info.value)
