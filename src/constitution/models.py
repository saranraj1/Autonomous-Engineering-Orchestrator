"""Domain models and typed schemas for the Engineering Constitution subsystem."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import IntEnum
import hashlib
import json
from typing import Any


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class InvariantCategory(IntEnum):
    """Explicit precedence levels for constitutional and operational invariants."""

    SYSTEM_SECURITY = 1
    ARCHITECTURAL_LAWS = 2
    TESTING_STANDARDS = 3
    USER_INSTRUCTIONS = 4

    @property
    def display_name(self) -> str:
        names = {
            1: "SYSTEM SECURITY",
            2: "ARCHITECTURAL LAWS",
            3: "TESTING & QUALITY STANDARDS",
            4: "USER & TASK INSTRUCTIONS",
        }
        return names.get(self.value, self.name)


@dataclass(frozen=True)
class ConstitutionRule:
    """An immutable, strongly typed constitutional invariant."""

    id: str
    title: str
    category: InvariantCategory
    precedence: int
    normative_text: str
    source_file: str
    enabled: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.id or not self.id.strip():
            raise ValueError("ConstitutionRule ID cannot be empty.")
        if not self.normative_text or not self.normative_text.strip():
            raise ValueError(f"ConstitutionRule '{self.id}' normative text cannot be empty.")
        if self.precedence != self.category.value:
            raise ValueError(
                f"ConstitutionRule '{self.id}' precedence ({self.precedence}) must match category value ({self.category.value})."
            )

    def to_canonical_dict(self) -> dict[str, Any]:
        """Returns deterministic dictionary representation for cryptographic hashing."""
        return {
            "id": self.id,
            "title": self.title,
            "category": self.category.value,
            "precedence": self.precedence,
            "normative_text": self.normative_text.strip(),
            "source_file": self.source_file,
            "enabled": self.enabled,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "category": self.category.name,
            "precedence": self.precedence,
            "normative_text": self.normative_text,
            "source_file": self.source_file,
            "enabled": self.enabled,
            "metadata": self.metadata,
        }


@dataclass(frozen=True)
class PolicyDocument:
    """An operational policy specification defining permission/execution boundaries."""

    name: str
    source_file: str
    sections: tuple[tuple[str, tuple[str, ...]], ...] = field(default_factory=tuple)
    raw_content: str = ""

    def get_section_items(self, section_name: str) -> tuple[str, ...]:
        """Returns items under a specific header section (e.g. ALLOW, DENY, ASK)."""
        target = section_name.strip().upper()
        for name, items in self.sections:
            if name.strip().upper() == target:
                return items
        return ()

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "source_file": self.source_file,
            "sections": [[s_name, list(s_items)] for s_name, s_items in self.sections],
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "source_file": self.source_file,
            "sections": {s_name: list(s_items) for s_name, s_items in self.sections},
            "raw_content": self.raw_content,
        }


def compute_constitution_checksum(
    rules: tuple[ConstitutionRule, ...], policies: tuple[PolicyDocument, ...]
) -> str:
    """Computes a deterministic SHA-256 hash over all constitutional rules and policies."""
    payload = {
        "rules": [r.to_canonical_dict() for r in sorted(rules, key=lambda x: (x.precedence, x.id))],
        "policies": [p.to_canonical_dict() for p in sorted(policies, key=lambda x: x.name)],
    }
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ConstitutionSpec:
    """Immutable bundle containing all verified constitutional laws and operational policies."""

    rules: tuple[ConstitutionRule, ...]
    policies: tuple[PolicyDocument, ...]
    version: str = "1.0.0"
    checksum: str = ""
    loaded_at: str = field(default_factory=utc_now_iso)
    provenance: str = "workspace"

    def __post_init__(self):
        if not self.checksum:
            computed = compute_constitution_checksum(self.rules, self.policies)
            object.__setattr__(self, "checksum", computed)

    def get_rules_by_category(self, category: InvariantCategory) -> tuple[ConstitutionRule, ...]:
        """Filters active rules belonging to a specific invariant category."""
        return tuple(r for r in self.rules if r.category == category and r.enabled)

    def get_policy(self, name: str) -> PolicyDocument | None:
        """Retrieves a policy document by name."""
        target = name.strip().lower()
        for p in self.policies:
            if p.name.strip().lower() == target:
                return p
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "checksum": self.checksum,
            "loaded_at": self.loaded_at,
            "provenance": self.provenance,
            "rules_count": len(self.rules),
            "policies_count": len(self.policies),
            "rules": [r.to_dict() for r in self.rules],
            "policies": [p.to_dict() for p in self.policies],
        }


@dataclass(frozen=True)
class CompilationMetadata:
    """Deterministic telemetry and accounting metadata generated during prompt invariant compilation."""

    constitution_checksum: str
    rules_considered: int
    rules_included: int
    rules_excluded: int
    estimated_tokens: int
    token_budget: int | None
    precedence_levels_included: tuple[int, ...]
    compiled_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "constitution_checksum": self.constitution_checksum,
            "rules_considered": self.rules_considered,
            "rules_included": self.rules_included,
            "rules_excluded": self.rules_excluded,
            "estimated_tokens": self.estimated_tokens,
            "token_budget": self.token_budget,
            "precedence_levels_included": list(self.precedence_levels_included),
            "compiled_at": self.compiled_at,
        }


# =============================================================================
# Subsystem Exceptions
# =============================================================================

class ConstitutionError(Exception):
    """Base exception for all Constitution-related failures."""


class ConstitutionLoadError(ConstitutionError):
    """Raised when constitution or policy documents cannot be loaded or parsed."""


class ConstitutionValidationError(ConstitutionError):
    """Raised when constitutional rules or policies fail validation."""


class ConstitutionOverrideAttemptError(ConstitutionError):
    """Raised when an instruction or prompt attempts to override or disable constitutional authority."""
