"""Comprehensive tests for Sprint 4: Advanced Documentation Testing & AST Drift Detection."""

from pathlib import Path
import pytest

from src.documentation.anchor_verifier import AnchorVerificationReport, AnchorVerifier
from src.documentation.ast_drift import (
    ASTDriftDetector,
    ASTDriftReport,
    ASTSymbolExtractor,
    DriftSeverity,
    DriftType,
)
from src.documentation.doctest_runner import (
    DocTestExecutionReport,
    DocTestResult,
    DocTestSnippet,
    SandboxedDocTestRunner,
)


class TestSandboxedDocTestRunner:
    """Verifies extraction and sandboxed execution of python doctests."""

    def test_extract_snippets_from_markdown(self):
        runner = SandboxedDocTestRunner()
        content = """# Guide
Here is some code:
```python
x = 10
y = 20
print(x + y)
# Output: 30
```
And text...
```py
import math
print(math.sqrt(16))
```
"""
        snippets = runner.extract_snippets("docs/guide.md", content)
        assert len(snippets) == 2
        assert snippets[0].line_number == 3
        assert snippets[0].expected_output == "30"
        assert "math.sqrt" in snippets[1].code

    def test_execute_snippet_success_with_expected_output(self, tmp_path):
        runner = SandboxedDocTestRunner(workspace_root=tmp_path)
        snippet = DocTestSnippet(
            file_path="guide.md",
            line_number=1,
            code="result = 40 + 2\nprint(f'Computed: {result}')",
            expected_output="Computed: 42",
        )
        res = runner.execute_snippet(snippet)
        assert res.passed is True
        assert res.output == "Computed: 42"
        assert res.error is None
        assert res.execution_time_ms > 0

    def test_execute_snippet_failure_on_exception(self, tmp_path):
        runner = SandboxedDocTestRunner(workspace_root=tmp_path)
        snippet = DocTestSnippet(
            file_path="guide.md",
            line_number=1,
            code="raise ValueError('Intentional doctest failure')",
        )
        res = runner.execute_snippet(snippet)
        assert res.passed is False
        assert "ValueError: Intentional doctest failure" in res.error

    def test_execute_snippet_timeout(self, tmp_path):
        runner = SandboxedDocTestRunner(execution_timeout_seconds=0.5, workspace_root=tmp_path)
        snippet = DocTestSnippet(
            file_path="slow.md",
            line_number=1,
            code="import time\ntime.sleep(2.0)",
        )
        res = runner.execute_snippet(snippet)
        assert res.passed is False
        assert "timed out" in res.error.lower()

    def test_run_file(self, tmp_path):
        md_file = tmp_path / "test_doc.md"
        md_file.write_text(
            "# Title\n```python\nprint('Hello AEO')\n# Output: Hello AEO\n```",
            encoding="utf-8",
        )
        runner = SandboxedDocTestRunner(workspace_root=tmp_path)
        report = runner.run_file(md_file)
        assert report.total_snippets == 1
        assert report.passed_count == 1
        assert report.failed_count == 0
        assert report.is_successful is True


class TestASTSymbolExtractorAndDrift:
    """Verifies AST-based extraction and codebase-documentation drift detection."""

    def test_ast_symbol_extraction(self, tmp_path):
        py_file = tmp_path / "service.py"
        py_file.write_text(
            '"""Module doc."""\n\n'
            'def calculate_total(subtotal: float, tax_rate: float = 0.1) -> float:\n'
            '    """Calculates invoice total."""\n'
            '    return subtotal * (1.0 + tax_rate)\n\n'
            'class PaymentProcessor:\n'
            '    """Handles payment transactions."""\n'
            '    def charge(self, amount: float, token: str) -> bool:\n'
            '        """Charges token."""\n'
            '        return True\n',
            encoding="utf-8",
        )

        extractor = ASTSymbolExtractor()
        symbols = extractor.extract_from_file(py_file)

        names = {s.name for s in symbols}
        assert "calculate_total" in names
        assert "PaymentProcessor" in names
        assert "PaymentProcessor.charge" in names

        calc_sym = next(s for s in symbols if s.name == "calculate_total")
        assert calc_sym.signature is not None
        assert calc_sym.signature.args == ["subtotal", "tax_rate"]
        assert calc_sym.docstring == "Calculates invoice total."

    def test_ast_drift_detects_phantom_symbols(self, tmp_path):
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        (src_dir / "app.py").write_text("class RealService:\n    pass\n", encoding="utf-8")

        docs_dir = tmp_path / "docs"
        docs_dir.mkdir()
        # Documentation references OldDeprecatedService which no longer exists!
        (docs_dir / "api.md").write_text(
            "# API Reference\nUse `RealService` for new flows. `OldDeprecatedService` is also available.",
            encoding="utf-8",
        )

        detector = ASTDriftDetector(workspace_root=tmp_path)
        report = detector.analyze_drift(src_dir="src", docs_dir="docs")

        assert report.total_symbols_analyzed >= 1
        assert report.documented_symbols_found >= 1

        phantoms = [f for f in report.drift_findings if f.drift_type == DriftType.PHANTOM_SYMBOL]
        assert len(phantoms) == 1
        assert phantoms[0].symbol_name == "OldDeprecatedService"
        assert phantoms[0].severity == DriftSeverity.WARNING


class TestAnchorVerifier:
    """Verifies anchor extraction and header slugification."""

    def test_slugify_heading(self):
        verifier = AnchorVerifier()
        assert verifier.slugify_heading("Quick Start Guide") == "quick-start-guide"
        assert verifier.slugify_heading("What is AEO v2.0?") == "what-is-aeo-v20"
        assert verifier.slugify_heading("`execute_task()` API") == "execute_task-api"

    def test_anchor_verification_clean_document(self):
        verifier = AnchorVerifier()
        content = """# Overview
Check out the [Quickstart Guide](#quickstart-guide) or the [Architecture Spec](#architecture-spec).

## Quickstart Guide
Instructions here...

## Architecture Spec
Details here...
"""
        report = verifier.verify_document("README.md", content)
        assert report.total_anchors_checked == 2
        assert report.broken_count == 0
        assert report.is_valid is True

    def test_anchor_verification_flags_broken_link(self):
        verifier = AnchorVerifier()
        content = """# Main Page
See the [Setup Steps](#setup-steps) and [Broken Section](#non-existent-header).

## Setup Steps
Run pip install...
"""
        report = verifier.verify_document("README.md", content)
        assert report.total_anchors_checked == 2
        assert report.broken_count == 1
        assert report.is_valid is False
        assert report.findings[0].anchor == "non-existent-header"
