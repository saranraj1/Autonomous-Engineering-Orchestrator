"""Organization-Wide Constitutional Policy Packs (Enterprise Inheritance & Enforcement)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

from src.constitution.models import ConstitutionRule, ConstitutionSpec, InvariantCategory


@dataclass(frozen=True)
class OrgConstitutionPack:
    """Versioned immutable enterprise policy pack shared across every project in an organization."""

    org_id: str
    pack_id: str
    version: str
    rules: tuple[ConstitutionRule, ...]
    pack_hash: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "org_id": self.org_id,
            "pack_id": self.pack_id,
            "version": self.version,
            "pack_hash": self.pack_hash,
            "rules": [
                {
                    "id": r.id,
                    "title": r.title,
                    "category": r.category.value,
                    "precedence": r.precedence,
                    "normative_text": r.normative_text,
                    "source_file": r.source_file,
                    "enabled": r.enabled,
                }
                for r in self.rules
            ],
        }


class OrgConstitutionPackStore:
    """Persists and resolves organization-level compliance constitution packs (SOC2/HIPAA/Internal)."""

    def __init__(self, base_dir: str | Path = ".agent/org_packs") -> None:
        self.base_dir = Path(base_dir)

    def _pack_path(self, org_id: str) -> Path:
        safe_org = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in org_id)
        return self.base_dir / f"{safe_org}.json"

    def save_pack(
        self,
        *,
        org_id: str,
        pack_id: str,
        version: str,
        rules: List[ConstitutionRule],
    ) -> OrgConstitutionPack:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        sorted_rules = tuple(sorted(rules, key=lambda r: (r.precedence, r.id)))
        canonical = json.dumps(
            {
                "org_id": org_id,
                "pack_id": pack_id,
                "version": version,
                "rules": [r.to_canonical_dict() for r in sorted_rules],
            },
            sort_keys=True,
        )
        pack_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        pack = OrgConstitutionPack(
            org_id=org_id,
            pack_id=pack_id,
            version=version,
            rules=sorted_rules,
            pack_hash=pack_hash,
        )
        self._pack_path(org_id).write_text(json.dumps(pack.to_dict(), indent=2), encoding="utf-8")
        return pack

    def load_pack(self, org_id: str) -> OrgConstitutionPack | None:
        path = self._pack_path(org_id)
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        rules: list[ConstitutionRule] = []
        for item in data.get("rules", []):
            cat = InvariantCategory(int(item["category"]))
            rules.append(
                ConstitutionRule(
                    id=str(item["id"]),
                    title=str(item["title"]),
                    category=cat,
                    precedence=cat.value,
                    normative_text=str(item["normative_text"]),
                    source_file=str(item.get("source_file") or f"org_pack:{data.get('pack_id', org_id)}"),
                    enabled=bool(item.get("enabled", True)),
                )
            )
        return OrgConstitutionPack(
            org_id=org_id,
            pack_id=str(data["pack_id"]),
            version=str(data["version"]),
            rules=tuple(sorted(rules, key=lambda r: (r.precedence, r.id))),
            pack_hash=str(data["pack_hash"]),
        )

    def merge_into_spec(self, base_spec: ConstitutionSpec, org_id: str) -> ConstitutionSpec:
        """Prepends inherited organization rules cleanly without duplicating workspace rules."""
        pack = self.load_pack(org_id)
        if not pack:
            return base_spec
        by_id: dict[str, ConstitutionRule] = {r.id: r for r in base_spec.rules}
        for org_rule in pack.rules:
            if org_rule.id not in by_id or org_rule.category == InvariantCategory.SYSTEM_SECURITY:
                by_id[org_rule.id] = org_rule
        merged_rules = tuple(sorted(by_id.values(), key=lambda r: (r.precedence, r.id)))
        return ConstitutionSpec(
            rules=merged_rules,
            policies=base_spec.policies,
            version=base_spec.version,
            provenance=f"{base_spec.provenance}+org:{pack.pack_id}@{pack.version}",
        )
