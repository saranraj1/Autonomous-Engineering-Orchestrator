"""Project domain model."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import uuid


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Project:
    """Represents an engineering project workspace and specification."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    root_path: str = ""
    specification: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    metadata: dict | None = None
    org_id: str | None = None
