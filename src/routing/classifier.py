"""Deterministic task category classifier based on authoritative task attributes."""

import re
from typing import Any
from src.routing.models import TaskCategory
from src.tasks.models import Task


class DeterministicCategoryClassifier:
    """Classifies engineering tasks deterministically into canonical TaskCategory enums.
    
    Invariants:
    - Classification derivations are pure functions of authoritative input strings.
    - Model self-reported confidence or external probabilistic guesses are strictly ignored.
    - Ambiguous or unclassifiable inputs fail closed to TaskCategory.UNKNOWN (HIGH_RISK).
    """

    # Keyword patterns compiled for fast, deterministic matching
    _SECURITY_KEYWORDS = re.compile(r"\b(security|secret|sandbox|breach|permission|authorization|auth|token|credential|vulnerability|cve|rbac|confinement|sanitize|redact)\b", re.IGNORECASE)
    _MIGRATION_KEYWORDS = re.compile(r"\b(migration|migrations|schema|table|alter table|create table|foreign key|ddl|database_migration)\b", re.IGNORECASE)
    _ARCHITECTURE_KEYWORDS = re.compile(r"\b(architecture|architectural|design doc|system design|rfc|topology|c4 container|data model contract)\b", re.IGNORECASE)
    _VERIFICATION_KEYWORDS = re.compile(r"\b(verification evidence|verify evidence|acceptance test|evidence hash|verification check|ground truth|audit verification|verification suite)\b", re.IGNORECASE)
    _DIAGNOSTIC_KEYWORDS = re.compile(r"\b(diagnostic|failure analysis|root cause|stack trace|triage|troubleshoot|remediation|repair prompt)\b", re.IGNORECASE)
    _LOG_COMPRESSION_KEYWORDS = re.compile(r"\b(log compression|compress log|condense log|truncate output|log summary|summarize log|stderr log|stdout log)\b", re.IGNORECASE)
    _EXTRACTION_KEYWORDS = re.compile(r"\b(extract summary|extraction|parse metadata|document summary|briefing summary)\b", re.IGNORECASE)
    _CODE_GEN_KEYWORDS = re.compile(r"\b(implement|code|coding|function|class|module|refactor|feature|bugfix|patch|build component)\b", re.IGNORECASE)

    def classify_task(self, task: Task | None, explicit_purpose: str | None = None) -> TaskCategory:
        """Deterministically classifies a Task or explicit purpose string into a TaskCategory."""
        # 1. Check explicit purpose override if valid canonical category
        if explicit_purpose:
            normalized_purpose = explicit_purpose.strip().upper()
            try:
                return TaskCategory(normalized_purpose)
            except ValueError:
                # Text analysis on purpose string
                cat = self.classify_text(explicit_purpose)
                if cat != TaskCategory.UNKNOWN:
                    return cat

        if task is None:
            return TaskCategory.UNKNOWN

        # 2. Check authoritative task metadata for explicit category declaration
        if task.metadata:
            meta_cat = task.metadata.get("category") or task.metadata.get("task_category")
            if meta_cat:
                try:
                    return TaskCategory(str(meta_cat).strip().upper())
                except ValueError:
                    pass

        # 3. First classify using core purpose fields: title, objective, description
        primary_components: list[str] = [task.title]
        if hasattr(task, "objective") and task.objective:
            primary_components.append(str(task.objective))
        if hasattr(task, "description") and task.description:
            primary_components.append(str(task.description))

        primary_text = " ".join(primary_components).strip()
        cat = self.classify_text(primary_text)
        if cat != TaskCategory.UNKNOWN:
            return cat

        # 4. Fallback to acceptance criteria if primary fields were inconclusive
        if task.acceptance_criteria:
            ac_text = " ".join(task.acceptance_criteria).strip()
            cat = self.classify_text(ac_text)
            if cat != TaskCategory.UNKNOWN:
                return cat

        return TaskCategory.UNKNOWN

    def classify_text(self, text: str) -> TaskCategory:
        """Deterministically matches text against canonical category hierarchy."""
        if not text or not text.strip():
            return TaskCategory.UNKNOWN

        # Strict deterministic order of precedence
        if self._SECURITY_KEYWORDS.search(text):
            return TaskCategory.SECURITY_DECISION
        if self._MIGRATION_KEYWORDS.search(text):
            return TaskCategory.DATABASE_MIGRATION
        if self._ARCHITECTURE_KEYWORDS.search(text):
            return TaskCategory.ARCHITECTURE_DESIGN
        if self._VERIFICATION_KEYWORDS.search(text):
            return TaskCategory.VERIFICATION_EVIDENCE
        if self._DIAGNOSTIC_KEYWORDS.search(text):
            return TaskCategory.DIAGNOSTIC_ANALYSIS
        if self._LOG_COMPRESSION_KEYWORDS.search(text):
            return TaskCategory.LOG_COMPRESSION
        if self._EXTRACTION_KEYWORDS.search(text):
            return TaskCategory.EXTRACTION_SUMMARY
        if self._CODE_GEN_KEYWORDS.search(text):
            return TaskCategory.CODE_GENERATION

        # If ambiguous / unclassifiable, fail closed to UNKNOWN
        return TaskCategory.UNKNOWN
