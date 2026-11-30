"""Autonomous Engineering Orchestrator (AEO) Unified Operator CLI."""

import asyncio
import json
import os
import sys
from typing import Any
import click

from src.cli.formatters import (
    format_project_created,
    format_plan_generated,
    format_review_presentation,
    format_approval_event,
    format_execution_result,
    format_project_summary,
    format_documentation_audit,
    format_documentation_scaffold,
    format_documentation_audits_history,
    format_release_gate_report,
    format_constitution_audit,
    format_constitution_spec,
    format_project_discoveries,
    format_economics_summary,
    format_budget_mutation,
    format_routing_decisions,
    format_routing_test_result,
    format_intelligence_report,
    format_benchmark_scorecard,
    format_benchmark_list,
    format_governance_verdicts,
    format_policy_proposal,
    format_policy_presentation,
    format_policy_approval_event,
    format_active_policy_state,
    format_project_diff,
    format_integration_results,
    format_project_report,
    format_json,
)
from src.service.models import ServiceError


def build_orchestrator_service(*args, **kwargs):
    """Lazy proxy preserving `patch('src.cli.main.build_orchestrator_service')` while keeping CLI startup fast."""
    from src.cli.factory import build_orchestrator_service as _impl
    return _impl(*args, **kwargs)



def _load_spec_content(spec_input: str) -> str:
    """Reads specification from file if path exists, otherwise returns text."""
    if os.path.exists(spec_input):
        with open(spec_input, "r", encoding="utf-8") as f:
            return f.read()
    return spec_input


def _get_service_from_ctx(
    ctx: click.Context,
    reviewer_name: str | None = None,
    enable_int5_recovery: bool | None = None,
    max_repair_attempts: int | None = None,
    integration_policy: str | None = None,
    cleanup_policy: str | None = None,
):
    from src.worktree.models import IntegrationPolicy, CleanupPolicy

    db_path = ctx.obj.get("db_path")
    recovery = enable_int5_recovery if enable_int5_recovery is not None else ctx.obj.get("recovery")
    retries = max_repair_attempts if max_repair_attempts is not None else ctx.obj.get("max_retries")

    integ_enum = None
    if integration_policy:
        integ_upper = integration_policy.strip().upper()
        if integ_upper in ("DIRECT_MERGE", "DIRECT"):
            integ_enum = IntegrationPolicy.DIRECT_MERGE
        elif integ_upper in ("MANUAL_REVIEW", "MANUAL"):
            integ_enum = IntegrationPolicy.MANUAL_REVIEW

    clean_enum = None
    if cleanup_policy:
        clean_upper = cleanup_policy.strip().upper()
        if clean_upper in ("PRUNE_COMPLETED", "PRUNE"):
            clean_enum = CleanupPolicy.PRUNE_COMPLETED
        elif clean_upper in ("RETAIN_ALL", "RETAIN"):
            clean_enum = CleanupPolicy.RETAIN_ALL
        elif clean_upper in ("RETAIN_FAILED_ONLY", "RETAIN_FAILED"):
            clean_enum = CleanupPolicy.RETAIN_FAILED_ONLY

    service, _ = build_orchestrator_service(
        db_path=db_path,
        override_operator_id=reviewer_name,
        enable_int5_recovery=recovery,
        max_repair_attempts=retries,
        integration_policy=integ_enum,
        cleanup_policy=clean_enum,
    )
    return service


@click.group()
@click.option("--db-path", default=None, help="Path to SQLite database file.")
@click.option("--json", "as_json", is_flag=True, default=False, help="Output in machine-readable JSON format.")
@click.option("-v", "--verbose", is_flag=True, default=False, help="Enable verbose logging.")
@click.pass_context
def cli(ctx: click.Context, db_path: str | None, as_json: bool, verbose: bool):
    """AEO - Autonomous Engineering Orchestrator CLI."""
    ctx.ensure_object(dict)
    ctx.obj["db_path"] = db_path
    ctx.obj["as_json"] = as_json
    ctx.obj["verbose"] = verbose


# -----------------------------------------------------------------------------
# Project Intake: init / create
# -----------------------------------------------------------------------------

@cli.command(name="init")
@click.option("-n", "--name", required=True, help="Descriptive name of the engineering project.")
@click.option("-p", "--path", "root_path", required=True, help="Absolute or relative root path of the project workspace.")
@click.option("-s", "--spec", "specification", default=None, help="High-level project specification or file path to spec.")
@click.option("--from-issue", default=None, help="GitHub issue number/URL to import via local `gh` CLI.")
@click.option("--strategy", type=click.Choice(["single", "adaptive", "squad"], case_sensitive=False), default="single", show_default=True, help="Per-project agent execution strategy.")
@click.option("--sandbox", type=click.Choice(["worktree_local", "docker_container", "auto"], case_sensitive=False), default="worktree_local", show_default=True, help="Per-project execution sandbox backend.")
@click.option("--metadata", "metadata_json", default=None, help="Optional metadata in JSON format.")
@click.pass_context
def init_project(
    ctx: click.Context,
    name: str,
    root_path: str,
    specification: str | None,
    from_issue: str | None,
    strategy: str,
    sandbox: str,
    metadata_json: str | None,
):
    """Initializes and persists a new engineering project specification."""
    try:
        service = _get_service_from_ctx(ctx)
        abs_root = os.path.abspath(root_path)
        if from_issue:
            from src.worktree.github_bridge import GitHubBridge

            issue_data = GitHubBridge.fetch_issue(from_issue, repo_path=abs_root)
            spec_content = issue_data["specification"]
            if specification:
                spec_content = f"{_load_spec_content(specification)}\n\n{spec_content}"
        elif specification:
            spec_content = _load_spec_content(specification)
        else:
            raise ValueError("Provide either --spec or --from-issue.")

        meta = json.loads(metadata_json) if metadata_json else {}
        meta["execution_strategy"] = strategy.lower()
        meta["execution_sandbox"] = sandbox.lower()

        project = service.create_project(
            name=name,
            root_path=abs_root,
            specification=spec_content,
            metadata=meta,
        )
        click.echo(format_project_created(project, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# -----------------------------------------------------------------------------
# Plan Generation: plan
# -----------------------------------------------------------------------------

@cli.command(name="plan")
@click.argument("project_id")
@click.option("--budget-tasks", type=int, default=None, help="Max tasks allowed in generated plan.")
@click.option("--max-depth", type=int, default=None, help="Max dependency depth allowed.")
@click.option("--max-fanout", type=int, default=None, help="Max dependency fanout allowed.")
@click.option("--summary", default="", help="Existing repository summary.")
@click.pass_context
def plan_project(ctx: click.Context, project_id: str, budget_tasks: int | None, max_depth: int | None, max_fanout: int | None, summary: str):
    """Generates an initial or revised candidate plan (TaskGraph) for a project."""
    try:
        from src.planner.models import PlanningBudget
        service = _get_service_from_ctx(ctx)
        budget = None
        if budget_tasks or max_depth or max_fanout:
            budget = PlanningBudget(
                max_tasks=budget_tasks or 20,
                max_depth=max_depth or 5,
                max_dependency_fanout=max_fanout or 5,
            )
        
        graph, _ = asyncio.run(
            service.generate_plan(
                project_id=project_id,
                existing_repo_summary=summary,
                budget=budget,
            )
        )
        click.echo(format_plan_generated(graph, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# -----------------------------------------------------------------------------
# Plan Review & Human Authorization Group: review
# -----------------------------------------------------------------------------

@cli.group(name="review")
def review_group():
    """Interactive human-in-the-loop plan review and authorization commands."""
    pass


@review_group.command(name="show")
@click.argument("project_id")
@click.option("--version", type=int, default=None, help="Specific plan version to review (defaults to latest).")
@click.pass_context
def review_show(ctx: click.Context, project_id: str, version: int | None):
    """Displays the plan review dashboard with canonical content hash."""
    try:
        service = _get_service_from_ctx(ctx)
        presentation = service.get_plan_review(project_id=project_id, version=version)
        click.echo(format_review_presentation(presentation, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@review_group.command(name="approve")
@click.argument("project_id")
@click.option("--hash", "expected_content_hash", required=True, help="Expected SHA-256 canonical hash of the plan.")
@click.option("--version", type=int, default=None, help="Plan version to approve.")
@click.option("--notes", default="", help="Optional approval notes or rationale.")
@click.option("--reviewer", default=None, help="Reviewer identity override.")
@click.pass_context
def review_approve(ctx: click.Context, project_id: str, expected_content_hash: str, version: int | None, notes: str, reviewer: str | None):
    """Approves a candidate plan, making it immutable and ready for execution."""
    try:
        service = _get_service_from_ctx(ctx, reviewer_name=reviewer)
        _, event = service.approve_plan(
            project_id=project_id,
            version=version,
            expected_content_hash=expected_content_hash,
            notes=notes,
            reviewer_name=reviewer,
        )
        click.echo(format_approval_event(event, action_name="approval", as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@review_group.command(name="reject")
@click.argument("project_id")
@click.option("--reason", required=True, help="Mandatory reason for rejection.")
@click.option("--version", type=int, default=None, help="Plan version to reject.")
@click.option("--hash", "expected_content_hash", default=None, help="Optional expected content hash.")
@click.option("--reviewer", default=None, help="Reviewer identity override.")
@click.pass_context
def review_reject(ctx: click.Context, project_id: str, reason: str, version: int | None, expected_content_hash: str | None, reviewer: str | None):
    """Rejects a candidate plan and halts pipeline activation."""
    try:
        service = _get_service_from_ctx(ctx, reviewer_name=reviewer)
        _, event = service.reject_plan(
            project_id=project_id,
            version=version,
            expected_content_hash=expected_content_hash,
            reason=reason,
            reviewer_name=reviewer,
        )
        click.echo(format_approval_event(event, action_name="rejection", as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@review_group.command(name="request-changes")
@click.argument("project_id")
@click.option("--feedback", required=True, help="Specific feedback detailing requested changes.")
@click.option("--version", type=int, default=None, help="Plan version to request changes for.")
@click.option("--hash", "expected_content_hash", default=None, help="Optional expected content hash.")
@click.option("--reviewer", default=None, help="Reviewer identity override.")
@click.pass_context
def review_request_changes(ctx: click.Context, project_id: str, feedback: str, version: int | None, expected_content_hash: str | None, reviewer: str | None):
    """Requests revisions on a candidate plan and records reviewer feedback."""
    try:
        service = _get_service_from_ctx(ctx, reviewer_name=reviewer)
        _, event = service.request_changes(
            project_id=project_id,
            version=version,
            expected_content_hash=expected_content_hash,
            feedback=feedback,
            reviewer_name=reviewer,
        )
        click.echo(format_approval_event(event, action_name="change request", as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@review_group.command(name="diff")
@click.argument("project_id")
@click.option("--version", type=int, default=None, help="Specific plan version (defaults to active/latest).")
@click.pass_context
def review_diff(ctx: click.Context, project_id: str, version: int | None):
    """Displays git diff and changed files across task worktrees."""
    try:
        service = _get_service_from_ctx(ctx)
        diff_data = service.get_project_diff(project_id=project_id, version=version)
        click.echo(format_project_diff(diff_data, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# -----------------------------------------------------------------------------
# Graph Execution: run / execute
# -----------------------------------------------------------------------------

@cli.command(name="run")
@click.argument("project_id")
@click.option("--version", type=int, default=None, help="Approved plan version to execute.")
@click.option("--workspace", default=None, help="Workspace directory override.")
@click.option("--recovery/--no-recovery", "enable_recovery", default=True, help="Enable INT-5 bounded diagnostic failure recovery.")
@click.option("--max-retries", type=int, default=1, help="Max repair retry budget.")
@click.option("--integration-policy", type=click.Choice(["direct_merge", "manual_review"], case_sensitive=False), default=None, help="Worktree integration policy override.")
@click.option("--cleanup-policy", type=click.Choice(["prune_completed", "retain_all", "retain_failed_only"], case_sensitive=False), default=None, help="Worktree cleanup policy override.")
@click.option("--strategy", type=click.Choice(["single", "adaptive", "squad"], case_sensitive=False), default=None, help="Per-project strategy override before running.")
@click.option("--sandbox", type=click.Choice(["worktree_local", "docker_container", "auto"], case_sensitive=False), default=None, help="Per-project sandbox override before running.")
@click.option("--require-distributed", is_flag=True, default=False, help="Fail closed if multi-node distributed admission gates do not pass.")
@click.option("--create-pr", is_flag=True, default=False, help="Explicit opt-in: push committed worktree branches and open GitHub PRs via `gh`.")
@click.pass_context
def run_project(
    ctx: click.Context,
    project_id: str,
    version: int | None,
    workspace: str | None,
    enable_recovery: bool,
    max_retries: int,
    integration_policy: str | None,
    cleanup_policy: str | None,
    strategy: str | None,
    sandbox: str | None,
    require_distributed: bool,
    create_pr: bool,
):
    """Executes an approved task graph sequentially through verification."""
    try:
        from src.scheduler.models import GraphExecutionStatus
        service = _get_service_from_ctx(
            ctx,
            enable_int5_recovery=enable_recovery,
            max_repair_attempts=max_retries,
            integration_policy=integration_policy,
            cleanup_policy=cleanup_policy,
        )
        if strategy is not None or sandbox is not None:
            service.update_project_settings(
                project_id,
                execution_strategy=strategy,
                execution_sandbox=sandbox,
            )
        result = asyncio.run(
            service.execute_project(
                project_id=project_id,
                version=version,
                workspace_path=workspace,
                require_distributed=require_distributed,
            )
        )
        click.echo(format_execution_result(result, as_json=ctx.obj.get("as_json", False)))
        if create_pr and result.status == GraphExecutionStatus.COMPLETED:
            from src.worktree.github_bridge import GitHubBridge

            proj = service.get_project(project_id)
            target_branch = (proj.metadata or {}).get("target_branch") or "master"
            for tid in result.tasks_completed:
                wt = service.repository.get_worktree(tid)
                if wt and wt.branch_name:
                    pr_res = GitHubBridge.push_branch_and_create_pr(
                        repo_path=proj.root_path,
                        branch_name=wt.branch_name,
                        target_branch=target_branch,
                        title=f"aeo({tid}): {proj.name}",
                        body=f"Automated AEO implementation for `{tid}`.",
                    )
                    if not ctx.obj.get("as_json", False):
                        click.echo(f"Created PR for {tid}: {pr_res.get('pr_url')}")
        if result.status == GraphExecutionStatus.FAILED:
            sys.exit(1)
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# -----------------------------------------------------------------------------
# Resumption / Crash Recovery: resume
# -----------------------------------------------------------------------------

@cli.command(name="resume")
@click.argument("project_id")
@click.option("--version", type=int, default=None, help="Active plan version to resume.")
@click.option("--workspace", default=None, help="Workspace directory override.")
@click.option("--recovery/--no-recovery", "enable_recovery", default=True, help="Enable INT-5 bounded diagnostic failure recovery.")
@click.option("--max-retries", type=int, default=1, help="Max repair retry budget.")
@click.option("--integration-policy", type=click.Choice(["direct_merge", "manual_review"], case_sensitive=False), default=None, help="Worktree integration policy override.")
@click.option("--cleanup-policy", type=click.Choice(["prune_completed", "retain_all", "retain_failed_only"], case_sensitive=False), default=None, help="Worktree cleanup policy override.")
@click.pass_context
def resume_project(ctx: click.Context, project_id: str, version: int | None, workspace: str | None, enable_recovery: bool, max_retries: int, integration_policy: str | None, cleanup_policy: str | None):
    """Resumes an interrupted or paused project execution from checkpoints."""
    try:
        from src.scheduler.models import GraphExecutionStatus
        service = _get_service_from_ctx(
            ctx,
            enable_int5_recovery=enable_recovery,
            max_repair_attempts=max_retries,
            integration_policy=integration_policy,
            cleanup_policy=cleanup_policy,
        )
        result = asyncio.run(
            service.resume_project(
                project_id=project_id,
                version=version,
                workspace_path=workspace,
            )
        )
        click.echo(format_execution_result(result, as_json=ctx.obj.get("as_json", False)))
        if result.status == GraphExecutionStatus.FAILED:
            sys.exit(1)
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# -----------------------------------------------------------------------------
# Worktree Integration: integrate
# -----------------------------------------------------------------------------

@cli.command(name="integrate")
@click.argument("project_id")
@click.option("--task", "task_id", default=None, help="Integrate a specific task (defaults to all READY_FOR_INTEGRATION tasks).")
@click.option("--policy", type=click.Choice(["direct_merge", "manual_review"], case_sensitive=False), default="direct_merge", help="Integration policy.")
@click.option("--target-branch", default="master", help="Target branch for merge.")
@click.pass_context
def integrate_cmd(ctx: click.Context, project_id: str, task_id: str | None, policy: str, target_branch: str):
    """Integrates verified task worktrees into the main branch."""
    try:
        from src.worktree.models import IntegrationPolicy
        integ_enum = (
            IntegrationPolicy.DIRECT_MERGE
            if policy.lower() == "direct_merge"
            else IntegrationPolicy.MANUAL_REVIEW
        )
        service = _get_service_from_ctx(ctx, integration_policy=policy)
        results = service.integrate_project(
            project_id=project_id,
            task_id=task_id,
            policy=integ_enum,
            target_branch=target_branch,
        )
        click.echo(format_integration_results(results, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# -----------------------------------------------------------------------------
# Repository Inspection: inspect-repo
# -----------------------------------------------------------------------------

@cli.command(name="inspect-repo")
@click.argument("project_id")
@click.pass_context
def inspect_repo_cmd(ctx: click.Context, project_id: str):
    """Inspects the project repository filesystem, test setup, and structure."""
    try:
        service = _get_service_from_ctx(ctx)
        result = service.inspect_repository(project_id)
        if ctx.obj.get("as_json", False):
            click.echo(format_json(result))
        else:
            click.echo("=" * 60)
            click.echo(f" REPOSITORY INSPECTION: {project_id}")
            click.echo("=" * 60)
            click.echo(result.get("summary", ""))
            click.echo("=" * 60)
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# -----------------------------------------------------------------------------
# Project Status: status
# -----------------------------------------------------------------------------

@cli.command(name="status")
@click.argument("project_id")
@click.pass_context
def status_project(ctx: click.Context, project_id: str):
    """Displays high-level project status and execution progress."""
    try:
        service = _get_service_from_ctx(ctx)
        summary = service.get_project_status(project_id)
        click.echo(format_project_summary(summary, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# -----------------------------------------------------------------------------
# Engineering Status & Morning Report: report
# -----------------------------------------------------------------------------

@cli.command(name="report")
@click.argument("project_id", required=False, default=None)
@click.option("--output", "-o", default=None, help="Output file path for the generated markdown report.")
@click.option("--morning", is_flag=True, default=False, help="Force generation of morning operational recovery report.")
@click.pass_context
def generate_report_cmd(ctx: click.Context, project_id: str | None, output: str | None, morning: bool):
    """Generates an authoritative engineering status, recovery, and provenance report."""
    try:
        service = _get_service_from_ctx(ctx)
        as_json = ctx.obj.get("as_json", False)

        if project_id and not morning:
            project = service.get_project(project_id)
            summary = service.get_project_status(project_id)
            graph_dict = {}
            review_dict = {}
            diff_dict = {}
            econ_dict = {}

            try:
                g = service.get_plan(project_id)
                graph_dict = g.to_dict() if hasattr(g, "to_dict") else {
                    "tasks": {tid: (t.to_dict() if hasattr(t, "to_dict") else vars(t)) for tid, t in g.tasks.items()}
                }
            except Exception:
                pass

            try:
                rev = service.get_plan_review(project_id)
                review_dict = rev.to_dict() if hasattr(rev, "to_dict") else vars(rev)
            except Exception:
                pass

            try:
                diff_dict = service.get_project_diff(project_id)
            except Exception:
                pass

            try:
                econ_dict = service.get_project_economics(project_id)
            except Exception:
                pass

            report_data = {
                "project": project.to_dict() if hasattr(project, "to_dict") else vars(project),
                "summary": summary.to_dict() if hasattr(summary, "to_dict") else vars(summary),
                "graph": graph_dict,
                "review": review_dict,
                "diff": diff_dict,
                "economics": econ_dict,
            }
            content = format_project_report(report_data, as_json=as_json)
        else:
            from src.reporting.morning_report import MorningReportGenerator
            from src.tasks.lifecycle import TaskLifecycleStore
            conn = service.repository.db.get_connection()
            store = TaskLifecycleStore(conn, verify_existing_schema=False)
            reporter = MorningReportGenerator(store)
            content = reporter.generate_markdown_report()

            try:
                projects = service.repository.list_projects()
                if projects:
                    proj_lines = ["\n## 7. Active Registered Projects", ""]
                    proj_lines.append("| Project ID | Name | Root Path | Created At |")
                    proj_lines.append("| :--- | :--- | :--- | :--- |")
                    for p in projects:
                        proj_lines.append(f"| `{p.id}` | {p.name} | `{p.root_path}` | {p.created_at} |")
                    content += "\n" + "\n".join(proj_lines) + "\n"
            except Exception:
                pass

        if output:
            with open(output, "w", encoding="utf-8") as f:
                f.write(content)
            click.secho(f"Report generated successfully: {output}", fg="green")
        else:
            click.echo(content)

    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# -----------------------------------------------------------------------------
# Inspect History & Verification Evidence: inspect
# -----------------------------------------------------------------------------

@cli.command(name="inspect")
@click.argument("project_id")
@click.option("--version", "-v", type=int, default=None, help="Graph version to inspect.")
@click.option("--task", "task_id", type=str, default=None, help="Inspect specific task ID only.")
@click.option("--failures", is_flag=True, default=False, help="Display detailed failure and diagnostic history.")
@click.pass_context
def inspect_project(ctx: click.Context, project_id: str, version: int | None, task_id: str | None, failures: bool):
    """Displays detailed execution status, task states, and verification evidence."""
    try:
        service = _get_service_from_ctx(ctx)
        status_info = service.get_execution_status(project_id, version)

        as_json = ctx.obj.get("as_json", False)
        if as_json:
            click.echo(format_json(status_info))
            return

        summary = status_info.get("summary", {})
        tasks = status_info.get("tasks", {})

        lines = [
            "=" * 60,
            f" EXECUTION INSPECTION: {project_id}",
            "=" * 60,
            f" Status:             [{summary.get('status')}]",
            f" Active Version:     v{summary.get('active_graph_version')}",
            f" Tasks Total:        {summary.get('tasks_total')}",
            f" Tasks Completed:    {summary.get('tasks_completed')}",
            f" Tasks Failed:       {summary.get('tasks_failed')}",
            f" Tasks Paused:       {summary.get('tasks_paused')}",
        ]

        latest_doc = status_info.get("latest_documentation_audit")
        if latest_doc:
            doc_status_str = "VALID (Clean)" if latest_doc.get("is_valid") else f"INVALID ({latest_doc.get('errors_count')} errors)"
            lines.append(f" Living Docs Status: {doc_status_str}")

        lines.extend([
            "-" * 60,
            " Task States Breakdown:",
        ])

        for tid, tinfo in sorted(tasks.items()):
            if task_id and tid != task_id:
                continue
            verif_str = f" (Verification: {tinfo.get('verification_status')})" if tinfo.get('verification_status') else ""
            disc_str = f" [Discovered: depth {tinfo.get('discovery_depth')}]" if tinfo.get("discovery_depth", 0) > 0 else ""
            lines.append(f"   - [{tid}] {tinfo.get('title')}: [{tinfo.get('status')}]{verif_str}{disc_str}")
            task_fails = tinfo.get("failures", [])
            if (failures or task_id) and task_fails:
                for f in task_fails:
                    diag = f.get("diagnostic", {})
                    lines.append(f"     * [Attempt {f.get('attempt_number')}] Class: [{f.get('failure_class')}] Status: [{f.get('remediation_status')}]")
                    lines.append(f"       Error:   {diag.get('error_type')}: {diag.get('error_message')}")
                    if diag.get("failed_test_name"):
                        lines.append(f"       Test:    {diag.get('failed_test_name')}")
                    if diag.get("suspect_files"):
                        lines.append(f"       Files:   {', '.join(diag.get('suspect_files'))}")

        lines.append("=" * 60)
        click.echo("\n".join(lines))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# -----------------------------------------------------------------------------
# Phase 3: Dynamic Task Discovery Commands: discoveries
# -----------------------------------------------------------------------------

@cli.command(name="discoveries")
@click.argument("project_id")
@click.option("--version", type=int, default=None, help="Graph version to inspect.")
@click.pass_context
def discoveries_command(ctx: click.Context, project_id: str, version: int | None):
    """Displays dynamic task discovery audit history for a project."""
    try:
        service = _get_service_from_ctx(ctx)
        records = service.get_project_discoveries(project_id=project_id, version=version)
        click.echo(format_project_discoveries(records, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# -----------------------------------------------------------------------------
# Phase 4: Execution Economics Commands: economics
# -----------------------------------------------------------------------------

@cli.group(name="economics")
def economics_group():
    """Execution economics, spend tracking, and budget control commands."""
    pass


@economics_group.command(name="status")
@click.argument("project_id")
@click.option("--version", type=int, default=None, help="Graph version to inspect.")
@click.pass_context
def economics_status(ctx: click.Context, project_id: str, version: int | None):
    """Displays project execution spend, token consumption, and budget status."""
    try:
        service = _get_service_from_ctx(ctx)
        econ_data = service.get_project_economics(project_id=project_id, graph_version=version)
        click.echo(format_economics_summary(econ_data, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@economics_group.command(name="mutate-limit")
@click.argument("project_id")
@click.option("--operator", "operator_id", required=True, help="Operator identifier authorizing this mutation.")
@click.option("--max-spend", "max_spend", type=float, required=True, help="New maximum model spend limit in USD.")
@click.option("--max-tokens", "max_tokens", type=int, default=None, help="New maximum token limit.")
@click.option("--reason", "reason", required=True, help="Mandatory business justification for budget limit change.")
@click.pass_context
def economics_mutate_limit(
    ctx: click.Context,
    project_id: str,
    operator_id: str,
    max_spend: float,
    max_tokens: int | None,
    reason: str,
):
    """Mutates spend and token limits for a project with operator audit trail."""
    try:
        service = _get_service_from_ctx(ctx)
        mutation = service.mutate_budget_limit(
            project_id=project_id,
            operator_id=operator_id,
            new_max_spend_usd=max_spend,
            new_max_tokens=max_tokens,
            reason=reason,
        )
        click.echo(format_budget_mutation(mutation, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# -----------------------------------------------------------------------------
# Phase 4: Model Routing Commands: routing
# -----------------------------------------------------------------------------

@cli.group(name="routing")
def routing_group():
    """Model routing inspection, policy evaluation, and testing commands."""
    pass


@routing_group.command(name="status")
@click.argument("project_id")
@click.option("--version", type=int, default=None, help="Graph version to inspect.")
@click.pass_context
def routing_status(ctx: click.Context, project_id: str, version: int | None):
    """Displays immutable audit log of model routing decisions for a project."""
    try:
        service = _get_service_from_ctx(ctx)
        decisions = service.get_routing_history(project_id=project_id, graph_version=version)
        click.echo(format_routing_decisions(decisions, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@routing_group.command(name="test")
@click.option("--title", required=True, help="Task title to classify and route.")
@click.option("--desc", "description", default="", help="Task description details.")
@click.pass_context
def routing_test(ctx: click.Context, title: str, description: str):
    """Tests deterministic category classification and model routing policy."""
    try:
        from src.tasks.models import Task, TaskPriority
        from src.routing.router import ModelRouter
        service = _get_service_from_ctx(ctx)
        synthetic_task = Task(
            id="TEST-TASK-0",
            title=title,
            description=description,
            priority=TaskPriority.MEDIUM,
            project_id="test-routing-project",
            graph_version=1,
        )
        if not service.model_router:
            # Fallback router instantiation if needed
            from src.routing.policy import RoutingPolicyRegistry, build_canonical_v1_policy
            policy_reg = RoutingPolicyRegistry()
            policy_reg.register_policy(build_canonical_v1_policy())
            service.model_router = ModelRouter(
                repository=service.repository,
                policy_registry=policy_reg,
            )
        decision = service.model_router.route_task(synthetic_task, run_id="TEST-RUN-CLI", persist=False)
        click.echo(format_routing_test_result(decision, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@routing_group.command(name="dynamic-test")
@click.option("--title", required=True, help="Task title to score across candidate models.")
@click.option("--desc", "description", default="", help="Task description details.")
@click.pass_context
def routing_dynamic_test(ctx: click.Context, title: str, description: str):
    """Evaluates DynamicModelRouter complexity scoring and candidate selection."""
    try:
        from src.tasks.models import Task, TaskPriority
        from src.routing.dynamic_router import DynamicModelRouter
        from src.routing.policy import RoutingPolicyRegistry, build_canonical_v1_policy

        service = _get_service_from_ctx(ctx)
        policy_reg = service.model_router.policy_registry if service.model_router else RoutingPolicyRegistry()
        if not service.model_router:
            policy_reg.register_policy(build_canonical_v1_policy())

        dyn_router = DynamicModelRouter(repository=service.repository, policy_registry=policy_reg)
        synthetic_task = Task(
            id="TEST-DYN-0",
            title=title,
            description=description,
            priority=TaskPriority.MEDIUM,
            project_id="test-routing-project",
            graph_version=1,
        )
        decision = dyn_router.route_task(synthetic_task, run_id="TEST-DYN-CLI")
        if ctx.obj.get("as_json", False):
            click.echo(format_json(decision))
        else:
            click.echo(
                f"Dynamic Route: {decision.selected_provider}/{decision.selected_model} "
                f"(Complexity: {decision.complexity_tier} [{decision.complexity_score:.2f}], "
                f"Category: {decision.category}, Risk: {decision.risk_level}, Circuit: {decision.circuit_breaker_status})"
            )
            click.echo(f"Reason: {decision.decision_reason}")
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# -----------------------------------------------------------------------------
# Phase 4: Execution Intelligence Commands: intelligence
# -----------------------------------------------------------------------------

@cli.group(name="intelligence")
def intelligence_group():
    """Execution intelligence, reliability analysis, and optimization commands."""
    pass


@intelligence_group.command(name="report")
@click.argument("project_id")
@click.option("--version", type=int, default=None, help="Graph version to analyze.")
@click.option("--min-obs", "min_observations", type=int, default=3, help="Minimum observations required for analytical confidence.")
@click.option("--policy-version", "policy_version", default=None, help="Analysis policy version.")
@click.pass_context
def intelligence_report(ctx: click.Context, project_id: str, version: int | None, min_observations: int, policy_version: str | None):
    """Generates execution intelligence, provider reliability stats, and advisory recommendations."""
    try:
        service = _get_service_from_ctx(ctx)
        report = service.get_execution_intelligence(
            project_id=project_id,
            graph_version=version,
            min_observations=min_observations,
            analysis_policy_version=policy_version,
        )
        click.echo(format_intelligence_report(report, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# -----------------------------------------------------------------------------
# Phase 5: Constitution & Compliance Commands: constitution
# -----------------------------------------------------------------------------

@cli.group(name="constitution")
def constitution_group():
    """Constitution inspection, hierarchical rule verification, and compliance audit."""
    pass


@constitution_group.command(name="show")
@click.argument("project_id")
@click.pass_context
def constitution_show(ctx: click.Context, project_id: str):
    """Displays the effective Constitution specification and operational policies for a project."""
    try:
        service = _get_service_from_ctx(ctx)
        spec = service.get_effective_constitution(project_id=project_id)
        click.echo(format_constitution_spec(spec, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@constitution_group.command(name="audit")
@click.argument("project_id")
@click.pass_context
def constitution_audit(ctx: click.Context, project_id: str):
    """Performs a comprehensive structural and hierarchical compliance audit on project constitution."""
    try:
        service = _get_service_from_ctx(ctx)
        report = service.audit_project_constitution(project_id=project_id)
        click.echo(format_constitution_audit(report, as_json=ctx.obj.get("as_json", False)))
        if not report.get("is_compliant", False):
            sys.exit(2)
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# -----------------------------------------------------------------------------
# Phase 6: Living Documentation Commands: doc
# -----------------------------------------------------------------------------

@cli.group(name="doc")
def doc_group():
    """Living documentation inspection, ground-truth auditing, and scaffolding commands."""
    pass


@doc_group.command(name="audit")
@click.argument("project_id")
@click.option("--version", type=int, default=None, help="Graph version to audit.")
@click.option("--workspace", default=None, help="Optional workspace path override.")
@click.option("--execute-snippets/--no-execute-snippets", default=False, help="Execute safe command snippets via VerificationEngine.")
@click.pass_context
def doc_audit(ctx: click.Context, project_id: str, version: int | None, workspace: str | None, execute_snippets: bool):
    """Audits workspace documentation against codebase ground truth and records report."""
    try:
        service = _get_service_from_ctx(ctx)
        report = service.audit_documentation(
            project_id=project_id,
            version=version,
            workspace_path=workspace,
            execute_snippets=execute_snippets,
        )
        click.echo(format_documentation_audit(report, as_json=ctx.obj.get("as_json", False)))
        if not report.is_valid:
            sys.exit(2)
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@doc_group.command(name="scaffold")
@click.argument("project_id")
@click.option(
    "--class",
    "doc_class",
    type=click.Choice(["README", "ARCHITECTURE", "API_REFERENCE", "CONFIGURATION"], case_sensitive=False),
    default="README",
    help="Documentation artifact class to scaffold.",
)
@click.option("--workspace", default=None, help="Optional workspace path override.")
@click.option("--output", "output_path", default=None, help="Optional file path to write generated scaffold.")
@click.pass_context
def doc_scaffold(ctx: click.Context, project_id: str, doc_class: str, workspace: str | None, output_path: str | None):
    """Generates a ground-truth derived documentation scaffold from inspected workspace."""
    try:
        service = _get_service_from_ctx(ctx)
        scaffold_text = service.generate_documentation_scaffold(
            project_id=project_id,
            doc_class=doc_class.upper(),
            workspace_path=workspace,
        )
        if output_path:
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(scaffold_text)
            click.secho(f"Scaffold generated and written to '{output_path}'.", fg="green")
        else:
            click.echo(format_documentation_scaffold(scaffold_text, doc_class=doc_class.upper(), as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@doc_group.command(name="status")
@click.argument("project_id")
@click.option("--version", type=int, default=None, help="Graph version to inspect.")
@click.pass_context
def doc_status(ctx: click.Context, project_id: str, version: int | None):
    """Retrieves the latest documentation ground-truth audit for a project."""
    try:
        service = _get_service_from_ctx(ctx)
        report = service.get_latest_documentation_audit(project_id=project_id, version=version)
        if not report:
            click.echo("No documentation audits found for this project.")
            return
        click.echo(format_documentation_audit(report, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@doc_group.command(name="history")
@click.argument("project_id")
@click.option("--version", type=int, default=None, help="Graph version to inspect.")
@click.pass_context
def doc_history(ctx: click.Context, project_id: str, version: int | None):
    """Displays historical documentation audits for a project."""
    try:
        service = _get_service_from_ctx(ctx)
        audits = service.get_documentation_audits(project_id=project_id, version=version)
        click.echo(format_documentation_audits_history(audits, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@doc_group.command(name="verify")
@click.argument("project_id")
@click.option("--version", type=int, default=None, help="Graph version to audit.")
@click.option("--workspace", default=None, help="Optional workspace path override.")
@click.option("--execute-snippets/--no-execute-snippets", default=False, help="Execute safe command snippets via VerificationEngine.")
@click.pass_context
def doc_verify(ctx: click.Context, project_id: str, version: int | None, workspace: str | None, execute_snippets: bool):
    """Alias for doc audit."""
    ctx.forward(doc_audit)


@doc_group.command(name="release-gate")
@click.argument("project_id")
@click.option("--version", type=int, default=None, help="Graph version to audit.")
@click.option("--workspace", default=None, help="Optional workspace path override.")
@click.pass_context
def doc_release_gate(ctx: click.Context, project_id: str, version: int | None, workspace: str | None):
    """Evaluates multi-artifact release verification gate audit before release authorization."""
    try:
        service = _get_service_from_ctx(ctx)
        report = service.verify_release_gate(
            project_id=project_id,
            version=version,
            workspace_path=workspace,
        )
        click.echo(format_release_gate_report(report, as_json=ctx.obj.get("as_json", False)))
        if report.status.value != "PASS":
            sys.exit(1)
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@doc_group.command(name="doctest")
@click.argument("target_path", default=".")
@click.option("--timeout", type=float, default=5.0, help="Per-snippet execution timeout in seconds.")
@click.pass_context
def doc_doctest(ctx: click.Context, target_path: str, timeout: float):
    """Extracts and executes Python snippets from Markdown documentation in a secret-sanitized sandbox."""
    try:
        from pathlib import Path
        from src.documentation.doctest_runner import SandboxedDocTestRunner

        target = Path(target_path).resolve()
        ws_root = target if target.is_dir() else target.parent
        runner = SandboxedDocTestRunner(execution_timeout_seconds=timeout, workspace_root=ws_root)
        if target.is_file():
            md_files = [target]
        else:
            md_files = [
                p for p in sorted(ws_root.rglob("*.md"))
                if not any(
                    part.startswith(".") or part in ("node_modules", "venv", "scratch", "__pycache__")
                    for part in p.relative_to(ws_root).parts
                )
            ]

        all_results = []
        total_snippets = 0
        passed_count = 0
        failed_count = 0
        for md_file in md_files:
            rep = runner.run_file(md_file)
            total_snippets += rep.total_snippets
            passed_count += rep.passed_count
            failed_count += rep.failed_count
            all_results.extend(rep.to_dict()["results"])

        summary = {
            "files_scanned": len(md_files),
            "total_snippets": total_snippets,
            "passed_count": passed_count,
            "failed_count": failed_count,
            "is_successful": failed_count == 0,
            "results": all_results,
        }
        if ctx.obj.get("as_json", False):
            click.echo(format_json(summary))
        else:
            click.echo(f"DocTest Summary: {passed_count}/{total_snippets} snippets passed across {len(md_files)} files.")
            for r in all_results:
                if not r["passed"]:
                    snip = r["snippet"]
                    click.secho(f"  FAIL {snip['file_path']}:{snip['line_number']} -> {r['error']}", fg="red")
        if failed_count > 0:
            sys.exit(2)
    except Exception as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# Register `docs` group as an alias for `doc`
cli.add_command(doc_group, name="docs")


# =============================================================================
# BENCHMARK COMMAND GROUP (TASK-7.1)
# =============================================================================

@cli.group(name="benchmark")
def benchmark_group():
    """Auxiliary reasoning offline benchmarking and scorecard commands."""
    pass


@benchmark_group.command(name="run")
@click.option("--project-id", required=True, help="Valid project ID for benchmark execution.")
@click.option("--provider", required=True, help="Target model provider (e.g. ollama, mock, google, anthropic).")
@click.option("--model", required=True, help="Target model identifier.")
@click.option("--category", default=None, help="Optional category filter (e.g. LOG_COMPRESSION, EXTRACTION_SUMMARY, DIAGNOSTIC_ANALYSIS).")
@click.option("--dataset-version", default="v1.0.0", help="Benchmark dataset version (default: v1.0.0).")
@click.option("--pricing-version", default="v1.0.0", help="Pricing schedule version (default: v1.0.0).")
@click.option("--artifacts-dir", default=".agent/benchmarks", help="Output directory for immutable scorecards.")
@click.pass_context
def benchmark_run(
    ctx: click.Context,
    project_id: str,
    provider: str,
    model: str,
    category: str | None,
    dataset_version: str,
    pricing_version: str,
    artifacts_dir: str,
):
    """Executes the offline benchmark suite sequentially and outputs scorecard."""
    try:
        service = _get_service_from_ctx(ctx)
        scorecard = asyncio.run(
            service.run_benchmark(
                project_id=project_id,
                provider=provider,
                model=model,
                category=category,
                dataset_version=dataset_version,
                pricing_schedule_version=pricing_version,
                artifacts_dir=artifacts_dir,
            )
        )
        click.echo(format_benchmark_scorecard(scorecard, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@benchmark_group.command(name="list")
@click.option("--artifacts-dir", default=".agent/benchmarks", help="Directory containing scorecards.")
@click.pass_context
def benchmark_list(ctx: click.Context, artifacts_dir: str):
    """Lists all persisted benchmark scorecards."""
    try:
        service = _get_service_from_ctx(ctx)
        scorecards = service.list_benchmark_scorecards(artifacts_dir=artifacts_dir)
        click.echo(format_benchmark_list(scorecards, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@benchmark_group.command(name="show")
@click.argument("scorecard_id")
@click.option("--artifacts-dir", default=".agent/benchmarks", help="Directory containing scorecards.")
@click.pass_context
def benchmark_show(ctx: click.Context, scorecard_id: str, artifacts_dir: str):
    """Displays a specific benchmark scorecard."""
    try:
        service = _get_service_from_ctx(ctx)
        scorecard = service.get_benchmark_scorecard(scorecard_id, artifacts_dir=artifacts_dir)
        if not scorecard:
            click.secho(f"Scorecard '{scorecard_id}' not found in {artifacts_dir}.", fg="red", err=True)
            sys.exit(1)
        click.echo(format_benchmark_scorecard(scorecard, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# =============================================================================
# POLICY GOVERNANCE COMMAND GROUP (TASK-7.2)
# =============================================================================

@cli.group(name="policy")
def policy_group():
    """Routing policy governance, proposal review, human approval, and activation commands."""
    pass


@policy_group.command(name="check")
@click.option("--scorecard", "scorecard_ids", multiple=True, required=True, help="Benchmark scorecard IDs to evaluate.")
@click.option("--artifacts-dir", default=".agent/benchmarks", help="Directory containing scorecards.")
@click.pass_context
def policy_check(ctx: click.Context, scorecard_ids: tuple[str, ...], artifacts_dir: str):
    """Evaluates benchmark scorecards against promotion criteria without mutating state (READ-ONLY)."""
    try:
        service = _get_service_from_ctx(ctx)
        verdicts = service.check_policy_evidence(
            scorecard_ids=list(scorecard_ids),
            artifacts_dir=artifacts_dir,
        )
        click.echo(format_governance_verdicts(verdicts, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@policy_group.command(name="propose")
@click.option("--scorecard", "scorecard_ids", multiple=True, required=True, help="Benchmark scorecard IDs providing evidence.")
@click.option("-r", "--rationale", required=True, help="Explicit human/governance justification rationale.")
@click.option("--target-version", default=None, help="Optional target semver string (e.g. v1.1.0).")
@click.option("--artifacts-dir", default=".agent/benchmarks", help="Directory containing scorecards.")
@click.pass_context
def policy_propose(ctx: click.Context, scorecard_ids: tuple[str, ...], rationale: str, target_version: str | None, artifacts_dir: str):
    """Generates an immutable PolicyProposal from benchmark evidence (MUTATING)."""
    try:
        service = _get_service_from_ctx(ctx)
        proposal = service.propose_policy(
            scorecard_ids=list(scorecard_ids),
            rationale=rationale,
            target_version=target_version,
            artifacts_dir=artifacts_dir,
        )
        click.echo(format_policy_proposal(proposal, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@policy_group.command(name="review")
@click.argument("proposal_id")
@click.pass_context
def policy_review(ctx: click.Context, proposal_id: str):
    """Presents a policy proposal and its approval status (READ-ONLY)."""
    try:
        service = _get_service_from_ctx(ctx)
        presentation = service.review_policy_proposal(proposal_id)
        click.echo(format_policy_presentation(presentation, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@policy_group.command(name="approve")
@click.argument("proposal_id")
@click.option("--expected-hash", required=True, help="Expected cryptographic proposal_hash.")
@click.option("-r", "--reason", default="", help="Optional approval rationale.")
@click.option("--reviewer", default=None, help="Operator identifier override.")
@click.pass_context
def policy_approve(ctx: click.Context, proposal_id: str, expected_hash: str, reason: str, reviewer: str | None):
    """Records human operator approval for a proposal (MUTATING)."""
    try:
        service = _get_service_from_ctx(ctx, reviewer_name=reviewer)
        event = service.approve_policy_proposal(
            proposal_id=proposal_id,
            expected_hash=expected_hash,
            reason=reason,
        )
        click.echo(format_policy_approval_event(event, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@policy_group.command(name="reject")
@click.argument("proposal_id")
@click.option("--expected-hash", required=True, help="Expected cryptographic proposal_hash.")
@click.option("-r", "--reason", required=True, help="Mandatory rejection rationale.")
@click.option("--reviewer", default=None, help="Operator identifier override.")
@click.pass_context
def policy_reject(ctx: click.Context, proposal_id: str, expected_hash: str, reason: str, reviewer: str | None):
    """Records human operator rejection for a proposal (MUTATING)."""
    try:
        service = _get_service_from_ctx(ctx, reviewer_name=reviewer)
        event = service.reject_policy_proposal(
            proposal_id=proposal_id,
            expected_hash=expected_hash,
            reason=reason,
        )
        click.echo(format_policy_approval_event(event, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@policy_group.command(name="request-changes")
@click.argument("proposal_id")
@click.option("--expected-hash", required=True, help="Expected cryptographic proposal_hash.")
@click.option("-r", "--reason", required=True, help="Mandatory change request notes.")
@click.option("--reviewer", default=None, help="Operator identifier override.")
@click.pass_context
def policy_request_changes(ctx: click.Context, proposal_id: str, expected_hash: str, reason: str, reviewer: str | None):
    """Records change request notes for a proposal (MUTATING)."""
    try:
        service = _get_service_from_ctx(ctx, reviewer_name=reviewer)
        event = service.request_policy_changes(
            proposal_id=proposal_id,
            expected_hash=expected_hash,
            reason=reason,
        )
        click.echo(format_policy_approval_event(event, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@policy_group.command(name="activate")
@click.argument("proposal_id")
@click.option("--expected-hash", required=True, help="Expected cryptographic proposal_hash.")
@click.pass_context
def policy_activate(ctx: click.Context, proposal_id: str, expected_hash: str):
    """Compiles policy version and atomically updates active policy pointer (MUTATING)."""
    try:
        service = _get_service_from_ctx(ctx)
        compiled_policy, policy_hash = service.activate_policy(
            proposal_id=proposal_id,
            expected_hash=expected_hash,
        )
        state = service.get_active_policy_state()
        click.echo(format_active_policy_state(state, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@policy_group.command(name="rollback")
@click.option("--target-version", required=True, help="Target policy version to roll back to.")
@click.option("-r", "--reason", required=True, help="Mandatory rollback justification rationale.")
@click.option("--reviewer", default=None, help="Operator identifier override.")
@click.pass_context
def policy_rollback(ctx: click.Context, target_version: str, reason: str, reviewer: str | None):
    """Atomically rolls back active policy pointer to target version (MUTATING)."""
    try:
        service = _get_service_from_ctx(ctx, reviewer_name=reviewer)
        service.rollback_policy(target_version=target_version, reason=reason)
        state = service.get_active_policy_state()
        click.echo(format_active_policy_state(state, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@policy_group.command(name="status")
@click.pass_context
def policy_status(ctx: click.Context):
    """Displays current active routing policy pointer and history (READ-ONLY)."""
    try:
        service = _get_service_from_ctx(ctx)
        state = service.get_active_policy_state()
        click.echo(format_active_policy_state(state, as_json=ctx.obj.get("as_json", False)))
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


# Register `policies` group as an alias for `policy`
cli.add_command(policy_group, name="policies")


@cli.command(name="ui")
@click.option("--host", default="127.0.0.1", show_default=True, help="Host interface to bind (loopback by default).")
@click.option("--port", default=8420, show_default=True, type=int, help="Port number to serve the Control-Plane UI.")
@click.option("--env-file", default=".env", show_default=True, help="Path to the environment file managed by Settings.")
@click.option("--no-open", is_flag=True, help="Do not automatically open the browser tab on startup.")
@click.option("--allow-remote", is_flag=True, help="Allow non-loopback network binding (requires --auth-token).")
@click.option("--auth-token", default=None, envvar="AEO_UI_TOKEN", help="Bearer token required when --allow-remote is set.")
@click.option("--dev-cors", is_flag=True, help="Enable Vite dev server CORS headers on localhost:5173.")
@click.pass_context
def ui_command(
    ctx: click.Context,
    host: str,
    port: int,
    env_file: str,
    no_open: bool,
    allow_remote: bool,
    auth_token: str | None,
    dev_cors: bool,
):
    """Starts the local AEO Control-Plane Workbench web server and UI."""
    try:
        import threading
        import webbrowser
        import uvicorn
        from src.ui_server.app import _is_loopback_host, create_ui_app
    except ImportError as err:
        click.secho(
            f"Error: UI server dependencies are missing ({err}). Install fastapi and uvicorn (`pip install '.[ui]'`).",
            fg="red",
            err=True,
        )
        sys.exit(1)

    if not _is_loopback_host(host) and not allow_remote:
        click.secho(
            "Error: Binding to non-loopback hosts requires --allow-remote and --auth-token.",
            fg="red",
            err=True,
        )
        sys.exit(1)

    db_path = (ctx.obj or {}).get("db_path")
    try:
        app = create_ui_app(
            db_path=db_path,
            env_path=env_file,
            allow_remote=allow_remote,
            auth_token=auth_token,
            dev_cors=dev_cors,
        )
    except ValueError as err:
        click.secho(f"Error: {err}", fg="red", err=True)
        sys.exit(1)

    url = f"http://{host}:{port}"
    click.echo(f"AEO Control-Plane Workbench listening at {url}")
    if not no_open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    uvicorn.run(app, host=host, port=port, log_level="info")


@cli.command(name="retry")
@click.argument("project_id")
@click.argument("task_id")
@click.option("--hint", default=None, help="Optional operator guidance hint injected into retry prompt.")
@click.option("--cmd", "override_cmd", default=None, help="Optional verification command override.")
@click.option("--workspace", default=None, help="Workspace directory override.")
@click.pass_context
def retry_task_command(
    ctx: click.Context,
    project_id: str,
    task_id: str,
    hint: str | None,
    override_cmd: str | None,
    workspace: str | None,
):
    """Retries a single task in place with optional guidance hint."""
    try:
        service = _get_service_from_ctx(ctx)
        task = asyncio.run(
            service.retry_task(
                project_id=project_id,
                task_id=task_id,
                hint=hint,
                override_verification_cmd=override_cmd,
                workspace_path=workspace,
            )
        )
        payload = {
            "project_id": project_id,
            "task_id": task.id,
            "status": task.status.value,
            "attempt_count": task.attempt_count,
        }
        if ctx.obj.get("as_json", False):
            click.echo(json.dumps(payload, indent=2))
        else:
            click.echo(f"Task {task.id} retry finished -> status={task.status.value} (attempts={task.attempt_count})")
    except (ServiceError, ValueError, Exception) as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@cli.group(name="mcp")
def mcp_group():
    """Model Context Protocol (MCP) stdio bridge commands."""
    pass


@mcp_group.command(name="serve")
@click.pass_context
def mcp_serve(ctx: click.Context):
    """Starts the AEO MCP stdio JSON-RPC 2.0 server."""
    from src.mcp_bridge.server import serve_mcp_stdio

    serve_mcp_stdio(db_path=(ctx.obj or {}).get("db_path"))


@cli.group(name="worker")
def worker_group():
    """Distributed worker node management commands."""
    pass


@worker_group.command(name="join")
@click.option("--control-plane", required=True, help="Control-plane mTLS endpoint (host:port).")
@click.option("--ca-cert", envvar="AEO_MTLS_CA_CERT", required=True, help="Path to cluster CA certificate PEM.")
@click.option("--client-cert", envvar="AEO_MTLS_CLIENT_CERT", required=True, help="Path to worker client certificate PEM.")
@click.option("--client-key", envvar="AEO_MTLS_CLIENT_KEY", required=True, help="Path to worker client private key PEM.")
@click.option("--node-id", default=None, help="Optional stable worker node identifier.")
@click.option("--sandbox-mode", default="worktree_local", show_default=True, help="Worker sandbox mode (worktree_local|docker_container|qemu_whpx).")
@click.option("--heartbeat-interval", type=float, default=5.0, show_default=True, help="Heartbeat interval in seconds.")
def worker_join(
    control_plane: str,
    ca_cert: str,
    client_cert: str,
    client_key: str,
    node_id: str | None,
    sandbox_mode: str,
    heartbeat_interval: float,
):
    """Joins a distributed AEO control-plane cluster over mutual TLS."""
    from src.distributed.worker_daemon import WorkerDaemon

    if ":" not in control_plane:
        click.secho("Error: --control-plane must be formatted as host:port.", fg="red", err=True)
        sys.exit(1)
    host, port_str = control_plane.rsplit(":", 1)
    try:
        port = int(port_str)
    except ValueError:
        click.secho(f"Error: Invalid port '{port_str}'.", fg="red", err=True)
        sys.exit(1)

    daemon = WorkerDaemon(
        control_plane_host=host.strip(),
        control_plane_port=port,
        ca_cert_path=ca_cert,
        client_cert_path=client_cert,
        client_key_path=client_key,
        node_id=node_id,
        heartbeat_interval=heartbeat_interval,
        sandbox_mode=sandbox_mode,
    )
    click.echo(f"Worker '{daemon.node_id}' joining control plane at {host}:{port} via mTLS...")
    try:
        daemon.run_forever()
    except KeyboardInterrupt:
        daemon.stop()
        click.echo("Worker daemon stopped.")


def main():
    """Main entrypoint for setuptools / poetry console script."""
    cli(obj={})


if __name__ == "__main__":
    main()




