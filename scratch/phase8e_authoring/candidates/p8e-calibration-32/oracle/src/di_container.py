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

    def resolve(self, service_type: type[T], scope: ScopeContext | None = None, _resolving_chain: tuple[type, ...] = ()) -> T:
        if service_type not in self._descriptors:
            raise ServiceNotFoundError(f"Service {service_type.__name__} not registered")

        if service_type in _resolving_chain:
            cycle = " -> ".join([t.__name__ for t in _resolving_chain + (service_type,)])
            raise CircularDependencyError(f"Circular dependency detected: {cycle}")

        desc = self._descriptors[service_type]
        next_chain = _resolving_chain + (service_type,)

        if desc.lifetime == ServiceLifetime.SINGLETON:
            if service_type not in self._singletons:
                eff_scope = scope if scope is not None else ScopeContext(self)
                self._singletons[service_type] = desc.factory(
                    _ResolvingScopeProxy(eff_scope, self, next_chain)
                )
            return self._singletons[service_type]

        elif desc.lifetime == ServiceLifetime.SCOPED:
            if scope is None:
                raise ScopeRequiredError(f"Scoped service {service_type.__name__} requires an active ScopeContext")
            cached = scope.get_scoped_instance(service_type)
            if cached is not None:
                return cached
            instance = desc.factory(_ResolvingScopeProxy(scope, self, next_chain))
            scope.store_scoped_instance(service_type, instance)
            return instance

        elif desc.lifetime == ServiceLifetime.TRANSIENT:
            eff_scope = scope if scope is not None else ScopeContext(self)
            return desc.factory(_ResolvingScopeProxy(eff_scope, self, next_chain))

        raise DIError(f"Unknown lifetime {desc.lifetime}")


class _ResolvingScopeProxy:
    def __init__(self, scope: ScopeContext, container: DIContainer, chain: tuple[type, ...]):
        self._scope = scope
        self._container = container
        self._chain = chain

    def resolve(self, service_type: type) -> Any:
        return self._container.resolve(service_type, scope=self._scope, _resolving_chain=self._chain)
