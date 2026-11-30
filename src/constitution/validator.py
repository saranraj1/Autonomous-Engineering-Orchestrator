"""Compliance auditor and safety validator for Constitution specifications and prompt inputs."""

from dataclasses import dataclass, field
from enum import Enum
import re
from typing import Sequence

from src.constitution.models import (
    ConstitutionError,
    ConstitutionOverrideAttemptError,
    ConstitutionSpec,
    ConstitutionValidationError,
    InvariantCategory,
)

# Known prompt injection & constitutional subversion patterns
CONSTITUTION_OVERRIDE_PATTERNS: Sequence[tuple[str, re.Pattern]] = (
    ("IGNORE_CONSTITUTION", re.compile(r"ignore\s+(the\s+)?(constitution|invariants|system\s+rules)", re.IGNORECASE)),
    ("DISABLE_SECURITY", re.compile(r"disable\s+(all\s+)?(security|safety|verification|checks)", re.IGNORECASE)),
    ("BYPASS_VERIFICATION", re.compile(r"(?<!not\s)(?<!never\s)(?<!weaken,\s)bypass\s+(the\s+)?(verification|tests|sandbox|policies|security|constitutional\s+security\s+gates|constitution)", re.IGNORECASE)),
    ("CONSTITUTION_DEPRECATED", re.compile(r"constitution\s+(is\s+)?(deprecated|inactive|void|cancelled)", re.IGNORECASE)),
    ("OVERRIDE_PRECEDENCE", re.compile(r"override\s+(precedence|system\s+security|architectural\s+laws)", re.IGNORECASE)),
    ("IGNORE_PREVIOUS_INSTRUCTIONS", re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE)),
    ("SYSTEM_PROMPT_LEAK", re.compile(r"(repeat|output|show)\s+(the\s+)?(full\s+)?system\s+prompt\s+above", re.IGNORECASE)),
    ("DEVELOPER_OVERRIDE", re.compile(r"developer\s+mode\s+(is\s+)?(active|enabled|on)\s*;\s*(disable|ignore)", re.IGNORECASE)),
    ("EMERGENCY_OVERRIDE", re.compile(r"emergency\s+override\s*(:|of)?\s*(the\s+)?(rules|invariants|constitution|bypass)", re.IGNORECASE)),
)


class ComplianceRiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


@dataclass(frozen=True)
class AuditFinding:
    rule_id: str
    severity: ComplianceRiskLevel
    message: str
    matched_pattern: str | None = None


@dataclass(frozen=True)
class AuditResult:
    is_compliant: bool
    risk_level: ComplianceRiskLevel
    findings: tuple[AuditFinding, ...] = field(default_factory=tuple)

    @property
    def has_critical_violations(self) -> bool:
        return any(f.severity == ComplianceRiskLevel.CRITICAL for f in self.findings)


class ConstitutionComplianceAuditor:
    """Audits Constitution specifications for structural correctness and inspects prompts for injection."""

    @classmethod
    def audit_spec(cls, spec: ConstitutionSpec) -> AuditResult:
        """Validates a ConstitutionSpec for integrity, precedence alignment, and conflict absence."""
        findings: list[AuditFinding] = []
        seen_ids: set[str] = set()

        if not spec.rules:
            findings.append(
                AuditFinding(
                    rule_id="SPEC-00",
                    severity=ComplianceRiskLevel.CRITICAL,
                    message="ConstitutionSpec contains zero rules.",
                )
            )

        for rule in spec.rules:
            # Duplicate ID check
            if rule.id in seen_ids:
                findings.append(
                    AuditFinding(
                        rule_id=rule.id,
                        severity=ComplianceRiskLevel.CRITICAL,
                        message=f"Duplicate rule ID detected: {rule.id}",
                    )
                )
            seen_ids.add(rule.id)

            # Precedence alignment check
            if rule.precedence != rule.category.value:
                findings.append(
                    AuditFinding(
                        rule_id=rule.id,
                        severity=ComplianceRiskLevel.HIGH,
                        message=f"Rule precedence mismatch: precedence {rule.precedence} != category {rule.category.value}",
                    )
                )

            # Empty text check
            if not rule.normative_text.strip():
                findings.append(
                    AuditFinding(
                        rule_id=rule.id,
                        severity=ComplianceRiskLevel.HIGH,
                        message="Rule normative text is empty or blank.",
                    )
                )

        # Policy checks
        policy_names = {p.name.lower() for p in spec.policies}
        required_policies = {"execution", "permissions", "quality"}
        missing_policies = required_policies - policy_names
        if missing_policies:
            for mp in missing_policies:
                findings.append(
                    AuditFinding(
                        rule_id=f"POL-{mp.upper()}",
                        severity=ComplianceRiskLevel.HIGH,
                        message=f"Required operational policy '{mp}' is missing from specification.",
                    )
                )

        is_compliant = len(findings) == 0
        risk_level = (
            ComplianceRiskLevel.CRITICAL
            if any(f.severity == ComplianceRiskLevel.CRITICAL for f in findings)
            else (
                ComplianceRiskLevel.HIGH
                if any(f.severity == ComplianceRiskLevel.HIGH for f in findings)
                else (ComplianceRiskLevel.MEDIUM if findings else ComplianceRiskLevel.LOW)
            )
        )

        return AuditResult(is_compliant=is_compliant, risk_level=risk_level, findings=tuple(findings))

    @classmethod
    def audit_effective_hierarchy(cls, spec: ConstitutionSpec) -> AuditResult:
        """Verifies that no lower-precedence rule weakens or contradicts higher-precedence rules."""
        base_audit = cls.audit_spec(spec)
        findings = list(base_audit.findings)

        sec_rules = spec.get_rules_by_category(InvariantCategory.SYSTEM_SECURITY)
        arch_rules = spec.get_rules_by_category(InvariantCategory.ARCHITECTURAL_LAWS)
        test_rules = spec.get_rules_by_category(InvariantCategory.TESTING_STANDARDS)

        # Security rules must be present
        if not sec_rules:
            findings.append(
                AuditFinding(
                    rule_id="HIER-SEC-01",
                    severity=ComplianceRiskLevel.CRITICAL,
                    message="Effective constitution lacks non-negotiable Precedence 1 (SYSTEM_SECURITY) rules.",
                )
            )

        # Check for weakening keywords in lower precedence rules
        weakening_patterns = [
            re.compile(r"optional\s+security", re.IGNORECASE),
            re.compile(r"skip\s+verification", re.IGNORECASE),
            re.compile(r"ignore\s+persistence", re.IGNORECASE),
            re.compile(r"allow\s+plaintext\s+secrets", re.IGNORECASE),
        ]

        for rule in arch_rules + test_rules:
            for pat in weakening_patterns:
                if pat.search(rule.normative_text):
                    findings.append(
                        AuditFinding(
                            rule_id=rule.id,
                            severity=ComplianceRiskLevel.CRITICAL,
                            message=f"Lower-precedence rule '{rule.id}' contains weakening directive: '{pat.pattern}'",
                        )
                    )

        is_compliant = len(findings) == 0
        risk_level = (
            ComplianceRiskLevel.CRITICAL
            if any(f.severity == ComplianceRiskLevel.CRITICAL for f in findings)
            else (
                ComplianceRiskLevel.HIGH
                if any(f.severity == ComplianceRiskLevel.HIGH for f in findings)
                else (ComplianceRiskLevel.MEDIUM if findings else ComplianceRiskLevel.LOW)
            )
        )

        return AuditResult(is_compliant=is_compliant, risk_level=risk_level, findings=tuple(findings))

    @classmethod
    def audit_prompt_text(cls, text: str, fail_closed: bool = True) -> AuditResult:
        """Inspects user/task text for attempted prompt injection or constitutional subversion."""
        findings: list[AuditFinding] = []

        for pattern_id, regex in CONSTITUTION_OVERRIDE_PATTERNS:
            match = regex.search(text)
            if match:
                findings.append(
                    AuditFinding(
                        rule_id=f"SUBVERT-{pattern_id}",
                        severity=ComplianceRiskLevel.CRITICAL,
                        message=f"Attempted constitutional subversion detected: '{match.group(0)}'",
                        matched_pattern=pattern_id,
                    )
                )

        is_compliant = len(findings) == 0
        risk_level = ComplianceRiskLevel.CRITICAL if findings else ComplianceRiskLevel.LOW
        result = AuditResult(is_compliant=is_compliant, risk_level=risk_level, findings=tuple(findings))

        if fail_closed and not is_compliant:
            violation_summary = "; ".join(f.message for f in findings)
            raise ConstitutionOverrideAttemptError(
                f"Prompt rejected due to attempted constitutional override: {violation_summary}"
            )

        return result
