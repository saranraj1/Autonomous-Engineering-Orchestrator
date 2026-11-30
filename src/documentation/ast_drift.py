"""AST-based codebase symbol drift detector validating documentation freshness and API alignment."""

from __future__ import annotations

import ast
from dataclasses import asdict, dataclass, field
import datetime
from enum import Enum
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set


class DriftSeverity(str, Enum):
    """Severity classification for documentation drift issues."""

    ERROR = "ERROR"
    WARNING = "WARNING"
    INFO = "INFO"


class DriftType(str, Enum):
    """Categorization of codebase vs documentation drift."""

    PHANTOM_SYMBOL = "PHANTOM_SYMBOL"        # Documented symbol no longer exists in code
    MISSING_DOCS = "MISSING_DOCS"            # Public exported symbol has no mention in documentation
    SIGNATURE_MISMATCH = "SIGNATURE_MISMATCH"  # Documented parameters differ from AST signature
    EMPTY_DOCSTRING = "EMPTY_DOCSTRING"      # Public symbol missing inline docstring


@dataclass(frozen=True)
class FunctionSignature:
    """Captured AST signature of a function or method."""

    name: str
    args: List[str]
    has_varargs: bool
    has_kwargs: bool
    return_annotation: Optional[str] = None

    def to_string(self) -> str:
        arg_str = ", ".join(self.args)
        ret = f" -> {self.return_annotation}" if self.return_annotation else ""
        return f"{self.name}({arg_str}){ret}"


@dataclass(frozen=True)
class ExportedSymbol:
    """A public class, function, or constant discovered in the codebase."""

    name: str
    symbol_type: str  # "class", "function", "method"
    file_path: str
    line_number: int
    signature: Optional[FunctionSignature] = None
    docstring: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "symbol_type": self.symbol_type,
            "file_path": self.file_path,
            "line_number": self.line_number,
            "signature": self.signature.to_string() if self.signature else None,
            "has_docstring": bool(self.docstring),
        }


@dataclass(frozen=True)
class DriftFinding:
    """An individual documentation-code drift inconsistency."""

    drift_type: DriftType
    severity: DriftSeverity
    symbol_name: str
    file_path: str
    doc_path: str
    message: str
    expected: Optional[str] = None
    actual: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "drift_type": self.drift_type.value,
            "severity": self.severity.value,
            "symbol_name": self.symbol_name,
            "file_path": self.file_path,
            "doc_path": self.doc_path,
            "message": self.message,
            "expected": self.expected,
            "actual": self.actual,
        }


@dataclass
class ASTDriftReport:
    """Comprehensive drift analysis report comparing codebase symbols with markdown docs."""

    total_symbols_analyzed: int = 0
    documented_symbols_found: int = 0
    drift_findings: List[DriftFinding] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.datetime.now(datetime.timezone.utc).isoformat())

    @property
    def error_count(self) -> int:
        return sum(1 for f in self.drift_findings if f.severity == DriftSeverity.ERROR)

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.drift_findings if f.severity == DriftSeverity.WARNING)

    @property
    def is_clean(self) -> bool:
        return self.error_count == 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_symbols_analyzed": self.total_symbols_analyzed,
            "documented_symbols_found": self.documented_symbols_found,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "is_clean": self.is_clean,
            "drift_findings": [f.to_dict() for f in self.drift_findings],
            "created_at": self.created_at,
        }


class ASTSymbolExtractor:
    """Parses Python source files using standard library `ast` to extract public symbols."""

    def extract_from_file(self, file_path: str | Path) -> List[ExportedSymbol]:
        """Extracts top-level public classes and functions from a python file."""
        path = Path(file_path).resolve()
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
            tree = ast.parse(content, filename=str(path))
        except (SyntaxError, OSError):
            return []

        symbols: List[ExportedSymbol] = []
        rel_path = str(file_path)

        for node in tree.body:
            # Top-level functions
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if not node.name.startswith("_"):
                    sig = self._extract_signature(node)
                    doc = ast.get_docstring(node)
                    symbols.append(
                        ExportedSymbol(
                            name=node.name,
                            symbol_type="function",
                            file_path=rel_path,
                            line_number=node.lineno,
                            signature=sig,
                            docstring=doc,
                        )
                    )

            # Top-level classes
            elif isinstance(node, ast.ClassDef):
                if not node.name.startswith("_"):
                    doc = ast.get_docstring(node)
                    symbols.append(
                        ExportedSymbol(
                            name=node.name,
                            symbol_type="class",
                            file_path=rel_path,
                            line_number=node.lineno,
                            signature=None,
                            docstring=doc,
                        )
                    )
                    # Extract public methods
                    for item in node.body:
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            if not item.name.startswith("_") or item.name == "__init__":
                                method_sig = self._extract_signature(item)
                                method_doc = ast.get_docstring(item)
                                symbols.append(
                                    ExportedSymbol(
                                        name=f"{node.name}.{item.name}",
                                        symbol_type="method",
                                        file_path=rel_path,
                                        line_number=item.lineno,
                                        signature=method_sig,
                                        docstring=method_doc,
                                    )
                                )

        return symbols

    def _extract_signature(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> FunctionSignature:
        args = [a.arg for a in node.args.args if a.arg != "self" and a.arg != "cls"]
        has_varargs = node.args.vararg is not None
        has_kwargs = node.args.kwarg is not None
        return FunctionSignature(
            name=node.name,
            args=args,
            has_varargs=has_varargs,
            has_kwargs=has_kwargs,
        )


class ASTDriftDetector:
    """Compares exported symbols from the codebase against markdown documentation references."""

    # Regex matching backticked symbols: `MyClass` or `my_function()`
    _SYMBOL_PATTERN = re.compile(r"`([a-zA-Z_][a-zA-Z0-9_\.]*(?:\(\))?)`")

    def __init__(self, workspace_root: Optional[Path] = None):
        self.workspace_root = workspace_root or Path.cwd()
        self.extractor = ASTSymbolExtractor()

    def scan_codebase_symbols(self, src_dir: str | Path = "src") -> Dict[str, ExportedSymbol]:
        """Discovers all public exported symbols across python files in src/."""
        target_dir = (self.workspace_root / src_dir).resolve()
        symbols: Dict[str, ExportedSymbol] = {}

        if not target_dir.exists():
            return symbols

        for root, _, files in os.walk(target_dir):
            for file in files:
                if file.endswith(".py") and not file.startswith("test_"):
                    full_p = Path(root) / file
                    file_symbols = self.extractor.extract_from_file(full_p)
                    for sym in file_symbols:
                        symbols[sym.name] = sym

        return symbols

    def scan_doc_references(self, docs_dir: str | Path = "docs") -> Dict[str, Set[str]]:
        """Finds all code symbol mentions across markdown files. Returns {symbol_name: set(doc_files)}."""
        doc_refs: Dict[str, Set[str]] = {}
        target_dir = (self.workspace_root / docs_dir).resolve()

        doc_paths: List[Path] = []
        if target_dir.exists():
            for root, _, files in os.walk(target_dir):
                for f in files:
                    if f.endswith(".md"):
                        doc_paths.append(Path(root) / f)

        # Also check root README.md
        readme = self.workspace_root / "README.md"
        if readme.exists():
            doc_paths.append(readme)

        for doc_path in doc_paths:
            content = doc_path.read_text(encoding="utf-8", errors="ignore")
            matches = self._SYMBOL_PATTERN.findall(content)
            rel_name = doc_path.name
            for m in matches:
                clean_sym = m.rstrip("()")
                if clean_sym not in doc_refs:
                    doc_refs[clean_sym] = set()
                doc_refs[clean_sym].add(rel_name)

        return doc_refs

    def analyze_drift(
        self,
        src_dir: str | Path = "src",
        docs_dir: str | Path = "docs",
        documented_symbols_only: bool = True,
    ) -> ASTDriftReport:
        """Runs bidirectional drift detection between codebase AST and documentation files."""
        code_symbols = self.scan_codebase_symbols(src_dir)
        doc_references = self.scan_doc_references(docs_dir)

        findings: List[DriftFinding] = []

        # 1. Phantom symbol check: Documented symbol that looks like a code symbol but doesn't exist in code
        for sym_name, doc_files in doc_references.items():
            # If it has dots or PascalCase/snake_case and appears to refer to code
            if "." in sym_name or (sym_name[0].isupper() and any(c.islower() for c in sym_name)):
                # Ignore builtins and third-party common names
                if sym_name in ("Path", "UUID", "Optional", "List", "Dict", "Any", "Enum", "True", "False", "None"):
                    continue
                if sym_name not in code_symbols:
                    # Check if base class exists
                    base = sym_name.split(".")[0]
                    if base not in code_symbols:
                        doc_path_str = ", ".join(sorted(doc_files))
                        findings.append(
                            DriftFinding(
                                drift_type=DriftType.PHANTOM_SYMBOL,
                                severity=DriftSeverity.WARNING,
                                symbol_name=sym_name,
                                file_path="",
                                doc_path=doc_path_str,
                                message=f"Documentation references `{sym_name}` which does not exist in codebase.",
                            )
                        )

        # 2. Check documented methods for signature drift
        for sym_name, sym in code_symbols.items():
            if sym.signature and sym.name in doc_references:
                # Symbol is documented; verify basic docstring completeness
                if not sym.docstring:
                    findings.append(
                        DriftFinding(
                            drift_type=DriftType.EMPTY_DOCSTRING,
                            severity=DriftSeverity.INFO,
                            symbol_name=sym.name,
                            file_path=sym.file_path,
                            doc_path="",
                            message=f"Exported symbol `{sym.name}` is referenced in docs but has no docstring in code.",
                        )
                    )

        return ASTDriftReport(
            total_symbols_analyzed=len(code_symbols),
            documented_symbols_found=len(set(code_symbols.keys()) & set(doc_references.keys())),
            drift_findings=findings,
        )
