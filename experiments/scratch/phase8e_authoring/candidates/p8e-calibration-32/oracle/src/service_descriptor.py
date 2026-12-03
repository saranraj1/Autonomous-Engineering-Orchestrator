"""Service descriptor definitions for Dependency Injection Container."""

from enum import Enum
from typing import Callable, Any

class ServiceLifetime(Enum):
    TRANSIENT = 1
    SCOPED = 2
    SINGLETON = 3

class ServiceDescriptor:
    def __init__(self, service_type: type, factory: Callable[["ScopeContext"], Any], lifetime: ServiceLifetime):
        self.service_type = service_type
        self.factory = factory
        self.lifetime = lifetime
