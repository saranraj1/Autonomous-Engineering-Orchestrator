"""Review data models, actions, audit records, presentation views, and exceptions."""

import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from src.tasks.models import utc_now_iso


class ReviewAction(str, Enum):
    """Supported human plan review actions."""

    APPROVE = "APPROVE"
    REJECT = "REJECT"
    REQUEST_CHANGES = "REQUEST_CHANGES"


@dataclass(frozen=True)
class PlanApprovalEvent:
    """Immutable audit record of a human review decision."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    project_id: str = ""
    graph_version: int = 1
    reviewer_id: str = "local-operator"
    action: ReviewAction = ReviewAction.APPROVE
    graph_content_hash: str = ""
    previous_status: str = "DRAFT"
    resulting_status: str = "APPROVED"
    reason: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "graph_version": self.graph_version,
            "reviewer_id": self.reviewer_id,
            "action": self.action.value,
            "graph_content_hash": self.graph_content_hash,
            "previous_status": self.previous_status,
            "resulting_status": self.resulting_status,
            "reason": self.reason,
            "created_at": self.created_at,
            "metadata": self.metadata,
        }


@dataclass
class ReviewPresentation:
    """Formatted presentation package of a TaskGraph for human review."""

    project_id: str
    project_name: str
    specification: str
    graph_version: int
    graph_status: str
    content_hash: str
    tasks_count: int
    dependencies_count: int
    max_depth: int
    max_fanout: int
    tasks: list[dict[str, Any]]
    execution_tiers: list[list[str]]
    quality_warnings: list[dict[str, Any]]
    created_at: str


class ReviewError(Exception):
    """Base exception for plan review operations."""
    pass


class StaleApprovalError(ReviewError):
    """Raised when the expected graph content hash does not match live database state."""
    pass


class GraphAlreadyApprovedError(ReviewError):
    """Raised when attempting to approve a graph that is already approved."""
    pass


class InvalidReviewActionError(ReviewError):
    """Raised when a review action is illegal for the graph's current state."""
    pass
