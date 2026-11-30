"""Domain models, schemas, and telemetry records for Phase 8 Multi-Agent Evaluation."""

from __future__ import annotations
import ast
import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import re
from typing import Any
import uuid


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


def compute_sha256(content: str) -> str:
    """Computes SHA-256 hash of a string."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


class FailureTaxonomy(str, Enum):
    """Explicit distinction across evaluation failure dimensions."""

    TASK_FAILURE = "TASK_FAILURE"
    INFRASTRUCTURE_FAILURE = "INFRASTRUCTURE_FAILURE"
    EXPERIMENT_INVALIDATION = "EXPERIMENT_INVALIDATION"


class ProviderInfrastructureError(RuntimeError):
    """Base exception for upstream model provider infrastructure outages."""


class ProviderQuotaExhaustedError(ProviderInfrastructureError):
    """Raised when upstream provider returns HTTP 429 or quota limit exhaustion."""


class ProviderAuthenticationError(ProviderInfrastructureError):
    """Raised when upstream provider returns HTTP 401/403 authentication/permission failure."""


class ProviderUnavailableError(ProviderInfrastructureError):
    """Raised when upstream provider returns HTTP 503, connection refused, or timeout."""


class InvalidStateTransitionError(ValueError):
    """Raised when an illegal experiment state transition is attempted."""


class ExperimentState(str, Enum):
    """Lifecycle states of an evaluation experiment."""

    INITIALIZED = "INITIALIZED"
    PREFLIGHT_CHECK = "PREFLIGHT_CHECK"
    RUNNING = "RUNNING"
    REPAIRING = "REPAIRING"
    TASK_COMPLETED = "TASK_COMPLETED"
    SUITE_COMPLETED = "SUITE_COMPLETED"
    ABORTED_PROVIDER_FAILURE = "ABORTED_PROVIDER_FAILURE"


class ExperimentStateMachine:
    """Strict state machine enforcing non-bypassable experiment lifecycle invariants."""

    _VALID_TRANSITIONS: dict[ExperimentState, set[ExperimentState]] = {
        ExperimentState.INITIALIZED: {
            ExperimentState.PREFLIGHT_CHECK,
            ExperimentState.RUNNING,
            ExperimentState.ABORTED_PROVIDER_FAILURE,
        },
        ExperimentState.PREFLIGHT_CHECK: {
            ExperimentState.RUNNING,
            ExperimentState.ABORTED_PROVIDER_FAILURE,
        },
        ExperimentState.RUNNING: {
            ExperimentState.REPAIRING,
            ExperimentState.TASK_COMPLETED,
            ExperimentState.ABORTED_PROVIDER_FAILURE,
        },
        ExperimentState.REPAIRING: {
            ExperimentState.TASK_COMPLETED,
            ExperimentState.ABORTED_PROVIDER_FAILURE,
        },
        ExperimentState.TASK_COMPLETED: {
            ExperimentState.RUNNING,
            ExperimentState.SUITE_COMPLETED,
            ExperimentState.ABORTED_PROVIDER_FAILURE,
        },
        ExperimentState.SUITE_COMPLETED: set(),  # Terminal state
        ExperimentState.ABORTED_PROVIDER_FAILURE: set(),  # Strictly terminal state
    }

    def __init__(self, experiment_id: str, initial_state: ExperimentState = ExperimentState.INITIALIZED) -> None:
        self.experiment_id = experiment_id
        self._current_state = initial_state
        self._history: list[tuple[ExperimentState, str]] = [(initial_state, utc_now_iso())]

    @property
    def current_state(self) -> ExperimentState:
        return self._current_state

    def transition_to(self, new_state: ExperimentState, reason: str = "") -> None:
        """Transitions to new state or raises InvalidStateTransitionError."""
        if self._current_state == ExperimentState.ABORTED_PROVIDER_FAILURE:
            raise InvalidStateTransitionError(
                f"Experiment '{self.experiment_id}' is permanently ABORTED_PROVIDER_FAILURE and cannot transition to '{new_state.value}'."
            )

        valid_targets = self._VALID_TRANSITIONS.get(self._current_state, set())
        if new_state not in valid_targets:
            raise InvalidStateTransitionError(
                f"Illegal state transition from '{self._current_state.value}' to '{new_state.value}' in experiment '{self.experiment_id}'."
            )

        self._current_state = new_state
        self._history.append((new_state, utc_now_iso()))


_CODE_KEYWORDS = {
    "def ", "class ", "import ", "from ", "return ", "async def ",
    "lambda ", "print(", "__init__", "self.", "raise ", "try:", "except ",
    "if ", "elif ", "else:", "for ", "while ", "with ", "assert ", "pass"
}


def _is_model_generated_content(target: Any) -> bool:
    """Returns True if the target exhibits obvious characteristics of model-generated content."""
    if not isinstance(target, str):
        return False
    if "```" in target or '"""' in target or "'''" in target:
        return True
    stripped = target.strip()
    for start_kw in ("def ", "class ", "import ", "from ", "async def ", "raise ", "@", "#", "//"):
        if stripped.startswith(start_kw):
            return True
    matches = sum(1 for kw in _CODE_KEYWORDS if kw in target)
    if matches >= 2:
        return True
    try:
        parsed_ast = ast.parse(target)
        for node in parsed_ast.body:
            # If the entire snippet is a single status/error assignment or annotation for 429, it is an error string, not code
            if len(parsed_ast.body) == 1:
                if isinstance(node, ast.Assign):
                    for target_node in node.targets:
                        if isinstance(target_node, ast.Name) and target_node.id.lower() in ("status", "error", "code", "status_code", "statuscode"):
                            if isinstance(node.value, ast.Constant) and node.value.value == 429:
                                return False
                elif isinstance(node, ast.AnnAssign):
                    if isinstance(node.target, ast.Name) and node.target.id.lower() in ("status", "error", "code", "status_code", "statuscode"):
                        val = getattr(node.value, "value", None) or getattr(node.annotation, "value", None)
                        if val == 429:
                            return False

            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef, ast.Import, ast.ImportFrom, ast.Assert,
                                 ast.If, ast.For, ast.While, ast.With, ast.Return)):
                return True
    except Exception:
        pass
    return False


def _is_file_or_artifact_mapping(data: dict) -> bool:
    """Returns True if a dict represents a mapping of files/artifacts or agent schemas."""
    file_extensions = (
        ".py", ".json", ".yaml", ".yml", ".md", ".txt",
        ".toml", ".sh", ".js", ".ts", ".html", ".css"
    )
    agent_keys = {
        "plan", "verdict", "files", "implementation",
        "analysis", "steps", "task", "feedback", "summary"
    }
    has_file_key = False
    for k in data.keys():
        if isinstance(k, str):
            if k.endswith(file_extensions) or "/" in k or "\\" in k:
                has_file_key = True
            if k.lower() in agent_keys and "error" not in data:
                return True
    if has_file_key and "error" not in data:
        return True
    return False


def _inspect_dict_for_provider_error(d: dict) -> ProviderInfrastructureError | None:
    """Inspects a dict or error envelope for provider error status codes and error payloads."""
    if _is_file_or_artifact_mapping(d):
        return None

    # 1. Check status / code fields
    for key in ("status", "status_code", "code", "statusCode", "error_code"):
        val = d.get(key)
        if val is not None:
            try:
                code = int(val)
                if code == 429:
                    msg = d.get("message") or d.get("error") or d.get("detail") or str(d)
                    return ProviderQuotaExhaustedError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: status={code}: {msg}")
                if code in (401, 403):
                    msg = d.get("message") or d.get("error") or d.get("detail") or str(d)
                    return ProviderAuthenticationError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: status={code}: {msg}")
                if code in (500, 502, 503, 504):
                    msg = d.get("message") or d.get("error") or d.get("detail") or str(d)
                    return ProviderUnavailableError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: status={code}: {msg}")
            except (ValueError, TypeError):
                pass

    # 2. Check explicit error envelope fields
    for err_key in ("error", "error_description"):
        if err_key in d:
            val = d[err_key]
            if isinstance(val, dict):
                for sub_key in ("message", "detail", "error", "error_description"):
                    if sub_key in val:
                        sub_err = _classify_error_message(val[sub_key], is_error_envelope=True)
                        if sub_err:
                            return sub_err
                nested_err = _inspect_dict_for_provider_error(val)
                if nested_err:
                    return nested_err
            err = _classify_error_message(val, is_error_envelope=True)
            if err:
                return err

    return None


def _classify_error_message(msg: Any, is_error_envelope: bool = False) -> ProviderInfrastructureError | None:
    """Helper to inspect error strings/messages with contextual pattern matching."""
    if msg is None:
        return None
    if isinstance(msg, ProviderInfrastructureError):
        return msg

    text = str(msg).strip()
    if not text:
        return None

    if _is_model_generated_content(text):
        return None

    # 1. Quota / Rate Limiting (HTTP 429)
    # Require explicit HTTP status context (e.g. "HTTP 429", "HTTP request failed with status 429", "status 429", "429 Too Many Requests")
    is_429_status = bool(
        re.search(r"\bhttp[^\n\r]*?\b429\b", text, re.I)
        or re.search(r"\b(?:status|error|code|status_code|statuscode)[\'\"]?\s*[:=]?\s*[\'\"]?429\b", text, re.I)
        or re.search(r"\b429\s+too many requests\b", text, re.I)
        or re.search(r"\b429\b[^\n\r]*?\b(?:quota|rate\s*limit|usage\s*limit|too many requests)\b", text, re.I)
    )
    is_usage_limit_phrase = bool(
        re.search(r"\breached\s+your\b[^\n\r]*?\busage\s+limit\b", text, re.I)
        or re.search(r"\busage\s+limit\s+reached\b", text, re.I)
    )
    quota_phrases = [
        "monthly usage limit",
        "weekly usage limit",
        "daily usage limit",
        "usage limit reached",
        "quota exceeded",
        "quota exhausted",
        "rate limit",
        "rate limit exceeded",
        "resource_exhausted",
        "exceeded your current quota",
    ]
    if is_429_status:
        return ProviderQuotaExhaustedError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {text}")
    if is_usage_limit_phrase:
        return ProviderQuotaExhaustedError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {text}")
    for qp in quota_phrases:
        if qp in text.lower():
            return ProviderQuotaExhaustedError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {text}")
    if "too many requests" in text.lower() and ("429" in text or "http" in text.lower()):
        return ProviderQuotaExhaustedError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {text}")
    if is_error_envelope and any(
        p in text.lower() for p in ["usage limit", "rate limit", "quota exceeded", "quota exhausted", "too many requests"]
    ):
        return ProviderQuotaExhaustedError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {text}")

    # 2. Authentication / Authorization (HTTP 401 / 403)
    # Require explicit HTTP status context (e.g. "HTTP 401", "401 Unauthorized", "403 Forbidden")
    is_auth_status = bool(
        re.search(r"\bhttp(?:/[0-9\.]+)?\s*[:=]?\s*40[13]\b", text, re.I)
        or re.search(r"\b40[13]\s+(?:unauthorized|forbidden)\b", text, re.I)
    )
    auth_phrases = [
        "invalid api key",
        "invalid_api_key",
        "authentication failed",
        "unauthorized: invalid",
        "forbidden: access denied",
        "api key expired",
    ]
    if is_auth_status:
        return ProviderAuthenticationError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {text}")
    for ap in auth_phrases:
        if ap in text.lower():
            return ProviderAuthenticationError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {text}")

    # 3. Provider Availability / Transport / Timeout (HTTP 502 / 503 / 504 / Transport)
    # Require explicit HTTP status context (e.g. "HTTP 502", "502 Bad Gateway", "503 Service Unavailable")
    is_5xx_status = bool(
        re.search(r"\bhttp(?:/[0-9\.]+)?\s*[:=]?\s*50[234]\b", text, re.I)
        or re.search(r"\b50[234]\s*[:\-]?\s*(?:bad gateway|service unavailable|gateway time-?out)\b", text, re.I)
    )
    transport_phrases = [
        "connection refused",
        "connection reset by peer",
        "network is unreachable",
        "task timed out after",
        "request timed out after",
    ]
    if is_5xx_status:
        return ProviderUnavailableError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {text}")
    for tp in transport_phrases:
        if tp in text.lower():
            return ProviderUnavailableError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {text}")
    if is_error_envelope and any(
        p in text.lower() for p in ["bad gateway", "service unavailable", "gateway timeout", "gateway time-out"]
    ):
        return ProviderUnavailableError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {text}")
    if re.search(r"\b(?:error|upstream|provider)\s*[:=]\s*(?:bad gateway|service unavailable|gateway time-?out)\b", text, re.I):
        return ProviderUnavailableError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {text}")

    return None


def classify_provider_error(target: Any) -> ProviderInfrastructureError | None:
    """Inspects an exception, response payload, or error envelope for upstream provider failure patterns.

    INVARIANT:
    Generated model content (source code, docstrings, comments, plans, reviews) must
    NEVER, by itself, be sufficient evidence of provider infrastructure failure.
    Provider failures must preferentially be classified from structured exceptions,
    HTTP status codes, transport errors, or explicit error envelopes.
    """
    if target is None:
        return None
    if isinstance(target, ProviderInfrastructureError):
        return target

    # 1. Structured Exception Objects
    if isinstance(target, Exception):
        if isinstance(target, (TimeoutError, asyncio.TimeoutError)):
            return ProviderUnavailableError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {target}")
        if isinstance(target, (ConnectionRefusedError, ConnectionResetError, BrokenPipeError)):
            return ProviderUnavailableError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {target}")

        # Check structured HTTP status attributes
        status_code = getattr(target, "status_code", None) or getattr(target, "status", None)
        resp = getattr(target, "response", None)
        if resp is not None:
            status_code = status_code or getattr(resp, "status_code", None) or getattr(resp, "status", None)
        if status_code is not None:
            try:
                code = int(status_code)
                if code == 429:
                    return ProviderQuotaExhaustedError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: HTTP 429 {target}")
                if code in (401, 403):
                    return ProviderAuthenticationError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: HTTP {code} {target}")
                if code in (500, 502, 503, 504):
                    return ProviderUnavailableError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: HTTP {code} {target}")
            except (ValueError, TypeError):
                pass

        exc_name = type(target).__name__
        if exc_name in ("AuthenticationError",):
            return ProviderAuthenticationError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {target}")
        if exc_name in ("RuntimeTimeoutError",):
            return ProviderUnavailableError(f"INFRASTRUCTURE_PROVIDER_UNAVAILABLE: {target}")

        return _classify_error_message(str(target), is_error_envelope=True)

    # 2. Structured Dict / JSON Error Envelopes
    if isinstance(target, dict):
        return _inspect_dict_for_provider_error(target)

    # 3. String Targets (JSON envelopes or raw error messages)
    if isinstance(target, str):
        stripped = target.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict):
                    err = _inspect_dict_for_provider_error(parsed)
                    if err:
                        return err
                    if _is_file_or_artifact_mapping(parsed):
                        return None
            except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
                pass

        if _is_model_generated_content(target):
            return None

        return _classify_error_message(target, is_error_envelope=False)

    return None



class Condition(str, Enum):
    """Phase 8 Experimental Conditions."""

    CONDITION_A = "CONDITION_A"  # Single-Agent Control
    CONDITION_B = "CONDITION_B"  # Specialized Multi-Agent (Planner + Imp + Rev + Repair)
    CONDITION_C = "CONDITION_C"  # Minimal Multi-Agent (Imp + Rev + Repair)


class AgentRole(str, Enum):
    """Orchestration roles in Phase 8 evaluation."""

    SINGLE_AGENT = "SINGLE_AGENT"
    PLANNER = "PLANNER"
    IMPLEMENTER = "IMPLEMENTER"
    REVIEWER = "REVIEWER"
    DIAGNOSTIC_REPAIR = "DIAGNOSTIC_REPAIR"


class ReviewerVerdict(str, Enum):
    """Advisory critique verdict emitted by Reviewer."""

    PASS_RECOMMENDATION = "PASS_RECOMMENDATION"
    CONCERN = "CONCERN"
    CRITICAL_CONCERN = "CRITICAL_CONCERN"


@dataclass(frozen=True)
class ReviewerResult:
    """Structured advisory review critique."""

    verdict: ReviewerVerdict
    findings: tuple[str, ...]
    acceptance_criterion: str
    severity: str
    evidence: str
    model_invocation_id: str
    timestamp: str = field(default_factory=utc_now_iso)
    content_sha256: str = ""
    token_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict.value,
            "findings": list(self.findings),
            "acceptance_criterion": self.acceptance_criterion,
            "severity": self.severity,
            "evidence": self.evidence,
            "model_invocation_id": self.model_invocation_id,
            "timestamp": self.timestamp,
            "content_sha256": self.content_sha256,
            "token_count": self.token_count,
        }


@dataclass(frozen=True)
class PlanResult:
    """Structured plan emitted by Planner."""

    plan_id: str
    task_id: str
    structured_plan: str
    model_invocation_id: str
    plan_sha256: str
    token_count: int = 0
    latency_ms: float = 0.0
    provenance: str = "ESTIMATED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "task_id": self.task_id,
            "structured_plan": self.structured_plan,
            "model_invocation_id": self.model_invocation_id,
            "plan_sha256": self.plan_sha256,
            "token_count": self.token_count,
            "latency_ms": self.latency_ms,
            "provenance": self.provenance,
        }


@dataclass(frozen=True)
class ModelInvocationRecord:
    """Detailed audit accounting record for an individual model reasoning invocation."""

    invocation_id: str
    parent_invocation_id: str | None
    task_id: str
    condition: Condition
    role: AgentRole
    provider: str
    model: str
    start_time: str
    end_time: str
    latency_ms: float
    input_tokens: int
    output_tokens: int
    token_provenance: str
    cost: float
    cost_provenance: str
    content_hash: str
    success: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "invocation_id": self.invocation_id,
            "parent_invocation_id": self.parent_invocation_id,
            "task_id": self.task_id,
            "condition": self.condition.value,
            "role": self.role.value,
            "provider": self.provider,
            "model": self.model,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "latency_ms": self.latency_ms,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "token_provenance": self.token_provenance,
            "cost": self.cost,
            "cost_provenance": self.cost_provenance,
            "content_hash": self.content_hash,
            "success": self.success,
        }


@dataclass(frozen=True)
class MessageLedgerEntry:
    """Immutable entry in the append-only inter-agent communication ledger."""

    message_id: str
    task_id: str
    condition: Condition
    sender_role: AgentRole
    receiver_role: AgentRole
    timestamp: str
    payload_type: str
    token_count: int
    content_sha256: str
    redaction_applied: bool
    parent_message_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "message_id": self.message_id,
            "task_id": self.task_id,
            "condition": self.condition.value,
            "sender_role": self.sender_role.value,
            "receiver_role": self.receiver_role.value,
            "timestamp": self.timestamp,
            "payload_type": self.payload_type,
            "token_count": self.token_count,
            "content_sha256": self.content_sha256,
            "redaction_applied": self.redaction_applied,
            "parent_message_id": self.parent_message_id,
        }


class ExperimentalFailureTag(str, Enum):
    """Non-invasive experimental metadata tags for coordination failure classification."""

    EXP_COORDINATION_ERROR = "EXP_COORDINATION_ERROR"
    EXP_CONTEXT_LOSS = "EXP_CONTEXT_LOSS"
    EXP_REVIEW_FALSE_ALARM = "EXP_REVIEW_FALSE_ALARM"
    EXP_BUDGET_DEADLOCK = "EXP_BUDGET_DEADLOCK"


@dataclass(frozen=True)
class MultiAgentTaskSpec:
    """Immutable task specification for matched-pair multi-agent evaluation."""

    id: str
    task_class: str  # Class A, B, C, D, E
    title: str
    description: str
    acceptance_criteria: tuple[str, ...]
    verification_commands: tuple[str, ...]
    initial_files: dict[str, str] = field(default_factory=dict)
    expected_files: tuple[str, ...] = field(default_factory=tuple)
    budget_ceiling_usd: float = 0.050
    token_ceiling: int = 10000
    timeout_seconds: int = 300
    task_spec_hash: str = ""

    def __post_init__(self) -> None:
        if not self.task_spec_hash:
            canonical_repr = f"{self.id}|{self.task_class}|{self.title}|{self.description}|{json.dumps(list(self.acceptance_criteria), sort_keys=True)}"
            object.__setattr__(self, "task_spec_hash", compute_sha256(canonical_repr))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "task_class": self.task_class,
            "title": self.title,
            "description": self.description,
            "acceptance_criteria": list(self.acceptance_criteria),
            "verification_commands": list(self.verification_commands),
            "initial_files": self.initial_files,
            "expected_files": list(self.expected_files),
            "budget_ceiling_usd": self.budget_ceiling_usd,
            "token_ceiling": self.token_ceiling,
            "timeout_seconds": self.timeout_seconds,
            "task_spec_hash": self.task_spec_hash,
        }


@dataclass
class ExperimentTelemetry:
    """Comprehensive task-level execution telemetry record."""

    experiment_id: str
    task_id: str
    task_spec_id: str
    condition: Condition
    task_class: str
    first_pass_success: bool = False
    final_success: bool = False
    failure_class: str | None = None
    experimental_failure_tag: ExperimentalFailureTag | None = None
    repair_attempted: bool = False
    repair_success: bool = False
    human_intervention: bool = False
    security_violation: bool = False
    budget_exhausted: bool = False
    wall_clock_ms: float = 0.0
    model_invocation_count: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    estimated_cost: float = 0.0
    cost_provenance: str = "DERIVED_FROM_ESTIMATED_USAGE"
    token_provenance: str = "ESTIMATED"
    latency_provenance: str = "DIRECTLY_MEASURED_PERF_COUNTER"
    verification_duration_ms: float = 0.0
    communication_count: int = 0
    reviewer_verdict: str | None = None
    planner_present: bool = False
    failure_taxonomy: FailureTaxonomy | None = None
    infrastructure_failure: bool = False
    abort_reason: str | None = None
    invocations: list[ModelInvocationRecord] = field(default_factory=list)
    ledger_entries: list[MessageLedgerEntry] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "experiment_id": self.experiment_id,
            "task_id": self.task_id,
            "task_spec_id": self.task_spec_id,
            "condition": self.condition.value,
            "task_class": self.task_class,
            "first_pass_success": self.first_pass_success,
            "final_success": self.final_success,
            "failure_class": self.failure_class,
            "failure_taxonomy": self.failure_taxonomy.value if self.failure_taxonomy else None,
            "infrastructure_failure": self.infrastructure_failure,
            "abort_reason": self.abort_reason,
            "experimental_failure_tag": self.experimental_failure_tag.value if self.experimental_failure_tag else None,
            "repair_attempted": self.repair_attempted,
            "repair_success": self.repair_success,
            "human_intervention": self.human_intervention,
            "security_violation": self.security_violation,
            "budget_exhausted": self.budget_exhausted,
            "wall_clock_ms": self.wall_clock_ms,
            "model_invocation_count": self.model_invocation_count,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "estimated_cost": self.estimated_cost,
            "cost_provenance": self.cost_provenance,
            "token_provenance": self.token_provenance,
            "latency_provenance": self.latency_provenance,
            "verification_duration_ms": self.verification_duration_ms,
            "communication_count": self.communication_count,
            "reviewer_verdict": self.reviewer_verdict,
            "planner_present": self.planner_present,
            "invocations": [inv.to_dict() for inv in self.invocations],
            "ledger_entries": [entry.to_dict() for entry in self.ledger_entries],
        }


@dataclass(frozen=True)
class ExperimentResult:
    """Immutable, complete result package for an individual evaluated task run."""

    experiment_id: str
    protocol_version: str
    git_commit_sha: str
    telemetry: ExperimentTelemetry
    status: str = "COMPLETED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "experiment_id": self.experiment_id,
            "protocol_version": self.protocol_version,
            "git_commit_sha": self.git_commit_sha,
            "status": self.status,
            "telemetry": self.telemetry.to_dict(),
        }
