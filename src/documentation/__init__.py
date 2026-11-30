"""Living Documentation & Ground-Truth Verification Subsystem."""

from src.documentation.models import (
    DocumentationClass,
    DocFindingSeverity,
    DocFindingType,
    DocValidationFinding,
    ExtractedCommandSnippet,
    DocumentSpec,
    DocumentationAuditReport,
    ReleaseGateStatus,
    ReleaseGateCheck,
    ReleaseGateReport,
)
from src.documentation.extractor import GroundTruthExtractor, GroundTruthCodebaseSummary, ExtractedApiEndpoint
from src.documentation.parser import MarkdownDocParser, ParsedMarkdownDocument, ParsedDocSection, ParsedDocLink
from src.documentation.verifier import DocumentationVerifier
from src.documentation.engine import LivingDocumentationEngine
from src.documentation.release_gate import ReleaseVerificationGate
from src.documentation.doctest_runner import (
    DocTestExecutionReport,
    DocTestResult,
    DocTestSnippet,
    SandboxedDocTestRunner,
)
from src.documentation.ast_drift import (
    ASTDriftDetector,
    ASTDriftReport,
    ASTSymbolExtractor,
    DriftFinding,
    DriftSeverity,
    DriftType,
    ExportedSymbol,
    FunctionSignature,
)
from src.documentation.anchor_verifier import (
    AnchorVerificationReport,
    AnchorVerifier,
    BrokenAnchorFinding,
)

__all__ = [
    "DocumentationClass",
    "DocFindingSeverity",
    "DocFindingType",
    "DocValidationFinding",
    "ExtractedCommandSnippet",
    "DocumentSpec",
    "DocumentationAuditReport",
    "ReleaseGateStatus",
    "ReleaseGateCheck",
    "ReleaseGateReport",
    "GroundTruthExtractor",
    "GroundTruthCodebaseSummary",
    "ExtractedApiEndpoint",
    "MarkdownDocParser",
    "ParsedMarkdownDocument",
    "ParsedDocSection",
    "ParsedDocLink",
    "DocumentationVerifier",
    "LivingDocumentationEngine",
    "ReleaseVerificationGate",
    "DocTestSnippet",
    "DocTestResult",
    "DocTestExecutionReport",
    "SandboxedDocTestRunner",
    "ExportedSymbol",
    "FunctionSignature",
    "DriftSeverity",
    "DriftType",
    "DriftFinding",
    "ASTDriftReport",
    "ASTSymbolExtractor",
    "ASTDriftDetector",
    "BrokenAnchorFinding",
    "AnchorVerificationReport",
    "AnchorVerifier",
]
