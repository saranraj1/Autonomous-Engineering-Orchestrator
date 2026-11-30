"""Dynamic Task Discovery and Bounded Graph Expansion subsystem."""

from src.discovery.models import (
    DiscoveredTaskSpec,
    DiscoveryRelationship,
    DiscoveryProposal,
    DiscoveryScopePolicy,
    DiscoveryAuditRecord,
    DiscoveryError,
    DiscoveryBudgetExceededError,
    DiscoveryDepthExceededError,
    FanOutExceededError,
    DiscoveryValidationError,
    DiscoveryAuthorizationRequiredError,
    compute_proposal_fingerprint,
)
from src.discovery.engine import TaskDiscoveryEngine

__all__ = [
    "DiscoveredTaskSpec",
    "DiscoveryRelationship",
    "DiscoveryProposal",
    "DiscoveryScopePolicy",
    "DiscoveryAuditRecord",
    "DiscoveryError",
    "DiscoveryBudgetExceededError",
    "DiscoveryDepthExceededError",
    "FanOutExceededError",
    "DiscoveryValidationError",
    "DiscoveryAuthorizationRequiredError",
    "compute_proposal_fingerprint",
    "TaskDiscoveryEngine",
]
