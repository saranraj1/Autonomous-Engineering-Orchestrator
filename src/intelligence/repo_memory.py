"""Persistent secret-redacted per-repository engineering memory (`.aeo/memory.json`)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import os
from typing import Any

from src.diagnostics.redaction import SecretRedactor
from src.policies.confinement import canonicalize_path


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class RepoMemoryEntry:
    """Single bounded convention or postmortem item learned in a repository."""

    kind: str  # "convention" | "postmortem" | "verification"
    summary: str
    task_id: str = ""
    tags: list[str] = field(default_factory=list)
    updated_at: str = field(default_factory=_utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RepoMemoryStore:
    """Stores redacted architectural conventions & INT-5 postmortems in `<repo>/.aeo/memory.json`."""

    MAX_ENTRIES = 50
    MAX_SUMMARY_CHARS = 400

    def __init__(self, repo_root: str) -> None:
        self.repo_root = canonicalize_path(repo_root) or os.path.abspath(repo_root)
        self.memory_dir = os.path.join(self.repo_root, ".aeo")
        self.memory_file = os.path.join(self.memory_dir, "memory.json")

    def ensure_git_exclude(self) -> None:
        """Adds `.aeo/` to `<repo>/.git/info/exclude` without touching tracked `.gitignore`."""
        git_info_dir = os.path.join(self.repo_root, ".git", "info")
        if not os.path.isdir(os.path.join(self.repo_root, ".git")):
            return
        try:
            os.makedirs(git_info_dir, exist_ok=True)
            exclude_path = os.path.join(git_info_dir, "exclude")
            existing = ""
            if os.path.exists(exclude_path):
                with open(exclude_path, "r", encoding="utf-8", errors="replace") as f:
                    existing = f.read()
            lines = {line.strip() for line in existing.splitlines()}
            if ".aeo/" not in lines and ".aeo" not in lines:
                prefix = "" if (not existing or existing.endswith("\n")) else "\n"
                with open(exclude_path, "a", encoding="utf-8") as f:
                    f.write(f"{prefix}.aeo/\n")
        except Exception:
            pass

    def load_entries(self) -> list[RepoMemoryEntry]:
        if not os.path.exists(self.memory_file):
            return []
        try:
            with open(self.memory_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            raw_entries = data.get("entries", []) if isinstance(data, dict) else []
            out: list[RepoMemoryEntry] = []
            for item in raw_entries:
                if not isinstance(item, dict):
                    continue
                summary = SecretRedactor.redact(str(item.get("summary", ""))).strip()
                if not summary:
                    continue
                out.append(
                    RepoMemoryEntry(
                        kind=str(item.get("kind", "convention")),
                        summary=summary[: self.MAX_SUMMARY_CHARS],
                        task_id=str(item.get("task_id", "")),
                        tags=[str(t) for t in item.get("tags", []) if t][:8],
                        updated_at=str(item.get("updated_at", _utc_now_iso())),
                    )
                )
            return out[-self.MAX_ENTRIES :]
        except Exception:
            return []

    def record_entry(
        self,
        kind: str,
        summary: str,
        task_id: str = "",
        tags: list[str] | None = None,
    ) -> RepoMemoryEntry:
        clean_summary = SecretRedactor.redact(summary or "").strip()
        if not clean_summary:
            raise ValueError("Memory summary cannot be empty.")
        clean_summary = clean_summary[: self.MAX_SUMMARY_CHARS]

        entries = self.load_entries()
        # Deduplicate exact/near-identical summaries
        entries = [e for e in entries if e.summary != clean_summary]
        new_entry = RepoMemoryEntry(
            kind=kind.strip() or "convention",
            summary=clean_summary,
            task_id=task_id.strip(),
            tags=[SecretRedactor.redact(str(t)) for t in (tags or []) if str(t).strip()][:8],
        )
        entries.append(new_entry)
        entries = entries[-self.MAX_ENTRIES :]

        os.makedirs(self.memory_dir, exist_ok=True)
        self.ensure_git_exclude()
        payload = {
            "schema_version": 1,
            "updated_at": _utc_now_iso(),
            "entries": [e.to_dict() for e in entries],
        }
        with open(self.memory_file, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        return new_entry

    def record_postmortem(self, task_id: str, title: str, lesson: str) -> RepoMemoryEntry:
        text = f"Task '{title}' insight: {lesson}"
        return self.record_entry(kind="postmortem", summary=text, task_id=task_id, tags=["int5", "lesson"])

    def record_verified_pattern(self, task_id: str, title: str, verification_cmd: str) -> RepoMemoryEntry:
        text = f"Verified '{title}' via `{verification_cmd}`"
        return self.record_entry(kind="verification", summary=text, task_id=task_id, tags=["verified"])

    def render_prompt_context(self, max_items: int = 8) -> str:
        entries = self.load_entries()
        if not entries:
            return ""
        selected = entries[-max_items:]
        lines = []
        for idx, entry in enumerate(selected, start=1):
            tag_str = f" [{entry.kind}]"
            lines.append(f"{idx}.{tag_str} {entry.summary}")
        return SecretRedactor.redact("\n".join(lines))
