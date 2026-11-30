"""Unit and integration tests for DecompositionQualityValidator and quality-aware planning."""

import pytest
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project
from src.planner import (
    PlannerRequest,
    PlannerResponse,
    PlanningEngine,
    MockPlannerProvider,
    SchemaValidator,
    DecompositionQualityValidator,
    PlanningErrorCode,
    PlanningFailedException,
)
from src.tasks.graph import PlanningBudget, GraphStatus


@pytest.fixture
def test_env(tmp_path):
    """Sets up an isolated database and repository for quality tests."""
    db_path = str(tmp_path / "test_quality.db")
    db = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db)
    proj = Project(
        id="proj-qual-1",
        name="Quality Test Project",
        root_path=str(tmp_path / "workspace"),
        specification="Build a production logging and telemetry service.",
    )
    repo.create_project(proj)

    yield {
        "db": db,
        "repo": repo,
        "project": proj,
    }
    db.close()


# =============================================================================
# 1. Hard Quality Violation Tests
# =============================================================================

def test_reject_placeholder_titles():
    """Verifies that placeholder titles like 'Task 1', 'TODO', 'TBD', 'Untitled' trigger hard violations."""
    validator = DecompositionQualityValidator()
    plan_json = """{
        "summary": "Plan with placeholder titles",
        "tasks": [
            {
                "id": "TASK-001",
                "title": "Task 1",
                "description": "Scaffold the project directory and files",
                "objective": "Initialize the logging repository layout",
                "priority": "HIGH",
                "acceptance_criteria": ["Project structure initialized"],
                "verification_commands": ["pytest tests/"]
            },
            {
                "id": "TASK-002",
                "title": "TODO",
                "description": "Implement core logger sink",
                "objective": "Support file and stdout log streaming",
                "priority": "MEDIUM",
                "acceptance_criteria": ["Logs stream to file"],
                "verification_commands": ["pytest tests/"]
            }
        ],
        "dependencies": []
    }"""
    plan = SchemaValidator.validate(plan_json)
    hard_violations, _ = validator.validate_quality(plan)

    assert len(hard_violations) == 2
    assert all(v.rule_id == "QR01_PLACEHOLDER_TITLE" for v in hard_violations)
    assert set(v.task_ids[0] for v in hard_violations) == {"TASK-001", "TASK-002"}


def test_reject_empty_or_placeholder_objectives():
    """Verifies that vague or placeholder objectives trigger hard violations."""
    validator = DecompositionQualityValidator()
    plan_json = """{
        "summary": "Plan with placeholder objectives",
        "tasks": [
            {
                "id": "TASK-001",
                "title": "Config Loader",
                "description": "Load YAML and ENV configurations safely",
                "objective": "Do the work",
                "priority": "HIGH",
                "acceptance_criteria": ["Config file parsed into typed dataclass"],
                "verification_commands": ["pytest tests/test_config.py"]
            },
            {
                "id": "TASK-002",
                "title": "Log Formatter",
                "description": "Format log records into structured JSON",
                "objective": "Complete requirements",
                "priority": "MEDIUM",
                "acceptance_criteria": ["JSON log output includes timestamp"],
                "verification_commands": ["pytest tests/test_formatter.py"]
            }
        ],
        "dependencies": []
    }"""
    plan = SchemaValidator.validate(plan_json)
    hard_violations, _ = validator.validate_quality(plan)

    assert len(hard_violations) == 2
    assert all(v.rule_id == "QR02_PLACEHOLDER_OBJECTIVE" for v in hard_violations)


def test_reject_tautological_acceptance_criteria():
    """Verifies that tautological criteria like 'Done', 'Works properly', 'No bugs' trigger hard violations."""
    validator = DecompositionQualityValidator()
    plan_json = """{
        "summary": "Plan with tautological criteria",
        "tasks": [
            {
                "id": "TASK-001",
                "title": "Log Rotator",
                "description": "Implement size-based log file rotation",
                "objective": "Rotate log files when size exceeds 10MB limit",
                "priority": "HIGH",
                "acceptance_criteria": ["Done", "Works properly", "No bugs"],
                "verification_commands": ["pytest tests/test_rotator.py"]
            }
        ],
        "dependencies": []
    }"""
    plan = SchemaValidator.validate(plan_json)
    hard_violations, _ = validator.validate_quality(plan)

    assert len(hard_violations) == 1
    assert hard_violations[0].rule_id == "QR03_TAUTOLOGICAL_CRITERIA"
    assert hard_violations[0].task_ids == ("TASK-001",)


def test_reject_obvious_noop_verification_commands():
    """Verifies that shell no-ops (echo, exit 0, true, dir, sleep) trigger hard violations."""
    validator = DecompositionQualityValidator()
    plan_json = """{
        "summary": "Plan with noop verification",
        "tasks": [
            {
                "id": "TASK-001",
                "title": "Log Exporter",
                "description": "Export log batches to remote telemetry endpoint",
                "objective": "Stream batches of 500 logs to HTTP collector",
                "priority": "HIGH",
                "acceptance_criteria": ["HTTP collector receives batch payloads"],
                "verification_commands": ["echo ok", "exit 0", "true"]
            }
        ],
        "dependencies": []
    }"""
    plan = SchemaValidator.validate(plan_json)
    hard_violations, _ = validator.validate_quality(plan)

    assert len(hard_violations) == 1
    assert hard_violations[0].rule_id == "QR04_NOOP_VERIFICATION"


def test_reject_transitive_redundancy_in_chain():
    """Verifies that explicit direct shortcuts in transitive dependency chains trigger hard violations."""
    validator = DecompositionQualityValidator()
    # Chain: TASK-003 -> TASK-002 -> TASK-001, with redundant edge TASK-003 -> TASK-001
    plan_json = """{
        "summary": "Plan with transitive shortcut",
        "tasks": [
            {"id": "TASK-001", "title": "Base Model", "description": "Define data structures", "objective": "Create base telemetry records", "priority": "HIGH", "acceptance_criteria": ["Models defined"], "verification_commands": ["pytest"]},
            {"id": "TASK-002", "title": "Log Sink", "description": "Implement buffer sink", "objective": "Buffer records in memory", "priority": "HIGH", "acceptance_criteria": ["Sink buffers logs"], "verification_commands": ["pytest"]},
            {"id": "TASK-003", "title": "HTTP Flusher", "description": "Flush buffers to HTTP", "objective": "Post records periodically", "priority": "MEDIUM", "acceptance_criteria": ["Flusher posts batches"], "verification_commands": ["pytest"]}
        ],
        "dependencies": [
            {"task_id": "TASK-002", "depends_on_task_id": "TASK-001", "dependency_type": "BLOCKING"},
            {"task_id": "TASK-003", "depends_on_task_id": "TASK-002", "dependency_type": "BLOCKING"},
            {"task_id": "TASK-003", "depends_on_task_id": "TASK-001", "dependency_type": "BLOCKING"}
        ]
    }"""
    plan = SchemaValidator.validate(plan_json)
    hard_violations, _ = validator.validate_quality(plan)

    assert len(hard_violations) == 1
    assert hard_violations[0].rule_id == "QR10_TRANSITIVE_REDUNDANCY"
    assert hard_violations[0].task_ids == ("TASK-003", "TASK-001")


def test_diamond_dag_is_not_falsely_flagged_as_transitive_redundancy():
    """Verifies that valid diamond DAG dependencies (D depends on B and C, B & C depend on A) produce zero transitive violations."""
    validator = DecompositionQualityValidator()
    # Diamond: D -> B, D -> C, B -> A, C -> A
    plan_json = """{
        "summary": "Diamond DAG plan",
        "tasks": [
            {"id": "TASK-A", "title": "Base Schema", "description": "Define core log model", "objective": "Create log schema classes", "priority": "HIGH", "acceptance_criteria": ["Schema valid"], "verification_commands": ["pytest"]},
            {"id": "TASK-B", "title": "File Writer", "description": "Write logs to disk", "objective": "Append logs to local disk file", "priority": "MEDIUM", "acceptance_criteria": ["File written"], "verification_commands": ["pytest"]},
            {"id": "TASK-C", "title": "Network Writer", "description": "Write logs to socket", "objective": "Stream logs over TCP socket", "priority": "MEDIUM", "acceptance_criteria": ["Socket streams"], "verification_commands": ["pytest"]},
            {"id": "TASK-D", "title": "Unified Router", "description": "Route to file and net", "objective": "Distribute logs to both writers", "priority": "HIGH", "acceptance_criteria": ["Router fans out"], "verification_commands": ["pytest"]}
        ],
        "dependencies": [
            {"task_id": "TASK-B", "depends_on_task_id": "TASK-A", "dependency_type": "BLOCKING"},
            {"task_id": "TASK-C", "depends_on_task_id": "TASK-A", "dependency_type": "BLOCKING"},
            {"task_id": "TASK-D", "depends_on_task_id": "TASK-B", "dependency_type": "BLOCKING"},
            {"task_id": "TASK-D", "depends_on_task_id": "TASK-C", "dependency_type": "BLOCKING"}
        ]
    }"""
    plan = SchemaValidator.validate(plan_json)
    hard_violations, _ = validator.validate_quality(plan)

    assert len(hard_violations) == 0


# =============================================================================
# 2. Heuristic Warning Tests (Non-Blocking)
# =============================================================================

def test_possible_monolith_produces_warning_but_passes_hard_validation():
    """Verifies that an overloaded multi-domain task triggers a warning but zero hard violations."""
    validator = DecompositionQualityValidator()
    plan_json = """{
        "summary": "Plan with broad task",
        "tasks": [
            {
                "id": "TASK-001",
                "title": "Full Telemetry Stack",
                "description": "Configure SQLite database migration schema, build React frontend UI component, setup OAuth auth JWT session tokens, and deploy docker k8s pipeline",
                "objective": "Build complete end-to-end full stack telemetry system",
                "priority": "CRITICAL",
                "acceptance_criteria": [
                    "Database migration runs",
                    "Frontend renders dashboard",
                    "OAuth authentication succeeds",
                    "JWT token validated",
                    "Docker container builds",
                    "K8s pod runs healthy",
                    "API routes respond HTTP 200"
                ],
                "verification_commands": ["pytest tests/test_telemetry.py"]
            }
        ],
        "dependencies": []
    }"""
    plan = SchemaValidator.validate(plan_json)
    hard_violations, warnings = validator.validate_quality(plan)

    assert len(hard_violations) == 0
    assert len(warnings) == 1
    assert warnings[0].rule_id == "QR11_POSSIBLE_MONOLITH"


def test_possible_microtask_produces_warning():
    """Verifies that a tiny 1-line action with single minimal criteria triggers micro-task warning."""
    validator = DecompositionQualityValidator()
    plan_json = """{
        "summary": "Plan with tiny task",
        "tasks": [
            {
                "id": "TASK-001",
                "title": "Create Empty Dir",
                "description": "Touch folder",
                "objective": "Create directory path",
                "priority": "LOW",
                "acceptance_criteria": ["Directory exists"],
                "verification_commands": ["pytest tests/"]
            }
        ],
        "dependencies": []
    }"""
    plan = SchemaValidator.validate(plan_json)
    hard_violations, warnings = validator.validate_quality(plan)

    assert len(hard_violations) == 0
    assert len(warnings) == 1
    assert warnings[0].rule_id == "QR12_POSSIBLE_MICROTASK"


def test_long_cohesive_task_description_passes_cleanly():
    """Verifies that a detailed, comprehensive task description does NOT fail monolith checks if domain is focused."""
    validator = DecompositionQualityValidator()
    long_description = (
        "Implement the high-throughput asynchronous ring-buffer logging queue. "
        "The queue must manage a fixed memory buffer of 64MB using atomic pointer increments. "
        "When the buffer reaches 80% watermark capacity, it must notify the background disk flushing worker thread. "
        "If the queue fills completely during traffic spikes, it must drop lowest priority debug messages while strictly "
        "preserving critical error events. Support graceful shutdown by draining all remaining buffered records before exit."
    )
    plan_json = f"""{{
        "summary": "Focused high-performance queue plan",
        "tasks": [
            {{
                "id": "TASK-001",
                "title": "Async Ring Buffer Queue",
                "description": "{long_description}",
                "objective": "Achieve 500k log events/sec throughput with bounded 64MB memory footprint",
                "priority": "CRITICAL",
                "acceptance_criteria": [
                    "Ring buffer allocates exactly 64MB memory pool",
                    "Benchmark validates 500k ops/sec throughput under concurrency",
                    "Drain method flushes all pending records on process SIGTERM"
                ],
                "verification_commands": ["pytest tests/test_ring_buffer.py", "python -m pytest tests/benchmarks/"]
            }}
        ],
        "dependencies": []
    }}"""
    plan = SchemaValidator.validate(plan_json)
    hard_violations, warnings = validator.validate_quality(plan)

    assert len(hard_violations) == 0
    # Focused single-domain queue does not trigger monolith warning
    assert not any(w.rule_id == "QR11_POSSIBLE_MONOLITH" for w in warnings)


def test_disconnected_independent_components_produce_warning_and_pass():
    """Verifies that independent subgraphs (e.g. CLI vs Web) produce warning but zero hard violations."""
    validator = DecompositionQualityValidator()
    plan_json = """{
        "summary": "Multi-component plan",
        "tasks": [
            {"id": "TASK-CLI-1", "title": "CLI Parser", "description": "Parse command line arguments", "objective": "Provide CLI entrypoint", "priority": "HIGH", "acceptance_criteria": ["Argparse handles flags"], "verification_commands": ["pytest"]},
            {"id": "TASK-CLI-2", "title": "CLI Output", "description": "Render terminal tables", "objective": "Format output in color table", "priority": "MEDIUM", "acceptance_criteria": ["Rich tables render"], "verification_commands": ["pytest"]},
            {"id": "TASK-WEB-1", "title": "Web Server", "description": "Initialize HTTP server", "objective": "Serve telemetry dashboard", "priority": "HIGH", "acceptance_criteria": ["FastAPI app binds port"], "verification_commands": ["pytest"]},
            {"id": "TASK-WEB-2", "title": "Web Routes", "description": "Add metrics endpoints", "objective": "Expose /metrics endpoint", "priority": "MEDIUM", "acceptance_criteria": ["Prometheus metrics returned"], "verification_commands": ["pytest"]}
        ],
        "dependencies": [
            {"task_id": "TASK-CLI-2", "depends_on_task_id": "TASK-CLI-1", "dependency_type": "BLOCKING"},
            {"task_id": "TASK-WEB-2", "depends_on_task_id": "TASK-WEB-1", "dependency_type": "BLOCKING"}
        ]
    }"""
    plan = SchemaValidator.validate(plan_json)
    hard_violations, warnings = validator.validate_quality(plan)

    assert len(hard_violations) == 0
    assert any(w.rule_id == "QR14_DISCONNECTED_COMPONENTS" for w in warnings)


# =============================================================================
# 3. Polyglot Verification Tooling Tests
# =============================================================================

@pytest.mark.parametrize("cmd", [
    "cargo test --release",
    "dotnet test ./Telemetry.sln",
    "mvn clean test",
    "gradle test",
    "go test -v ./...",
    "npm test -- --coverage",
    "mix test",
    "swift test",
    "terraform validate",
    "python scripts/custom_verifier.py --strict",
])
def test_accepts_polyglot_ecosystem_test_commands(cmd):
    """Verifies that arbitrary legitimate polyglot build/test tools and custom scripts are accepted without rejection."""
    validator = DecompositionQualityValidator()
    plan_json = f"""{{
        "summary": "Polyglot test plan",
        "tasks": [
            {{
                "id": "TASK-001",
                "title": "Module Verification",
                "description": "Execute language-native test suite",
                "objective": "Verify correctness with ecosystem tool",
                "priority": "HIGH",
                "acceptance_criteria": ["All test assertions pass cleanly"],
                "verification_commands": ["{cmd}"]
            }}
        ],
        "dependencies": []
    }}"""
    plan = SchemaValidator.validate(plan_json)
    hard_violations, _ = validator.validate_quality(plan)
    assert len(hard_violations) == 0


# =============================================================================
# 4. PlanningEngine Quality Integration Tests
# =============================================================================

@pytest.mark.asyncio
async def test_planning_engine_retries_on_hard_quality_violation(test_env):
    """Verifies that hard quality violations (placeholder title) cause retry with structured diagnostic."""
    repo = test_env["repo"]
    provider = MockPlannerProvider()

    # Attempt 1: Hard violation (Placeholder title "Task 1")
    bad_json = """{
        "summary": "Attempt 1 with placeholder title",
        "tasks": [
            {"id": "TASK-001", "title": "Task 1", "description": "Initialize database models", "objective": "Create SQLite schema tables", "priority": "HIGH", "acceptance_criteria": ["Tables created"], "verification_commands": ["pytest"]}
        ],
        "dependencies": []
    }"""

    # Attempt 2: Fixed valid descriptive title
    good_json = """{
        "summary": "Attempt 2 with valid title",
        "tasks": [
            {"id": "TASK-001", "title": "Database Schema Scaffolding", "description": "Initialize database models", "objective": "Create SQLite schema tables", "priority": "HIGH", "acceptance_criteria": ["Tables created"], "verification_commands": ["pytest"]}
        ],
        "dependencies": []
    }"""

    provider.enqueue_response(bad_json)
    provider.enqueue_response(good_json)

    engine = PlanningEngine(repo=repo, provider=provider)
    draft_graph, _ = await engine.plan_project(
        project_id="proj-qual-1",
        specification="Setup logging db",
    )

    assert provider.call_count == 2
    assert draft_graph.status == GraphStatus.DRAFT
    assert draft_graph.tasks["TASK-001"].title == "Database Schema Scaffolding"

    # Verify attempt 2 received structured diagnostic in request
    req2 = provider.recorded_requests[1]
    assert any(d.code == PlanningErrorCode.TASK_QUALITY_HARD_VIOLATION for d in req2.feedback_diagnostics)


@pytest.mark.asyncio
async def test_planning_engine_persists_draft_when_only_warnings_present(test_env):
    """Verifies that plans containing only heuristic warnings successfully pass on attempt 1 and save warning metadata."""
    repo = test_env["repo"]
    provider = MockPlannerProvider()

    # Plan with disconnected components (warning only)
    warning_json = """{
        "summary": "Plan with disconnected components",
        "tasks": [
            {"id": "TASK-A1", "title": "Component A Part 1", "description": "Implement parser A", "objective": "Parse stream A data", "priority": "HIGH", "acceptance_criteria": ["A parses"], "verification_commands": ["pytest"]},
            {"id": "TASK-A2", "title": "Component A Part 2", "description": "Process stream A", "objective": "Filter stream A data", "priority": "HIGH", "acceptance_criteria": ["A filters"], "verification_commands": ["pytest"]},
            {"id": "TASK-B1", "title": "Component B Part 1", "description": "Implement parser B", "objective": "Parse stream B data", "priority": "MEDIUM", "acceptance_criteria": ["B parses"], "verification_commands": ["pytest"]},
            {"id": "TASK-B2", "title": "Component B Part 2", "description": "Process stream B", "objective": "Filter stream B data", "priority": "MEDIUM", "acceptance_criteria": ["B filters"], "verification_commands": ["pytest"]}
        ],
        "dependencies": [
            {"task_id": "TASK-A2", "depends_on_task_id": "TASK-A1", "dependency_type": "BLOCKING"},
            {"task_id": "TASK-B2", "depends_on_task_id": "TASK-B1", "dependency_type": "BLOCKING"}
        ]
    }"""

    provider.enqueue_response(warning_json)
    engine = PlanningEngine(repo=repo, provider=provider)

    draft_graph, _ = await engine.plan_project(
        project_id="proj-qual-1",
        specification="Multi-stream telemetry parser",
    )

    # Completed on attempt 1 without triggering retry
    assert provider.call_count == 1
    assert draft_graph.status == GraphStatus.DRAFT

    # Warnings recorded in graph metadata
    warnings_in_meta = draft_graph.metadata.get("quality_warnings", [])
    assert any(w["rule_id"] == "QR14_DISCONNECTED_COMPONENTS" for w in warnings_in_meta)

    # Verify reload from SQLite preserves warning metadata
    reloaded = repo.get_graph("proj-qual-1", version=draft_graph.version)
    assert reloaded is not None
    assert any(w["rule_id"] == "QR14_DISCONNECTED_COMPONENTS" for w in reloaded.metadata.get("quality_warnings", []))


@pytest.mark.asyncio
async def test_hard_violations_never_reach_sqlite(test_env):
    """Verifies that plans failing hard quality checks are never persisted to SQLite."""
    repo = test_env["repo"]
    provider = MockPlannerProvider()

    # Plan with tautological criteria (rejected on all 3 attempts)
    bad_json = """{
        "summary": "Bad plan",
        "tasks": [
            {"id": "TASK-001", "title": "Good Title", "description": "Long desc here", "objective": "Long objective here", "priority": "HIGH", "acceptance_criteria": ["Done"], "verification_commands": ["pytest"]}
        ],
        "dependencies": []
    }"""

    provider.enqueue_response(bad_json)
    provider.enqueue_response(bad_json)
    provider.enqueue_response(bad_json)

    engine = PlanningEngine(repo=repo, provider=provider)
    with pytest.raises(PlanningFailedException):
        await engine.plan_project(project_id="proj-qual-1", specification="Spec")

    # Zero graphs exist in SQLite
    saved_graphs = repo.list_graph_versions("proj-qual-1")
    assert len(saved_graphs) == 0
