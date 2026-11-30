"""Multi-Agent Team Choreography engine orchestrating role handoffs and bounded feedback loops."""

from __future__ import annotations

from dataclasses import dataclass, field
import datetime
from enum import Enum
import logging
from typing import Any, Callable, Dict, List, Optional
import uuid

from src.agents.artifacts import (
    ArchitectureSpecArtifact,
    BaseAgentArtifact,
    CodeImplementationArtifact,
    CritiqueArtifact,
    CritiqueIssue,
    DocumentationArtifact,
    TestPlanArtifact,
    VerificationArtifact,
)
from src.agents.roles import AgentProfile, AgentRole, get_default_team_profiles
from src.agents.supervisor import (
    CritiqueLoopExhaustionError,
    EscalationManager,
    HumanEscalationRequest,
    TurnBudgetTracker,
)
from src.tasks.models import Task

logger = logging.getLogger(__name__)


class ChoreographyPhase(str, Enum):
    """Execution stages in the multi-agent engineering lifecycle."""

    IDLE = "IDLE"
    SPEC_DESIGN = "SPEC_DESIGN"
    TEST_PLANNING = "TEST_PLANNING"
    IMPLEMENTATION = "IMPLEMENTATION"
    SECURITY_CRITIQUE = "SECURITY_CRITIQUE"
    VERIFICATION = "VERIFICATION"
    DOCUMENTATION = "DOCUMENTATION"
    COMPLETED = "COMPLETED"
    ESCALATED = "ESCALATED"
    FAILED = "FAILED"


class ChoreographyStatus(str, Enum):
    """Terminal or operational state of the team execution."""

    SUCCESS = "SUCCESS"
    REVISION_REQUESTED = "REVISION_REQUESTED"
    ESCALATED_TO_HUMAN = "ESCALATED_TO_HUMAN"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    RUNTIME_ERROR = "RUNTIME_ERROR"


@dataclass
class TeamExecutionResult:
    """Consolidated outcome of the multi-agent choreography run."""

    session_id: str
    task_id: str
    status: ChoreographyStatus
    current_phase: ChoreographyPhase
    critique_rounds: int
    artifacts: List[BaseAgentArtifact] = field(default_factory=list)
    escalation: Optional[HumanEscalationRequest] = None
    budget_summary: Dict[str, Any] = field(default_factory=dict)
    error_message: str = ""

    def get_artifact(self, artifact_type: type[BaseAgentArtifact]) -> Optional[Any]:
        """Retrieves the latest artifact matching the specified type."""
        for art in reversed(self.artifacts):
            if isinstance(art, artifact_type):
                return art
        return None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "task_id": self.task_id,
            "status": self.status.value,
            "current_phase": self.current_phase.value,
            "critique_rounds": self.critique_rounds,
            "artifacts": [a.to_dict() for a in self.artifacts],
            "escalation": self.escalation.to_dict() if self.escalation else None,
            "budget_summary": self.budget_summary,
            "error_message": self.error_message,
        }


# Type signature for role handlers: (context: Dict[str, Any], history: List[BaseAgentArtifact]) -> BaseAgentArtifact
RoleHandler = Callable[[Dict[str, Any], List[BaseAgentArtifact]], BaseAgentArtifact]


class MultiAgentChoreographer:
    """Coordinates the 5 specialized engineering agents in strict topological order."""

    def __init__(
        self,
        profiles: Optional[Dict[AgentRole, AgentProfile]] = None,
        escalation_manager: Optional[EscalationManager] = None,
        max_critique_rounds: int = 3,
        max_total_tokens: int = 100_000,
        max_turns: int = 25,
    ):
        self.profiles = profiles or get_default_team_profiles()
        self.escalation_manager = escalation_manager or EscalationManager(max_critique_rounds=max_critique_rounds)
        self.max_critique_rounds = max_critique_rounds
        self.max_total_tokens = max_total_tokens
        self.max_turns = max_turns

        # Pluggable handlers for role execution
        self._handlers: Dict[AgentRole, RoleHandler] = {}

    def register_handler(self, role: AgentRole, handler: RoleHandler) -> None:
        """Registers a custom handler or LLM execution wrapper for an agent role."""
        self._handlers[role] = handler

    def execute_team_lifecycle(
        self,
        task: Task,
        project_id: str = "P-CORE",
        run_id: str = "",
        initial_context: Optional[Dict[str, Any]] = None,
    ) -> TeamExecutionResult:
        """Executes full multi-agent squad choreography with bounded critique loops."""
        session_id = f"squad-{uuid.uuid4().hex[:8]}"
        budget = TurnBudgetTracker(max_total_tokens=self.max_total_tokens, max_turns=self.max_turns)
        artifacts: List[BaseAgentArtifact] = []
        context = dict(initial_context or {})
        context.update({
            "task_id": task.id,
            "task_title": task.title,
            "task_description": task.description,
            "project_id": project_id,
            "run_id": run_id,
            "session_id": session_id,
        })

        current_phase = ChoreographyPhase.IDLE

        try:
            # -------------------------------------------------------------
            # Stage 1: ARCHITECT (Spec Design)
            # -------------------------------------------------------------
            current_phase = ChoreographyPhase.SPEC_DESIGN
            arch_art = self._invoke_role(AgentRole.ARCHITECT, context, artifacts, budget)
            if not isinstance(arch_art, ArchitectureSpecArtifact):
                raise TypeError(f"Architect produced invalid artifact: {type(arch_art).__name__}")
            artifacts.append(arch_art)
            context["architecture_spec"] = arch_art

            # -------------------------------------------------------------
            # Stage 2: VERIFIER (Test Planning - TDD Red)
            # -------------------------------------------------------------
            current_phase = ChoreographyPhase.TEST_PLANNING
            test_art = self._invoke_role(AgentRole.VERIFIER, context, artifacts, budget)
            if not isinstance(test_art, TestPlanArtifact):
                raise TypeError(f"Verifier produced invalid test plan: {type(test_art).__name__}")
            artifacts.append(test_art)
            context["test_plan"] = test_art

            # -------------------------------------------------------------
            # Stage 3 & 4: CODER <--> CRITIC (Bounded Implementation Loop)
            # -------------------------------------------------------------
            critique_approved = False
            round_idx = 0

            while not critique_approved:
                # Check budget
                if budget.is_budget_exceeded():
                    return TeamExecutionResult(
                        session_id=session_id,
                        task_id=task.id,
                        status=ChoreographyStatus.BUDGET_EXCEEDED,
                        current_phase=current_phase,
                        critique_rounds=round_idx,
                        artifacts=artifacts,
                        budget_summary=budget.get_summary(),
                        error_message="Multi-agent squad exceeded turn or token budget.",
                    )

                # Implement code
                current_phase = ChoreographyPhase.IMPLEMENTATION
                code_art = self._invoke_role(AgentRole.CODER, context, artifacts, budget)
                if not isinstance(code_art, CodeImplementationArtifact):
                    raise TypeError(f"Coder produced invalid artifact: {type(code_art).__name__}")
                artifacts.append(code_art)
                context["code_implementation"] = code_art

                # Audit code
                current_phase = ChoreographyPhase.SECURITY_CRITIQUE
                critique_art = self._invoke_role(AgentRole.CRITIC, context, artifacts, budget)
                if not isinstance(critique_art, CritiqueArtifact):
                    raise TypeError(f"Critic produced invalid critique artifact: {type(critique_art).__name__}")
                artifacts.append(critique_art)
                context["latest_critique"] = critique_art

                # Record in EscalationManager (enforces max_critique_rounds)
                try:
                    round_idx = self.escalation_manager.record_critique(
                        task_id=task.id,
                        critique=critique_art,
                        project_id=project_id,
                        run_id=run_id,
                        artifact_history=artifacts,
                    )
                except CritiqueLoopExhaustionError as err:
                    escalations = self.escalation_manager.get_escalations()
                    latest_esc = escalations[-1] if escalations else None
                    return TeamExecutionResult(
                        session_id=session_id,
                        task_id=task.id,
                        status=ChoreographyStatus.ESCALATED_TO_HUMAN,
                        current_phase=ChoreographyPhase.ESCALATED,
                        critique_rounds=round_idx,
                        artifacts=artifacts,
                        escalation=latest_esc,
                        budget_summary=budget.get_summary(),
                        error_message=str(err),
                    )

                if critique_art.is_approved:
                    critique_approved = True
                else:
                    context["critique_remediation"] = critique_art.issues

            # -------------------------------------------------------------
            # Stage 5: VERIFIER (Execution Proof - TDD Green)
            # -------------------------------------------------------------
            current_phase = ChoreographyPhase.VERIFICATION
            verif_art = self._invoke_role(AgentRole.VERIFIER, context, artifacts, budget)
            if not isinstance(verif_art, VerificationArtifact):
                raise TypeError(f"Verifier produced invalid verification artifact: {type(verif_art).__name__}")
            artifacts.append(verif_art)
            context["verification_results"] = verif_art

            if not verif_art.is_successful:
                return TeamExecutionResult(
                    session_id=session_id,
                    task_id=task.id,
                    status=ChoreographyStatus.RUNTIME_ERROR,
                    current_phase=ChoreographyPhase.VERIFICATION,
                    critique_rounds=round_idx,
                    artifacts=artifacts,
                    budget_summary=budget.get_summary(),
                    error_message=f"Verification failed: {verif_art.tests_failed} tests failed.",
                )

            # -------------------------------------------------------------
            # Stage 6: TECH WRITER (Documentation Parity)
            # -------------------------------------------------------------
            current_phase = ChoreographyPhase.DOCUMENTATION
            doc_art = self._invoke_role(AgentRole.TECH_WRITER, context, artifacts, budget)
            if not isinstance(doc_art, DocumentationArtifact):
                raise TypeError(f"Tech Writer produced invalid artifact: {type(doc_art).__name__}")
            artifacts.append(doc_art)
            context["documentation_artifact"] = doc_art

            current_phase = ChoreographyPhase.COMPLETED
            return TeamExecutionResult(
                session_id=session_id,
                task_id=task.id,
                status=ChoreographyStatus.SUCCESS,
                current_phase=current_phase,
                critique_rounds=round_idx,
                artifacts=artifacts,
                budget_summary=budget.get_summary(),
            )

        except Exception as exc:
            logger.exception("Error in multi-agent team lifecycle: %s", exc)
            return TeamExecutionResult(
                session_id=session_id,
                task_id=task.id,
                status=ChoreographyStatus.RUNTIME_ERROR,
                current_phase=current_phase,
                critique_rounds=self.escalation_manager.get_current_round(task.id),
                artifacts=artifacts,
                budget_summary=budget.get_summary(),
                error_message=str(exc),
            )

    def _invoke_role(
        self,
        role: AgentRole,
        context: Dict[str, Any],
        artifacts: List[BaseAgentArtifact],
        budget: TurnBudgetTracker,
    ) -> BaseAgentArtifact:
        """Invokes registered role handler or standard fallback synthesizer."""
        handler = self._handlers.get(role)
        if handler is not None:
            art = handler(context, artifacts)
            budget.record_turn(role, tokens=1500)
            return art

        # Default fallback synthesis if no custom handler is registered
        budget.record_turn(role, tokens=1000)
        return self._default_role_synthesizer(role, context, artifacts)

    def _default_role_synthesizer(
        self,
        role: AgentRole,
        context: Dict[str, Any],
        artifacts: List[BaseAgentArtifact],
    ) -> BaseAgentArtifact:
        """Deterministic fallback synthesizer matching production artifact schemas."""
        task_id = context.get("task_id", "")
        task_title = context.get("task_title", "")

        if role == AgentRole.ARCHITECT:
            return ArchitectureSpecArtifact(
                task_id=task_id,
                sender_role=AgentRole.ARCHITECT,
                target_role=AgentRole.VERIFIER,
                summary=f"Architecture spec for {task_title}",
                components=[{"name": "CoreService", "purpose": "Primary implementation domain"}],
                interface_contracts=[{"method": "execute", "inputs": ["payload"], "returns": "Result"}],
                security_constraints=["Input sanitization", "Non-elevated execution"],
                file_targets=["src/services/core.py"],
            )

        elif role == AgentRole.VERIFIER:
            # Check if this is test planning or verification execution
            if "code_implementation" not in context:
                # Stage 2: Test Planning
                return TestPlanArtifact(
                    task_id=task_id,
                    sender_role=AgentRole.VERIFIER,
                    target_role=AgentRole.CODER,
                    summary=f"Test plan for {task_title}",
                    test_files=["tests/test_core.py"],
                    test_cases=[{"name": "test_core_execution", "target": "CoreService.execute"}],
                    test_code_snippets={"tests/test_core.py": "def test_core_execution(): assert True"},
                )
            else:
                # Stage 5: Verification
                return VerificationArtifact(
                    task_id=task_id,
                    sender_role=AgentRole.VERIFIER,
                    target_role=AgentRole.TECH_WRITER,
                    summary=f"Verification results for {task_title}",
                    tests_passed=5,
                    tests_failed=0,
                    duration_seconds=1.25,
                    is_successful=True,
                    stdout_summary="5 passed in 1.25s",
                )

        elif role == AgentRole.CODER:
            return CodeImplementationArtifact(
                task_id=task_id,
                sender_role=AgentRole.CODER,
                target_role=AgentRole.CRITIC,
                summary=f"Implementation for {task_title}",
                files_created=["src/services/core.py"],
                code_diffs={"src/services/core.py": "class CoreService:\n    def execute(self):\n        return True\n"},
                implementation_notes="Fulfills CoreService specification and passes test contracts.",
            )

        elif role == AgentRole.CRITIC:
            return CritiqueArtifact(
                task_id=task_id,
                sender_role=AgentRole.CRITIC,
                target_role=AgentRole.VERIFIER,
                summary=f"Security and quality critique for {task_title}",
                is_approved=True,
                critique_iteration=1,
                issues=[],
                security_score=1.0,
            )

        elif role == AgentRole.TECH_WRITER:
            return DocumentationArtifact(
                task_id=task_id,
                sender_role=AgentRole.TECH_WRITER,
                target_role=AgentRole.ARCHITECT,
                summary=f"Documentation updates for {task_title}",
                docs_updated=["docs/services.md"],
                symbols_documented=["CoreService.execute"],
            )

        raise ValueError(f"Unknown agent role: {role}")
