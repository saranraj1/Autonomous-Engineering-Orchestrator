"""Command-line interface package for Autonomous Engineering Orchestrator."""


def __getattr__(name: str):
    if name in ("cli", "main"):
        from src.cli import main as _main_mod
        return getattr(_main_mod, name)
    if name == "build_orchestrator_service":
        from src.cli.factory import build_orchestrator_service
        return build_orchestrator_service
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["cli", "main", "build_orchestrator_service"]
