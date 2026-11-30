# Phase 8D Execution Engine Hardening

**Protocol**: `Phase-8.1-Hardened`  
**Components**: `src/benchmarking/multi_agent/roles.py`, `src/benchmarking/multi_agent/orchestrators.py`, `src/benchmarking/multi_agent/controller.py`  

---

## 1. Code Extraction Hierarchy

To eliminate the common parser defect that caused the 0% completion rate in the previous pilot, all code extraction in `roles.py` has been refactored into a strict 4-level hierarchy:

```
[Model Output]
      │
      ├─► 1. Structured JSON Parsing (Direct or ```json ... ```)
      │        │
      │        ▼ (Extract {"path": "content"} dictionary)
      │
      ├─► 2. Controlled Markdown Extraction Fallback
      │        │
      │        ▼ (Strip ```python / ```py / ``` fences, strip preambles/trailers)
      │
      ├─► 3. Path Confinement Gate [CRITICAL SECURITY]
      │        │
      │        ▼ (Reject relative escapes '../', absolute escapes, and sensitive files)
      │
      └─► 4. AST Pre-Flight Syntax Gate
               │
               ▼ (ast.parse() on every .py file -> Reject SyntaxError before write)
```

---

## 2. Elimination of Destructive Fallbacks

The anti-pattern:
```python
# PROHIBITED DESTRUCTIVE FALLBACK (REMOVED)
except Exception:
    if self.task_spec.expected_files:
        target_file = self.task_spec.expected_files[0]
        self._write_file_safe(target_file, raw_output)  # Dumped raw conversational markdown
```
has been **completely eradicated**.

If a model response contains unparseable text or invalid Python syntax:
- `RoleOutputParseError("ROLE_OUTPUT_PARSE_ERROR")` or `GeneratedSourceSyntaxError("GENERATED_SOURCE_SYNTAX_INVALID")` is raised.
- **Zero unvalidated text is written to workspace files.**
- The error fails closed safely without corrupting workspace source code.

---

## 3. AST Pre-Flight Gate Specification

Before writing any modified Python source to disk:
1. `ast.parse(file_content, filename=file_path)` is executed.
2. If `SyntaxError` is raised, execution halts with `GeneratedSourceSyntaxError`.
3. `pytest` is never invoked on broken markdown artifacts.

---

## 4. Multi-Agent Role Authority & Information Flow Invariants

1. **Planner**: Strictly read-only. Emits structured plan recorded in ledger. Cannot write files, run commands, or alter budget/policy.
2. **Implementer**: Receives `ORIGINAL TASK SPECIFICATION + PLANNER OUTPUT`. Cannot alter governance, budgets, or sandbox rules.
3. **Reviewer**: Strictly advisory. Produces `ReviewerVerdict` (PASS / CONCERN / CRITICAL_CONCERN). Cannot modify files or override `VerificationEngine`.
4. **Diagnostic Repair**: Active strictly for `CLASS_A_REPAIRABLE` failures post-verification with $K_{\max} = 1$. Repair path remains fail-closed for classes B, C, and D.
