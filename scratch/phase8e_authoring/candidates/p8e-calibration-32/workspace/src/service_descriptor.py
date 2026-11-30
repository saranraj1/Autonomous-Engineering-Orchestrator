"""Service descriptor definitions for Dependency Injection Container."""

from enum import Enum
from typing import Callable, Any

class ServiceLifetime(Enum):
    TRANSIENT = 1
    SCOPED = 2
    SINGLETON = 3

class ServiceDescriptor:
    def __init__(self, service_type: type, factory: Callable[["ScopeContext"], Any], lifetime: ServiceLifetime):
        # Defect: ignores lifetime and treats all as TRANSIENT
        self.service_type = service_type
        self.factory = factory
        self.lifetime = ServiceLifetime.TRANSIENT
