"""Invariant tests for plugin extension system."""
import pytest
from src.plugin_contract import IPlugin
from src.sandbox_policy import SandboxPolicy
from src.resource_tracker import ResourceTracker
from src.plugin_runtime import PluginRuntime
from src.extension_manager import ExtensionManager, MissingDependencyError

def test_missing_dependencies_block_registration():
    policy = SandboxPolicy(system_allowed={"STORAGE"})
    tracker = ResourceTracker()
    runtime = PluginRuntime(policy, tracker)
    mgr = ExtensionManager(runtime)
    
    p = IPlugin("dependent_plugin", dependencies=["non_existent_core"])
    with pytest.raises(MissingDependencyError) as exc_info:
        mgr.register(p)
    assert "requires unregistered dependency" in str(exc_info.value)

def test_clean_plugin_unloads_without_resource_leak_error():
    policy = SandboxPolicy(system_allowed={"STORAGE"})
    tracker = ResourceTracker()
    runtime = PluginRuntime(policy, tracker)
    mgr = ExtensionManager(runtime)
    
    p = IPlugin("clean_p")
    mgr.register(p)
    mgr.unload("clean_p")  # Should not raise
