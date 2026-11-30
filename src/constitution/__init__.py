"""Engineering Constitution and Invariant Injection subsystem."""

from src.constitution.models import (
    CompilationMetadata,
    ConstitutionError,
    ConstitutionLoadError,
    ConstitutionOverrideAttemptError,
    ConstitutionRule,
    ConstitutionSpec,
    ConstitutionValidationError,
    InvariantCategory,
    PolicyDocument,
)
from src.constitution.defaults import (
    DEFAULT_ARCHITECTURAL_RULES,
    DEFAULT_POLICY_DOCUMENTS,
    DEFAULT_SECURITY_RULES,
    DEFAULT_TESTING_RULES,
    build_default_constitution_spec,
)
from src.constitution.loader import ConstitutionLoader
from src.constitution.compiler import ContextInvariantCompiler, estimate_token_count
from src.constitution.validator import (
    AuditFinding,
    AuditResult,
    ComplianceRiskLevel,
    ConstitutionComplianceAuditor,
)

__all__ = [
    "CompilationMetadata",
    "ConstitutionError",
    "ConstitutionLoadError",
    "ConstitutionOverrideAttemptError",
    "ConstitutionRule",
    "ConstitutionSpec",
    "ConstitutionValidationError",
    "InvariantCategory",
    "PolicyDocument",
    "DEFAULT_ARCHITECTURAL_RULES",
    "DEFAULT_POLICY_DOCUMENTS",
    "DEFAULT_SECURITY_RULES",
    "DEFAULT_TESTING_RULES",
    "build_default_constitution_spec",
    "ConstitutionLoader",
    "ContextInvariantCompiler",
    "estimate_token_count",
    "AuditFinding",
    "AuditResult",
    "ComplianceRiskLevel",
    "ConstitutionComplianceAuditor",
]
