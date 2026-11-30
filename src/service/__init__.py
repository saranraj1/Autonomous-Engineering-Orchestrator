"""Application service package exports."""

from src.service.models import (
    ProjectStatus,
    ProjectSummary,
    ServiceError,
    ProjectNotFoundError,
    InvalidProjectStateError,
)


def __getattr__(name: str):
    if name == "OrchestratorService":
        from src.service.orchestrator import OrchestratorService
        return OrchestratorService
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = [
    "ProjectStatus",
    "ProjectSummary",
    "ServiceError",
    "ProjectNotFoundError",
    "InvalidProjectStateError",
    "OrchestratorService",
]
