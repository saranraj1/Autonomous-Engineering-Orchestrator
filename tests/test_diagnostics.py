"""Unit tests for diagnostic extraction, secret redaction, failure classification, and repair prompts."""

import pytest
from src.diagnostics.models import (
    DiagnosticDetail,
    DiagnosticConfidence,
    FailureClass,
    FailureRecord,
    RemediationStatus,
    LEGAL_REMEDIATION_TRANSITIONS,
)
from src.diagnostics.redaction import SecretRedactor
from src.diagnostics.extractors import (
    PytestTracebackExtractor,
    PythonExceptionExtractor,
    CompilerErrorExtractor,
    GenericCommandExitExtractor,
    CompositeDiagnosticExtractor,
)
from src.diagnostics.classifier import EvidenceBasedFailureClassifier
from src.diagnostics.repair_prompt import RepairPromptSynthesizer
from src.diagnostics.analyzer import DiagnosticAnalyzer
from src.tasks.models import Task, TaskPriority, TaskStatus
from src.verification.models import VerificationResult, VerificationStatus, VerificationCommandResult


def test_secret_redaction():
    """Verifies that API keys, passwords, and private keys are deterministically redacted."""
    raw = """
    Error connecting with key AIzaSyD3xP1234567890abcdefghijklmnop and sk-1234567890abcdef12345678.
    Authorization: Bearer mysecrettoken1234567890==
    ghp_1234567890abcdefghijklmnopqrstuvwx
    aws_key = "AKIAIOSFODNN7EXAMPLE"
    password="SuperSecretPassword123"
    -----BEGIN RSA PRIVATE KEY-----
    MIIEowIBAAKCAQEA0...
    -----END RSA PRIVATE KEY-----
    """
    redacted = SecretRedactor.redact(raw)
    assert "AIzaSy" not in redacted
    assert "sk-" not in redacted
    assert "ghp_" not in redacted
    assert "AKIAIOS" not in redacted
    assert "SuperSecretPassword123" not in redacted
    assert "MIIEowIBAAKCAQEA0" not in redacted
    assert "[REDACTED_API_KEY]" in redacted
    assert "[REDACTED_GITHUB_TOKEN]" in redacted
    assert "[REDACTED_AWS_KEY]" in redacted
    assert "[REDACTED_SECRET]" in redacted
    assert "[REDACTED_PRIVATE_KEY]" in redacted


def test_pytest_traceback_extractor():
    """Verifies deterministic parsing of pytest failure sections."""
    stdout = """
    ============================= test session starts =============================
    collected 2 items

    tests/test_calculator.py .F                                              [100%]

    ================================== FAILURES ===================================
    ________________________________ test_divide __________________________________

        def test_divide():
    >       assert divide(10, 0) == 0
    E       ZeroDivisionError: division by zero

    tests/test_calculator.py:15: ZeroDivisionError
    =========================== short test summary info ===========================
    FAILED tests/test_calculator.py::test_divide - ZeroDivisionError: division by zero
    ============================== 1 failed, 1 passed in 0.12s ====================
    """
    extractor = PytestTracebackExtractor()
    assert extractor.can_extract(stdout, "") is True

    diag = extractor.extract(command="pytest", exit_code=1, stdout=stdout, stderr="")
    assert diag.failed_test_name == "test_divide"
    assert diag.error_type == "ZeroDivisionError"
    assert "division by zero" in diag.error_message
    assert "tests/test_calculator.py" in diag.suspect_files
    assert diag.confidence == DiagnosticConfidence.HIGH
    assert "ZeroDivisionError" in diag.stack_trace


def test_python_exception_extractor():
    """Verifies deterministic extraction of Python tracebacks and syntax errors."""
    stderr = """
    Traceback (most recent call last):
      File "src/math_module/core.py", line 42, in compute_sum
        result = a + b
    TypeError: unsupported operand type(s) for +: 'int' and 'str'
    """
    extractor = PythonExceptionExtractor()
    assert extractor.can_extract("", stderr) is True

    diag = extractor.extract(command="python run.py", exit_code=1, stdout="", stderr=stderr)
    assert diag.error_type == "TypeError"
    assert "unsupported operand type" in diag.error_message
    assert "src/math_module/core.py" in diag.suspect_files
    assert diag.confidence == DiagnosticConfidence.HIGH


def test_compiler_error_extractor():
    """Verifies extraction of compiler/linter error lines."""
    output = "src/utils/parser.cpp:18:5: error: 'string' was not declared in this scope"
    extractor = CompilerErrorExtractor()
    assert extractor.can_extract(output, "") is True

    diag = extractor.extract(command="gcc src/utils/parser.cpp", exit_code=1, stdout=output, stderr="")
    assert diag.error_type == "CompilerError"
    assert "'string' was not declared in this scope" in diag.error_message
    assert "src/utils/parser.cpp" in diag.suspect_files
    assert diag.confidence == DiagnosticConfidence.MEDIUM


def test_generic_fallback_extractor():
    """Verifies deterministic fallback when output is unrecognized."""
    extractor = GenericCommandExitExtractor()
    diag = extractor.extract(
        command="custom_tool run",
        exit_code=42,
        stdout="Process terminated unexpectedly",
        stderr="",
    )
    assert diag.error_type == "CommandExitFailure"
    assert "Process terminated unexpectedly" in diag.error_message
    assert diag.confidence == DiagnosticConfidence.INSUFFICIENT_EVIDENCE
    assert "exit_code:42" in diag.matched_signals


def test_extraction_determinism():
    """Invariant: Identical raw input must always produce identical structured output."""
    raw_out = "File \"app.py\", line 10\n    def invalid syntax\n                  ^\nSyntaxError: invalid syntax"
    extractor = CompositeDiagnosticExtractor()

    diag1 = extractor.extract("python -m py_compile app.py", 1, "", raw_out)
    diag2 = extractor.extract("python -m py_compile app.py", 1, "", raw_out)

    assert diag1.to_dict() == diag2.to_dict()


def test_failure_classification_precedence():
    """Verifies strict classification precedence: Security -> Corrupted -> Infrastructure -> Repairable -> Unknown."""
    # 1. Security Precedence
    sec_diag = DiagnosticDetail(
        error_type="PermissionError",
        error_message="Sandbox confinement escape attempted on /etc/passwd",
        confidence=DiagnosticConfidence.HIGH,
    )
    fclass, reason, sigs = EvidenceBasedFailureClassifier.classify(sec_diag)
    assert fclass == FailureClass.CLASS_C_SECURITY

    # 2. Corrupted Precedence
    corr_diag = DiagnosticDetail(
        error_type="GitError",
        error_message="fatal: not a git repository or corrupt worktree",
        confidence=DiagnosticConfidence.HIGH,
    )
    fclass, reason, sigs = EvidenceBasedFailureClassifier.classify(corr_diag)
    assert fclass == FailureClass.CLASS_B_CORRUPTED

    # 3. Infrastructure Precedence
    infra_diag = DiagnosticDetail(
        error_type="ConnectionError",
        error_message="Connection reset by peer; service unavailable",
        confidence=DiagnosticConfidence.HIGH,
    )
    fclass, reason, sigs = EvidenceBasedFailureClassifier.classify(infra_diag)
    assert fclass == FailureClass.CLASS_D_INFRASTRUCTURE

    # 4. Repairable Precedence
    repair_diag = DiagnosticDetail(
        error_type="AssertionError",
        error_message="assert calculate_total([10, 20]) == 30",
        failed_test_name="test_calculate_total",
        suspect_files=("tests/test_shop.py", "src/shop.py"),
        confidence=DiagnosticConfidence.HIGH,
    )
    fclass, reason, sigs = EvidenceBasedFailureClassifier.classify(repair_diag)
    assert fclass == FailureClass.CLASS_A_REPAIRABLE

    # 5. Unknown Precedence
    unknown_diag = DiagnosticDetail(
        error_type="UnrecognizedCustomError",
        error_message="Exit 137 with unrecognized format",
        confidence=DiagnosticConfidence.INSUFFICIENT_EVIDENCE,
    )
    fclass, reason, sigs = EvidenceBasedFailureClassifier.classify(unknown_diag)
    assert fclass == FailureClass.UNKNOWN


def test_repair_prompt_synthesis_safety():
    """Verifies that synthesized repair prompt contains all necessary safety constraints and diagnostics."""
    task = Task(
        id="TASK-1",
        project_id="PROJ-TEST",
        title="Implement Shopping Cart",
        description="Build ShoppingCart class supporting add_item and total.",
        status=TaskStatus.RUNNING,
        priority=TaskPriority.HIGH,
        acceptance_criteria=["total() computes item sum", "empty cart returns 0"],
        verification_commands=["pytest tests/test_cart.py"],
    )
    failure = FailureRecord(
        project_id="PROJ-TEST",
        graph_version=1,
        task_id="TASK-1",
        failure_class=FailureClass.CLASS_A_REPAIRABLE,
        diagnostic=DiagnosticDetail(
            error_type="AssertionError",
            error_message="assert cart.total() == 30, got 0",
            suspect_files=("src/cart.py", "tests/test_cart.py"),
            stack_trace="> assert cart.total() == 30\nE AssertionError: assert 0 == 30",
            failed_test_name="test_cart_total",
            command="pytest tests/test_cart.py",
            confidence=DiagnosticConfidence.HIGH,
        ),
        attempt_number=1,
    )

    prompt = RepairPromptSynthesizer.synthesize(
        task=task,
        graph=None,
        workspace_path="/workspace/proj",
        failure_record=failure,
    )

    assert "REPAIR ATTEMPT 2 FOR TASK: [TASK-1]" in prompt
    assert "Build ShoppingCart class" in prompt
    assert "total() computes item sum" in prompt
    assert "pytest tests/test_cart.py" in prompt
    assert "AssertionError" in prompt
    assert "assert cart.total() == 30" in prompt
    assert "src/cart.py" in prompt
    assert "MANDATORY REPAIR CONSTRAINTS:" in prompt
    assert "Do NOT weaken, bypass, or delete tests" in prompt
