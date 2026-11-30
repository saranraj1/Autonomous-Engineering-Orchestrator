"""Comprehensive tests for the AEO v2.0 Multi-Agent Production Architecture."""

import pytest

from src.agents.artifacts import (
    ArchitectureSpecArtifact,
    CodeImplementationArtifact,
    CritiqueArtifact,
    CritiqueIssue,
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
from src.tasks.models import Task, TaskPriority, TaskStatus


class TestMultiAgentRolesAndProfiles:
    """Verifies that all 5 specialized engineering roles are defined with appropriate constraints."""

    def test_default_team_profiles_defined(self):
        profiles = get_default_team_profiles()
        assert len(profiles) == 5
        assert set(profiles.keys()) == {
            AgentRole.ARCHITECT,
            AgentRole.CODER,
            AgentRole.CRITIC,
            AgentRole.VERIFIER,
            AgentRole.TECH_WRITER,
        }

    def test_role_capability_matrix_and_budgets(self):
        profiles = get_default_team_profiles()

        # Architect & Critic must be FRONTIER tier
        assert profiles[AgentRole.ARCHITECT].default_model_tier == "FRONTIER"
        assert profiles[AgentRole.CRITIC].default_model_tier == "FRONTIER"

        # Coder has highest turn token budget
        assert profiles[AgentRole.CODER].turn_token_budget >= 10000

        # Tech writer is LIGHTWEIGHT tier
        assert profiles[AgentRole.TECH_WRITER].default_model_tier == "LIGHTWEIGHT"

        # Check serialization
        d = profiles[AgentRole.ARCHITECT].to_dict()
        assert d["role"] == "ARCHITECT"
        assert "system_design" in d["capabilities"]


class TestStructuredArtifacts:
    """Verifies typed artifacts schema validation, serialization, and immutability."""

    def test_architecture_spec_artifact_validation(self):
        # Empty spec without components or summary fails validation
        with pytest.raises(ValueError):
            ArchitectureSpecArtifact(components=[], interface_contracts=[], summary="")

        spec = ArchitectureSpecArtifact(
            task_id="T-01",
            summary="Order service architecture",
            components=[{"name": "OrderService"}],
            interface_contracts=[{"method": "create_order"}],
            security_constraints=["Validate JWT"],
            file_targets=["src/orders.py"],
        )
        assert spec.sender_role == AgentRole.ARCHITECT
        assert spec.target_role == AgentRole.CODER
        d = spec.to_dict()
        assert d["task_id"] == "T-01"
        assert d["sender_role"] == "ARCHITECT"
        assert len(d["components"]) == 1

    def test_critique_artifact_with_issues(self):
        issue = CritiqueIssue(
            severity="HIGH",
            file_path="src/auth.py",
            line_number=42,
            description="Hardcoded credential fallback detected",
            remediation_hint="Use environment variable with secure fail-closed pattern",
        )
        critique = CritiqueArtifact(
            task_id="T-02",
            is_approved=False,
            critique_iteration=1,
            issues=[issue],
            security_score=0.45,
            rejection_reason="High-severity security vulnerability in authentication logic",
        )
        assert critique.is_approved is False
        assert critique.security_score == 0.45
        d = critique.to_dict()
        assert len(d["issues"]) == 1
        assert d["issues"][0]["severity"] == "HIGH"


class TestEscalationManagerAndTurnBudget:
    """Verifies turn budgeting and bounded critique loop enforcement."""

    def test_turn_budget_tracking(self):
        budget = TurnBudgetTracker(max_total_tokens=5000, max_turns=4)
        assert budget.is_budget_exceeded() is False

        budget.record_turn(AgentRole.ARCHITECT, tokens=2000)
        budget.record_turn(AgentRole.CODER, tokens=2500)
        assert budget.is_budget_exceeded() is False

        # Exceed tokens
        budget.record_turn(AgentRole.CRITIC, tokens=1000)
        assert budget.is_budget_exceeded() is True

    def test_critique_exhaustion_escalates_to_human(self):
        mgr = EscalationManager(max_critique_rounds=3)
        issue = CritiqueIssue("HIGH", "auth.py", 10, "Flaw", "Fix")
        rejected_critique = CritiqueArtifact(
            task_id="T-LOOP",
            is_approved=False,
            issues=[issue],
            rejection_reason="Persistent security vulnerability",
        )

        # Rounds 1, 2, 3 should record normally
        r1 = mgr.record_critique("T-LOOP", rejected_critique)
        assert r1 == 1
        r2 = mgr.record_critique("T-LOOP", rejected_critique)
        assert r2 == 2
        r3 = mgr.record_critique("T-LOOP", rejected_critique)
        assert r3 == 3

        # Round 4 exceeds limit (3) and must raise CritiqueLoopExhaustionError
        with pytest.raises(CritiqueLoopExhaustionError) as exc_info:
            mgr.record_critique("T-LOOP", rejected_critique)
        assert "exceeded limit of 3 rounds" in str(exc_info.value)

        # Escalation request logged
        escalations = mgr.get_escalations()
        assert len(escalations) == 1
        assert escalations[0].task_id == "T-LOOP"
        assert escalations[0].critique_round == 4


class TestMultiAgentChoreographyLifecycle:
    """Verifies end-to-end execution of the multi-agent squad."""

    @pytest.fixture
    def sample_task(self):
        return Task(
            id="T-SQUAD-101",
            project_id="P-ENTERPRISE",
            graph_version=1,
            title="Implement resilient PostgreSQL session pooling",
            description="Add connection checkout, keepalives, and automatic failover",
            status=TaskStatus.READY,
            priority=TaskPriority.HIGH,
        )

    def test_successful_default_lifecycle(self, sample_task):
        choreographer = MultiAgentChoreographer()
        result = choreographer.execute_team_lifecycle(sample_task)

        assert isinstance(result, TeamExecutionResult)
        assert result.status == ChoreographyStatus.SUCCESS
        assert result.current_phase == ChoreographyPhase.COMPLETED
        assert result.critique_rounds == 1
        assert len(result.artifacts) == 6  # Arch, TestPlan, Coder, Critic, Verifier, TechWriter

        # Verify artifact chain
        arch = result.get_artifact(ArchitectureSpecArtifact)
        assert arch is not None
        assert "CoreService" in arch.components[0]["name"]

        test_plan = result.get_artifact(TestPlanArtifact)
        assert test_plan is not None
        assert len(test_plan.test_files) > 0

        code = result.get_artifact(CodeImplementationArtifact)
        assert code is not None
        assert len(code.files_created) > 0

        critique = result.get_artifact(CritiqueArtifact)
        assert critique is not None
        assert critique.is_approved is True

        verif = result.get_artifact(VerificationArtifact)
        assert verif is not None
        assert verif.tests_passed > 0

        docs = result.get_artifact(DocumentationArtifact)
        assert docs is not None
        assert len(docs.docs_updated) > 0

    def test_critique_rejection_and_successful_revision(self, sample_task):
        choreographer = MultiAgentChoreographer()
        attempt_counter = {"coder_calls": 0, "critic_calls": 0}

        def mock_coder(context, history):
            attempt_counter["coder_calls"] += 1
            return CodeImplementationArtifact(
                task_id=sample_task.id,
                sender_role=AgentRole.CODER,
                target_role=AgentRole.CRITIC,
                summary=f"Implementation attempt #{attempt_counter['coder_calls']}",
                files_created=["src/pool.py"],
            )

        def mock_critic(context, history):
            attempt_counter["critic_calls"] += 1
            if attempt_counter["critic_calls"] == 1:
                # Reject on round 1 with remediation feedback
                return CritiqueArtifact(
                    task_id=sample_task.id,
                    sender_role=AgentRole.CRITIC,
                    target_role=AgentRole.CODER,
                    is_approved=False,
                    critique_iteration=1,
                    issues=[CritiqueIssue("MEDIUM", "src/pool.py", 15, "Missing connection timeout", "Add timeout parameter")],
                    rejection_reason="Connection timeout parameter missing",
                )
            else:
                # Approve on round 2
                return CritiqueArtifact(
                    task_id=sample_task.id,
                    sender_role=AgentRole.CRITIC,
                    target_role=AgentRole.VERIFIER,
                    is_approved=True,
                    critique_iteration=2,
                    issues=[],
                )

        choreographer.register_handler(AgentRole.CODER, mock_coder)
        choreographer.register_handler(AgentRole.CRITIC, mock_critic)

        result = choreographer.execute_team_lifecycle(sample_task)

        assert result.status == ChoreographyStatus.SUCCESS
        assert attempt_counter["coder_calls"] == 2
        assert attempt_counter["critic_calls"] == 2
        assert result.critique_rounds == 2

    def test_critique_loop_exhaustion_triggers_human_escalation(self, sample_task):
        choreographer = MultiAgentChoreographer(max_critique_rounds=2)

        # Critic always rejects
        def persistent_reject_critic(context, history):
            return CritiqueArtifact(
                task_id=sample_task.id,
                sender_role=AgentRole.CRITIC,
                target_role=AgentRole.CODER,
                is_approved=False,
                issues=[CritiqueIssue("HIGH", "src/sec.py", 1, "Critical unmitigated flaw", "Redo architecture")],
                rejection_reason="Critical architectural security flaw",
            )

        choreographer.register_handler(AgentRole.CRITIC, persistent_reject_critic)

        result = choreographer.execute_team_lifecycle(sample_task)

        assert result.status == ChoreographyStatus.ESCALATED_TO_HUMAN
        assert result.current_phase == ChoreographyPhase.ESCALATED
        assert result.escalation is not None
        assert result.escalation.task_id == sample_task.id
        assert result.escalation.critique_round == 3  # Exceeded max 2 rounds
        assert "exceeded limit of 2 rounds" in result.error_message
