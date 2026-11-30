"""Sandboxed DocTest Runner extracting and executing Python snippets from Markdown documentation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import datetime
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Any, Dict, List, Optional

from src.verification.engine import sanitize_environment


@dataclass(frozen=True)
class DocTestSnippet:
    """An executable Python code snippet extracted from markdown documentation."""

    file_path: str
    line_number: int
    code: str
    expected_output: Optional[str] = None
    is_interactive_doctest: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DocTestResult:
    """Outcome of executing a single extracted documentation snippet."""

    snippet: DocTestSnippet
    passed: bool
    output: str
    error: Optional[str] = None
    execution_time_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "snippet": self.snippet.to_dict(),
            "passed": self.passed,
            "output": self.output,
            "error": self.error,
            "execution_time_ms": round(self.execution_time_ms, 2),
        }


@dataclass
class DocTestExecutionReport:
    """Aggregated results of running doctests across documentation."""

    total_snippets: int = 0
    passed_count: int = 0
    failed_count: int = 0
    results: List[DocTestResult] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.datetime.now(datetime.timezone.utc).isoformat())

    @property
    def is_successful(self) -> bool:
        return self.failed_count == 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_snippets": self.total_snippets,
            "passed_count": self.passed_count,
            "failed_count": self.failed_count,
            "is_successful": self.is_successful,
            "results": [r.to_dict() for r in self.results],
            "created_at": self.created_at,
        }


class SandboxedDocTestRunner:
    """Extracts python blocks from markdown and validates execution in isolated sandbox."""

    # Regex matching ```python blocks
    _PYTHON_BLOCK_RE = re.compile(
        r"```(?:python|py)\s*\n(.*?)```",
        re.DOTALL | re.MULTILINE,
    )

    def __init__(self, execution_timeout_seconds: float = 5.0, workspace_root: Optional[Path] = None):
        self.execution_timeout_seconds = execution_timeout_seconds
        self.workspace_root = workspace_root or Path.cwd()

    def extract_snippets(self, file_path: str | Path, content: str) -> List[DocTestSnippet]:
        """Parses markdown content and extracts executable Python code snippets."""
        snippets: List[DocTestSnippet] = []
        rel_path = str(file_path)

        for match in self._PYTHON_BLOCK_RE.finditer(content):
            code_block = match.group(1).strip()
            # Calculate line number
            start_pos = match.start()
            line_no = content[:start_pos].count("\n") + 1

            # Skip non-executable or purely pseudo-code blocks (e.g. contain placeholders like <...>)
            if "<your-" in code_block or "..." in code_block and len(code_block.splitlines()) == 1:
                continue

            # Check if interactive doctest (contains >>>)
            is_interactive = ">>>" in code_block
            expected_output = None

            # Look for explicit `# Output:` comments
            out_match = re.search(r"#\s*Output:\s*(.*)", code_block, re.IGNORECASE)
            if out_match:
                expected_output = out_match.group(1).strip()

            snippets.append(
                DocTestSnippet(
                    file_path=rel_path,
                    line_number=line_no,
                    code=code_block,
                    expected_output=expected_output,
                    is_interactive_doctest=is_interactive,
                )
            )

        return snippets

    def execute_snippet(self, snippet: DocTestSnippet) -> DocTestResult:
        """Executes a single code snippet in a sandboxed, ephemeral Python subprocess."""
        start_time = datetime.datetime.now()

        # Write code to an ephemeral scratch file
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tmp_file:
            ws_path_str = str(self.workspace_root.resolve()).replace("\\", "\\\\")
            if snippet.is_interactive_doctest:
                escaped_doc = repr(snippet.code)
                harness = (
                    f"import sys, doctest\n"
                    f"sys.path.insert(0, '{ws_path_str}')\n"
                    f"doc_src = {escaped_doc}\n"
                    f"finder = doctest.DocTestParser()\n"
                    f"test = finder.get_doctest(doc_src, {{}}, 'doc_snippet', {repr(snippet.file_path)}, {snippet.line_number})\n"
                    f"runner = doctest.DocTestRunner()\n"
                    f"res = runner.run(test)\n"
                    f"if res.failed:\n"
                    f"    raise AssertionError(f'{{res.failed}} doctest example(s) failed')\n"
                )
            else:
                harness = f"import sys\nsys.path.insert(0, '{ws_path_str}')\n\n{snippet.code}\n"
            tmp_file.write(harness)
            tmp_path = tmp_file.name

        try:
            env = sanitize_environment()
            env["PYTHONPATH"] = str(self.workspace_root.resolve())

            proc = subprocess.run(
                [sys.executable, tmp_path],
                capture_output=True,
                text=True,
                timeout=self.execution_timeout_seconds,
                cwd=str(self.workspace_root.resolve()),
                env=env,
            )

            duration = (datetime.datetime.now() - start_time).total_seconds() * 1000.0

            if proc.returncode != 0:
                err_msg = proc.stderr.strip() or f"Process exited with code {proc.returncode}"
                return DocTestResult(
                    snippet=snippet,
                    passed=False,
                    output=proc.stdout.strip(),
                    error=err_msg,
                    execution_time_ms=duration,
                )

            # If expected output was specified, check it
            stdout = proc.stdout.strip()
            if snippet.expected_output:
                if snippet.expected_output not in stdout:
                    return DocTestResult(
                        snippet=snippet,
                        passed=False,
                        output=stdout,
                        error=f"Expected output '{snippet.expected_output}' not found in stdout: '{stdout}'",
                        execution_time_ms=duration,
                    )

            return DocTestResult(
                snippet=snippet,
                passed=True,
                output=stdout,
                error=None,
                execution_time_ms=duration,
            )

        except subprocess.TimeoutExpired:
            duration = (datetime.datetime.now() - start_time).total_seconds() * 1000.0
            return DocTestResult(
                snippet=snippet,
                passed=False,
                output="",
                error=f"Execution timed out after {self.execution_timeout_seconds} seconds",
                execution_time_ms=duration,
            )
        except Exception as exc:
            duration = (datetime.datetime.now() - start_time).total_seconds() * 1000.0
            return DocTestResult(
                snippet=snippet,
                passed=False,
                output="",
                error=str(exc),
                execution_time_ms=duration,
            )
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass

    def run_file(self, file_path: str | Path) -> DocTestExecutionReport:
        """Runs all executable doctests in a markdown file."""
        path = Path(file_path).resolve()
        content = path.read_text(encoding="utf-8", errors="ignore")
        snippets = self.extract_snippets(path, content)

        results: List[DocTestResult] = []
        passed = 0
        failed = 0

        for snip in snippets:
            res = self.execute_snippet(snip)
            results.append(res)
            if res.passed:
                passed += 1
            else:
                failed += 1

        return DocTestExecutionReport(
            total_snippets=len(snippets),
            passed_count=passed,
            failed_count=failed,
            results=results,
        )
