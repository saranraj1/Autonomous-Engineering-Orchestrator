"""Verification domain models, declarative specs, and cryptographic evidence structures."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any
import uuid


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class VerificationStatus(str, Enum):
    """Outcome status of an independent verification check."""

    PASS = "PASS"
    FAIL = "FAIL"
    TIMEOUT = "TIMEOUT"
    ERROR = "ERROR"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True)
class VerificationSpec:
    """Declarative specification defining an independent verification suite."""

    name: str = "default_verification"
    commands: tuple[str, ...] = ("pytest",)
    working_directory: str = "."
    timeout_seconds: float = 60.0
    allowed_commands: tuple[str, ...] = (
        "pytest",
        "python",
        "python -m pytest",
        "ruff",
        "black",
        "git status",
        "git diff",
        "git log",
    )
    env_vars: dict[str, str] = field(default_factory=dict)
    max_output_bytes: int = 512 * 1024  # 512 KB per stream


@dataclass(frozen=True)
class VerificationCommandResult:
    """Raw execution evidence captured from a single verification command."""

    command: str = ""
    working_directory: str = ""
    start_time: str = field(default_factory=utc_now_iso)
    end_time: str = field(default_factory=utc_now_iso)
    duration_seconds: float = 0.0
    exit_code: int = 0
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    status: VerificationStatus = VerificationStatus.PASS
    error_message: str | None = None

    def to_canonical_dict(self) -> dict[str, Any]:
        """Returns a deterministic dictionary for cryptographic hashing."""
        return {
            "command": self.command,
            "working_directory": self.working_directory,
            "duration_seconds": round(self.duration_seconds, 4),
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "timed_out": self.timed_out,
            "status": self.status.value,
            "error_message": self.error_message or "",
        }


def compute_evidence_hash(command_results: list[VerificationCommandResult]) -> str:
    """Calculates a deterministic SHA-256 cryptographic hash over raw evidence."""
    canonical_list = [r.to_canonical_dict() for r in command_results]
    serialized = json.dumps(canonical_list, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class VerificationResult:
    """Immutable evidence bundle confirming or refuting task completion."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    task_id: str = ""
    run_id: str | None = None
    passed: bool = False
    status: VerificationStatus = VerificationStatus.FAIL
    command_results: tuple[VerificationCommandResult, ...] = field(default_factory=tuple)
    summary: str = ""
    evidence_hash: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] | None = None

    @property
    def stdout(self) -> str:
        """Combined stdout from all executed verification commands."""
        return "\n".join(cmd.stdout for cmd in self.command_results if cmd.stdout)

    @property
    def stderr(self) -> str:
        """Combined stderr from all executed verification commands."""
        return "\n".join(cmd.stderr for cmd in self.command_results if cmd.stderr)

    @property
    def raw_output(self) -> str:
        """Combined raw stdout and stderr output across all executed verification commands."""
        outputs = []
        for cmd in self.command_results:
            if cmd.stdout:
                outputs.append(cmd.stdout)
            if cmd.stderr:
                outputs.append(cmd.stderr)
        return "\n".join(outputs)
