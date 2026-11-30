"""Deterministic MockPlannerProvider for unit, integration, and CI testing."""

import time
from typing import Any
from src.planner.interface import PlannerProvider
from src.planner.models import PlannerRequest, PlannerResponse, PlanningFatalError


class MockPlannerProvider(PlannerProvider):
    """Programmable mock provider for deterministic tests without network or LLM dependencies."""

    def __init__(self, provider_id: str = "mock-planner", default_model: str = "mock-gpt"):
        self._provider_id = provider_id
        self._default_model = default_model
        self._responses_queue: list[str | Exception] = []
        self.recorded_requests: list[PlannerRequest] = []
        self.call_count: int = 0

    @property
    def provider_id(self) -> str:
        return self._provider_id

    def enqueue_response(self, response_text_or_exception: str | Exception) -> None:
        """Enqueues a scripted response or exception for subsequent calls."""
        self._responses_queue.append(response_text_or_exception)

    async def generate_plan_raw(self, request: PlannerRequest) -> PlannerResponse:
        """Pops the next enqueued response or generates a default minimal valid plan."""
        self.call_count += 1
        self.recorded_requests.append(request)
        start_time = time.monotonic()

        if self._responses_queue:
            next_item = self._responses_queue.pop(0)
            if isinstance(next_item, Exception):
                raise next_item
            raw_text = next_item
        else:
            # Default minimal valid plan
            raw_text = f"""{{
                "summary": "Default mock plan for {request.project_id}",
                "tasks": [
                    {{
                        "id": "TASK-001",
                        "title": "Initial Setup",
                        "description": "Scaffold core structures",
                        "objective": "Initialize the base project architecture",
                        "priority": "HIGH",
                        "acceptance_criteria": ["Files exist", "Tests pass"],
                        "verification_commands": ["pytest tests/"]
                    }},
                    {{
                        "id": "TASK-002",
                        "title": "Feature Implementation",
                        "description": "Implement the main logic",
                        "objective": "Complete feature requirements",
                        "priority": "MEDIUM",
                        "acceptance_criteria": ["Feature works"],
                        "verification_commands": ["pytest tests/"]
                    }}
                ],
                "dependencies": [
                    {{
                        "task_id": "TASK-002",
                        "depends_on_task_id": "TASK-001",
                        "dependency_type": "BLOCKING"
                    }}
                ]
            }}"""

        duration = time.monotonic() - start_time
        return PlannerResponse(
            raw_response=raw_text,
            provider_id=self.provider_id,
            model_name=self._default_model,
            prompt_tokens=150,
            completion_tokens=200,
            total_tokens=350,
            duration_seconds=duration,
        )
