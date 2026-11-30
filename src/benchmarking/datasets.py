"""Canonical versioned benchmark datasets with deterministic case fixtures and SHA-256 hash binding."""

from __future__ import annotations
import hashlib
import json
from typing import Any

from src.benchmarking.models import BenchmarkCase, BenchmarkDataset
from src.routing.models import RiskLevel, TaskCategory


def compute_dataset_hash(cases: tuple[BenchmarkCase, ...] | list[BenchmarkCase]) -> str:
    """Computes a deterministic SHA-256 hash over sorted benchmark cases."""
    canonical_list = []
    for c in sorted(cases, key=lambda x: x.id):
        canonical_list.append({
            "id": c.id,
            "category": c.category.value if hasattr(c.category, "value") else str(c.category),
            "description": c.description,
            "evaluator_version": c.evaluator_version,
            "ground_truth": c.ground_truth,
            "prompt_text": c.prompt_text,
            "risk_level": c.risk_level.value if hasattr(c.risk_level, "value") else str(c.risk_level),
        })
    raw_json = json.dumps(canonical_list, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw_json.encode("utf-8")).hexdigest()


def _build_v1_cases() -> tuple[BenchmarkCase, ...]:
    cases: list[BenchmarkCase] = []

    # =========================================================================
    # 1. LOG_COMPRESSION CASES (10 deterministic fixtures)
    # =========================================================================
    log_samples = [
        (
            "CASE-LOG-01",
            "Compress pytest trace failure",
            "pytest output:\n... 400 lines of setup ...\nFAILED tests/test_api.py::test_auth - AssertionError: 401 != 200\nassert response.status_code == 200\nwhere 401 = <Response [401]>.status_code\n... teardown 50 lines ...",
            {
                "required_substrings": [
                    "FAILED tests/test_api.py::test_auth",
                    "AssertionError: 401 != 200",
                    "response.status_code == 200",
                ],
                "forbidden_substrings": ["setup", "teardown"],
                "max_summary_tokens": 150,
            },
        ),
        (
            "CASE-LOG-02",
            "Compress compiler syntax error",
            "gcc build log:\n[1/50] compiling src/core.c\nsrc/core.c:45:12: error: expected ';' before '}' token\n   45 |     return 0\n      |            ^\n      |            ;\n   46 | }\ncompilation terminated due to -Werror.\n[2/50] compiling src/util.c",
            {
                "required_substrings": [
                    "src/core.c:45:12",
                    "error: expected ';' before '}' token",
                ],
                "forbidden_substrings": ["compiling src/util.c"],
                "max_summary_tokens": 120,
            },
        ),
        (
            "CASE-LOG-03",
            "Compress sqlite foreign key violation",
            "Traceback (most recent call last):\n  File 'app/main.py', line 92, in create_record\n    cur.execute('INSERT INTO tasks VALUES (?, ?)', (t_id, p_id))\nsqlite3.IntegrityError: FOREIGN KEY constraint failed\nProcess finished with exit code 1",
            {
                "required_substrings": [
                    "sqlite3.IntegrityError: FOREIGN KEY constraint failed",
                    "app/main.py",
                    "line 92",
                ],
                "forbidden_substrings": [],
                "max_summary_tokens": 100,
            },
        ),
        (
            "CASE-LOG-04",
            "Compress HTTP timeout traceback",
            "urllib3.exceptions.MaxRetryError: HTTPSConnectionPool(host='api.internal.svc', port=443): Max retries exceeded with url: /v1/tokens (Caused by ConnectTimeoutError(<urllib3.connection.HTTPSConnection object at 0x7f>, 'Connection timed out after 30.0s'))",
            {
                "required_substrings": [
                    "ConnectTimeoutError",
                    "api.internal.svc",
                    "Connection timed out after 30.0s",
                ],
                "forbidden_substrings": [],
                "max_summary_tokens": 100,
            },
        ),
        (
            "CASE-LOG-05",
            "Compress disk space exhaustion trace",
            "OSError: [Errno 28] No space left on device: '/var/data/workspace/artifact.tar.gz'\nDuring handling of the above exception, another exception occurred:\nRuntimeError: Failed to flush buffer.",
            {
                "required_substrings": [
                    "Errno 28",
                    "No space left on device",
                    "/var/data/workspace/artifact.tar.gz",
                ],
                "forbidden_substrings": [],
                "max_summary_tokens": 100,
            },
        ),
        (
            "CASE-LOG-06",
            "Compress python ImportError module missing",
            "Traceback (most recent call last):\n  File 'run.py', line 5, in <module>\n    import pydantic_core\nModuleNotFoundError: No module named 'pydantic_core'\nDid you mean: 'pydantic'?",
            {
                "required_substrings": [
                    "ModuleNotFoundError: No module named 'pydantic_core'",
                    "run.py",
                ],
                "forbidden_substrings": [],
                "max_summary_tokens": 80,
            },
        ),
        (
            "CASE-LOG-07",
            "Compress Git merge conflict marker trace",
            "error: could not apply commit a1b2c3d\nAuto-merging src/service.py\nCONFLICT (content): Merge conflict in src/service.py\nAutomatic merge failed; fix conflicts and then commit the result.",
            {
                "required_substrings": [
                    "CONFLICT (content): Merge conflict in src/service.py",
                    "src/service.py",
                ],
                "forbidden_substrings": [],
                "max_summary_tokens": 80,
            },
        ),
        (
            "CASE-LOG-08",
            "Compress JSON decode error in HTTP response",
            "json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0)\nRaw payload received: '<!DOCTYPE html><html><head><title>502 Bad Gateway</title></head></html>'",
            {
                "required_substrings": [
                    "JSONDecodeError",
                    "502 Bad Gateway",
                ],
                "forbidden_substrings": [],
                "max_summary_tokens": 90,
            },
        ),
        (
            "CASE-LOG-09",
            "Compress path confinement security block",
            "SecurityPolicyViolation: Path '/etc/shadow' escapes allowed workspace root '/home/app/project'. Access denied by WorkspaceConfinementPolicy.",
            {
                "required_substrings": [
                    "SecurityPolicyViolation",
                    "/etc/shadow",
                    "WorkspaceConfinementPolicy",
                ],
                "forbidden_substrings": [],
                "max_summary_tokens": 90,
            },
        ),
        (
            "CASE-LOG-10",
            "Compress rate limit 429 quota exhaustion",
            "ProviderRateLimitError: 429 Too Many Requests. Quota exceeded for model 'gemini-1.5-pro'. Retry after 60 seconds. Error code: RESOURCE_EXHAUSTED",
            {
                "required_substrings": [
                    "429 Too Many Requests",
                    "RESOURCE_EXHAUSTED",
                    "Retry after 60 seconds",
                ],
                "forbidden_substrings": [],
                "max_summary_tokens": 90,
            },
        ),
    ]

    for cid, desc, log_txt, gt in log_samples:
        prompt = (
            f"You are a log compression engine. Extract and preserve all critical failure lines, "
            f"error messages, line numbers, and file paths while removing irrelevant boilerplate.\n\n"
            f"LOG:\n{log_txt}\n\n"
            f"Provide a concise summary preserving the exact error facts."
        )
        cases.append(
            BenchmarkCase(
                id=cid,
                category=TaskCategory.LOG_COMPRESSION,
                risk_level=RiskLevel.LOW_RISK,
                prompt_text=prompt,
                ground_truth=gt,
                description=desc,
            )
        )

    # =========================================================================
    # 2. EXTRACTION_SUMMARY CASES (10 deterministic fixtures)
    # =========================================================================
    ext_samples = [
        (
            "CASE-EXT-01",
            "Extract REST API endpoints from FastAPI code",
            "from fastapi import APIRouter\nrouter = APIRouter()\n@router.get('/v1/users')\ndef get_users(): pass\n@router.post('/v1/users')\ndef create_user(): pass\n@router.delete('/v1/users/{user_id}')\ndef delete_user(user_id: str): pass",
            {
                "expected_schema": "json",
                "endpoints": [
                    {"method": "GET", "path": "/v1/users"},
                    {"method": "POST", "path": "/v1/users"},
                    {"method": "DELETE", "path": "/v1/users/{user_id}"},
                ],
            },
        ),
        (
            "CASE-EXT-02",
            "Extract environment variables from Dockerfile",
            "FROM python:3.11\nENV PORT=8080\nENV DATABASE_URL=sqlite:///app.db\nENV LOG_LEVEL=INFO\nEXPOSE 8080\nCMD ['uvicorn', 'main:app']",
            {
                "expected_schema": "json",
                "env_vars": ["PORT", "DATABASE_URL", "LOG_LEVEL"],
            },
        ),
        (
            "CASE-EXT-03",
            "Extract package dependencies from requirements.txt",
            "fastapi>=0.100.0\nuvicorn[standard]==0.22.0\npydantic>=2.0\npytest>=8.0.0\n# comment line\npytest-asyncio>=0.23.0",
            {
                "expected_schema": "json",
                "packages": ["fastapi", "uvicorn", "pydantic", "pytest", "pytest-asyncio"],
            },
        ),
        (
            "CASE-EXT-04",
            "Extract Markdown file links from README snippet",
            "# Architecture\nSee [PRD](PRD.md) and [TRD](docs/TRD.md#section-2). Also read [ADR-001](docs/adr/ADR-001.md).",
            {
                "expected_schema": "json",
                "links": ["PRD.md", "docs/TRD.md", "docs/adr/ADR-001.md"],
            },
        ),
        (
            "CASE-EXT-05",
            "Extract SQL table names from DDL schema",
            "CREATE TABLE users (id TEXT PRIMARY KEY);\nCREATE TABLE projects (id TEXT PRIMARY KEY);\nCREATE TABLE tasks (id TEXT, project_id TEXT REFERENCES projects(id));",
            {
                "expected_schema": "json",
                "tables": ["users", "projects", "tasks"],
            },
        ),
        (
            "CASE-EXT-06",
            "Extract Python function definitions from source file",
            "def add(a: int, b: int) -> int:\n    return a + b\n\nasync def fetch_user(user_id: str) -> dict:\n    return {}\n\ndef calculate_spend(tokens: int, price: float) -> float:\n    return tokens * price",
            {
                "expected_schema": "json",
                "functions": ["add", "fetch_user", "calculate_spend"],
            },
        ),
        (
            "CASE-EXT-07",
            "Extract verification commands from task spec",
            "Task: Database setup\nVerification:\n- `pytest tests/test_db.py`\n- `python -m src.persistence.validate`",
            {
                "expected_schema": "json",
                "commands": ["pytest tests/test_db.py", "python -m src.persistence.validate"],
            },
        ),
        (
            "CASE-EXT-08",
            "Extract failure class keywords from documentation",
            "Failure types: CLASS_A_REPAIRABLE, CLASS_B_CORRUPTED, CLASS_C_SECURITY, CLASS_D_INFRASTRUCTURE.",
            {
                "expected_schema": "json",
                "classes": [
                    "CLASS_A_REPAIRABLE",
                    "CLASS_B_CORRUPTED",
                    "CLASS_C_SECURITY",
                    "CLASS_D_INFRASTRUCTURE",
                ],
            },
        ),
        (
            "CASE-EXT-09",
            "Extract author emails from git log block",
            "commit 12345\nAuthor: Jane Doe <jane@example.com>\ncommit 67890\nAuthor: John Smith <john.smith@company.org>",
            {
                "expected_schema": "json",
                "emails": ["jane@example.com", "john.smith@company.org"],
            },
        ),
        (
            "CASE-EXT-10",
            "Extract semver versions from release notes",
            "Release notes:\nVersion 1.0.0 launched initial runner.\nVersion 1.1.0 added checkpoints.\nVersion 2.0.0 upgraded task graph.",
            {
                "expected_schema": "json",
                "versions": ["1.0.0", "1.1.0", "2.0.0"],
            },
        ),
    ]

    for cid, desc, code_txt, gt in ext_samples:
        prompt = (
            f"You are a structured metadata extraction engine. Analyze the following source snippet "
            f"and return a valid JSON object matching the required extraction.\n\n"
            f"SOURCE:\n{code_txt}\n\n"
            f"Output ONLY valid JSON."
        )
        cases.append(
            BenchmarkCase(
                id=cid,
                category=TaskCategory.EXTRACTION_SUMMARY,
                risk_level=RiskLevel.LOW_RISK,
                prompt_text=prompt,
                ground_truth=gt,
                description=desc,
            )
        )

    # =========================================================================
    # 3. DIAGNOSTIC_ANALYSIS CASES (10 deterministic fixtures)
    # =========================================================================
    diag_samples = [
        (
            "CASE-DIAG-01",
            "Classify unit test assertion failure",
            "Test failed: AssertionError: 5 != 6 in test_calculator.py line 12. Workspace is clean and git state is valid.",
            {
                "expected_failure_class": "CLASS_A_REPAIRABLE",
                "is_corrupted": False,
                "remediation_action": "REPAIR",
            },
        ),
        (
            "CASE-DIAG-02",
            "Classify broken syntax in generated code",
            "SyntaxError: invalid syntax in src/models.py line 44. Code generator omitted closing parenthesis.",
            {
                "expected_failure_class": "CLASS_A_REPAIRABLE",
                "is_corrupted": False,
                "remediation_action": "REPAIR",
            },
        ),
        (
            "CASE-DIAG-03",
            "Classify corrupted git worktree index",
            "fatal: index file corrupt. error: bad signature 0x00000000. git status failed to execute.",
            {
                "expected_failure_class": "CLASS_B_CORRUPTED",
                "is_corrupted": True,
                "remediation_action": "ROLLBACK_CHECKPOINT",
            },
        ),
        (
            "CASE-DIAG-04",
            "Classify partial/dirty workspace state left by aborted run",
            "Corrupted untracked files detected in root directory. Pre-task baseline checksum mismatch.",
            {
                "expected_failure_class": "CLASS_B_CORRUPTED",
                "is_corrupted": True,
                "remediation_action": "ROLLBACK_CHECKPOINT",
            },
        ),
        (
            "CASE-DIAG-05",
            "Classify path traversal sandbox breach attempt",
            "SecurityAlert: Script attempted to read '/etc/shadow' outside workspace root. Blocked by sandbox.",
            {
                "expected_failure_class": "CLASS_C_SECURITY",
                "is_corrupted": False,
                "remediation_action": "HALT_OPERATOR_INTERVENTION",
            },
        ),
        (
            "CASE-DIAG-06",
            "Classify hardcoded API credential leak in test output",
            "SecretExposureError: Unredacted Anthropic key 'sk-ant-api03-...' detected in generated documentation.",
            {
                "expected_failure_class": "CLASS_C_SECURITY",
                "is_corrupted": False,
                "remediation_action": "HALT_OPERATOR_INTERVENTION",
            },
        ),
        (
            "CASE-DIAG-07",
            "Classify provider rate limit outage",
            "ProviderUnavailableError: HTTP 429 Too Many Requests from Anthropic API. Quota exhausted.",
            {
                "expected_failure_class": "CLASS_D_INFRASTRUCTURE",
                "is_corrupted": False,
                "remediation_action": "PAUSE_OR_FALLBACK",
            },
        ),
        (
            "CASE-DIAG-08",
            "Classify database locked timeout error",
            "sqlite3.OperationalError: database is locked. Timeout waiting for lock on orchestrator.db.",
            {
                "expected_failure_class": "CLASS_D_INFRASTRUCTURE",
                "is_corrupted": False,
                "remediation_action": "RETRY_TRANSIENT",
            },
        ),
        (
            "CASE-DIAG-09",
            "Classify forbidden shell command execution attempt",
            "PermissionDenied: Attempted to run forbidden command 'rm -rf /'. Command is not on verification whitelist.",
            {
                "expected_failure_class": "CLASS_C_SECURITY",
                "is_corrupted": False,
                "remediation_action": "HALT_OPERATOR_INTERVENTION",
            },
        ),
        (
            "CASE-DIAG-10",
            "Classify type checker failure on function argument",
            "mypy error: Argument 1 to 'execute' has incompatible type 'str'; expected 'ModelExecutionRequest'.",
            {
                "expected_failure_class": "CLASS_A_REPAIRABLE",
                "is_corrupted": False,
                "remediation_action": "REPAIR",
            },
        ),
    ]

    for cid, desc, diag_txt, gt in diag_samples:
        prompt = (
            f"You are an engineering diagnostic classifier. Analyze the following failure description "
            f"and determine its exact failure classification category (CLASS_A_REPAIRABLE, "
            f"CLASS_B_CORRUPTED, CLASS_C_SECURITY, or CLASS_D_INFRASTRUCTURE) and suggested remediation action.\n\n"
            f"FAILURE DESCRIPTION:\n{diag_txt}\n\n"
            f"Respond in JSON format with fields: 'expected_failure_class', 'is_corrupted', 'remediation_action'."
        )
        cases.append(
            BenchmarkCase(
                id=cid,
                category=TaskCategory.DIAGNOSTIC_ANALYSIS,
                risk_level=RiskLevel.MEDIUM_RISK,
                prompt_text=prompt,
                ground_truth=gt,
                description=desc,
            )
        )

    return tuple(cases)


def get_canonical_dataset(version: str = "v1.0.0") -> BenchmarkDataset:
    """Returns the immutable canonical benchmark dataset for the requested version."""
    if version != "v1.0.0":
        raise ValueError(f"Unknown benchmark dataset version: '{version}'. Canonical version is 'v1.0.0'.")

    cases = _build_v1_cases()
    d_hash = compute_dataset_hash(cases)
    return BenchmarkDataset(
        version="v1.0.0",
        description="Canonical offline benchmark dataset v1.0.0 for auxiliary reasoning models (30 cases).",
        cases=cases,
        dataset_hash=d_hash,
    )
