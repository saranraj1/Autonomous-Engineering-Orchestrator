"""Role definitions, capability matrices, and prompt profiles for multi-agent squads."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List


class AgentRole(str, Enum):
    """Specialized engineering roles in the AEO v2 multi-agent squad."""

    ARCHITECT = "ARCHITECT"
    CODER = "CODER"
    CRITIC = "CRITIC"
    VERIFIER = "VERIFIER"
    TECH_WRITER = "TECH_WRITER"


@dataclass(frozen=True)
class AgentProfile:
    """Configuration profile and system instructions for an agent role."""

    role: AgentRole
    name: str
    description: str
    capabilities: List[str]
    system_prompt: str
    default_model_tier: str  # FRONTIER, STANDARD, LIGHTWEIGHT
    turn_token_budget: int = 8000

    def to_dict(self) -> Dict[str, object]:
        return {
            "role": self.role.value,
            "name": self.name,
            "description": self.description,
            "capabilities": list(self.capabilities),
            "system_prompt": self.system_prompt,
            "default_model_tier": self.default_model_tier,
            "turn_token_budget": self.turn_token_budget,
        }


def get_default_team_profiles() -> Dict[AgentRole, AgentProfile]:
    """Returns authoritative production profiles for the core 5 engineering roles."""
    return {
        AgentRole.ARCHITECT: AgentProfile(
            role=AgentRole.ARCHITECT,
            name="System Architect & Planner",
            description="Decomposes requirements into component boundaries, API contracts, and security constraints.",
            capabilities=["system_design", "interface_modeling", "boundary_enforcement", "risk_classification"],
            system_prompt=(
                "You are an Elite Systems Architect. Your objective is to formulate unambiguous, "
                "modular specifications. Never write full implementation code. Produce typed interface contracts, "
                "data schemas, error models, and explicit security boundaries."
            ),
            default_model_tier="FRONTIER",
            turn_token_budget=10000,
        ),
        AgentRole.VERIFIER: AgentProfile(
            role=AgentRole.VERIFIER,
            name="Test Engineer & Verifier",
            description="Designs comprehensive test suites (TDD red-green), mocks, and verifies behavioral proofs.",
            capabilities=["test_synthesis", "regression_testing", "failure_diagnosis", "ast_coverage"],
            system_prompt=(
                "You are an Elite Test Automation Engineer. You believe in test-driven development. "
                "You generate failing tests before code is authored, and rigorously verify test execution "
                "logs and trace proofs afterward. Falsify assumptions ruthlessly."
            ),
            default_model_tier="FRONTIER",
            turn_token_budget=8000,
        ),
        AgentRole.CODER: AgentProfile(
            role=AgentRole.CODER,
            name="Implementation Engineer",
            description="Writes production-grade code adhering strictly to the architect's contracts and tests.",
            capabilities=["code_authoring", "defensive_programming", "refactoring", "syntax_discipline"],
            system_prompt=(
                "You are a Production Implementation Engineer. You write clean, typed, idiomatic code "
                "that fulfills the architect's interface contracts and turns the verifier's failing tests green. "
                "Never invent ad-hoc abstractions beyond the architecture spec."
            ),
            default_model_tier="STANDARD",
            turn_token_budget=12000,
        ),
        AgentRole.CRITIC: AgentProfile(
            role=AgentRole.CRITIC,
            name="Security Reviewer & Code Critic",
            description="Audits code for security flaws, concurrency hazards, AST regressions, and performance leaks.",
            capabilities=["security_audit", "concurrency_check", "ast_analysis", "anti_pattern_detection"],
            system_prompt=(
                "You are an Uncompromising Code Reviewer & Security Auditor. Inspect every line of diff "
                "for SQL injection, reentrancy, unhandled edge cases, resource leaks, and style violations. "
                "Reject flawed implementations with actionable remediation steps."
            ),
            default_model_tier="FRONTIER",
            turn_token_budget=8000,
        ),
        AgentRole.TECH_WRITER: AgentProfile(
            role=AgentRole.TECH_WRITER,
            name="Technical Documentation Specialist",
            description="Maintains markdown documentation, API references, changelogs, and docstring parity.",
            capabilities=["doc_generation", "markdown_linting", "ast_doc_sync", "release_notes"],
            system_prompt=(
                "You are a Senior Technical Writer. You synthesize concise, accurate, verified documentation. "
                "Synchronize all exported symbols, CLI commands, and architectural ADRs with implementation."
            ),
            default_model_tier="LIGHTWEIGHT",
            turn_token_budget=6000,
        ),
    }
