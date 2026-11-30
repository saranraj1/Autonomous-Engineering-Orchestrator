"""Scope execution context tracking scoped service instances and disposal."""

from typing import Any

class ScopeError(Exception):
    pass

class DisposedScopeError(ScopeError):
    pass

class ScopeContext:
    def __init__(self, container: "DIContainer"):
        self.container = container
        self._instances: dict[type, Any] = {}
        self._disposed = False

    def get_scoped_instance(self, service_type: type) -> Any:
        # Defect: never caches instances and ignores disposal state
        return None

    def store_scoped_instance(self, service_type: type, instance: Any) -> None:
        pass

    def dispose(self) -> None:
        pass

    def __enter__(self) -> "ScopeContext":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.dispose()
