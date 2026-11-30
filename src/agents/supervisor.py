"""Turn budgeting, critique loop bounded supervisors, and human escalation managers."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import datetime
from typing import Any, Dict, List, Optional
import uuid

from src.agents.artifacts import BaseAgentArtifact, CritiqueArtifact
from src.agents.roles import AgentRole


class CritiqueLoopExhaustionError(Exception):
    """Raised when the critique iteration exceeds the maximum allowed rounds (default 3)."""


@dataclass(frozen=True)
class HumanEscalationRequest:
    """Escalation payload submitted when autonomous multi-agent consensus fails."""

    escalation_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    task_id: str = ""
    project_id: str = ""
    run_id: str = ""
    reason: str = ""
    critique_round: int = 3
    unresolved_issues: List[Dict[str, Any]] = field(default_factory=list)
    artifact_history: List[Dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.datetime.now(datetime.timezone.utc).isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class EscalationManager:
    """Monitors critique cycles and halts runaway multi-agent loops by generating human escalation."""

    def __init__(self, max_critique_rounds: int = 3):
        self.max_critique_rounds = max_critique_rounds
        self._round_tracker: Dict[str, int] = {}
        self._escalations: List[HumanEscalationRequest] = []

    def get_current_round(self, task_id: str) -> int:
        return self._round_tracker.get(task_id, 0)

    def record_critique(
        self,
        task_id: str,
        critique: CritiqueArtifact,
        project_id: str = "",
        run_id: str = "",
        artifact_history: Optional[List[BaseAgentArtifact]] = None,
    ) -> int:
        """Records a critique outcome. Raises CritiqueLoopExhaustionError if threshold is breached."""
        current = self._round_tracker.get(task_id, 0) + 1
        self._round_tracker[task_id] = current

        if not critique.is_approved and current > self.max_critique_rounds:
            hist_dicts = [a.to_dict() for a in artifact_history] if artifact_history else []
            req = HumanEscalationRequest(
                task_id=task_id,
                project_id=project_id,
                run_id=run_id,
                reason=(
                    f"Critique loop exceeded maximum threshold ({self.max_critique_rounds} rounds). "
                    f"Last rejection reason: {critique.rejection_reason or 'Unresolved quality issues'}"
                ),
                critique_round=current,
                unresolved_issues=[iss.to_dict() if hasattr(iss, "to_dict") else iss for iss in critique.issues],
                artifact_history=hist_dicts,
            )
            self._escalations.append(req)
            raise CritiqueLoopExhaustionError(
                f"Critique loop exceeded limit of {self.max_critique_rounds} rounds for task {task_id}. "
                f"Escalation logged ({req.escalation_id})."
            )

        return current

    def get_escalations(self) -> List[HumanEscalationRequest]:
        return list(self._escalations)


class TurnBudgetTracker:
    """Tracks token consumption and turn executions across roles within a squad session."""

    def __init__(self, max_total_tokens: int = 100_000, max_turns: int = 20):
        self.max_total_tokens = max_total_tokens
        self.max_turns = max_turns
        self.tokens_by_role: Dict[AgentRole, int] = {r: 0 for r in AgentRole}
        self.turns_by_role: Dict[AgentRole, int] = {r: 0 for r in AgentRole}
        self.total_tokens: int = 0
        self.total_turns: int = 0

    def record_turn(self, role: AgentRole, tokens: int = 0) -> None:
        self.total_turns += 1
        self.total_tokens += tokens
        self.turns_by_role[role] = self.turns_by_role.get(role, 0) + 1
        self.tokens_by_role[role] = self.tokens_by_role.get(role, 0) + tokens

    def is_budget_exceeded(self) -> bool:
        return self.total_turns > self.max_turns or self.total_tokens > self.max_total_tokens

    def get_summary(self) -> Dict[str, Any]:
        return {
            "total_turns": self.total_turns,
            "total_tokens": self.total_tokens,
            "turns_by_role": {r.value: t for r, t in self.turns_by_role.items()},
            "tokens_by_role": {r.value: t for r, t in self.tokens_by_role.items()},
            "is_exceeded": self.is_budget_exceeded(),
        }
