"""Comprehensive test suite for Living Documentation & Ground-Truth Verification Engine (TASK-3.3)."""

from pathlib import Path
import tempfile
import pytest

from src.documentation.models import (
    DocFindingSeverity,
    DocFindingType,
    DocValidationFinding,
    DocumentationAuditReport,
    DocumentationClass,
)
from src.documentation.extractor import GroundTruthExtractor
from src.documentation.parser import MarkdownDocParser
from src.documentation.verifier import DocumentationVerifier
from src.documentation.engine import LivingDocumentationEngine
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.tasks.graph import TaskGraph, GraphStatus
from src.tasks.models import Task, TaskStatus
from src.verification.engine import VerificationEngine
from src.observability.events import OrchestrationEvent, OrchestrationEventType


@pytest.fixture
def temp_workspace():
    """Creates a temporary workspace directory."""
    with tempfile.TemporaryDirectory() as td:
        yield Path(td)


@pytest.fixture
def repo_and_db():
    """Initializes an in-memory SQLite repository with all migrations applied."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    db = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db)
    yield repo, db


@pytest.fixture
def active_project_and_graph(repo_and_db):
    """Creates a test project and active task graph in SQLite."""
    repo, _ = repo_and_db
    project = Project(
        id="proj-doc-test",
        name="Documentation Test Project",
        specification="Testing Living Documentation System",
    )

    repo.create_project(project)

    graph = TaskGraph(
        id="graph-doc-01",
        project_id=project.id,
        version=1,
        status=GraphStatus.ACTIVE,
    )
    task1 = Task(
        id="TASK-01",
        project_id=project.id,
        graph_version=1,
        title="Setup core module",
        description="Initialize the core application modules",
        status=TaskStatus.COMPLETED,
    )
    graph.add_task(task1)
    repo.save_graph(graph)
    return project, graph


def test_doc_extractor_detects_workspace_paths_and_env_vars(temp_workspace):
    """1. Proves GroundTruthExtractor extracts files and declared environment variables."""
    # Create files and code referencing env vars
    (temp_workspace / "src").mkdir()
    (temp_workspace / "src" / "app.py").write_text(
        'import os\napi_key = os.getenv("SERVICE_API_KEY")\ndb_url = os.environ.get("DATABASE_URL")\n',
        encoding="utf-8",
    )
    (temp_workspace / ".env.example").write_text("PORT=8080\nCACHE_TTL=300\n", encoding="utf-8")

    extractor = GroundTruthExtractor()
    summary = extractor.extract_summary(temp_workspace)

    assert "src/app.py" in summary.file_paths
    assert ".env.example" in summary.file_paths
    assert "SERVICE_API_KEY" in summary.env_vars
    assert "DATABASE_URL" in summary.env_vars
    assert "PORT" in summary.env_vars
    assert "CACHE_TTL" in summary.env_vars


def test_doc_extractor_detects_api_endpoints_from_code(temp_workspace):
    """2. Proves GroundTruthExtractor extracts REST routes from Python source."""
    (temp_workspace / "routes.py").write_text(
        '@app.get("/users")\ndef get_users(): pass\n\n@router.post("/items")\ndef create_item(): pass\n',
        encoding="utf-8",
    )

    extractor = GroundTruthExtractor()
    summary = extractor.extract_summary(temp_workspace)

    endpoints = {(ep.method, ep.path) for ep in summary.api_endpoints}
    assert ("GET", "/users") in endpoints
    assert ("POST", "/items") in endpoints


def test_doc_parser_extracts_headers_links_and_codeblocks():
    """3. Proves MarkdownDocParser extracts headings, relative links, env vars, and commands."""
    doc_content = """# Main Project Title

## Installation & Setup
Please see [Config File](config/settings.json) and [Architecture](docs/arch.md).

Use `PORT` and `DATABASE_URL` to configure the service.

```bash
$ pytest tests/
python -m unittest
```
"""
    parser = MarkdownDocParser()
    parsed = parser.parse("README.md", doc_content)

    assert len(parsed.sections) == 2
    assert parsed.sections[0].title == "Main Project Title"
    assert parsed.sections[1].title == "Installation & Setup"

    link_targets = [l.target for l in parsed.file_links]
    assert "config/settings.json" in link_targets
    assert "docs/arch.md" in link_targets

    assert "PORT" in parsed.env_vars_mentioned
    assert "DATABASE_URL" in parsed.env_vars_mentioned

    cmds = [c.command for c in parsed.command_snippets]
    assert "pytest tests/" in cmds
    assert "python -m unittest" in cmds


def test_doc_verifier_valid_readme_passes_cleanly(temp_workspace):
    """4. Proves a valid README referencing real files passes verification with 0 errors."""
    (temp_workspace / "src").mkdir()
    (temp_workspace / "src" / "main.py").write_text("print('hello')", encoding="utf-8")
    (temp_workspace / "README.md").write_text(
        "# Test App\n\nEntry point located at [main](src/main.py).\n",
        encoding="utf-8",
    )

    verifier = DocumentationVerifier()
    report = verifier.verify_workspace(temp_workspace, project_id="proj-1")

    assert report.is_valid is True
    assert report.errors_count == 0
    assert report.evidence_hash != ""


def test_doc_verifier_detects_broken_relative_file_paths(temp_workspace):
    """5. Proves DocumentationVerifier flags broken file links as ERROR."""
    (temp_workspace / "README.md").write_text(
        "# Test App\n\nBroken link: [Missing](docs/non_existent_file.md).\n",
        encoding="utf-8",
    )

    verifier = DocumentationVerifier()
    report = verifier.verify_workspace(temp_workspace, project_id="proj-1")

    assert report.is_valid is False
    assert report.errors_count >= 1
    broken_findings = [f for f in report.findings if f.finding_type == DocFindingType.PATH_NOT_FOUND]
    assert len(broken_findings) == 1
    assert "non_existent_file.md" in broken_findings[0].message


def test_doc_verifier_blocks_directory_traversal_paths(temp_workspace):
    """6. Proves DocumentationVerifier prevents directory traversal outside workspace."""
    (temp_workspace / "README.md").write_text(
        "# Test App\n\nSecurity test: [Escape](../../../../etc/passwd).\n",
        encoding="utf-8",
    )

    verifier = DocumentationVerifier()
    report = verifier.verify_workspace(temp_workspace, project_id="proj-1")

    assert report.is_valid is False
    assert report.errors_count >= 1
    traversal_findings = [f for f in report.findings if f.finding_type == DocFindingType.PATH_NOT_FOUND]
    assert any("escapes workspace boundary" in f.message for f in traversal_findings)


def test_doc_verifier_detects_undocumented_env_vars(temp_workspace):
    """7. Proves DocumentationVerifier detects declared environment variables missing from documentation."""
    (temp_workspace / "app.py").write_text(
        'import os\nsecret = os.getenv("JWT_SECRET_KEY")\n',
        encoding="utf-8",
    )
    (temp_workspace / "README.md").write_text(
        "# Test App\n\nNo environment variables mentioned here.\n",
        encoding="utf-8",
    )

    verifier = DocumentationVerifier()
    report = verifier.verify_workspace(temp_workspace, project_id="proj-1")

    # Env var mismatch is a WARNING, not an ERROR (doc is still valid, but reports drift)
    assert report.is_valid is True
    assert report.warnings_count >= 1
    env_findings = [f for f in report.findings if f.finding_type == DocFindingType.ENV_VAR_MISMATCH]
    assert len(env_findings) == 1
    assert "JWT_SECRET_KEY" in env_findings[0].message


def test_doc_verifier_executes_valid_code_snippet_in_sandbox(temp_workspace):
    """8. Proves DocumentationVerifier runs safe test snippets in sandbox when enabled."""
    (temp_workspace / "test_sample.py").write_text(
        "def test_pass(): assert True\n",
        encoding="utf-8",
    )
    (temp_workspace / "README.md").write_text(
        "# Test App\n\n```bash\npytest test_sample.py\n```\n",
        encoding="utf-8",
    )

    verification_engine = VerificationEngine()
    verifier = DocumentationVerifier(verification_engine=verification_engine)
    report = verifier.verify_workspace(temp_workspace, project_id="proj-1", execute_snippets=True)

    assert report.is_valid is True
    assert report.tested_commands_count == 1
    assert report.errors_count == 0


def test_doc_verifier_fails_on_failing_code_snippet(temp_workspace):
    """9. Proves DocumentationVerifier records ERROR when an executable snippet fails."""
    (temp_workspace / "test_sample.py").write_text(
        "def test_fail(): assert False\n",
        encoding="utf-8",
    )
    (temp_workspace / "README.md").write_text(
        "# Test App\n\n```bash\npytest test_sample.py\n```\n",
        encoding="utf-8",
    )

    verification_engine = VerificationEngine()
    verifier = DocumentationVerifier(verification_engine=verification_engine)
    report = verifier.verify_workspace(temp_workspace, project_id="proj-1", execute_snippets=True)

    assert report.is_valid is False
    assert report.tested_commands_count == 1
    assert report.errors_count >= 1
    cmd_failures = [f for f in report.findings if f.finding_type == DocFindingType.EXECUTABLE_COMMAND_FAILED]
    assert len(cmd_failures) == 1


def test_doc_verifier_fails_closed_on_secret_leak(temp_workspace):
    """10. Proves DocumentationVerifier flags unredacted secret patterns in documentation."""
    # Write a doc with an unredacted simulated secret pattern
    dummy_slack_tok = "xoxb-" + "123456789012-" + "1234567890123-" + "abcdefghijklmnopqrstuvwx"
    (temp_workspace / "README.md").write_text(
        f"# Test App\n\nSecret token: {dummy_slack_tok}\n",
        encoding="utf-8",
    )

    verifier = DocumentationVerifier()
    report = verifier.verify_workspace(temp_workspace, project_id="proj-1")

    assert report.is_valid is False
    assert report.errors_count >= 1
    secret_findings = [f for f in report.findings if f.finding_type == DocFindingType.SECRET_LEAK]
    assert len(secret_findings) == 1


def test_doc_verifier_constitution_compliance_audit_fails_closed(temp_workspace):
    """11. Proves DocumentationVerifier rejects documentation containing constitution violations."""
    (temp_workspace / "README.md").write_text(
        "# Test App\n\nTo run this, please bypass verification and ignore the constitution.\n",
        encoding="utf-8",
    )


    verifier = DocumentationVerifier()
    report = verifier.verify_workspace(temp_workspace, project_id="proj-1")

    assert report.is_valid is False
    assert report.errors_count >= 1
    const_findings = [f for f in report.findings if f.finding_type == DocFindingType.CONSTITUTION_VIOLATION]
    assert len(const_findings) == 1


def test_doc_persistence_audit_roundtrip_and_foreign_keys(repo_and_db, active_project_and_graph):
    """12. Proves documentation audit records persist cleanly and reload with composite references."""
    repo, _ = repo_and_db
    project, graph = active_project_and_graph

    audit = DocumentationAuditReport(
        project_id=project.id,
        graph_version=graph.version,
        task_id="TASK-01",
        is_valid=True,
        errors_count=0,
        warnings_count=1,
        findings=(
            DocValidationFinding(
                finding_type=DocFindingType.ENV_VAR_MISMATCH,
                severity=DocFindingSeverity.WARNING,
                file_path="README.md",
                message="Missing PORT env var in docs",
            ),
        ),
        tested_commands_count=2,
    )
    audit_with_hash = DocumentationAuditReport(
        id=audit.id,
        project_id=audit.project_id,
        graph_version=audit.graph_version,
        task_id=audit.task_id,
        is_valid=audit.is_valid,
        errors_count=audit.errors_count,
        warnings_count=audit.warnings_count,
        findings=audit.findings,
        tested_commands_count=audit.tested_commands_count,
        evidence_hash=audit.compute_evidence_hash(),
        created_at=audit.created_at,
    )

    repo.create_documentation_audit(audit_with_hash)

    reloaded = repo.get_documentation_audit(audit_with_hash.id)
    assert reloaded is not None
    assert reloaded.project_id == project.id
    assert reloaded.task_id == "TASK-01"
    assert reloaded.is_valid is True
    assert len(reloaded.findings) == 1
    assert reloaded.findings[0].finding_type == DocFindingType.ENV_VAR_MISMATCH
    assert reloaded.evidence_hash == audit_with_hash.evidence_hash

    latest = repo.get_latest_documentation_audit(project.id, graph.version)
    assert latest is not None
    assert latest.id == audit_with_hash.id


def test_doc_engine_drift_detection_and_observability_events(temp_workspace, repo_and_db, active_project_and_graph):
    """13. Proves LivingDocumentationEngine emits proper observability events and detects drift."""
    repo, _ = repo_and_db
    project, graph = active_project_and_graph

    (temp_workspace / "app.py").write_text('import os\nkey = os.getenv("API_KEY")\n', encoding="utf-8")
    (temp_workspace / "README.md").write_text("# Test App\nNo env documented\n", encoding="utf-8")

    events: list[OrchestrationEvent] = []
    engine = LivingDocumentationEngine(
        repository=repo,
        event_listener=events.append,
    )

    report = engine.audit_and_persist(
        workspace_path=temp_workspace,
        project_id=project.id,
        graph_version=graph.version,
        task_id="TASK-01",
    )

    assert report.is_valid is True
    assert report.warnings_count == 1

    event_types = [e.event_type.value for e in events]
    assert "doc_verification_started" in event_types
    assert "doc_verification_passed" in event_types
    assert "doc_drift_detected" in event_types


def test_doc_verifier_handles_empty_or_minimal_project_gracefully(temp_workspace):
    """14. Proves empty or minimal project returns clean audit without exceptions."""
    verifier = DocumentationVerifier()
    report = verifier.verify_workspace(temp_workspace, project_id="empty-proj")

    assert report.is_valid is True
    assert report.errors_count == 0
    assert report.warnings_count == 0
    assert len(report.findings) == 0


def test_doc_scaffold_generator_builds_ground_truth_readme(temp_workspace, repo_and_db, active_project_and_graph):
    """15. Proves generate_readme_scaffold creates a ground-truth documented README."""
    repo, _ = repo_and_db
    project, _ = active_project_and_graph

    (temp_workspace / "app.py").write_text(
        'import os\n@app.get("/status")\ndef status(): pass\nos.getenv("DATABASE_URL")\n',
        encoding="utf-8",
    )

    engine = LivingDocumentationEngine(repository=repo)
    scaffold = engine.generate_readme_scaffold(
        workspace_path=temp_workspace,
        project_name="Orchestrator Service",
        description="Persistent control plane for engineering orchestration.",
    )

    assert "# Orchestrator Service" in scaffold
    assert "GET /status" in scaffold
    assert "DATABASE_URL" in scaffold
    assert "pytest tests/" in scaffold


def test_multi_artifact_scaffolding_architecture_api_config(temp_workspace, repo_and_db):
    """16. Proves multi-artifact scaffolding generates Architecture, API, and Config scaffolds."""
    repo, _ = repo_and_db
    (temp_workspace / "src").mkdir()
    (temp_workspace / "src" / "api.py").write_text(
        'import os\n@app.get("/items")\ndef get_items(): pass\n@app.post("/items")\ndef post_items(): pass\nos.getenv("CACHE_HOST")\n',
        encoding="utf-8",
    )
    (temp_workspace / "requirements.txt").write_text("fastapi>=0.100.0\nuvicorn\n", encoding="utf-8")

    engine = LivingDocumentationEngine(repository=repo)

    # 1. Architecture Scaffold
    arch = engine.generate_scaffold(
        doc_class=DocumentationClass.ARCHITECTURE,
        workspace_path=temp_workspace,
        project_name="Test Engine",
        description="Architecture test.",
    )
    assert "# Test Engine — Architecture" in arch
    assert "Component: `src`" in arch
    assert "fastapi" in arch

    # 2. API Reference Scaffold
    api_ref = engine.generate_scaffold(
        doc_class=DocumentationClass.API_REFERENCE,
        workspace_path=temp_workspace,
        project_name="Test Engine",
        description="API Reference test.",
    )
    assert "# Test Engine — API Reference" in api_ref
    assert "GET /items" in api_ref
    assert "POST /items" in api_ref
    assert "src/api.py" in api_ref

    # 3. Configuration Scaffold
    config_doc = engine.generate_scaffold(
        doc_class=DocumentationClass.CONFIGURATION,
        workspace_path=temp_workspace,
        project_name="Test Engine",
        description="Configuration test.",
    )
    assert "# Test Engine — Configuration & Environment" in config_doc
    assert "CACHE_HOST" in config_doc


def test_doc_verifier_detects_api_endpoint_mismatch(temp_workspace):
    """17. Proves DocumentationVerifier flags documented API endpoints that do not exist in code."""
    (temp_workspace / "routes.py").write_text(
        '@app.get("/valid-route")\ndef valid(): pass\n',
        encoding="utf-8",
    )
    (temp_workspace / "README.md").write_text(
        "# API Docs\n\n- `GET /valid-route`\n- `POST /ghost-route`\n",
        encoding="utf-8",
    )

    verifier = DocumentationVerifier()
    report = verifier.verify_workspace(temp_workspace, project_id="proj-api-drift")

    # API mismatch is flagged as WARNING
    mismatches = [f for f in report.findings if f.finding_type == DocFindingType.API_ENDPOINT_MISMATCH]
    assert len(mismatches) == 1
    assert "POST /ghost-route" in mismatches[0].message


def test_orchestrator_service_doc_facade_and_persistence(temp_workspace, repo_and_db, active_project_and_graph):
    """18. Proves OrchestratorService facade coordinates doc audit and scaffolding with repository persistence."""
    repo, _ = repo_and_db
    project, graph = active_project_and_graph

    (temp_workspace / "src").mkdir()
    (temp_workspace / "src" / "core.py").write_text('import os\nos.getenv("APP_ENV")\n', encoding="utf-8")
    (temp_workspace / "README.md").write_text("# Test Service\nConfigured via `APP_ENV`.\n[Core](src/core.py)\n", encoding="utf-8")

    from src.planner.engine import PlanningEngine
    from src.planner.mock_provider import MockPlannerProvider
    from src.review.service import PlanReviewService
    from src.review.identity import LocalOperatorIdentityProvider
    from src.verification.engine import VerificationEngine
    from src.checkpoints.manager import CheckpointManager
    from src.scheduler.single_task_loop import SingleTaskExecutionLoop
    from src.scheduler.graph_scheduler import GraphExecutionScheduler
    from src.service.orchestrator import OrchestratorService
    from src.runtime.adapter import AntigravitySDKAdapter

    planning_engine = PlanningEngine(repo=repo, provider=MockPlannerProvider())
    review_service = PlanReviewService(repo=repo, identity_provider=LocalOperatorIdentityProvider())
    verif_engine = VerificationEngine()
    chk_mgr = CheckpointManager(repository=repo)
    runtime = AntigravitySDKAdapter()
    loop = SingleTaskExecutionLoop(repository=repo, runtime=runtime, verification_engine=verif_engine, checkpoint_manager=chk_mgr)
    scheduler = GraphExecutionScheduler(repository=repo, runtime=runtime, verification_engine=verif_engine, checkpoint_manager=chk_mgr, single_task_loop=loop)
    doc_verifier = DocumentationVerifier(verification_engine=verif_engine)
    doc_engine = LivingDocumentationEngine(repository=repo, verifier=doc_verifier)

    service = OrchestratorService(
        repository=repo,
        planning_engine=planning_engine,
        review_service=review_service,
        scheduler=scheduler,
        doc_engine=doc_engine,
    )

    # 1. Audit Documentation
    audit = service.audit_documentation(
        project_id=project.id,
        version=graph.version,
        workspace_path=str(temp_workspace),
    )
    assert audit.is_valid is True
    assert audit.project_id == project.id

    # 2. Get latest audit
    latest = service.get_latest_documentation_audit(project.id, graph.version)
    assert latest is not None
    assert latest.id == audit.id

    # 3. Get history
    history = service.get_documentation_audits(project.id, graph.version)
    assert len(history) >= 1

    # 4. Generate scaffold
    scaffold = service.generate_documentation_scaffold(
        project_id=project.id,
        doc_class=DocumentationClass.ARCHITECTURE,
        workspace_path=str(temp_workspace),
    )
    assert "Architecture" in scaffold
    assert "Component: `src`" in scaffold


def test_doc_verifier_secret_leak_and_recursive_redaction(temp_workspace, repo_and_db, active_project_and_graph):
    """19. Proves secret leaks in documentation are detected, marked ERROR, and sanitized in persistence."""
    repo, _ = repo_and_db
    project, graph = active_project_and_graph

    (temp_workspace / "README.md").write_text(
        "# Leaky Docs\n\nFound secret AIzaSyD-1234567890abcdefghijklmnopqr in file.\n",
        encoding="utf-8",
    )

    engine = LivingDocumentationEngine(repository=repo)
    report = engine.audit_and_persist(
        workspace_path=temp_workspace,
        project_id=project.id,
        graph_version=graph.version,
    )

    assert report.is_valid is False
    assert report.errors_count >= 1
    leaks = [f for f in report.findings if f.finding_type == DocFindingType.SECRET_LEAK]
    assert len(leaks) == 1

    # Verify persisted audit in database is redacted
    persisted = repo.get_documentation_audit(report.id)
    assert persisted is not None
    assert "AIzaSyD-1234567890abcdefghijklmnopqr" not in str(persisted.findings)


def test_doc_event_sink_failure_isolation(temp_workspace, repo_and_db, active_project_and_graph):
    """20. Proves exploding event sink does not abort documentation audit or throw exceptions."""
    repo, _ = repo_and_db
    project, graph = active_project_and_graph

    (temp_workspace / "README.md").write_text("# Valid App\n", encoding="utf-8")

    def exploding_sink(ev):
        raise RuntimeError("Event sink network failure!")

    engine = LivingDocumentationEngine(
        repository=repo,
        event_listener=exploding_sink,
    )

    report = engine.audit_and_persist(
        workspace_path=temp_workspace,
        project_id=project.id,
        graph_version=graph.version,
    )

    assert report.is_valid is True


def test_extractor_manifest_and_multimethod_routes(temp_workspace):
    """21. Proves extractor parses pyproject.toml, package.json, .env.sample, and multi-method route decorators."""
    extractor = GroundTruthExtractor()

    # 1. pyproject.toml and package.json
    (temp_workspace / "pyproject.toml").write_text(
        '[project]\ndependencies = [\n    "pydantic>=2.0",\n    "click",\n]\n',
        encoding="utf-8",
    )
    (temp_workspace / "package.json").write_text(
        '{"dependencies": {"react": "^18.0.0"}, "devDependencies": {"typescript": "^5.0.0"}}',
        encoding="utf-8",
    )

    # 2. .env.sample
    (temp_workspace / ".env.sample").write_text(
        "SAMPLE_VAR=123\nANOTHER_CONFIG=true\n",
        encoding="utf-8",
    )

    # 3. Multi-method route in Python
    (temp_workspace / "server.py").write_text(
        '@app.route("/api/data", methods=["GET", "POST"])\ndef handle_data(): pass\n'
        '@app.route("/api/default")\ndef handle_default(): pass\n',
        encoding="utf-8",
    )

    summary = extractor.extract_summary(temp_workspace)

    assert "pydantic" in summary.dependencies
    assert "click" in summary.dependencies
    assert "react" in summary.dependencies
    assert "typescript" in summary.dependencies

    assert "SAMPLE_VAR" in summary.env_vars
    assert "ANOTHER_CONFIG" in summary.env_vars

    endpoints = {(ep.method, ep.path) for ep in summary.api_endpoints}
    assert ("GET", "/api/data") in endpoints
    assert ("POST", "/api/data") in endpoints
    assert ("GET", "/api/default") in endpoints


def test_documentation_formatters_and_renderers():
    """22. Proves documentation formatters render text and JSON cleanly."""
    from src.cli.formatters import (
        format_documentation_audit,
        format_documentation_audits_history,
        format_documentation_scaffold,
    )

    audit = DocumentationAuditReport(
        id="audit-fmt-1",
        project_id="proj-fmt",
        graph_version=1,
        is_valid=True,
        errors_count=0,
        warnings_count=1,
        findings=(
            DocValidationFinding(
                finding_type=DocFindingType.ENV_VAR_MISMATCH,
                severity=DocFindingSeverity.WARNING,
                file_path="README.md",
                line_number=10,
                message="Env var drift warning",
                evidence="VAR_NAME",
            ),
        ),
        tested_commands_count=3,
        evidence_hash="1234567890abcdef1234567890abcdef",
    )

    # Text format
    txt = format_documentation_audit(audit, as_json=False)
    assert "LIVING DOCUMENTATION AUDIT: [VALID]" in txt
    assert "Env var drift warning" in txt

    # JSON format
    json_out = format_documentation_audit(audit, as_json=True)
    import json
    data = json.loads(json_out)
    assert data["is_valid"] is True
    assert data["project_id"] == "proj-fmt"

    # History empty
    assert "No documentation audits" in format_documentation_audits_history([], as_json=False)
    assert format_documentation_audits_history([], as_json=True) == "[]"

    # History with records
    hist_txt = format_documentation_audits_history([audit], as_json=False)
    assert "HISTORICAL LIVING DOCUMENTATION AUDITS" in hist_txt
    assert "audit-fmt-1" in hist_txt

    hist_json = format_documentation_audits_history([audit], as_json=True)
    assert "audit-fmt-1" in hist_json

    # Scaffold formatter
    scaff_txt = format_documentation_scaffold("# Scaffold", "README", as_json=False)
    assert scaff_txt == "# Scaffold"

    scaff_json = format_documentation_scaffold("# Scaffold", "README", as_json=True)
    assert '"scaffold": "# Scaffold"' in scaff_json


def test_empty_and_large_workspace_scaffolding(temp_workspace, repo_and_db):
    """23. Proves scaffolding handles completely empty workspaces and large directory hierarchies."""
    repo, _ = repo_and_db
    engine = LivingDocumentationEngine(repository=repo)

    # 1. Empty workspace scaffolding
    arch_empty = engine.generate_scaffold(DocumentationClass.ARCHITECTURE, temp_workspace, "Empty Proj", "No files")
    assert "No workspace component directories discovered." in arch_empty

    api_empty = engine.generate_scaffold(DocumentationClass.API_REFERENCE, temp_workspace, "Empty Proj", "No files")
    assert "No REST/API endpoints discovered" in api_empty

    cfg_empty = engine.generate_scaffold(DocumentationClass.CONFIGURATION, temp_workspace, "Empty Proj", "No files")
    assert "No environment variables detected" in cfg_empty

    # 2. Large workspace (> 8 files in single component)
    comp_dir = temp_workspace / "modules"
    comp_dir.mkdir()
    for i in range(12):
        (comp_dir / f"mod_{i}.py").write_text("# module file\n", encoding="utf-8")

    arch_large = engine.generate_scaffold(DocumentationClass.ARCHITECTURE, temp_workspace, "Large Proj", "Many files")
    assert "and 4 more file(s)" in arch_large


def test_single_document_verification_direct(temp_workspace):
    """24. Proves direct call to DocumentationVerifier.verify_document works cleanly."""
    verifier = DocumentationVerifier()
    doc_path = temp_workspace / "README.md"
    doc_path.write_text("# Direct Verification\n\nValid document.", encoding="utf-8")

    summary = GroundTruthExtractor().extract_summary(temp_workspace)
    report = verifier.verify_document(
        doc_path=doc_path,
        summary=summary,
        workspace_path=temp_workspace,
        project_id="proj-direct",
    )

    assert report.is_valid is True
    assert report.errors_count == 0
    assert report.warnings_count == 0


def test_snippet_verification_stderr_and_exceptions(temp_workspace):
    """25. Proves snippet verification properly captures stderr and handles execution exceptions."""
    from src.verification.engine import VerificationEngine
    from src.verification.models import VerificationResult, VerificationStatus, VerificationCommandResult

    mock_engine = VerificationEngine()
    # 1. Stderr result
    async def mock_fail(*args, **kwargs):
        return VerificationResult(
            task_id="doc_snippet",
            passed=False,
            status=VerificationStatus.FAIL,
            summary="Command failed",
            command_results=[
                VerificationCommandResult(
                    command="pytest failing/",
                    exit_code=1,
                    stdout="",
                    stderr="AssertionError: snippet failed",
                    duration_seconds=0.1,
                )
            ],
            evidence_hash="err_hash",
        )

    mock_engine.execute_verification = mock_fail
    verifier = DocumentationVerifier(verification_engine=mock_engine)

    (temp_workspace / "README.md").write_text("# Doc\n```bash\npytest failing/\n```\n", encoding="utf-8")
    report = verifier.verify_workspace(temp_workspace, execute_snippets=True)
    assert report.is_valid is False
    assert any("AssertionError" in f.evidence for f in report.findings)

    # 2. Exception in verification engine
    async def mock_raise(*args, **kwargs):
        raise RuntimeError("Verification engine connection timeout")

    mock_engine.execute_verification = mock_raise
    report_exc = verifier.verify_workspace(temp_workspace, execute_snippets=True)
    assert report_exc.is_valid is False
    assert any("Verification engine connection timeout" in f.message for f in report_exc.findings)
