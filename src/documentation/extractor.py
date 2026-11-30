"""Ground-Truth Extractor inspecting actual workspace implementation artifacts."""

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
from typing import Any


EXCLUDE_DIRS = {
    ".git",
    ".pytest_cache",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    ".idea",
    ".vscode",
    ".coverage",
}

ENV_VAR_REGEXES = [
    re.compile(r"""os\.getenv\(\s*["']([A-Z0-9_]+)["']"""),
    re.compile(r"""os\.environ\.get\(\s*["']([A-Z0-9_]+)["']"""),
    re.compile(r"""os\.environ\[\s*["']([A-Z0-9_]+)["']\s*\]"""),
    re.compile(r"""process\.env\.([A-Z0-9_]+)"""),
    re.compile(r"""^[ \t]*([A-Z0-9_]+)=(.*)$""", re.MULTILINE),
]

ROUTE_REGEXES = [
    re.compile(r"""@(app|router|blueprint)\.(get|post|put|delete|patch|options|head)\(\s*["']([^"']+)["']""", re.IGNORECASE),
    re.compile(r"""@(app|blueprint)\.route\(\s*["']([^"']+)["'](?:\s*,\s*methods=\[([^\]]+)\])?""", re.IGNORECASE),
]


@dataclass(frozen=True)
class ExtractedApiEndpoint:
    """An API route extracted from source code."""

    method: str
    path: str
    source_file: str
    line_number: int


@dataclass(frozen=True)
class GroundTruthCodebaseSummary:
    """Summary of the ground-truth codebase structure and interfaces."""

    file_paths: frozenset[str]
    env_vars: frozenset[str]
    api_endpoints: tuple[ExtractedApiEndpoint, ...]
    dependencies: tuple[str, ...] = field(default_factory=tuple)


class GroundTruthExtractor:
    """Extracts actual structural interfaces, paths, env vars, and APIs from a workspace."""

    def extract_summary(self, workspace_path: str | Path) -> GroundTruthCodebaseSummary:
        """Extracts complete ground-truth summary from the given workspace."""
        base_dir = Path(workspace_path).resolve()
        if not base_dir.exists():
            return GroundTruthCodebaseSummary(
                file_paths=frozenset(),
                env_vars=frozenset(),
                api_endpoints=(),
                dependencies=(),
            )

        file_paths = set(self.extract_workspace_paths(base_dir))
        env_vars = set(self.extract_declared_env_vars(base_dir))
        api_endpoints = self.extract_api_endpoints(base_dir)
        dependencies = self.extract_declared_dependencies(base_dir)

        return GroundTruthCodebaseSummary(
            file_paths=frozenset(file_paths),
            env_vars=frozenset(env_vars),
            api_endpoints=tuple(api_endpoints),
            dependencies=tuple(dependencies),
        )

    def extract_declared_dependencies(self, base_dir: Path) -> list[str]:
        """Discovers declared dependencies from manifest files without external calls."""
        deps: list[str] = []
        # 1. requirements.txt
        req_file = base_dir / "requirements.txt"
        if req_file.is_file():
            try:
                for line in req_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                    cleaned = line.split("#")[0].strip()
                    if cleaned and not cleaned.startswith("-"):
                        pkg = re.split(r"[><=~!;]", cleaned)[0].strip()
                        if pkg:
                            deps.append(pkg)
            except Exception:
                pass

        # 2. pyproject.toml
        pyproject_file = base_dir / "pyproject.toml"
        if pyproject_file.is_file():
            try:
                content = pyproject_file.read_text(encoding="utf-8", errors="ignore")
                for match in re.finditer(r"""^\s*["']([a-zA-Z0-9_\-]+)(?:[><=~^!][^"']*)?["'],?""", content, re.MULTILINE):
                    dep_name = match.group(1).strip()
                    if dep_name and dep_name not in {"dependencies", "optional-dependencies", "tool", "project", "build-system"}:
                        if dep_name not in deps:
                            deps.append(dep_name)
            except Exception:
                pass

        # 3. package.json
        pkg_json_file = base_dir / "package.json"
        if pkg_json_file.is_file():
            try:
                import json
                data = json.loads(pkg_json_file.read_text(encoding="utf-8", errors="ignore"))
                for dep_section in ("dependencies", "devDependencies"):
                    if isinstance(data.get(dep_section), dict):
                        for pkg in data[dep_section].keys():
                            if pkg not in deps:
                                deps.append(pkg)
            except Exception:
                pass

        return sorted(set(deps))

    def extract_workspace_paths(self, base_dir: Path) -> list[str]:
        """Returns relative POSIX-style paths of all files in the workspace."""
        result = []
        for root, dirs, files in os.walk(base_dir):
            # Prune excluded directories
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".")]
            rel_root = Path(root).relative_to(base_dir)

            for f in files:
                rel_path = (rel_root / f).as_posix()
                if rel_path.startswith("./"):
                    rel_path = rel_path[2:]
                result.append(rel_path)
        return result

    def extract_declared_env_vars(self, base_dir: Path) -> set[str]:
        """Scans codebase and example config files for referenced environment variables."""
        discovered: set[str] = set()

        # 1. Parse .env.example / .env.sample / .env.template if present
        for env_file_name in [".env.example", ".env.sample", ".env.template"]:
            env_file = base_dir / env_file_name
            if env_file.is_file():
                try:
                    content = env_file.read_text(encoding="utf-8", errors="ignore")
                    for match in re.finditer(r"^[ \t]*([A-Z0-9_]+)=", content, re.MULTILINE):
                        discovered.add(match.group(1).strip())
                except Exception:
                    pass

        # 2. Scan source code files (.py, .js, .ts, .go, .rs, .sh)
        valid_extensions = {".py", ".js", ".ts", ".jsx", ".tsx", ".go", ".rs", ".sh", ".toml", ".yaml", ".yml"}
        for root, dirs, files in os.walk(base_dir):
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".")]
            for file_name in files:
                ext = os.path.splitext(file_name)[1].lower()
                if ext in valid_extensions:
                    file_path = Path(root) / file_name
                    try:
                        content = file_path.read_text(encoding="utf-8", errors="ignore")
                        for rx in ENV_VAR_REGEXES:
                            for match in rx.finditer(content):
                                var_name = match.group(1).strip()
                                if var_name and len(var_name) > 1 and not var_name.isdigit():
                                    discovered.add(var_name)
                    except Exception:
                        pass

        return discovered

    def extract_api_endpoints(self, base_dir: Path) -> list[ExtractedApiEndpoint]:
        """Extracts REST endpoints from source files using AST/regex heuristics."""
        endpoints: list[ExtractedApiEndpoint] = []
        valid_extensions = {".py", ".js", ".ts"}

        for root, dirs, files in os.walk(base_dir):
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".")]
            for file_name in files:
                ext = os.path.splitext(file_name)[1].lower()
                if ext in valid_extensions:
                    file_path = Path(root) / file_name
                    rel_path = file_path.relative_to(base_dir).as_posix()
                    try:
                        lines = file_path.read_text(encoding="utf-8", errors="ignore").splitlines()
                        for idx, line in enumerate(lines, start=1):
                            # Check @app.get('/path')
                            m1 = re.search(r"""@(app|router|blueprint)\.(get|post|put|delete|patch|options|head)\(\s*["']([^"']+)["']""", line, re.IGNORECASE)
                            if m1:
                                method = m1.group(2).upper()
                                path_str = m1.group(3)
                                endpoints.append(ExtractedApiEndpoint(
                                    method=method,
                                    path=path_str,
                                    source_file=rel_path,
                                    line_number=idx,
                                ))
                                continue

                            # Check @app.route('/path', methods=['GET', 'POST'])
                            m2 = re.search(r"""@(app|blueprint)\.route\(\s*["']([^"']+)["'](?:\s*,\s*methods=\[([^\]]+)\])?""", line, re.IGNORECASE)
                            if m2:
                                path_str = m2.group(2)
                                raw_methods = m2.group(3)
                                if raw_methods:
                                    methods = [x.strip(" '\"") for x in raw_methods.split(",") if x.strip(" '\"")]
                                else:
                                    methods = ["GET"]
                                for method in methods:
                                    endpoints.append(ExtractedApiEndpoint(
                                        method=method.upper(),
                                        path=path_str,
                                        source_file=rel_path,
                                        line_number=idx,
                                    ))
                    except Exception:
                        pass

        return endpoints
