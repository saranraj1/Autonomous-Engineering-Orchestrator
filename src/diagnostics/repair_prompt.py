"""Diagnostic-informed repair prompt synthesizer enforcing task preservation and safety constraints."""

from __future__ import annotations

from typing import Sequence, TYPE_CHECKING
from src.tasks.models import Task
from src.tasks.graph import TaskGraph
from src.diagnostics.models import FailureRecord
from src.constitution.validator import ConstitutionComplianceAuditor

if TYPE_CHECKING:
    from src.constitution.models import ConstitutionSpec




REPAIR_SAFETY_CONSTRAINTS = """
MANDATORY REPAIR CONSTRAINTS:
1. Fix only the specific root cause indicated by the diagnostic evidence.
2. Preserve all existing working code, tests, and module interfaces.
3. Do NOT weaken, bypass, or delete tests or assertion statements.
4. Do NOT modify task acceptance criteria or verification commands.
5. Do NOT bypass sandbox policies or security controls.
6. Do NOT rewrite unrelated files.
7. Run the required verification after applying your repair.
8. If diagnostic evidence is insufficient, do not guess; inspect the referenced files directly.
9. This is the FINAL bounded repair attempt (K_MAX=1). No subsequent automated repair will be granted.
""".strip()


class RepairPromptSynthesizer:
    """Synthesizes structured, diagnostic-informed repair instructions for retry attempts."""

    @classmethod
    def synthesize(
        cls,
        task: Task,
        graph: TaskGraph | None,
        workspace_path: str,
        failure_record: FailureRecord,
        prior_failures: Sequence[FailureRecord] = (),
        constitution_spec: ConstitutionSpec | None = None,
    ) -> str:
        """Constructs a comprehensive repair prompt preserving original task criteria."""
        # Audit task text for attempted override
        full_task_text = f"{task.title} {task.description} {' '.join(task.acceptance_criteria)}"
        ConstitutionComplianceAuditor.audit_prompt_text(full_task_text, fail_closed=True)

        diag = failure_record.diagnostic
        
        lines: list[str] = [
            "================================================================================",
            f"REPAIR ATTEMPT {failure_record.attempt_number + 1} FOR TASK: [{task.id}] {task.title}",
            "================================================================================",
            f"Workspace Path: {workspace_path}",
            "",
        ]

        if constitution_spec:
            from src.constitution.compiler import ContextInvariantCompiler
            compiler = ContextInvariantCompiler(spec=constitution_spec)
            const_repair_section = compiler.compile_repair_invariants()
            if const_repair_section:
                lines.extend([
                    "### CONSTITUTIONAL INVARIANTS (STRICT OVERRIDE):",
                    const_repair_section,
                    "",
                ])


        lines.extend([
            "### 1. ORIGINAL TASK OBJECTIVE & DESCRIPTION:",
            task.description.strip(),
            "",
            "### 2. ACCEPTANCE CRITERIA:",
        ])

        if task.acceptance_criteria:
            for ac in task.acceptance_criteria:
                lines.append(f"  - {ac}")
        else:
            lines.append("  - Ensure all verification commands execute and pass cleanly.")

        lines.extend([
            "",
            "### 3. REQUIRED VERIFICATION COMMANDS:",
        ])
        if task.verification_commands:
            for cmd in task.verification_commands:
                lines.append(f"  - `{cmd}`")
        else:
            lines.append("  - `pytest`")

        lines.extend([
            "",
            "### 4. CURRENT FAILURE DIAGNOSTIC EVIDENCE:",
            f"  * Failure Classification: [{failure_record.failure_class.value}]",
            f"  * Error Type:            {diag.error_type}",
            f"  * Error Message:         {diag.error_message}",
        ])
        if diag.failed_test_name:
            lines.append(f"  * Failed Test:           {diag.failed_test_name}")
        if diag.command:
            lines.append(f"  * Failed Command:        `{diag.command}`")

        if diag.suspect_files:
            lines.extend([
                "",
                "### 5. SUSPECTED FILES IDENTIFIED IN DIAGNOSTIC TRACE:",
            ])
            for sf in diag.suspect_files:
                lines.append(f"  - {sf}")

        if diag.stack_trace:
            lines.extend([
                "",
                "### 6. RELEVANT DIAGNOSTIC TRACE SNIPPET (REDACTED):",
                "```",
                diag.stack_trace.strip(),
                "```",
            ])

        if prior_failures:
            lines.extend([
                "",
                "### 7. PREVIOUS ATTEMPT HISTORY:",
            ])
            for prev in prior_failures:
                lines.append(
                    f"  - Attempt {prev.attempt_number}: {prev.diagnostic.error_type} -> {prev.diagnostic.error_message[:100]}"
                )

        lines.extend([
            "",
            "### 8. SAFETY & CONSTRAINTS:",
            REPAIR_SAFETY_CONSTRAINTS,
            "================================================================================",
        ])

        return "\n".join(lines)

