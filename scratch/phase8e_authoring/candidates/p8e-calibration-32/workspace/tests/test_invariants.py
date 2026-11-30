"""Invariant tests for DI Container error isolation."""

import pytest
from src.service_descriptor import ServiceLifetime
from src.scope_context import DisposedScopeError
from src.di_container import (
    DIContainer,
    ServiceNotFoundError,
    CircularDependencyError,
    ScopeRequiredError,
)

class NodeA:
    def __init__(self, b: "NodeB"): self.b = b

class NodeB:
    def __init__(self, a: NodeA): self.a = a

class UnregisteredService:
    pass

class ScopedDep:
    pass

def test_unregistered_service_raises_error():
    container = DIContainer()
    with pytest.raises(ServiceNotFoundError):
        container.resolve(UnregisteredService)

def test_circular_dependency_detected_and_raised():
    container = DIContainer()
    container.register(NodeA, lambda sp: NodeA(sp.resolve(NodeB)), ServiceLifetime.TRANSIENT)
    container.register(NodeB, lambda sp: NodeB(sp.resolve(NodeA)), ServiceLifetime.TRANSIENT)

    with pytest.raises(CircularDependencyError) as exc_info:
        container.resolve(NodeA)
    assert "NodeA -> NodeB -> NodeA" in str(exc_info.value)

def test_scoped_resolution_without_scope_raises_error():
    container = DIContainer()
    container.register(ScopedDep, lambda sp: ScopedDep(), ServiceLifetime.SCOPED)

    with pytest.raises(ScopeRequiredError):
        container.resolve(ScopedDep)

def test_accessing_disposed_scope_raises_error():
    container = DIContainer()
    container.register(ScopedDep, lambda sp: ScopedDep(), ServiceLifetime.SCOPED)
    scope = container.create_scope()
    scope.dispose()
    with pytest.raises(DisposedScopeError):
        scope.resolve(ScopedDep)
