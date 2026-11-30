"""Tests for policy governance CLI commands (aeo policy *)."""

import json
from pathlib import Path
import pytest
from click.testing import CliRunner

from src.benchmarking.models import CaseEvaluationScore, BenchmarkScorecard, compute_canonical_scorecard_hash
from src.cli.main import cli
from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.project.models import Project


@pytest.fixture
def cli_environment(tmp_path: Path):
    """Sets up a temporary CLI environment with test database, benchmarks, and policies."""
    db_path = str(tmp_path / "test_cli.db")
    db_manager = DatabaseManager(db_path=db_path)
    repo = PersistenceRepository(db_manager)

    project = Project(
        id="PROJ-TEST",
        name="CLI Test Project",
        root_path=str(tmp_path / "workspace"),
        specification="Test specification for policy CLI.",
    )
    repo.create_project(project)

    # Set up mock benchmark scorecard
    benchmarks_dir = tmp_path / ".agent" / "benchmarks"
    benchmarks_dir.mkdir(parents=True, exist_ok=True)

    case_res = (
        CaseEvaluationScore(
            case_id="CASE-01",
            category="LOG_COMPRESSION",
            passed=True,
            score=1.0,
            metrics={},
            raw_output="test output",
            latency_ms=450.0,
            cost_usd=0.0001,
            input_tokens=100,
            output_tokens=50,
        ),
    )

    ev_hash = compute_canonical_scorecard_hash(
        dataset_version="v1.0.0",
        dataset_hash="hash-ds-01",
        category="LOG_COMPRESSION",
        provider="ollama",
        model="qwen2.5-coder:7b",
        pricing_schedule_version="v1.0.0",
        evaluator_version="v1.0.0",
        case_results=case_res,
        aggregate_metrics={
            "total_cases": 10,
            "passed_cases": 10,
            "failed_cases": 0,
            "accuracy": 1.0,
            "avg_latency_ms": 450.0,
            "total_spend_usd": 0.001,
            "total_input_tokens": 1000,
            "total_output_tokens": 500,
        },
    )

    scorecard = BenchmarkScorecard(
        id="SC-CLI-01",
        project_id="PROJ-TEST",
        run_id="RUN-CLI-01",
        provider="ollama",
        model="qwen2.5-coder:7b",
        category="LOG_COMPRESSION",
        dataset_version="v1.0.0",
        dataset_hash="hash-ds-01",
        evaluator_version="v1.0.0",
        pricing_schedule_version="v1.0.0",
        total_cases=10,
        passed_cases=10,
        failed_cases=0,
        accuracy=1.0,
        avg_latency_ms=450.0,
        total_input_tokens=1000,
        total_output_tokens=500,
        total_spend_usd=0.001,
        category_scores={"LOG_COMPRESSION": {"total": 10, "passed": 10, "accuracy": 1.0, "avg_score": 1.0}},
        case_results=case_res,
        evidence_hash=ev_hash,
    )

    sc_path = benchmarks_dir / f"{scorecard.id}.json"
    with open(sc_path, "w", encoding="utf-8") as f:
        json.dump(scorecard.to_dict(), f, indent=2)

    policies_dir = tmp_path / ".agent" / "policies"
    policies_dir.mkdir(parents=True, exist_ok=True)

    return {
        "db_path": db_path,
        "tmp_path": tmp_path,
        "benchmarks_dir": str(benchmarks_dir),
        "policies_dir": str(policies_dir),
        "scorecard": scorecard,
    }


def test_cli_policy_check(cli_environment):
    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "policy",
            "check",
            "--scorecard",
            "SC-CLI-01",
            "--artifacts-dir",
            cli_environment["benchmarks_dir"],
        ],
    )
    assert result.exit_code == 0
    assert "POLICY GOVERNANCE EVIDENCE VERDICTS" in result.output
    assert "LOG_COMPRESSION" in result.output
    assert "ollama/qwen2.5-coder:7b" in result.output


def test_cli_policy_check_json(cli_environment):
    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "--json",
            "policy",
            "check",
            "--scorecard",
            "SC-CLI-01",
            "--artifacts-dir",
            cli_environment["benchmarks_dir"],
        ],
    )
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert isinstance(data, list)
    assert len(data) >= 1
    assert data[0]["category"] == "LOG_COMPRESSION"


def test_cli_policy_lifecycle_full_flow(cli_environment, monkeypatch):
    runner = CliRunner()
    # Change working directory so .agent/policies is local
    monkeypatch.chdir(cli_environment["tmp_path"])

    # 1. Propose policy
    prop_res = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "--json",
            "policy",
            "propose",
            "--scorecard",
            "SC-CLI-01",
            "-r",
            "Promote ollama for low-risk compression based on benchmark",
            "--artifacts-dir",
            cli_environment["benchmarks_dir"],
        ],
    )
    assert prop_res.exit_code == 0
    prop_data = json.loads(prop_res.output)
    proposal_id = prop_data["proposal_id"]
    proposal_hash = prop_data["proposal_hash"]
    assert proposal_id.startswith("PROP-")

    # 2. Review proposal (read-only)
    rev_res = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "policy",
            "review",
            proposal_id,
        ],
    )
    assert rev_res.exit_code == 0
    assert "POLICY REVIEW PRESENTATION" in rev_res.output
    assert "Status:              PROPOSED" in rev_res.output

    # 3. Approve proposal
    appr_res = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "policy",
            "approve",
            proposal_id,
            "--expected-hash",
            proposal_hash,
            "-r",
            "Approved by team lead after safety review",
            "--reviewer",
            "lead-operator",
        ],
    )
    assert appr_res.exit_code == 0
    assert "POLICY APPROVAL EVENT: APPROVE" in appr_res.output
    assert "lead-operator" in appr_res.output

    # 4. Activate policy
    act_res = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "policy",
            "activate",
            proposal_id,
            "--expected-hash",
            proposal_hash,
        ],
    )
    assert act_res.exit_code == 0
    assert "ACTIVE ROUTING POLICY STATE" in act_res.output
    assert "Active Version:     v1.1.0" in act_res.output

    # 5. Status check
    stat_res = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "policy",
            "status",
        ],
    )
    assert stat_res.exit_code == 0
    assert "Active Version:     v1.1.0" in stat_res.output

    # 6. Rollback policy
    rb_res = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "policy",
            "rollback",
            "--target-version",
            "v1.0.0",
            "-r",
            "Rolling back due to unexpected production latency",
            "--reviewer",
            "oncall-engineer",
        ],
    )
    assert rb_res.exit_code == 0
    assert "Active Version:     v1.0.0" in rb_res.output
    assert "ROLLBACK" in rb_res.output


def test_cli_policy_rejection_flow(cli_environment, monkeypatch):
    runner = CliRunner()
    monkeypatch.chdir(cli_environment["tmp_path"])

    # 1. Propose policy
    prop_res = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "--json",
            "policy",
            "propose",
            "--scorecard",
            "SC-CLI-01",
            "-r",
            "Candidate proposal for rejection testing",
            "--artifacts-dir",
            cli_environment["benchmarks_dir"],
        ],
    )
    assert prop_res.exit_code == 0
    prop_data = json.loads(prop_res.output)
    proposal_id = prop_data["proposal_id"]
    proposal_hash = prop_data["proposal_hash"]

    # 2. Reject proposal
    rej_res = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "policy",
            "reject",
            proposal_id,
            "--expected-hash",
            proposal_hash,
            "-r",
            "Cost savings insufficient for hardware investment",
        ],
    )
    assert rej_res.exit_code == 0
    assert "POLICY APPROVAL EVENT: REJECT" in rej_res.output

    # 3. Attempt to activate rejected proposal fails
    act_res = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "policy",
            "activate",
            proposal_id,
            "--expected-hash",
            proposal_hash,
        ],
    )
    assert act_res.exit_code != 0
    assert "Error" in act_res.output


def test_cli_policy_request_changes_flow(cli_environment, monkeypatch):
    runner = CliRunner()
    monkeypatch.chdir(cli_environment["tmp_path"])

    prop_res = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "--json",
            "policy",
            "propose",
            "--scorecard",
            "SC-CLI-01",
            "-r",
            "Candidate proposal for change request testing",
            "--artifacts-dir",
            cli_environment["benchmarks_dir"],
        ],
    )
    assert prop_res.exit_code == 0
    prop_data = json.loads(prop_res.output)
    proposal_id = prop_data["proposal_id"]
    proposal_hash = prop_data["proposal_hash"]

    req_res = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "policy",
            "request-changes",
            proposal_id,
            "--expected-hash",
            proposal_hash,
            "-r",
            "Need to re-evaluate with lower latency",
        ],
    )
    assert req_res.exit_code == 0
    assert "POLICY APPROVAL EVENT: REQUEST_CHANGES" in req_res.output

    rev_res = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "policy",
            "review",
            proposal_id,
        ],
    )
    assert rev_res.exit_code == 0
    assert "Status:              CHANGES_REQUESTED" in rev_res.output


def test_cli_policy_approve_hash_mismatch(cli_environment, monkeypatch):
    runner = CliRunner()
    monkeypatch.chdir(cli_environment["tmp_path"])

    prop_res = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "--json",
            "policy",
            "propose",
            "--scorecard",
            "SC-CLI-01",
            "-r",
            "Candidate proposal for mismatch test",
            "--artifacts-dir",
            cli_environment["benchmarks_dir"],
        ],
    )
    assert prop_res.exit_code == 0
    prop_data = json.loads(prop_res.output)
    proposal_id = prop_data["proposal_id"]

    appr_res = runner.invoke(
        cli,
        [
            "--db-path",
            cli_environment["db_path"],
            "policy",
            "approve",
            proposal_id,
            "--expected-hash",
            "0" * 64,
        ],
    )
    assert appr_res.exit_code != 0
    assert "Error" in appr_res.output

