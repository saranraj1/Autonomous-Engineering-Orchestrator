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

    @property
    def is_disposed(self) -> bool:
        return self._disposed

    def get_scoped_instance(self, service_type: type) -> Any:
        if self._disposed:
            raise DisposedScopeError("Cannot resolve services from a disposed scope")
        return self._instances.get(service_type)

    def store_scoped_instance(self, service_type: type, instance: Any) -> None:
        if self._disposed:
            raise DisposedScopeError("Cannot store services in a disposed scope")
        self._instances[service_type] = instance

    def dispose(self) -> None:
        if not self._disposed:
            self._disposed = True
            for inst in self._instances.values():
                if hasattr(inst, "close") and callable(inst.close):
                    inst.close()
                elif hasattr(inst, "dispose") and callable(inst.dispose):
                    inst.dispose()
            self._instances.clear()

    def resolve(self, service_type: type) -> Any:
        return self.container.resolve(service_type, scope=self)

    def __enter__(self) -> "ScopeContext":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.dispose()
