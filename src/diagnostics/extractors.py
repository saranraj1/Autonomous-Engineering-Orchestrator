"""Deterministic trace and error extractors for test runners, exceptions, and command outputs."""

import os
import re
from typing import Sequence
from src.diagnostics.models import DiagnosticDetail, DiagnosticConfidence
from src.diagnostics.redaction import SecretRedactor


# Match pytest failure headers: "___ test_something ___" or "FAILED tests/test_foo.py::test_bar"
PYTEST_HEADER_REGEX = re.compile(r"_{3,}\s*([a-zA-Z0-9_]+)\s*_{3,}|FAILED\s+([^\s:]+)::([a-zA-Z0-9_]+)")

# Match python traceback line: File "foo.py", line 123, in bar
PYTHON_FILE_LINE_REGEX = re.compile(r'File\s+["\']([^"\']+)["\'],\s+line\s+(\d+)')
PYTEST_FILE_LINE_REGEX = re.compile(r'([a-zA-Z0-9_\-\/\\]+\.py):(\d+):')

# Match compiler / linter error line: file.ext:12:34: error: ...
COMPILER_ERROR_REGEX = re.compile(r'([a-zA-Z0-9_\-\/\\]+\.[a-zA-Z0-9_]+):(\d+)(?::\d+)?:?\s+(?:error|fatal error|Error):\s*(.+)')

# Match final Python exception line: "E   AssertionError: assert 1 == 0" or "ValueError: invalid literal"
PYTEST_ERROR_LINE_REGEX = re.compile(r"E\s+([A-Za-z0-9_]+Error|[A-Za-z0-9_]+Exception|[A-Za-z0-9_]+):\s*(.+)")
PYTHON_EXCEPTION_LINE_REGEX = re.compile(r"^\s*([A-Za-z0-9_]+Error|[A-Za-z0-9_]+Exception|[A-Za-z0-9_]+):\s*(.+)$", re.MULTILINE)


class BaseDiagnosticExtractor:
    """Base interface for deterministic diagnostic extractors."""

    def can_extract(self, stdout: str, stderr: str) -> bool:
        raise NotImplementedError

    def extract(self, command: str, exit_code: int, stdout: str, stderr: str) -> DiagnosticDetail:
        raise NotImplementedError


class PytestTracebackExtractor(BaseDiagnosticExtractor):
    """Deterministically parses pytest test suite failures and assertion errors."""

    def can_extract(self, stdout: str, stderr: str) -> bool:
        combined = f"{stdout}\n{stderr}"
        return "pytest" in combined or "=== FAILURES ===" in combined or "___ test_" in combined or "short test summary info" in combined

    def extract(self, command: str, exit_code: int, stdout: str, stderr: str) -> DiagnosticDetail:
        combined = f"{stdout}\n{stderr}"
        
        # 1. Extract Failed Test Name
        test_name = None
        for m in PYTEST_HEADER_REGEX.finditer(combined):
            if m.group(1):
                test_name = m.group(1)
                break
            elif m.group(3):
                test_name = m.group(3)
                break

        # 2. Extract Error Type and Message
        error_type = "AssertionError"
        error_message = ""
        m_err = PYTEST_ERROR_LINE_REGEX.search(combined)
        if m_err:
            error_type = m_err.group(1).strip()
            error_message = m_err.group(2).strip()
        else:
            m_py_err = PYTHON_EXCEPTION_LINE_REGEX.search(combined)
            if m_py_err:
                error_type = m_py_err.group(1).strip()
                error_message = m_py_err.group(2).strip()
            else:
                error_message = f"Pytest failed with exit code {exit_code}"

        # 3. Extract Suspect Files
        suspect_files = []
        for m in PYTEST_FILE_LINE_REGEX.finditer(combined):
            fname = m.group(1).replace("\\", "/")
            if fname not in suspect_files and not fname.startswith("<"):
                suspect_files.append(fname)
        for m in PYTHON_FILE_LINE_REGEX.finditer(combined):
            fname = m.group(1).replace("\\", "/")
            if fname not in suspect_files and not fname.startswith("<"):
                suspect_files.append(fname)

        # 4. Extract Bounded Stack Trace Snippet (Max 25 lines)
        stack_lines = []
        in_failure = False
        for line in combined.splitlines():
            if "=== FAILURES ===" in line or "___ test_" in line:
                in_failure = True
            if in_failure:
                stack_lines.append(line)
                if len(stack_lines) >= 25 or "=== short test summary info ===" in line:
                    break
        
        snippet = "\n".join(stack_lines) if stack_lines else combined[:1500]

        return DiagnosticDetail(
            error_type=error_type,
            error_message=SecretRedactor.redact(error_message),
            suspect_files=tuple(suspect_files[:5]),
            stack_trace=SecretRedactor.redact(snippet),
            failed_test_name=test_name,
            command=command,
            confidence=DiagnosticConfidence.HIGH if (test_name and m_err) else DiagnosticConfidence.MEDIUM,
            matched_signals=("pytest_failures_section", f"error:{error_type}"),
        )


class PythonExceptionExtractor(BaseDiagnosticExtractor):
    """Deterministically parses Python tracebacks, syntax errors, and uncaught exceptions."""

    def can_extract(self, stdout: str, stderr: str) -> bool:
        combined = f"{stdout}\n{stderr}"
        return "Traceback (most recent call last):" in combined or "SyntaxError:" in combined or "IndentationError:" in combined

    def extract(self, command: str, exit_code: int, stdout: str, stderr: str) -> DiagnosticDetail:
        combined = f"{stdout}\n{stderr}"
        
        # 1. Extract Exception Type and Message
        error_type = "PythonRuntimeError"
        error_message = ""
        m_err = PYTHON_EXCEPTION_LINE_REGEX.search(combined)
        if m_err:
            error_type = m_err.group(1).strip()
            error_message = m_err.group(2).strip()
        else:
            error_message = f"Python execution failed with exit code {exit_code}"

        # 2. Extract Suspect Files
        suspect_files = []
        for m in PYTHON_FILE_LINE_REGEX.finditer(combined):
            fname = m.group(1).replace("\\", "/")
            if fname not in suspect_files and not fname.startswith("<"):
                suspect_files.append(fname)

        # 3. Extract Stack Trace (Bounded to 25 lines)
        trace_lines = []
        capturing = False
        for line in combined.splitlines():
            if "Traceback (most recent call last):" in line or "SyntaxError:" in line:
                capturing = True
            if capturing:
                trace_lines.append(line)
                if len(trace_lines) >= 25:
                    break
        
        snippet = "\n".join(trace_lines) if trace_lines else combined[:1500]

        return DiagnosticDetail(
            error_type=error_type,
            error_message=SecretRedactor.redact(error_message),
            suspect_files=tuple(suspect_files[:5]),
            stack_trace=SecretRedactor.redact(snippet),
            failed_test_name=None,
            command=command,
            confidence=DiagnosticConfidence.HIGH if m_err else DiagnosticConfidence.MEDIUM,
            matched_signals=("python_traceback", f"error:{error_type}"),
        )


class CompilerErrorExtractor(BaseDiagnosticExtractor):
    """Deterministically parses compiler, linter, and type checker error messages."""

    def can_extract(self, stdout: str, stderr: str) -> bool:
        combined = f"{stdout}\n{stderr}"
        return bool(COMPILER_ERROR_REGEX.search(combined))

    def extract(self, command: str, exit_code: int, stdout: str, stderr: str) -> DiagnosticDetail:
        combined = f"{stdout}\n{stderr}"
        suspect_files = []
        messages = []

        for m in COMPILER_ERROR_REGEX.finditer(combined):
            fname = m.group(1).replace("\\", "/")
            if fname not in suspect_files:
                suspect_files.append(fname)
            messages.append(m.group(3).strip())

        err_msg = messages[0] if messages else f"Compiler / Linter failed with exit code {exit_code}"

        return DiagnosticDetail(
            error_type="CompilerError",
            error_message=SecretRedactor.redact(err_msg),
            suspect_files=tuple(suspect_files[:5]),
            stack_trace=SecretRedactor.redact("\n".join(combined.splitlines()[:20])),
            failed_test_name=None,
            command=command,
            confidence=DiagnosticConfidence.MEDIUM,
            matched_signals=("compiler_error_format",),
        )


class GenericCommandExitExtractor(BaseDiagnosticExtractor):
    """Deterministic fallback extractor for unknown failure formats."""

    def can_extract(self, stdout: str, stderr: str) -> bool:
        return True

    def extract(self, command: str, exit_code: int, stdout: str, stderr: str) -> DiagnosticDetail:
        # Find first non-empty stderr line or last stdout line
        err_line = ""
        for l in stderr.splitlines():
            if l.strip():
                err_line = l.strip()
                break
        if not err_line:
            for l in reversed(stdout.splitlines()):
                if l.strip():
                    err_line = l.strip()
                    break

        error_message = err_line or f"Command '{command}' failed with non-zero exit code {exit_code}"
        combined_snippet = (stderr or stdout)[:1000]

        return DiagnosticDetail(
            error_type="CommandExitFailure",
            error_message=SecretRedactor.redact(error_message),
            suspect_files=(),
            stack_trace=SecretRedactor.redact(combined_snippet),
            failed_test_name=None,
            command=command,
            confidence=DiagnosticConfidence.INSUFFICIENT_EVIDENCE,
            matched_signals=("generic_exit_code", f"exit_code:{exit_code}"),
        )


class CompositeDiagnosticExtractor:
    """Dispatches verification outputs across specialized deterministic extractors."""

    def __init__(self, extractors: Sequence[BaseDiagnosticExtractor] | None = None):
        self.extractors = extractors or [
            PytestTracebackExtractor(),
            PythonExceptionExtractor(),
            CompilerErrorExtractor(),
            GenericCommandExitExtractor(),
        ]

    def extract(self, command: str, exit_code: int, stdout: str, stderr: str) -> DiagnosticDetail:
        """Extracts structured diagnostic detail using the first matching extractor."""
        for ext in self.extractors:
            if ext.can_extract(stdout, stderr):
                return ext.extract(command, exit_code, stdout, stderr)
        return GenericCommandExitExtractor().extract(command, exit_code, stdout, stderr)
