"""Authoritative versioned RoutingPolicy and RoutingPolicyRegistry."""

from dataclasses import dataclass, field
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from src.routing.models import (
    CATEGORY_RISK_MAP,
    CategoryRule,
    InvalidRoutingPolicyError,
    MissingRoutingPolicyError,
    RiskLevel,
    RoutingError,
    TaskCategory,
)

logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# Governance Policy Exceptions
# -----------------------------------------------------------------------------

class ActivePolicyCorruptedError(RoutingError):
    """Raised when active_policy.json pointer is corrupted, tampered with, or invalid."""


class MissingActivePolicyError(RoutingError):
    """Raised when active_policy.json is missing when custom policies exist."""


class PolicyVersionConflictError(RoutingError):
    """Raised when attempting to overwrite an immutable registered policy version with different rules."""


# -----------------------------------------------------------------------------
# RoutingPolicy Model & Canonical Hashing
# -----------------------------------------------------------------------------

@dataclass(frozen=True)
class RoutingPolicy:
    """Immutable versioned model routing policy encoding provider eligibility and downgrade constraints."""

    version: str
    rules: dict[TaskCategory, CategoryRule]
    description: str = "Authoritative routing policy"
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.version or not self.version.strip():
            raise InvalidRoutingPolicyError("RoutingPolicy version cannot be empty.")

        # Ensure all 9 canonical TaskCategories are explicitly defined
        for category in TaskCategory:
            if category not in self.rules:
                raise InvalidRoutingPolicyError(
                    f"RoutingPolicy '{self.version}' is missing rule for canonical category '{category.value}'."
                )

            rule = self.rules[category]
            if rule.category != category:
                raise InvalidRoutingPolicyError(
                    f"Category mismatch in rule: expected '{category.value}', got '{rule.category.value}'."
                )

    def get_rule(self, category: TaskCategory) -> CategoryRule:
        """Retrieves the rule for a category. Fails closed to UNKNOWN rule if somehow missing."""
        return self.rules.get(category, self.rules[TaskCategory.UNKNOWN])

    def to_dict(self) -> dict[str, Any]:
        """Returns a deterministic dictionary representation."""
        return {
            "version": self.version,
            "description": self.description,
            "rules": [
                {
                    "category": r.category.value,
                    "risk_level": r.risk_level.value,
                    "allowed_providers": list(r.allowed_providers),
                    "primary_provider": r.primary_provider,
                    "primary_model": r.primary_model,
                    "fallback_provider": r.fallback_provider,
                    "fallback_model": r.fallback_model,
                    "allow_downgrade": r.allow_downgrade,
                }
                for r in sorted(self.rules.values(), key=lambda r: r.category.value)
            ],
            "metadata": dict(self.metadata),
        }


def compute_canonical_policy_hash(policy: RoutingPolicy) -> str:
    """Computes a deterministic SHA-256 hash of a compiled RoutingPolicy."""
    norm_rules = []
    for cat in sorted(TaskCategory, key=lambda c: c.value):
        rule = policy.get_rule(cat)
        norm_rules.append({
            "category": rule.category.value,
            "risk_level": rule.risk_level.value,
            "allowed_providers": sorted(list(rule.allowed_providers)),
            "primary_provider": rule.primary_provider,
            "primary_model": rule.primary_model,
            "fallback_provider": rule.fallback_provider,
            "fallback_model": rule.fallback_model,
            "allow_downgrade": bool(rule.allow_downgrade),
        })

    canonical_payload = {
        "version": policy.version,
        "rules": norm_rules,
    }
    canonical_json = json.dumps(canonical_payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


# -----------------------------------------------------------------------------
# Canonical Initial Policy v1.0.0
# -----------------------------------------------------------------------------

def build_canonical_v1_policy() -> RoutingPolicy:
    """Builds the canonical v1.0.0 routing policy with strict non-downgrade invariants for HIGH_RISK."""
    rules: dict[TaskCategory, CategoryRule] = {
        # High Risk Categories -> Only Primary Runtime, Downgrades Forbidden
        TaskCategory.SECURITY_DECISION: CategoryRule(
            category=TaskCategory.SECURITY_DECISION,
            risk_level=RiskLevel.HIGH_RISK,
            allowed_providers=("antigravity", "anthropic"),
            primary_provider="antigravity",
            primary_model="primary-sdk",
            fallback_provider=None,
            fallback_model=None,
            allow_downgrade=False,
        ),
        TaskCategory.ARCHITECTURE_DESIGN: CategoryRule(
            category=TaskCategory.ARCHITECTURE_DESIGN,
            risk_level=RiskLevel.HIGH_RISK,
            allowed_providers=("antigravity", "anthropic"),
            primary_provider="antigravity",
            primary_model="primary-sdk",
            fallback_provider=None,
            fallback_model=None,
            allow_downgrade=False,
        ),
        TaskCategory.DATABASE_MIGRATION: CategoryRule(
            category=TaskCategory.DATABASE_MIGRATION,
            risk_level=RiskLevel.HIGH_RISK,
            allowed_providers=("antigravity", "anthropic"),
            primary_provider="antigravity",
            primary_model="primary-sdk",
            fallback_provider=None,
            fallback_model=None,
            allow_downgrade=False,
        ),
        TaskCategory.CODE_GENERATION: CategoryRule(
            category=TaskCategory.CODE_GENERATION,
            risk_level=RiskLevel.HIGH_RISK,
            allowed_providers=("antigravity", "anthropic"),
            primary_provider="antigravity",
            primary_model="primary-sdk",
            fallback_provider=None,
            fallback_model=None,
            allow_downgrade=False,
        ),
        TaskCategory.VERIFICATION_EVIDENCE: CategoryRule(
            category=TaskCategory.VERIFICATION_EVIDENCE,
            risk_level=RiskLevel.HIGH_RISK,
            allowed_providers=("antigravity", "anthropic"),
            primary_provider="antigravity",
            primary_model="primary-sdk",
            fallback_provider=None,
            fallback_model=None,
            allow_downgrade=False,
        ),
        TaskCategory.UNKNOWN: CategoryRule(
            category=TaskCategory.UNKNOWN,
            risk_level=RiskLevel.HIGH_RISK,
            allowed_providers=("antigravity", "anthropic"),
            primary_provider="antigravity",
            primary_model="primary-sdk",
            fallback_provider=None,
            fallback_model=None,
            allow_downgrade=False,
        ),

        # Medium Risk Category -> Diagnostic Analysis
        TaskCategory.DIAGNOSTIC_ANALYSIS: CategoryRule(
            category=TaskCategory.DIAGNOSTIC_ANALYSIS,
            risk_level=RiskLevel.MEDIUM_RISK,
            allowed_providers=("antigravity", "anthropic", "google"),
            primary_provider="anthropic",
            primary_model="claude-3-5-sonnet",
            fallback_provider="google",
            fallback_model="gemini-1.5-flash",
            allow_downgrade=True,
        ),

        # Low Risk Categories -> Log Compression & Extraction Summary
        TaskCategory.LOG_COMPRESSION: CategoryRule(
            category=TaskCategory.LOG_COMPRESSION,
            risk_level=RiskLevel.LOW_RISK,
            allowed_providers=("anthropic", "google", "ollama", "mock"),
            primary_provider="anthropic",
            primary_model="claude-3-5-haiku",
            fallback_provider="google",
            fallback_model="gemini-1.5-flash",
            allow_downgrade=True,
        ),
        TaskCategory.EXTRACTION_SUMMARY: CategoryRule(
            category=TaskCategory.EXTRACTION_SUMMARY,
            risk_level=RiskLevel.LOW_RISK,
            allowed_providers=("anthropic", "google", "ollama", "mock"),
            primary_provider="anthropic",
            primary_model="claude-3-5-haiku",
            fallback_provider="google",
            fallback_model="gemini-1.5-flash",
            allow_downgrade=True,
        ),
    }

    return RoutingPolicy(
        version="v1.0.0",
        rules=rules,
        description="Canonical initial routing policy v1.0.0",
    )


# -----------------------------------------------------------------------------
# RoutingPolicyRegistry
# -----------------------------------------------------------------------------

class RoutingPolicyRegistry:
    """Registry maintaining immutable versioned RoutingPolicy instances with disk loading support."""

    def __init__(self, default_version: str = "v1.0.0") -> None:
        self._default_version = default_version
        self._policies: dict[str, RoutingPolicy] = {}
        # Register canonical v1.0.0 policy
        canonical_v1 = build_canonical_v1_policy()
        self.register_policy(canonical_v1)

    @property
    def default_version(self) -> str:
        return self._default_version

    def get_active_version(self) -> str:
        """Returns the current active default policy version string."""
        return self._default_version

    def register_policy(self, policy: RoutingPolicy) -> None:
        """Registers a versioned policy. Rejects attempts to mutate an existing registered version with different rules."""
        if policy.version in self._policies:
            existing = self._policies[policy.version]
            if compute_canonical_policy_hash(existing) != compute_canonical_policy_hash(policy):
                raise PolicyVersionConflictError(
                    f"Policy version '{policy.version}' is already registered with different rules and cannot be overwritten."
                )
        self._policies[policy.version] = policy

    def get_policy(self, version: str | None = None) -> RoutingPolicy:
        """Retrieves a policy by version. Fails closed if version does not exist."""
        ver = version or self._default_version
        if ver not in self._policies:
            raise MissingRoutingPolicyError(
                f"Routing policy version '{ver}' is not registered. Available versions: {list(self._policies.keys())}."
            )
        return self._policies[ver]

    def set_default_version(self, version: str) -> None:
        """Sets the runtime default policy version. Fails closed if the version is not registered."""
        if version not in self._policies:
            raise MissingRoutingPolicyError(
                f"Cannot set default version to '{version}': policy version is not registered."
            )
        self._default_version = version

    def list_policies(self) -> list[RoutingPolicy]:
        """Returns a list of all registered RoutingPolicy instances."""
        return list(self._policies.values())

    def load_from_directory(self, policies_dir: Path | str, fail_closed: bool = True) -> None:
        """Discovers and registers policy versions from disk and projects the active default version.

        Fails closed if active_policy.json is corrupt, tampered with, or points to an unregistered version.
        """
        p_dir = Path(policies_dir).resolve()
        if not p_dir.exists():
            return

        versions_dir = p_dir / "versions"
        if versions_dir.exists() and versions_dir.is_dir():
            for filepath in sorted(versions_dir.glob("*.json")):
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        data = json.load(f)

                    ver = data.get("version")
                    if not ver:
                        raise InvalidRoutingPolicyError(f"Policy file '{filepath.name}' is missing 'version'.")

                    rules_data = data.get("rules", [])
                    rules_dict: dict[TaskCategory, CategoryRule] = {}
                    for r in rules_data:
                        cat_enum = TaskCategory(r["category"])
                        risk_enum = RiskLevel(r["risk_level"])
                        rules_dict[cat_enum] = CategoryRule(
                            category=cat_enum,
                            risk_level=risk_enum,
                            allowed_providers=tuple(r.get("allowed_providers", ())),
                            primary_provider=r.get("primary_provider", ""),
                            primary_model=r.get("primary_model", ""),
                            fallback_provider=r.get("fallback_provider"),
                            fallback_model=r.get("fallback_model"),
                            allow_downgrade=bool(r.get("allow_downgrade", False)),
                        )

                    policy = RoutingPolicy(
                        version=ver,
                        rules=rules_dict,
                        description=data.get("description", "Loaded policy"),
                        metadata=data.get("metadata", {}),
                    )

                    # Validate policy hash if provided in file
                    declared_hash = data.get("policy_hash")
                    if declared_hash:
                        live_hash = compute_canonical_policy_hash(policy)
                        if live_hash != declared_hash:
                            raise InvalidRoutingPolicyError(
                                f"Policy file '{filepath.name}' policy_hash mismatch: expected '{declared_hash}', computed '{live_hash}'."
                            )

                    self.register_policy(policy)
                except Exception as e:
                    if fail_closed:
                        raise InvalidRoutingPolicyError(f"Failed to load policy artifact from '{filepath}': {e}") from e
                    logger.warning(f"Skipping malformed policy file '{filepath}': {e}")

        # Active Policy Pointer Resolution
        active_file = p_dir / "active_policy.json"
        if active_file.exists():
            try:
                with open(active_file, "r", encoding="utf-8") as f:
                    active_data = json.load(f)

                active_ver = active_data.get("active_version")
                if not active_ver or not str(active_ver).strip():
                    raise ActivePolicyCorruptedError("active_policy.json is missing 'active_version'.")

                if active_ver not in self._policies:
                    raise ActivePolicyCorruptedError(
                        f"active_policy.json points to unregistered version '{active_ver}'."
                    )

                declared_active_hash = active_data.get("active_policy_hash")
                if declared_active_hash:
                    active_policy = self._policies[active_ver]
                    computed_active_hash = compute_canonical_policy_hash(active_policy)
                    if computed_active_hash != declared_active_hash:
                        raise ActivePolicyCorruptedError(
                            f"active_policy.json active_policy_hash mismatch for version '{active_ver}'."
                        )

                self._default_version = active_ver
            except Exception as e:
                if fail_closed:
                    if isinstance(e, (ActivePolicyCorruptedError, MissingActivePolicyError)):
                        raise
                    raise ActivePolicyCorruptedError(f"Failed to load active_policy.json: {e}") from e
                logger.warning(f"Error loading active_policy.json: {e}")

