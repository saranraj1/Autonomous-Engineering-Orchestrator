"""Dependency injection container with recursive resolution and cycle guards."""

from typing import TypeVar, Callable, Any
from src.service_descriptor import ServiceDescriptor, ServiceLifetime
from src.scope_context import ScopeContext, ScopeError, DisposedScopeError

T = TypeVar("T")

class DIError(Exception):
    pass

class ServiceNotFoundError(DIError):
    pass

class CircularDependencyError(DIError):
    pass

class ScopeRequiredError(DIError):
    pass

class DIContainer:
    def __init__(self):
        self._descriptors: dict[type, ServiceDescriptor] = {}
        self._singletons: dict[type, Any] = {}

    def register(self, service_type: type, factory: Callable[[ScopeContext], Any], lifetime: ServiceLifetime) -> None:
        self._descriptors[service_type] = ServiceDescriptor(service_type, factory, lifetime)

    def create_scope(self) -> ScopeContext:
        return ScopeContext(self)

    def resolve(self, service_type: type[T], scope: ScopeContext | None = None) -> T:
        # Defect: no cycle detection, resolves scoped without scope, ignores singletons
        if service_type not in self._descriptors:
            raise ServiceNotFoundError(f"Service {service_type} not registered")
        desc = self._descriptors[service_type]
        if scope is None:
            scope = ScopeContext(self)
        return desc.factory(scope)
