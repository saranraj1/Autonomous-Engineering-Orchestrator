"""Pydantic schemas and schema validation for structured plan proposals."""

import json
import re
from enum import Enum
from pydantic import BaseModel, Field, field_validator, model_validator
from src.planner.models import PlanSchemaValidationError, PlanningDiagnostic, PlanningErrorCode


class ProposedDependencyType(str, Enum):
    """Supported dependency types in Phase 2."""

    BLOCKING = "BLOCKING"


class ProposedDependency(BaseModel):
    """Pydantic schema representing a proposed dependency edge."""

    task_id: str = Field(..., description="ID of downstream dependent task (e.g. TASK-002)")
    depends_on_task_id: str = Field(..., description="ID of prerequisite task that must complete first (e.g. TASK-001)")
    dependency_type: ProposedDependencyType = Field(
        default=ProposedDependencyType.BLOCKING,
        description="Phase 2 supports ONLY BLOCKING dependencies",
    )

    @model_validator(mode="after")
    def validate_no_self_dependency(self) -> "ProposedDependency":
        if self.task_id == self.depends_on_task_id:
            raise ValueError(f"Self-dependency detected: task '{self.task_id}' cannot depend on itself.")
        return self


class ProposedTask(BaseModel):
    """Pydantic schema representing a proposed task."""

    id: str = Field(..., pattern=r"^TASK-[0-9A-Za-z_-]+$", description="Canonical alphanumeric task ID (e.g. TASK-001)")
    title: str = Field(..., min_length=3, max_length=120, description="Concise task title")
    description: str = Field(..., min_length=3, description="Detailed task description")
    objective: str = Field(..., min_length=3, description="Specific measurable task outcome")
    priority: str = Field(default="MEDIUM", pattern=r"^(CRITICAL|HIGH|MEDIUM|LOW)$", description="Task priority")
    is_required: bool = Field(
        default=True,
        description="Whether this task is mandatory (true) or an optional low-cost hygiene/doc/test leaf (false)",
    )
    acceptance_criteria: list[str] = Field(..., min_length=1, description="List of discrete verification criteria")
    verification_commands: list[str] = Field(..., min_length=1, description="Declarative proposed verification shell commands")

    @field_validator("acceptance_criteria", "verification_commands")
    @classmethod
    def validate_non_empty_items(cls, v: list[str]) -> list[str]:
        cleaned = [item.strip() for item in v if item and item.strip()]
        if not cleaned:
            raise ValueError("List cannot contain only empty or whitespace items.")
        return cleaned


class ProposedPlan(BaseModel):
    """Top-level Pydantic schema representing a complete candidate project plan proposal."""

    summary: str = Field(..., min_length=10, description="High-level plan summary and decomposition strategy")
    tasks: list[ProposedTask] = Field(..., min_length=1, description="Non-empty list of proposed tasks")
    dependencies: list[ProposedDependency] = Field(default_factory=list, description="List of dependency edges")

    @model_validator(mode="after")
    def validate_unique_task_ids_and_known_references(self) -> "ProposedPlan":
        # 1. Unique task IDs
        seen_task_ids: set[str] = set()
        for task in self.tasks:
            if task.id in seen_task_ids:
                raise ValueError(f"Duplicate task ID detected in plan: '{task.id}'. Each task ID must be unique.")
            seen_task_ids.add(task.id)

        # 2. Dependency task reference checks
        seen_edges: set[tuple[str, str]] = set()
        for dep in self.dependencies:
            if dep.task_id not in seen_task_ids:
                raise ValueError(f"Dependency references unknown task_id '{dep.task_id}'.")
            if dep.depends_on_task_id not in seen_task_ids:
                raise ValueError(f"Dependency references unknown depends_on_task_id '{dep.depends_on_task_id}'.")

            edge = (dep.task_id, dep.depends_on_task_id)
            if edge in seen_edges:
                raise ValueError(f"Duplicate dependency edge detected: ({dep.task_id} -> {dep.depends_on_task_id}).")
            seen_edges.add(edge)

        return self


class SchemaValidator:
    """Extracts and validates structured ProposedPlan instances from model output strings."""

    @staticmethod
    def extract_json(raw_text: str) -> str:
        """Extracts JSON string from markdown code-fences or raw text."""
        trimmed = raw_text.strip()

        # If already valid JSON, return immediately
        try:
            json.loads(trimmed)
            return trimmed
        except Exception:
            pass

        # Handle ```json ... ``` or ``` ... ``` outer wrapper code blocks
        if trimmed.startswith("```"):
            code_fence_match = re.search(r"^```(?:json)?\s*([\s\S]*?)\s*```$", trimmed, re.IGNORECASE)
            if code_fence_match:
                cand = code_fence_match.group(1).strip()
                try:
                    json.loads(cand)
                    return cand
                except Exception:
                    pass

        # Handle embedded code blocks that contain JSON
        json_fence_match = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", trimmed, re.IGNORECASE)
        if json_fence_match:
            cand = json_fence_match.group(1).strip()
            try:
                json.loads(cand)
                return cand
            except Exception:
                pass

        # Handle direct JSON substring enclosed in { ... }
        if "{" in trimmed and "}" in trimmed:
            first_brace = trimmed.find("{")
            last_brace = trimmed.rfind("}")
            if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
                cand = trimmed[first_brace : last_brace + 1].strip()
                try:
                    json.loads(cand)
                    return cand
                except Exception:
                    pass
                return cand

        return trimmed

    @classmethod
    def validate(cls, raw_text: str) -> ProposedPlan:
        """Parses and validates a candidate plan proposal, raising PlanSchemaValidationError on failure."""
        json_str = cls.extract_json(raw_text)
        try:
            parsed_dict = json.loads(json_str)
        except Exception as e:
            raise PlanSchemaValidationError(
                message=f"Model output is not valid JSON: {str(e)}",
                details=json_str[:500],
            ) from e

        try:
            return ProposedPlan.model_validate(parsed_dict)
        except Exception as e:
            raise PlanSchemaValidationError(
                message=f"Plan schema validation failed: {str(e)}",
                details=str(e),
            ) from e
