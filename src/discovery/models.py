"""Domain models and schemas for Dynamic Task Discovery & Bounded Graph Expansion."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any
import uuid

from src.tasks.models import TaskPriority


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class DiscoveryRelationship(str, Enum):
    """Directional relationship of discovered tasks relative to their parent."""

    CHILD = "CHILD"                  # Downstream subtask executed AFTER parent (P -> C)
    PREREQUISITE = "PREREQUISITE"    # Emergent upstream prerequisite executed BEFORE parent (PR -> P)


@dataclass(frozen=True)
class DiscoveredTaskSpec:
    """Specification of an emergent task proposed by a running parent task."""

    title: str
    description: str
    priority: TaskPriority = TaskPriority.MEDIUM
    acceptance_criteria: tuple[str, ...] = field(default_factory=tuple)
    verification_commands: tuple[str, ...] = field(default_factory=tuple)
    is_required: bool = True
    discovery_reason: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.title or not self.title.strip():
            raise ValueError("Discovered task title cannot be empty.")
        if not self.description or not self.description.strip():
            raise ValueError("Discovered task description cannot be empty.")
        if not self.discovery_reason or not self.discovery_reason.strip():
            raise ValueError("Discovered task discovery_reason cannot be empty.")

    def to_canonical_dict(self) -> dict[str, Any]:
        """Returns deterministic dictionary representation for cryptographic fingerprinting."""
        return {
            "title": self.title.strip(),
            "description": self.description.strip(),
            "priority": self.priority.value,
            "acceptance_criteria": sorted([ac.strip() for ac in self.acceptance_criteria]),
            "verification_commands": [vc.strip() for vc in self.verification_commands],
            "is_required": self.is_required,
            "discovery_reason": self.discovery_reason.strip(),
        }


def compute_proposal_fingerprint(
    project_id: str,
    graph_version: int,
    parent_task_id: str,
    relationship: DiscoveryRelationship,
    discovered_tasks: tuple[DiscoveredTaskSpec, ...],
) -> str:
    """Computes a deterministic SHA-256 fingerprint over proposal payload for idempotency."""
    canonical_payload = {
        "project_id": project_id,
        "graph_version": graph_version,
        "parent_task_id": parent_task_id,
        "relationship": relationship.value,
        "discovered_tasks": [t.to_canonical_dict() for t in discovered_tasks],
    }
    serialized = json.dumps(canonical_payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class DiscoveryProposal:
    """Proposal emitted during task execution requesting dynamic graph expansion."""

    project_id: str
    graph_version: int
    parent_task_id: str
    relationship: DiscoveryRelationship = DiscoveryRelationship.CHILD
    discovered_tasks: tuple[DiscoveredTaskSpec, ...] = field(default_factory=tuple)
    proposed_by_run_id: str | None = None
    fingerprint: str = ""

    def __post_init__(self):
        if not self.project_id:
            raise ValueError("DiscoveryProposal project_id cannot be empty.")
        if not self.parent_task_id:
            raise ValueError("DiscoveryProposal parent_task_id cannot be empty.")
        if not self.discovered_tasks:
            raise ValueError("DiscoveryProposal must contain at least one discovered task.")
        if not self.fingerprint:
            computed = compute_proposal_fingerprint(
                self.project_id,
                self.graph_version,
                self.parent_task_id,
                self.relationship,
                self.discovered_tasks,
            )
            object.__setattr__(self, "fingerprint", computed)


@dataclass(frozen=True)
class DiscoveryScopePolicy:
    """Policy bounds defining the pre-authorized discovery envelope."""

    max_discovery_depth: int = 3
    max_children_per_parent: int = 5
    max_discovery_attempts_per_task: int = 3
    require_human_approval_for_scope_expansion: bool = True


@dataclass(frozen=True)
class DiscoveryAuditRecord:
    """Immutable persistent audit record of an accepted graph discovery operation."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    project_id: str = ""
    graph_version: int = 1
    parent_task_id: str = ""
    relationship: str = "CHILD"
    fingerprint: str = ""
    discovered_task_ids: tuple[str, ...] = field(default_factory=tuple)
    reason: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)


# =============================================================================
# Subsystem Exceptions
# =============================================================================

class DiscoveryError(Exception):
    """Base exception for all dynamic discovery errors."""


class DiscoveryBudgetExceededError(DiscoveryError):
    """Raised when discovered tasks would exceed PlanningBudget.max_tasks ceiling."""


class DiscoveryDepthExceededError(DiscoveryError):
    """Raised when discovered tasks exceed max_discovery_depth."""


class FanOutExceededError(DiscoveryError):
    """Raised when parent exceeds max_children_per_parent limit."""


class DiscoveryValidationError(DiscoveryError):
    """Raised when discovery proposal fails decomposition quality or DAG validation."""


class DiscoveryAuthorizationRequiredError(DiscoveryError):
    """Raised when discovery proposal exceeds the pre-authorized envelope and requires human review."""
