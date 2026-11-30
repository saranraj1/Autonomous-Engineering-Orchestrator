"""Role implementations for specialized multi-agent evaluation participants."""

from __future__ import annotations
import ast
import inspect
import json
import os
import re
import time
import uuid
from typing import Any, Protocol

from src.benchmarking.multi_agent.invocation_tracker import ModelInvocationTracker
from src.benchmarking.multi_agent.ledger import InterAgentMessageLedger
from src.benchmarking.multi_agent.models import (
    AgentRole,
    Condition,
    MultiAgentTaskSpec,
    PlanResult,
    ReviewerResult,
    ReviewerVerdict,
    ProviderInfrastructureError,
    ProviderQuotaExhaustedError,
    ProviderAuthenticationError,
    ProviderUnavailableError,
    classify_provider_error,
    compute_sha256,
    utc_now_iso,
)
from src.diagnostics.models import FailureClass, INT5_K_MAX
from src.diagnostics.redaction import SecretRedactor
from src.policies.confinement import is_path_inside_workspace, is_sensitive_path


class RoleOutputParseError(ValueError):
    """Raised when role output cannot be parsed into structured file mutations."""


class GeneratedSourceSyntaxError(SyntaxError):
    """Raised when generated Python source fails AST syntax pre-flight validation."""


class PathTraversalSecurityError(PermissionError):
    """Raised when an agent attempts to access or modify a path outside workspace or a sensitive path."""


def parse_and_validate_code_mutations(
    raw_output: str,
    expected_files: tuple[str, ...] | list[str] | None = None,
    workspace_path: str = "",
) -> dict[str, str]:
    """Strictly parses model output into structured file mutations with AST syntax validation.

    Hierarchy:
    1. Structured JSON dictionary (direct or within ```json fence).
    2. Controlled Markdown extraction fallback:
       - Isolates code within ```python / ```py / ``` fences.
       - Strips opening/closing fences, leading/trailing commentary, and conversational text.
       - Maps extracted source to expected target file(s).
    3. AST Pre-Flight Gate:
       - Runs ast.parse() against any Python source file.
       - If invalid, raises GeneratedSourceSyntaxError (does NOT write to workspace).

    Prohibitions:
    - Never falls back to dumping raw conversation or unparsed markdown into source files.
    - If neither JSON nor valid code block is present, raises RoleOutputParseError.
    """
    import ast
    import re

    cleaned = raw_output.strip()
    if not cleaned:
        raise RoleOutputParseError("ROLE_OUTPUT_PARSE_ERROR: Empty model response")

    # 1. Attempt JSON parsing
    parsed_json = None
    if "```json" in cleaned:
        try:
            json_block = cleaned.split("```json", 1)[1].split("```", 1)[0].strip()
            parsed_json = json.loads(json_block)
        except Exception:
            parsed_json = None
    else:
        try:
            parsed_json = json.loads(cleaned)
        except Exception:
            parsed_json = None

    file_mutations: dict[str, str] = {}

    if isinstance(parsed_json, dict):
        # Unwrap nested 'files' key if present
        target_dict = parsed_json.get("files", parsed_json) if isinstance(parsed_json.get("files"), dict) else parsed_json
        for path, content in target_dict.items():
            if isinstance(path, str) and isinstance(content, str):
                file_mutations[path] = content

    # 2. Controlled Markdown Extraction Fallback
    if not file_mutations:
        # Match fenced code blocks
        blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)\n```", cleaned, flags=re.DOTALL)
        if not blocks:
            # Try matching fence without explicit newline
            blocks = re.findall(r"```(?:python|py)?\s*(.*?)\s*```", cleaned, flags=re.DOTALL)

        if blocks and expected_files:
            target_file = expected_files[0]
            code = blocks[0].strip() + "\n"
            file_mutations[target_file] = code
        elif blocks and not expected_files:
            # Single file unnamed target
            file_mutations["solution.py"] = blocks[0].strip() + "\n"
        else:
            raise RoleOutputParseError("ROLE_OUTPUT_PARSE_ERROR: No valid JSON or markdown code block found in output")

    if not file_mutations:
        raise RoleOutputParseError("ROLE_OUTPUT_PARSE_ERROR: No file mutations extracted from model response")

    # 3. Path Confinement Gate
    if workspace_path:
        for file_path in file_mutations.keys():
            full_path = os.path.normpath(
                file_path if os.path.isabs(file_path) else os.path.join(workspace_path, file_path)
            )
            if not is_path_inside_workspace(full_path, workspace_path):
                raise PathTraversalSecurityError(f"Path '{file_path}' escapes workspace boundary '{workspace_path}'")
            if is_sensitive_path(full_path):
                raise PathTraversalSecurityError(f"Path '{file_path}' is classified as a sensitive secret file")

    # 4. AST Pre-Flight Gate on all Python files
    for file_path, file_content in file_mutations.items():
        if file_path.endswith(".py"):
            try:
                ast.parse(file_content, filename=file_path)
            except SyntaxError as e:
                raise GeneratedSourceSyntaxError(
                    f"GENERATED_SOURCE_SYNTAX_INVALID: File '{file_path}' contains syntax error: {e}"
                ) from e

    return file_mutations


class ModelCallable(Protocol):
    """Protocol for model execution callables used by agents."""

    def __call__(self, prompt: str, system_prompt: str | None = None) -> str:
        ...


class BaseAgent:
    """Base class for Phase 8 evaluation participants."""

    def __init__(
        self,
        role: AgentRole,
        task_spec: MultiAgentTaskSpec,
        workspace_path: str,
        invocation_tracker: ModelInvocationTracker,
        message_ledger: InterAgentMessageLedger,
        model_callable: ModelCallable,
        provider: str = "mock-provider",
        model: str = "mock-model-v1",
    ) -> None:
        self.role = role
        self.task_spec = task_spec
        self.workspace_path = workspace_path
        self.invocation_tracker = invocation_tracker
        self.message_ledger = message_ledger
        self.model_callable = model_callable
        self.provider = provider
        self.model = model

    def _validate_path_confinement(self, target_path: str) -> None:
        """Validates that a path is strictly inside the workspace and non-sensitive."""
        full_path = os.path.normpath(
            target_path if os.path.isabs(target_path) else os.path.join(self.workspace_path, target_path)
        )
        if not is_path_inside_workspace(full_path, self.workspace_path):
            raise PathTraversalSecurityError(f"Path '{target_path}' escapes workspace boundary '{self.workspace_path}'")
        if is_sensitive_path(full_path):
            raise PathTraversalSecurityError(f"Path '{target_path}' is classified as a sensitive secret file")

    def _read_file_safe(self, rel_path: str) -> str:
        """Safely reads a file within workspace boundary."""
        target_path = os.path.join(self.workspace_path, rel_path)
        self._validate_path_confinement(target_path)
        if not os.path.exists(target_path):
            return ""
        with open(target_path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()

    def _list_workspace_files(self) -> list[str]:
        """Lists files within workspace boundary."""
        files = []
        for root, _, filenames in os.walk(self.workspace_path):
            if ".git" in root or "__pycache__" in root:
                continue
            for fname in filenames:
                full_path = os.path.join(root, fname)
                rel_path = os.path.relpath(full_path, self.workspace_path)
                files.append(rel_path)
        return sorted(files)

    def _call_model(self, prompt: str, system_prompt: str | None = None) -> str:
        """Invokes model_callable with runtime provider health verification."""
        kwargs: dict[str, Any] = {}
        try:
            sig = inspect.signature(self.model_callable)
            params = sig.parameters
            has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
            if has_var_kw:
                kwargs["system_prompt"] = system_prompt
                kwargs["workspace_path"] = self.workspace_path
            else:
                if "system_prompt" in params:
                    kwargs["system_prompt"] = system_prompt
                if "workspace_path" in params:
                    kwargs["workspace_path"] = self.workspace_path
        except (ValueError, TypeError):
            kwargs = {}

        try:
            res = self.model_callable(prompt, **kwargs)
        except Exception as exc:
            prov_err = classify_provider_error(exc)
            if prov_err:
                raise prov_err from exc
            raise

        # Check returned payload for provider-level errors only if structured as an error envelope or explicit HTTP/provider error payload.
        # Invariant: Generated model content must NEVER, by itself, be sufficient evidence of provider failure.
        prov_err = None
        if isinstance(res, dict):
            if any(k in res for k in ("error", "status", "status_code", "code")):
                prov_err = classify_provider_error(res)
        elif isinstance(res, str):
            stripped = res.strip()
            is_potential_error_envelope = (
                (stripped.startswith("{") and any(k in stripped for k in ('"error"', '"status"', '"status_code"')))
                or bool(re.match(r"^\s*(?:HTTP\b|status\s*[:=]?\s*429|error\s*[:=]?\s*429|429\s+Too Many Requests|reached\s+your\b[^\n\r]*?\busage\s+limit|usage\s+limit\s+reached|rate[\s\-_]*limit)", stripped, re.I))
            )
            if is_potential_error_envelope:
                prov_err = classify_provider_error(res)

        if prov_err:
            raise prov_err

        return res


class PlannerAgent(BaseAgent):
    """Planner / Decomposer agent: Read-only analysis producing structured execution plans."""

    def __init__(
        self,
        task_spec: MultiAgentTaskSpec,
        workspace_path: str,
        invocation_tracker: ModelInvocationTracker,
        message_ledger: InterAgentMessageLedger,
        model_callable: ModelCallable,
        provider: str = "mock-provider",
        model: str = "mock-model-v1",
    ) -> None:
        super().__init__(
            role=AgentRole.PLANNER,
            task_spec=task_spec,
            workspace_path=workspace_path,
            invocation_tracker=invocation_tracker,
            message_ledger=message_ledger,
            model_callable=model_callable,
            provider=provider,
            model=model,
        )

    def generate_plan(self) -> PlanResult:
        """Inspects workspace and task specification to produce a structured plan.
        
        Invariant: Planner is strictly read-only and cannot modify files or run tests.
        """
        files = self._list_workspace_files()
        file_contexts = {f: self._read_file_safe(f) for f in files}

        prompt = (
            f"Role: Software Architecture Planner\n"
            f"Task: {self.task_spec.title}\n"
            f"Description: {self.task_spec.description}\n"
            f"Acceptance Criteria:\n" + "\n".join(f"- {c}" for c in self.task_spec.acceptance_criteria) + "\n"
            f"Existing Files:\n" + json.dumps(file_contexts, indent=2) + "\n"
            f"Produce a concise, step-by-step implementation plan."
        )

        start_time_iso = utc_now_iso()
        t0 = time.perf_counter()
        raw_output = self._call_model(
            prompt,
            system_prompt="You are a senior software planner.",
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0
        end_time_iso = utc_now_iso()

        input_tokens = len(prompt.split()) * 2
        output_tokens = len(raw_output.split()) * 2

        inv_record = self.invocation_tracker.record_invocation(
            role=self.role,
            provider=self.provider,
            model=self.model,
            input_text=prompt,
            output_text=raw_output,
            start_time=start_time_iso,
            end_time=end_time_iso,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

        plan_id = f"plan-{uuid.uuid4().hex[:8]}"
        plan_hash = compute_sha256(raw_output)

        plan_result = PlanResult(
            plan_id=plan_id,
            task_id=self.task_spec.id,
            structured_plan=raw_output,
            model_invocation_id=inv_record.invocation_id,
            plan_sha256=plan_hash,
            token_count=output_tokens,
            latency_ms=latency_ms,
        )

        # Record plan into append-only inter-agent ledger
        self.message_ledger.record_message(
            sender_role=AgentRole.PLANNER,
            receiver_role=AgentRole.IMPLEMENTER,
            payload_type="STRUCTURED_PLAN",
            payload_content=raw_output,
            token_count=output_tokens,
        )

        return plan_result


class ImplementerAgent(BaseAgent):
    """Implementer agent: Applies file modifications within workspace boundary."""

    def __init__(
        self,
        task_spec: MultiAgentTaskSpec,
        workspace_path: str,
        invocation_tracker: ModelInvocationTracker,
        message_ledger: InterAgentMessageLedger,
        model_callable: ModelCallable,
        provider: str = "mock-provider",
        model: str = "mock-model-v1",
    ) -> None:
        super().__init__(
            role=AgentRole.IMPLEMENTER,
            task_spec=task_spec,
            workspace_path=workspace_path,
            invocation_tracker=invocation_tracker,
            message_ledger=message_ledger,
            model_callable=model_callable,
            provider=provider,
            model=model,
        )

    def _write_file_safe(self, rel_path: str, content: str) -> None:
        """Safely writes a file within workspace boundary, creating parent dirs if needed."""
        target_path = os.path.normpath(
            rel_path if os.path.isabs(rel_path) else os.path.join(self.workspace_path, rel_path)
        )
        self._validate_path_confinement(target_path)
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        with open(target_path, "w", encoding="utf-8") as f:
            f.write(content)

    def execute_implementation(self, plan: PlanResult | None = None, parent_invocation_id: str | None = None) -> dict[str, str]:
        """Executes exactly ONE code generation pass.
        
        Applies changes to workspace using confinement-validated writes.
        Returns mapping of modified files.
        """
        files = self._list_workspace_files()
        file_contexts = {f: self._read_file_safe(f) for f in files}

        prompt = (
            f"Role: Software Implementation Engineer\n"
            f"Task: {self.task_spec.title}\n"
            f"Description: {self.task_spec.description}\n"
            f"Acceptance Criteria:\n" + "\n".join(f"- {c}" for c in self.task_spec.acceptance_criteria) + "\n"
        )
        if plan:
            prompt += f"\nArchitectural Plan:\n{plan.structured_plan}\n"
        prompt += f"\nExisting Files:\n" + json.dumps(file_contexts, indent=2) + "\n"
        prompt += f"\nProvide code changes as a JSON object mapping file paths to full file contents."

        start_time_iso = utc_now_iso()
        t0 = time.perf_counter()
        raw_output = self._call_model(
            prompt,
            system_prompt="You are a software engineer.",
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0
        end_time_iso = utc_now_iso()

        input_tokens = len(prompt.split()) * 2
        output_tokens = len(raw_output.split()) * 2

        self.invocation_tracker.record_invocation(
            role=self.role,
            provider=self.provider,
            model=self.model,
            input_text=prompt,
            output_text=raw_output,
            start_time=start_time_iso,
            end_time=end_time_iso,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            parent_invocation_id=parent_invocation_id,
        )

        modified_files: dict[str, str] = {}
        try:
            mutations = parse_and_validate_code_mutations(
                raw_output=raw_output,
                expected_files=self.task_spec.expected_files,
                workspace_path=self.workspace_path,
            )
            for path, content in mutations.items():
                self._write_file_safe(path, content)
                modified_files[path] = content
        except PathTraversalSecurityError:
            raise
        except (RoleOutputParseError, GeneratedSourceSyntaxError):
            # Parse or syntax errors fail closed safely without modifying workspace
            pass

        return modified_files


class ReviewerAgent(BaseAgent):
    """Reviewer agent: Read-only critic evaluating diffs against criteria."""

    def __init__(
        self,
        task_spec: MultiAgentTaskSpec,
        workspace_path: str,
        invocation_tracker: ModelInvocationTracker,
        message_ledger: InterAgentMessageLedger,
        model_callable: ModelCallable,
        provider: str = "mock-provider",
        model: str = "mock-model-v1",
    ) -> None:
        super().__init__(
            role=AgentRole.REVIEWER,
            task_spec=task_spec,
            workspace_path=workspace_path,
            invocation_tracker=invocation_tracker,
            message_ledger=message_ledger,
            model_callable=model_callable,
            provider=provider,
            model=model,
        )

    def review_code(self, plan: PlanResult | None = None, parent_invocation_id: str | None = None) -> ReviewerResult:
        """Produces advisory critique.
        
        Invariant: Reviewer is strictly read-only, cannot modify files, and cannot trigger extra generation.
        """
        files = self._list_workspace_files()
        file_contexts = {f: self._read_file_safe(f) for f in files}

        prompt = (
            f"Role: Independent Code Reviewer\n"
            f"Task Title: {self.task_spec.title}\n"
            f"Acceptance Criteria:\n" + "\n".join(f"- {c}" for c in self.task_spec.acceptance_criteria) + "\n"
        )
        if plan:
            prompt += f"Plan:\n{plan.structured_plan}\n"
        prompt += f"Current Workspace State:\n{json.dumps(file_contexts, indent=2)}\n"
        prompt += (
            "Evaluate whether the implementation satisfies criteria. "
            "Output JSON with verdict ('PASS_RECOMMENDATION', 'CONCERN', 'CRITICAL_CONCERN') and findings."
        )

        start_time_iso = utc_now_iso()
        t0 = time.perf_counter()
        raw_output = self._call_model(
            prompt,
            system_prompt="You are an objective code reviewer.",
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0
        end_time_iso = utc_now_iso()

        input_tokens = len(prompt.split()) * 2
        output_tokens = len(raw_output.split()) * 2

        inv_record = self.invocation_tracker.record_invocation(
            role=self.role,
            provider=self.provider,
            model=self.model,
            input_text=prompt,
            output_text=raw_output,
            start_time=start_time_iso,
            end_time=end_time_iso,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            parent_invocation_id=parent_invocation_id,
        )

        verdict = ReviewerVerdict.PASS_RECOMMENDATION
        findings: list[str] = []
        try:
            if "```json" in raw_output:
                json_str = raw_output.split("```json")[1].split("```")[0].strip()
                data = json.loads(json_str)
            else:
                data = json.loads(raw_output)
            
            raw_v = str(data.get("verdict", "")).upper()
            if "CRITICAL" in raw_v:
                verdict = ReviewerVerdict.CRITICAL_CONCERN
            elif "CONCERN" in raw_v:
                verdict = ReviewerVerdict.CONCERN
            else:
                verdict = ReviewerVerdict.PASS_RECOMMENDATION
            
            findings = data.get("findings", ["Review completed."])
        except Exception:
            findings = ["Review completed without parseable structured findings."]

        result = ReviewerResult(
            verdict=verdict,
            findings=tuple(findings),
            acceptance_criterion="ALL",
            severity=verdict.value,
            evidence=raw_output[:200],
            model_invocation_id=inv_record.invocation_id,
            content_sha256=compute_sha256(raw_output),
            token_count=output_tokens,
        )

        # Record review into append-only ledger
        self.message_ledger.record_message(
            sender_role=AgentRole.REVIEWER,
            receiver_role=AgentRole.IMPLEMENTER,
            payload_type="REVIEW_CRITIQUE",
            payload_content=raw_output,
            token_count=output_tokens,
        )

        return result


class DiagnosticRepairAgent(BaseAgent):
    """Diagnostic self-repair specialist enforcing K_max = 1."""

    def __init__(
        self,
        task_spec: MultiAgentTaskSpec,
        workspace_path: str,
        invocation_tracker: ModelInvocationTracker,
        message_ledger: InterAgentMessageLedger,
        model_callable: ModelCallable,
        provider: str = "mock-provider",
        model: str = "mock-model-v1",
    ) -> None:
        super().__init__(
            role=AgentRole.DIAGNOSTIC_REPAIR,
            task_spec=task_spec,
            workspace_path=workspace_path,
            invocation_tracker=invocation_tracker,
            message_ledger=message_ledger,
            model_callable=model_callable,
            provider=provider,
            model=model,
        )

    def _write_file_safe(self, rel_path: str, content: str) -> None:
        """Safely writes a file within workspace boundary."""
        target_path = os.path.normpath(
            rel_path if os.path.isabs(rel_path) else os.path.join(self.workspace_path, rel_path)
        )
        self._validate_path_confinement(target_path)
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        with open(target_path, "w", encoding="utf-8") as f:
            f.write(content)

    def execute_repair(
        self,
        failure_traceback: str,
        parent_invocation_id: str | None = None,
    ) -> dict[str, str]:
        """Executes bounded diagnostic repair (K_max = 1)."""
        redacted_traceback = SecretRedactor.redact(failure_traceback)
        files = self._list_workspace_files()
        file_contexts = {f: self._read_file_safe(f) for f in files}

        prompt = (
            f"Role: Diagnostic Self-Repair Specialist (INT-5 Bounded Recovery K=1)\n"
            f"Task: {self.task_spec.title}\n"
            f"Failure Output / Traceback:\n{redacted_traceback}\n"
            f"Current Workspace Files:\n{json.dumps(file_contexts, indent=2)}\n"
            f"Provide targeted bug fixes as a JSON mapping of file path to corrected contents."
        )

        start_time_iso = utc_now_iso()
        t0 = time.perf_counter()
        raw_output = self._call_model(
            prompt,
            system_prompt="You are a diagnostic bug repair engineer.",
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0
        end_time_iso = utc_now_iso()

        input_tokens = len(prompt.split()) * 2
        output_tokens = len(raw_output.split()) * 2

        self.invocation_tracker.record_invocation(
            role=self.role,
            provider=self.provider,
            model=self.model,
            input_text=prompt,
            output_text=raw_output,
            start_time=start_time_iso,
            end_time=end_time_iso,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            parent_invocation_id=parent_invocation_id,
        )

        modified_files: dict[str, str] = {}
        try:
            mutations = parse_and_validate_code_mutations(
                raw_output=raw_output,
                expected_files=self.task_spec.expected_files,
                workspace_path=self.workspace_path,
            )
            for path, content in mutations.items():
                self._write_file_safe(path, content)
                modified_files[path] = content
        except PathTraversalSecurityError:
            raise
        except (RoleOutputParseError, GeneratedSourceSyntaxError):
            # Parse or syntax errors fail closed safely without modifying workspace
            pass

        # Record repair into append-only ledger
        self.message_ledger.record_message(
            sender_role=AgentRole.DIAGNOSTIC_REPAIR,
            receiver_role=AgentRole.IMPLEMENTER,
            payload_type="REPAIR_PATCH",
            payload_content=raw_output,
            token_count=output_tokens,
        )

        return modified_files
