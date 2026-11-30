"""Abstract interface defining the AgentRuntime lifecycle contract."""

from abc import ABC, abstractmethod
from typing import Callable
from src.runtime.models import RuntimeConfig, AgentExecutionResult
from src.runtime.events import AgentEvent


class AgentRuntime(ABC):
    """Abstract execution engine interface for autonomous coding agents."""

    @abstractmethod
    async def initialize(self, config: RuntimeConfig) -> None:
        """Initializes runtime session state and underlying harness."""

    @abstractmethod
    async def execute_task(
        self,
        prompt: str,
        workspace_path: str,
        timeout_seconds: float | None = None,
        event_callback: Callable[[AgentEvent], None] | None = None,
    ) -> AgentExecutionResult:
        """Executes a coding task prompt within the specified workspace boundary."""

    @abstractmethod
    async def cancel(self) -> None:
        """Gracefully interrupts and cancels in-flight agent execution."""

    @abstractmethod
    async def close(self) -> None:
        """Cleans up harness resources and terminates background worker processes."""

    async def __aenter__(self) -> "AgentRuntime":
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()
