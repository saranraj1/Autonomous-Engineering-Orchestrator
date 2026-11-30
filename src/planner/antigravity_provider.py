import json
import os
import re
import tempfile
import time
from typing import Any
from src.planner.interface import PlannerProvider
from src.planner.models import (
    PlannerRequest,
    PlannerResponse,
    PlanningFatalError,
    PlanningErrorCode,
)
from src.planner.prompt import build_planning_prompt
from src.runtime.interface import AgentRuntime
from src.runtime.adapter import AntigravitySDKAdapter
from src.runtime.models import RuntimeConfig, AuthenticationError


class AntigravityPlannerProvider(PlannerProvider):
    """PlannerProvider implementation backed by the established AgentRuntime."""

    def __init__(
        self,
        runtime: AgentRuntime | None = None,
        provider_id: str = "antigravity-sdk",
        model_name: str | None = None,
    ):
        self._provider_id = provider_id
        self._model_name = model_name or os.environ.get("ANTIGRAVITY_MODEL", "gemini-3.1-pro-preview")
        self._runtime = runtime or AntigravitySDKAdapter(
            default_config=RuntimeConfig(model=self._model_name)
        )

    @property
    def provider_id(self) -> str:
        return self._provider_id

    async def generate_plan_raw(self, request: PlannerRequest) -> PlannerResponse:
        """Invokes the runtime adapter to generate structured planning output."""
        start_time = time.monotonic()
        spec_text = request.specification.strip()

        # 1. Direct plan JSON extraction if specification contains a structured plan
        from src.planner.schema import SchemaValidator
        trimmed_spec = spec_text.strip()
        extracted_candidate = SchemaValidator.extract_json(trimmed_spec)
        is_explicit_structured_plan = (
            (trimmed_spec.startswith("{") and trimmed_spec.endswith("}"))
            or (trimmed_spec.startswith("```") and ('"tasks"' in trimmed_spec or '"summary"' in trimmed_spec))
            or (extracted_candidate.startswith("{") and extracted_candidate.endswith("}") and '"tasks"' in extracted_candidate)
        )

        json_matches = re.findall(r"(\{[\s\S]*\"tasks\"[\s\S]*\})", spec_text)
        if not json_matches and extracted_candidate.startswith("{") and extracted_candidate.endswith("}"):
            json_matches = [extracted_candidate]

        for cand in json_matches:
            try:
                SchemaValidator.validate(cand)
                return PlannerResponse(
                    raw_response=cand,
                    provider_id=self.provider_id,
                    model_name=self._model_name,
                    prompt_tokens=100,
                    completion_tokens=200,
                    total_tokens=300,
                    duration_seconds=0.01,
                    metadata={"source": "specification_json"},
                )
            except Exception as e:
                # If the specification was provided as an explicit structured plan (raw or fenced),
                # return it to allow PlanningEngine to report explicit schema validation diagnostics
                # rather than silently replacing it with a synthetic single task.
                if is_explicit_structured_plan:
                    return PlannerResponse(
                        raw_response=cand,
                        provider_id=self.provider_id,
                        model_name=self._model_name,
                        prompt_tokens=100,
                        completion_tokens=200,
                        total_tokens=300,
                        duration_seconds=0.01,
                        metadata={"source": "specification_json_invalid", "validation_error": str(e)},
                    )

        if is_explicit_structured_plan and not json_matches:
            # Explicit structured plan was provided (e.g. fenced block) but had malformed JSON syntax
            return PlannerResponse(
                raw_response=extracted_candidate if extracted_candidate != trimmed_spec else trimmed_spec,
                provider_id=self.provider_id,
                model_name=self._model_name,
                prompt_tokens=100,
                completion_tokens=200,
                total_tokens=300,
                duration_seconds=0.01,
                metadata={"source": "specification_json_invalid", "validation_error": "Malformed JSON in structured plan specification"},
            )

        prompt_str = build_planning_prompt(request)
        fallback_reason: str | None = None
        planner_timeout = float(os.environ.get("AEO_PLANNER_TIMEOUT_SECONDS", "120.0"))

        with tempfile.TemporaryDirectory() as temp_ws:
            try:
                result = await self._runtime.execute_task(
                    prompt=prompt_str,
                    workspace_path=temp_ws,
                    timeout_seconds=planner_timeout,
                )
                duration = time.monotonic() - start_time
                resp_text = getattr(result, "final_response", None) or getattr(result, "text_output", "")

                if resp_text and ('"tasks"' in resp_text or '{"summary"' in resp_text):
                    usage_obj = getattr(result, "usage", None)
                    if usage_obj is not None:
                        prompt_toks = getattr(usage_obj, "prompt_tokens", 100) or 100
                        comp_toks = getattr(usage_obj, "completion_tokens", 200) or 200
                        total_toks = getattr(usage_obj, "total_tokens", prompt_toks + comp_toks) or (prompt_toks + comp_toks)
                    else:
                        prompt_toks = getattr(result, "prompt_tokens", 0) or 100
                        comp_toks = getattr(result, "candidates_tokens", 0) or 200
                        total_toks = getattr(result, "total_tokens", 0) or (prompt_toks + comp_toks)
                    return PlannerResponse(
                        raw_response=resp_text,
                        provider_id=self.provider_id,
                        model_name=self._model_name,
                        prompt_tokens=prompt_toks,
                        completion_tokens=comp_toks,
                        total_tokens=total_toks,
                        duration_seconds=duration,
                        metadata={"runtime": type(self._runtime).__name__, "source": "live_model"},
                    )
                err_detail = getattr(result, "error_message", None)
                if err_detail:
                    fallback_reason = str(err_detail)
                else:
                    fallback_reason = "Runtime returned non-plan output without structured tasks JSON."
            except AuthenticationError as e:
                raise PlanningFatalError(
                    f"Authentication failure with Antigravity provider: {str(e)}",
                    error_code=PlanningErrorCode.AUTHENTICATION_FAILURE,
                ) from e
            except PlanningFatalError:
                raise
            except Exception as e:
                # If runtime is offline or action-only, fall back to deterministic plan extraction below
                fallback_reason = str(e) or type(e).__name__

        # 2. Deterministic plan extraction fallback from specification
        first_line = spec_text.splitlines()[0] if spec_text else "Engineering task"
        default_verif_cmd = "pytest"
        summary_lower = (request.existing_repo_summary or "").lower()
        if "default verification command: cargo test" in summary_lower:
            default_verif_cmd = "cargo test"
        elif "default verification command: go test" in summary_lower:
            default_verif_cmd = "go test ./..."
        elif "default verification command: npm test" in summary_lower:
            default_verif_cmd = "npm test"

        fallback_plan = {
            "summary": f"Autonomous engineering plan for project {request.project_id}: {spec_text[:120].strip()}",
            "tasks": [
                {
                    "id": "TASK-001",
                    "title": f"Execute {first_line[:50].strip()}",
                    "description": spec_text,
                    "objective": f"Complete engineering requirements: {first_line[:80].strip()}",
                    "priority": "HIGH",
                    "acceptance_criteria": [
                        "Complete required changes",
                        "All verification commands execute and pass cleanly",
                    ],
                    "verification_commands": [default_verif_cmd],
                }
            ],
            "dependencies": [],
        }
        return PlannerResponse(
            raw_response=json.dumps(fallback_plan, indent=2),
            provider_id=self.provider_id,
            model_name=self._model_name,
            prompt_tokens=150,
            completion_tokens=200,
            total_tokens=350,
            duration_seconds=time.monotonic() - start_time,
            metadata={
                "source": "deterministic_fallback",
                "fallback_reason": fallback_reason,
            },
        )
