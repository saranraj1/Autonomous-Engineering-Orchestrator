"""Abstract PlannerProvider interface definition."""

from abc import ABC, abstractmethod
from src.planner.models import PlannerRequest, PlannerResponse


class PlannerProvider(ABC):
    """Abstract interface for planning model providers."""

    @property
    @abstractmethod
    def provider_id(self) -> str:
        """Unique provider identifier (e.g. 'antigravity-sdk', 'mock-planner')."""
        ...

    @abstractmethod
    async def generate_plan_raw(self, request: PlannerRequest) -> PlannerResponse:
        """Invokes the model with the structured prompt and returns PlannerResponse.
        
        Args:
            request: Structured planning request containing spec, budget, repo context, and feedback.
            
        Returns:
            PlannerResponse containing raw text, token metadata, and duration.
        """
        ...
