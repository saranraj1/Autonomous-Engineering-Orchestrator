"""Diagnostics and failure intelligence subsystem."""

from src.diagnostics.models import (
    FailureClass,
    RemediationStatus,
    DiagnosticConfidence,
    DiagnosticDetail,
    FailureRecord,
    LEGAL_REMEDIATION_TRANSITIONS,
)
from src.diagnostics.redaction import SecretRedactor
from src.diagnostics.extractors import (
    BaseDiagnosticExtractor,
    PytestTracebackExtractor,
    PythonExceptionExtractor,
    CompilerErrorExtractor,
    GenericCommandExitExtractor,
    CompositeDiagnosticExtractor,
)
from src.diagnostics.classifier import EvidenceBasedFailureClassifier
from src.diagnostics.repair_prompt import RepairPromptSynthesizer
from src.diagnostics.analyzer import DiagnosticAnalyzer

__all__ = [
    "FailureClass",
    "RemediationStatus",
    "DiagnosticConfidence",
    "DiagnosticDetail",
    "FailureRecord",
    "LEGAL_REMEDIATION_TRANSITIONS",
    "SecretRedactor",
    "BaseDiagnosticExtractor",
    "PytestTracebackExtractor",
    "PythonExceptionExtractor",
    "CompilerErrorExtractor",
    "GenericCommandExitExtractor",
    "CompositeDiagnosticExtractor",
    "EvidenceBasedFailureClassifier",
    "RepairPromptSynthesizer",
    "DiagnosticAnalyzer",
]
