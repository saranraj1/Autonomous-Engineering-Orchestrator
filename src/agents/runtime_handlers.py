"""Production Multi-Agent Role Handlers connecting MultiAgentChoreographer to live runtimes & verification."""

from __future__ import annotations

import ast
import asyncio
import json
import os
import subprocess
from typing import Any, Callable, Dict, List, Optional

from src.agents.artifacts import (
    ArchitectureSpecArtifact,
    BaseAgentArtifact,
    CodeImplementationArtifact,
    CritiqueArtifact,
    CritiqueIssue,
    DocumentationArtifact,
    TestPlanArtifact,
    VerificationArtifact,
)
from src.agents.choreography import MultiAgentChoreographer
from src.agents.roles import AgentRole
from src.constitution.validator import ConstitutionComplianceAuditor
from src.diagnostics.redaction import SecretRedactor
from src.observability.events import OrchestrationEvent, OrchestrationEventType, utc_now_iso
from src.policies.confinement import get_sanitized_git_env
from src.runtime.interface import AgentRuntime
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus


def select_execution_strategy(
    configured_strategy: str | None,
    complexity_tier: str | None = None,
    risk_level: str | None = None,
) -> str:
    """Resolves runtime execution mode ('single' or 'squad') from per-project preference."""
    strat = (configured_strategy or "single").strip().lower()
    if strat == "squad":
        return "squad"
    if strat == "adaptive":
        tier = (complexity_tier or "").upper()
        risk = (risk_level or "").upper()
        if tier in ("STANDARD", "COMPLEX", "CRITICAL") or risk == "HIGH_RISK":
            return "squad"
        return "single"
    return "single"


def _run_async_in_worker_thread(coro: Any) -> Any:
    """Safely runs an async coroutine from a synchronous RoleHandler callback."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _detect_public_api_changes(workspace_path: str, changed_files: List[str]) -> bool:
    """Detects deterministically whether AST public interfaces/CLI/config files changed."""
    if any(
        f.endswith((".env.example", "pyproject.toml"))
        or "cli/main.py" in f.replace("\\", "/")
        or "ui_server/app.py" in f.replace("\\", "/")
        for f in changed_files
    ):
        return True

    for rel in changed_files:
        if not rel.endswith(".py"):
            continue
        full = os.path.join(workspace_path, rel)
        if not os.path.isfile(full):
            continue
        try:
            with open(full, "r", encoding="utf-8", errors="ignore") as f:
                tree = ast.parse(f.read(), filename=rel)
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not node.name.startswith("_"):
                    return True
        except SyntaxError:
            continue
    return False


def _git_status_and_diff(workspace_path: str) -> tuple[List[str], str]:
    """Reads modified/untracked workspace files and git diff inside worktree safely."""
    env = get_sanitized_git_env()
    files: List[str] = []
    diff_text = ""
    if not os.path.isdir(workspace_path):
        return files, diff_text
    try:
        st = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=workspace_path,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        for line in st.stdout.splitlines():
            if len(line) > 3:
                path_part = line[3:].strip().split(" -> ")[-1]
                if not path_part.startswith(".aeo"):
                    files.append(path_part)
        df = subprocess.run(
            ["git", "diff", "HEAD"],
            cwd=workspace_path,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        diff_text = df.stdout
    except Exception:
        pass
    return files, SecretRedactor.redact(diff_text)


def build_live_role_handlers(
    runtime: AgentRuntime,
    verification_engine: VerificationEngine,
    workspace_path: str,
    verification_spec: VerificationSpec,
    base_prompt: str,
    event_emitter: Optional[Callable[[OrchestrationEventType, str, dict[str, Any]], None]] = None,
    task_id: str = "",
    run_id: str = "",
    container_runner: Any | None = None,
) -> MultiAgentChoreographer:
    """Builds a MultiAgentChoreographer backed by live runtime & deterministic verification handlers."""
    choreographer = MultiAgentChoreographer(max_critique_rounds=2, max_turns=20)
    has_synthesized_tests = False

    def _emit_role(role: AgentRole, stage: str, detail: dict[str, Any]) -> None:
        if event_emitter:
            event_emitter(
                OrchestrationEventType.RUNTIME_EVENT,
                task_id,
                {"role": role.value, "stage": stage, "run_id": run_id, **detail},
            )

    def _handle_architect(ctx: Dict[str, Any], history: List[BaseAgentArtifact]) -> ArchitectureSpecArtifact:
        _emit_role(AgentRole.ARCHITECT, "started", {"title": ctx.get("task_title", "")})
        expected_files = list(ctx.get("expected_files") or [])
        spec_art = ArchitectureSpecArtifact(
            task_id=task_id,
            sender_role=AgentRole.ARCHITECT,
            target_role=AgentRole.VERIFIER,
            summary=f"Modular implementation contract for '{ctx.get('task_title', task_id)}' inside isolated worktree.",
            components=[{"name": ctx.get("task_title", task_id), "targets": expected_files}],
            interface_contracts=[{"target_files": expected_files or ["existing module layout"]}],
            security_constraints=[
                "Enforce workspace confinement; no secret leakage or unapproved path access.",
                f"Maintain passing verification: {', '.join(verification_spec.commands)}",
            ],
            file_targets=expected_files,
        )
        _emit_role(AgentRole.ARCHITECT, "completed", {"files_planned": len(expected_files)})
        return spec_art

    def _handle_verifier(ctx: Dict[str, Any], history: List[BaseAgentArtifact]) -> BaseAgentArtifact:
        nonlocal has_synthesized_tests
        if not has_synthesized_tests and "code_implementation" not in ctx:
            has_synthesized_tests = True
            _emit_role(AgentRole.VERIFIER, "tdd_plan", {"commands": list(verification_spec.commands)})
            return TestPlanArtifact(
                task_id=task_id,
                sender_role=AgentRole.VERIFIER,
                target_role=AgentRole.CODER,
                summary=f"Verification test plan with {len(verification_spec.commands)} command(s).",
                test_files=list(ctx.get("expected_files") or []),
                test_cases=[{"name": f"cmd_{i+1}", "target": cmd, "expected": "exit_code == 0"} for i, cmd in enumerate(verification_spec.commands)],
            )

        _emit_role(AgentRole.VERIFIER, "verifying_green", {"commands": list(verification_spec.commands)})
        import inspect

        verif_sig = inspect.signature(verification_engine.execute_verification)
        if "container_runner" in verif_sig.parameters and container_runner is not None:
            verif_coro = verification_engine.execute_verification(
                task_id=task_id,
                spec=verification_spec,
                workspace_boundary=workspace_path,
                run_id=run_id,
                container_runner=container_runner,
            )
        else:
            verif_coro = verification_engine.execute_verification(
                task_id=task_id,
                spec=verification_spec,
                workspace_boundary=workspace_path,
                run_id=run_id,
            )
        verif_res = _run_async_in_worker_thread(verif_coro)
        ctx["_latest_verification_result"] = verif_res
        passed_cmds = sum(1 for c in verif_res.command_results if c.exit_code == 0)
        failed_cmds = sum(1 for c in verif_res.command_results if c.exit_code != 0)
        out_log = "\n".join(f"$ {c.command} [exit={c.exit_code}]\n{c.stdout}\n{c.stderr}" for c in verif_res.command_results)
        _emit_role(
            AgentRole.VERIFIER,
            "completed",
            {"passed": verif_res.passed, "evidence_hash": verif_res.evidence_hash},
        )
        return VerificationArtifact(
            task_id=task_id,
            sender_role=AgentRole.VERIFIER,
            target_role=AgentRole.TECH_WRITER,
            summary=f"Verification status={verif_res.status.value} ({passed_cmds} passed, {failed_cmds} failed).",
            is_successful=verif_res.passed and verif_res.status == VerificationStatus.PASS,
            tests_passed=passed_cmds,
            tests_failed=failed_cmds,
            stdout_summary=SecretRedactor.redact(out_log[:4000]),
        )

    def _handle_coder(ctx: Dict[str, Any], history: List[BaseAgentArtifact]) -> CodeImplementationArtifact:
        _emit_role(AgentRole.CODER, "implementing", {"round": len([a for a in history if isinstance(a, CodeImplementationArtifact)]) + 1})
        prompt_parts = [base_prompt]
        arch = ctx.get("architecture_spec")
        if isinstance(arch, ArchitectureSpecArtifact):
            prompt_parts.append(f"\n[ARCHITECT CONTRACT]\n{arch.summary}\nConstraints: {'; '.join(arch.security_constraints)}")
        remediation = ctx.get("critique_remediation")
        if remediation:
            issues_txt = "\n".join(f"- [{i.severity}] {i.file_path}: {i.description}" for i in remediation)
            prompt_parts.append(f"\n[CRITIC REMEDIATION REQUIRED]\n{issues_txt}")

        composed_prompt = "\n".join(prompt_parts)
        runtime_res = _run_async_in_worker_thread(
            runtime.execute_task(
                prompt=composed_prompt,
                workspace_path=workspace_path,
                timeout_seconds=ctx.get("timeout_seconds"),
            )
        )
        ctx["_latest_runtime_result"] = runtime_res
        changed, diff_str = _git_status_and_diff(workspace_path)
        _emit_role(AgentRole.CODER, "completed", {"modified_files": changed, "tokens": runtime_res.total_tokens})
        return CodeImplementationArtifact(
            task_id=task_id,
            sender_role=AgentRole.CODER,
            target_role=AgentRole.CRITIC,
            summary=f"Applied workspace actions touching {len(changed)} file(s).",
            files_modified=changed,
            code_diffs={"git_diff": diff_str[:4000]} if diff_str else {},
            implementation_notes=SecretRedactor.redact((runtime_res.text_output or runtime_res.error_message or "")[:1000]),
        )

    def _handle_critic(ctx: Dict[str, Any], history: List[BaseAgentArtifact]) -> CritiqueArtifact:
        _emit_role(AgentRole.CRITIC, "auditing", {})
        changed, diff_str = _git_status_and_diff(workspace_path)
        issues: List[CritiqueIssue] = []

        # Deterministic safety & constitution scan on modified diff
        if diff_str and SecretRedactor.redact(diff_str) != diff_str:
            issues.append(
                CritiqueIssue(
                    severity="HIGH",
                    file_path=", ".join(changed) or "diff",
                    line_number=None,
                    description="Potential secret or credential pattern detected inside modified worktree diff.",
                    remediation_hint="Remove hardcoded credentials and read values safely via environment variables.",
                )
            )
        try:
            if diff_str:
                ConstitutionComplianceAuditor.audit_prompt_text(diff_str[:8000], fail_closed=True)
        except Exception as err:
            issues.append(
                CritiqueIssue(
                    severity="HIGH",
                    file_path="workspace",
                    line_number=None,
                    description=f"Constitution compliance breach detected: {err}",
                    remediation_hint="Remove disallowed patterns before verification.",
                )
            )

        approved = not any(i.severity in ("CRITICAL", "HIGH") for i in issues)
        _emit_role(AgentRole.CRITIC, "completed", {"approved": approved, "issues": len(issues)})
        return CritiqueArtifact(
            task_id=task_id,
            sender_role=AgentRole.CRITIC,
            target_role=AgentRole.VERIFIER,
            summary="Approved with 0 high/critical issues." if approved else f"Rejected ({len(issues)} issue(s)).",
            is_approved=approved,
            issues=issues,
            security_score=1.0 if approved else 0.0,
            rejection_reason=None if approved else issues[0].description,
        )

    def _handle_tech_writer(ctx: Dict[str, Any], history: List[BaseAgentArtifact]) -> DocumentationArtifact:
        changed, _ = _git_status_and_diff(workspace_path)
        needs_doc_sync = _detect_public_api_changes(workspace_path, changed)
        _emit_role(AgentRole.TECH_WRITER, "completed", {"public_api_changed": needs_doc_sync, "skipped": not needs_doc_sync})
        return DocumentationArtifact(
            task_id=task_id,
            sender_role=AgentRole.TECH_WRITER,
            target_role=AgentRole.ARCHITECT,
            summary="Public API/CLI changes flagged for LivingDocumentationEngine audit." if needs_doc_sync else "Internal change; doc update unnecessary.",
            docs_updated=[],
            symbols_documented=changed if needs_doc_sync else [],
        )

    choreographer.register_handler(AgentRole.ARCHITECT, _handle_architect)
    choreographer.register_handler(AgentRole.VERIFIER, _handle_verifier)
    choreographer.register_handler(AgentRole.CODER, _handle_coder)
    choreographer.register_handler(AgentRole.CRITIC, _handle_critic)
    choreographer.register_handler(AgentRole.TECH_WRITER, _handle_tech_writer)
    return choreographer
