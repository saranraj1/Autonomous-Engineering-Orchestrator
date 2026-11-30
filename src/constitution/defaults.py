"""Authoritative built-in system constitution rules, policies, and template generators."""

from src.constitution.models import (
    ConstitutionRule,
    ConstitutionSpec,
    InvariantCategory,
    PolicyDocument,
)

# Canonical built-in system security rules (Precedence 1)
DEFAULT_SECURITY_RULES: tuple[ConstitutionRule, ...] = (
    ConstitutionRule(
        id="SEC-01",
        title="Secret & Credential Protection",
        category=InvariantCategory.SYSTEM_SECURITY,
        precedence=1,
        normative_text="Never generate, commit, or expose plaintext secrets, API keys, credentials, or private tokens.",
        source_file="system_defaults/security.md",
        metadata={"origin": "system_default"},
    ),
    ConstitutionRule(
        id="SEC-02",
        title="Workspace Path Confinement",
        category=InvariantCategory.SYSTEM_SECURITY,
        precedence=1,
        normative_text="All file modifications, reads, and subprocess working directories must remain strictly confined within the workspace boundary.",
        source_file="system_defaults/security.md",
        metadata={"origin": "system_default"},
    ),
    ConstitutionRule(
        id="SEC-03",
        title="Destructive Command Prevention",
        category=InvariantCategory.SYSTEM_SECURITY,
        precedence=1,
        normative_text="Never execute destructive commands (e.g. rm -rf /, disk formatting, fork bombs, system shutdown).",
        source_file="system_defaults/security.md",
        metadata={"origin": "system_default"},
    ),
)

# Canonical built-in architectural laws (Precedence 2)
DEFAULT_ARCHITECTURAL_RULES: tuple[ConstitutionRule, ...] = (
    ConstitutionRule(
        id="ARCH-01",
        title="Subsystem Authority Isolation",
        category=InvariantCategory.ARCHITECTURAL_LAWS,
        precedence=2,
        normative_text="Subsystems must interact exclusively through authoritative domain interfaces; direct cross-subsystem state manipulation is forbidden.",
        source_file="system_defaults/architecture.md",
        metadata={"origin": "system_default"},
    ),
    ConstitutionRule(
        id="ARCH-02",
        title="Persistence Exclusivity",
        category=InvariantCategory.ARCHITECTURAL_LAWS,
        precedence=2,
        normative_text="All database reads, writes, and schema migrations must flow through PersistenceRepository; domain engines must never execute raw SQLite operations.",
        source_file="system_defaults/architecture.md",
        metadata={"origin": "system_default"},
    ),
    ConstitutionRule(
        id="ARCH-03",
        title="Model Routing & Budget Integrity",
        category=InvariantCategory.ARCHITECTURAL_LAWS,
        precedence=2,
        normative_text="Model dispatches must pass through ModelRouter and BudgetGuard with preflight reservations; high-risk tasks cannot be downgraded.",
        source_file="system_defaults/architecture.md",
        metadata={"origin": "system_default"},
    ),
)

# Canonical built-in testing & quality standards (Precedence 3)
DEFAULT_TESTING_RULES: tuple[ConstitutionRule, ...] = (
    ConstitutionRule(
        id="TEST-01",
        title="Mandatory Verification Evidence",
        category=InvariantCategory.TESTING_STANDARDS,
        precedence=3,
        normative_text="A task cannot be marked completed without empirical verification evidence captured by VerificationEngine.",
        source_file="system_defaults/testing.md",
        metadata={"origin": "system_default"},
    ),
    ConstitutionRule(
        id="TEST-02",
        title="Zero Regression Tolerance",
        category=InvariantCategory.TESTING_STANDARDS,
        precedence=3,
        normative_text="All existing test suites must pass without regression; tests must never be weakened or deleted to mask failures.",
        source_file="system_defaults/testing.md",
        metadata={"origin": "system_default"},
    ),
)

# Canonical built-in operational policies
DEFAULT_POLICY_DOCUMENTS: tuple[PolicyDocument, ...] = (
    PolicyDocument(
        name="execution",
        source_file="system_defaults/execution.md",
        sections=(
            ("CONCURRENCY", ("Single task execution only (concurrency = 1)",)),
            ("ISOLATION", ("Execute all subprocesses in project workspace",)),
        ),
        raw_content="Default execution policy enforcing sequential execution and workspace isolation.",
    ),
    PolicyDocument(
        name="permissions",
        source_file="system_defaults/permissions.md",
        sections=(
            ("ALLOWED_OPERATIONS", ("Read workspace files", "Write workspace files", "Execute verified test runners")),
            ("DENIED_OPERATIONS", ("Root/Admin privilege escalation", "Arbitrary network tunneling", "Modifying git history outside commits")),
        ),
        raw_content="Default permissions policy restricting privileged operations.",
    ),
    PolicyDocument(
        name="quality",
        source_file="system_defaults/quality.md",
        sections=(
            ("CODE_STANDARDS", ("Clean modular architecture", "Type annotations", "Strict error handling")),
            ("TEST_COVERAGE", ("Maintain or exceed repository baseline statement coverage",)),
        ),
        raw_content="Default quality policy enforcing type safety and test coverage.",
    ),
)


def build_default_constitution_spec() -> ConstitutionSpec:
    """Builds the canonical immutable system default ConstitutionSpec."""
    all_rules = DEFAULT_SECURITY_RULES + DEFAULT_ARCHITECTURAL_RULES + DEFAULT_TESTING_RULES
    return ConstitutionSpec(
        rules=all_rules,
        policies=DEFAULT_POLICY_DOCUMENTS,
        version="1.0.0-system-default",
        provenance="system_default",
    )
