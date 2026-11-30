"""Multi-Agent Production Architecture and Team Choreography for AEO v2.0."""

from src.agents.artifacts import (
    ArchitectureSpecArtifact,
    BaseAgentArtifact,
    CodeImplementationArtifact,
    CritiqueArtifact,
    DocumentationArtifact,
    TestPlanArtifact,
    VerificationArtifact,
)
from src.agents.choreography import (
    ChoreographyPhase,
    ChoreographyStatus,
    MultiAgentChoreographer,
    TeamExecutionResult,
)
from src.agents.roles import AgentProfile, AgentRole, get_default_team_profiles
from src.agents.supervisor import (
    CritiqueLoopExhaustionError,
    EscalationManager,
    HumanEscalationRequest,
    TurnBudgetTracker,
)

__all__ = [
    "AgentRole",
    "AgentProfile",
    "get_default_team_profiles",
    "BaseAgentArtifact",
    "ArchitectureSpecArtifact",
    "TestPlanArtifact",
    "CodeImplementationArtifact",
    "CritiqueArtifact",
    "VerificationArtifact",
    "DocumentationArtifact",
    "ChoreographyPhase",
    "ChoreographyStatus",
    "MultiAgentChoreographer",
    "TeamExecutionResult",
    "EscalationManager",
    "HumanEscalationRequest",
    "CritiqueLoopExhaustionError",
    "TurnBudgetTracker",
]
