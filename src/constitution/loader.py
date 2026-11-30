"""Deterministic loader and parser for engineering constitution and operational policies."""

import os
import re
from pathlib import Path
from typing import Mapping, Sequence

from src.constitution.defaults import build_default_constitution_spec
from src.constitution.models import (
    ConstitutionLoadError,
    ConstitutionRule,
    ConstitutionSpec,
    InvariantCategory,
    PolicyDocument,
)

# Canonical mapping from constitution filenames to InvariantCategory
CONSTITUTION_FILE_CATEGORY_MAP: Mapping[str, InvariantCategory] = {
    "security.md": InvariantCategory.SYSTEM_SECURITY,
    "architecture.md": InvariantCategory.ARCHITECTURAL_LAWS,
    "engineering.md": InvariantCategory.ARCHITECTURAL_LAWS,
    "dependencies.md": InvariantCategory.ARCHITECTURAL_LAWS,
    "testing.md": InvariantCategory.TESTING_STANDARDS,
    "completion.md": InvariantCategory.TESTING_STANDARDS,
    "documentation.md": InvariantCategory.TESTING_STANDARDS,
    "git.md": InvariantCategory.TESTING_STANDARDS,
}

# Prefix mapping for rule ID generation
CATEGORY_FILE_PREFIX_MAP: Mapping[str, str] = {
    "security.md": "SEC",
    "architecture.md": "ARCH",
    "engineering.md": "ENG",
    "dependencies.md": "DEP",
    "testing.md": "TEST",
    "completion.md": "COMP",
    "documentation.md": "DOC",
    "git.md": "GIT",
}

EXPECTED_POLICY_FILES: Sequence[str] = (
    "execution.md",
    "permissions.md",
    "quality.md",
)


class ConstitutionLoader:
    """Loads, validates, and serializes constitution rules and policies from disk."""

    def __init__(self, root_dir: str | Path | None = None):
        """Initializes loader with repository or constitution root path."""
        if root_dir is None:
            # Default to repo root if present
            self.root_dir = Path.cwd()
        else:
            self.root_dir = Path(root_dir)

    def resolve_paths(self, target_dir: Path | None = None) -> tuple[Path, Path]:
        """Resolves .agent/constitution and .agent/policies directories."""
        base_dir = target_dir or self.root_dir
        agent_dir = base_dir / ".agent"
        if not agent_dir.exists() and (base_dir / "constitution").exists():
            const_dir = base_dir / "constitution"
            policy_dir = base_dir / "policies"
        else:
            const_dir = agent_dir / "constitution"
            policy_dir = agent_dir / "policies"

        return const_dir, policy_dir

    def load_spec(self, target_dir: Path | None = None) -> ConstitutionSpec:
        """Loads and deterministically validates all constitutional rules and policies."""
        const_dir, policy_dir = self.resolve_paths(target_dir)

        if not const_dir.exists() or not const_dir.is_dir():
            raise ConstitutionLoadError(
                f"Constitution directory does not exist or is not a directory: {const_dir}"
            )
        if not policy_dir.exists() or not policy_dir.is_dir():
            raise ConstitutionLoadError(
                f"Policies directory does not exist or is not a directory: {policy_dir}"
            )

        rules: list[ConstitutionRule] = []
        seen_rule_ids: set[str] = set()

        # Deterministically iterate over known constitution files in stable sorted order
        for filename in sorted(CONSTITUTION_FILE_CATEGORY_MAP.keys()):
            filepath = const_dir / filename
            if not filepath.exists():
                raise ConstitutionLoadError(
                    f"Required constitution file missing: {filepath}"
                )
            category = CONSTITUTION_FILE_CATEGORY_MAP[filename]
            prefix = CATEGORY_FILE_PREFIX_MAP.get(filename, "RULE")
            parsed_rules = self._parse_constitution_file(filepath, category, prefix, seen_rule_ids)
            rules.extend(parsed_rules)

        # Deterministically load policies
        policies: list[PolicyDocument] = []
        for filename in sorted(EXPECTED_POLICY_FILES):
            filepath = policy_dir / filename
            if not filepath.exists():
                raise ConstitutionLoadError(f"Required policy file missing: {filepath}")
            policy_doc = self._parse_policy_file(filepath)
            policies.append(policy_doc)

        # Sort rules strictly by (precedence, id)
        sorted_rules = tuple(sorted(rules, key=lambda r: (r.precedence, r.id)))
        sorted_policies = tuple(sorted(policies, key=lambda p: p.name))

        return ConstitutionSpec(
            rules=sorted_rules,
            policies=sorted_policies,
            provenance="workspace",
        )

    def load_effective_spec(
        self,
        workspace_path: str | Path | None = None,
        allow_fallback: bool = True,
        org_id: str | None = None,
        org_pack_store: object | None = None,
    ) -> ConstitutionSpec:
        """Resolves the effective constitution specification for a workspace.
        
        If workspace constitution exists, loads and validates it strictly.
        If missing and allow_fallback is True, returns built-in system defaults with explicit provenance.
        If missing and allow_fallback is False, raises ConstitutionLoadError.
        """
        target_dir = Path(workspace_path) if workspace_path else self.root_dir
        const_dir, _ = self.resolve_paths(target_dir)

        if not const_dir.exists() or not const_dir.is_dir():
            if allow_fallback:
                spec = build_default_constitution_spec()
            else:
                raise ConstitutionLoadError(
                    f"No workspace constitution found at {const_dir} and allow_fallback=False."
                )
        else:
            # Workspace directory exists -> must be strictly valid (fail closed on malformed files)
            spec = self.load_spec(target_dir=target_dir)

        eff_org = org_id or os.environ.get("AEO_ORG_ID", "").strip() or None
        if eff_org:
            from src.constitution.org_packs import OrgConstitutionPackStore

            store = org_pack_store if isinstance(org_pack_store, OrgConstitutionPackStore) else OrgConstitutionPackStore()
            spec = store.merge_into_spec(spec, eff_org)
        return spec

    def _parse_constitution_file(
        self,
        filepath: Path,
        category: InvariantCategory,
        prefix: str,
        seen_rule_ids: set[str],
    ) -> list[ConstitutionRule]:
        """Parses a markdown constitution file extracting numbered or bulleted rules."""
        try:
            content = filepath.read_text(encoding="utf-8")
        except Exception as e:
            raise ConstitutionLoadError(f"Failed to read constitution file {filepath}: {e}") from e

        lines = content.splitlines()
        rules: list[ConstitutionRule] = []
        rule_index = 1
        current_title = filepath.stem.capitalize()

        for line in lines:
            trimmed = line.strip()
            if not trimmed:
                continue

            if trimmed.startswith("#"):
                header_match = re.match(r"^#+\s+(.+)$", trimmed)
                if header_match:
                    current_title = header_match.group(1).strip()
                continue

            # Match numbered rule: "1. Never expose secrets."
            numbered_match = re.match(r"^\d+\.\s+(.+)$", trimmed)
            if numbered_match:
                rule_text = numbered_match.group(1).strip()
                rule_id = f"{prefix}-{rule_index:02d}"
                if rule_id in seen_rule_ids:
                    raise ConstitutionLoadError(f"Duplicate rule ID detected: '{rule_id}' in {filepath}")
                seen_rule_ids.add(rule_id)

                rule = ConstitutionRule(
                    id=rule_id,
                    title=f"{current_title} #{rule_index}",
                    category=category,
                    precedence=category.value,
                    normative_text=rule_text,
                    source_file=filepath.name,
                )
                rules.append(rule)
                rule_index += 1
                continue

            # Match bulleted rule: "- Keep core orchestration provider-agnostic."
            bullet_match = re.match(r"^[-*]\s+(.+)$", trimmed)
            if bullet_match:
                rule_text = bullet_match.group(1).strip()
                rule_id = f"{prefix}-{rule_index:02d}"
                if rule_id in seen_rule_ids:
                    raise ConstitutionLoadError(f"Duplicate rule ID detected: '{rule_id}' in {filepath}")
                seen_rule_ids.add(rule_id)

                rule = ConstitutionRule(
                    id=rule_id,
                    title=f"{current_title} #{rule_index}",
                    category=category,
                    precedence=category.value,
                    normative_text=rule_text,
                    source_file=filepath.name,
                )
                rules.append(rule)
                rule_index += 1

        if not rules:
            raise ConstitutionLoadError(
                f"Constitution file {filepath.name} contains no valid rules (expected numbered or bulleted list)."
            )

        return rules

    def _parse_policy_file(self, filepath: Path) -> PolicyDocument:
        """Parses a markdown policy file extracting header sections and their items."""
        try:
            content = filepath.read_text(encoding="utf-8")
        except Exception as e:
            raise ConstitutionLoadError(f"Failed to read policy file {filepath}: {e}") from e

        lines = content.splitlines()
        sections_dict: dict[str, list[str]] = {}
        current_section = "GENERAL"

        for line in lines:
            trimmed = line.strip()
            if not trimmed:
                continue

            if trimmed.startswith("##"):
                header_match = re.match(r"^##+\s+(.+)$", trimmed)
                if header_match:
                    current_section = header_match.group(1).strip()
                    if current_section not in sections_dict:
                        sections_dict[current_section] = []
                continue

            # Check for bullet/item
            bullet_match = re.match(r"^[-*]\s+(.+)$", trimmed)
            if bullet_match:
                item_text = bullet_match.group(1).strip().rstrip(";.,")
                if current_section not in sections_dict:
                    sections_dict[current_section] = []
                sections_dict[current_section].append(item_text)
            elif current_section and not trimmed.startswith("#") and not trimmed.startswith("```"):
                item_text = trimmed.rstrip(";.,")
                if current_section not in sections_dict:
                    sections_dict[current_section] = []
                sections_dict[current_section].append(item_text)


        sections_tuple = tuple(
            (sec_name, tuple(items)) for sec_name, items in sorted(sections_dict.items())
        )

        return PolicyDocument(
            name=filepath.stem,
            source_file=filepath.name,
            sections=sections_tuple,
            raw_content=content,
        )
