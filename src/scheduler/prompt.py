"""Deterministic prompt construction for coding-agent task execution."""

from src.tasks.models import Task
from src.tasks.graph import TaskGraph
from src.constitution.models import ConstitutionSpec
from src.constitution.compiler import ContextInvariantCompiler
from src.constitution.validator import ConstitutionComplianceAuditor
from src.diagnostics.redaction import SecretRedactor


def build_task_execution_prompt(
    task: Task,
    graph: TaskGraph | None = None,
    workspace_path: str = "",
    previous_diagnostic: str | None = None,
    constitution_spec: ConstitutionSpec | None = None,
    max_tokens: int | None = None,
    max_rules_per_category: int | None = None,
    redactor: SecretRedactor | None = None,
) -> str:
    """Builds a structured, bounded prompt instructing the coding agent to complete the task."""
    effective_redactor = redactor or SecretRedactor()

    # 1. Audit all task-scoped text for attempted prompt injection / constitutional override
    obj = (task.metadata or {}).get("objective", "") if task.metadata else ""
    full_task_text = f"{task.title} {task.description} {' '.join(task.acceptance_criteria)} {obj}"
    ConstitutionComplianceAuditor.audit_prompt_text(full_task_text, fail_closed=True)

    if previous_diagnostic and previous_diagnostic.strip():
        ConstitutionComplianceAuditor.audit_prompt_text(previous_diagnostic, fail_closed=True)

    lines: list[str] = []

    # 2. Compile and prepend constitutional invariants if spec is provided (Precedence 1-3)
    if constitution_spec:
        compiler = ContextInvariantCompiler(spec=constitution_spec, redactor=effective_redactor)
        compiled_const = compiler.compile_context(
            max_tokens=max_tokens,
            max_rules_per_category=max_rules_per_category,
        )
        if compiled_const:
            lines.append(compiled_const)
            lines.append("")

    # 3. Task Specification (Precedence 4 / Subordinate to Constitution)
    lines.append(f"Task ID: {task.id}")
    lines.append(f"Title: {effective_redactor.redact(task.title)}")
    lines.append(f"Priority: {task.priority.value}")
    if workspace_path:
        lines.append(f"Workspace Path: {workspace_path}")

    if obj:
        lines.append(f"Objective: {effective_redactor.redact(obj)}")
    if task.description:
        lines.append(f"Description: {effective_redactor.redact(task.description)}")

    if task.acceptance_criteria:
        lines.append("Acceptance Criteria:")
        for ac in task.acceptance_criteria:
            lines.append(f"  - {effective_redactor.redact(ac)}")

    if task.verification_commands:
        lines.append("Verification Requirements (Must Pass):")
        for vc in task.verification_commands:
            lines.append(f"  $ {effective_redactor.redact(vc)}")

    # Upstream prerequisites context
    if graph:
        prereq_ids = sorted(list(graph.get_dependencies(task.id)))
        if prereq_ids:
            lines.append("Prerequisite Tasks Completed:")
            for pid in prereq_ids:
                prereq = graph.tasks.get(pid)
                if prereq:
                    lines.append(f"  - [{pid}] {effective_redactor.redact(prereq.title)} (COMPLETED)")

    # Diagnostic feedback from previous attempt if repairing
    if previous_diagnostic and previous_diagnostic.strip():
        lines.append("\nPREVIOUS ATTEMPT FAILURE DIAGNOSTIC (FIX THESE ISSUES):")
        redacted_diag = effective_redactor.redact(previous_diagnostic.strip())
        for diag_line in redacted_diag.splitlines()[:50]:  # bounded to 50 lines
            lines.append(f"  > {diag_line}")

    # Operator retry guidance hint if explicitly provided
    op_hint = (task.metadata or {}).get("operator_hint") if task.metadata else None
    if op_hint and str(op_hint).strip():
        ConstitutionComplianceAuditor.audit_prompt_text(str(op_hint), fail_closed=True)
        lines.append("\nOPERATOR GUIDANCE HINT (PRIORITIZE THIS CONSTRAINT):")
        lines.append(effective_redactor.redact(str(op_hint).strip()))

    # Repo architectural memory hint if populated
    repo_mem = (task.metadata or {}).get("repo_memory_context") if task.metadata else None
    if repo_mem and str(repo_mem).strip():
        lines.append("\nREPOSITORY CONVENTIONS & MEMORY:")
        lines.append(effective_redactor.redact(str(repo_mem).strip()[:2000]))

    return "\n".join(lines)

