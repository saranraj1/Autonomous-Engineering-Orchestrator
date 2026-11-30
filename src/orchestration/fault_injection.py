"""Deterministic Fault-Injection Framework Re-Export (Stage 0.6.25 — Workstream D).

Canonical implementation lives in `src.bridge.fault_injection` so both the
Control Plane (`src.orchestration`) and isolated worker runtime (`src.runtime`)
share identical checkpoint semantics without coupling worker processes to Control
Plane orchestration modules.
"""

from src.bridge.fault_injection import (
    ENV_FAULT_CONFIG,
    ENV_FAULT_STATE_FILE,
    FaultAction,
    FaultCheckpoint,
    FaultInjector,
    FaultRule,
    InjectedFaultError,
)

__all__ = [
    "ENV_FAULT_CONFIG",
    "ENV_FAULT_STATE_FILE",
    "FaultAction",
    "FaultCheckpoint",
    "FaultInjector",
    "FaultRule",
    "InjectedFaultError",
]
