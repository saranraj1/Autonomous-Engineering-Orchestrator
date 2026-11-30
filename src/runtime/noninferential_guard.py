"""Mechanically enforced non-inference guard for Phase 8E non-inferential qualification.

When PHASE8E_NONINFERENTIAL=1 (or equivalent) is set, any attempt to invoke
live model inference, dispatch provider adapters, or execute agent repair runs
immediately raises NonInferentialModeViolation before any network or sub-process
call can be initiated.
"""

import os


class NonInferentialModeViolation(RuntimeError):
    """Raised when live model or provider inference is attempted while non-inferential mode is active."""
    pass


def is_noninferential_mode() -> bool:
    """Returns True if non-inferential qualification mode is mechanically active."""
    val = os.environ.get("PHASE8E_NONINFERENTIAL", "").strip().lower()
    return val in ("1", "true", "yes", "on")


def check_noninferential_guard(caller_context: str = "") -> None:
    """Checks the non-inferential guard and raises NonInferentialModeViolation if active.

    Executes synchronously at the narrowest model dispatch boundary BEFORE any
    network requests, subprocess executions, or provider calls are made.
    """
    if is_noninferential_mode():
        msg = (
            f"NON-INFERENTIAL MODE VIOLATION: Live model invocation attempted while "
            f"PHASE8E_NONINFERENTIAL=1. Context: '{caller_context}'. "
            f"Live inference, provider calls, and agent repairs are strictly forbidden."
        )
        raise NonInferentialModeViolation(msg)
