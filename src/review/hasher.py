"""Deterministic canonical SHA-256 graph content hasher."""

import hashlib
import json
from typing import Any
from src.tasks.graph import TaskGraph


def compute_canonical_graph_hash(graph: TaskGraph) -> str:
    """Computes a deterministic SHA-256 hex digest of all execution-relevant graph content.
    
    The hash includes:
    - project_id and version
    - all tasks sorted by ID (id, title, description, objective, priority, acceptance_criteria, verification_commands)
    - all dependencies sorted by (task_id, depends_on_task_id) (task_id, depends_on_task_id, dependency_type)
    
    The hash excludes:
    - mutable status (e.g. DRAFT vs APPROVED)
    - transient timestamps (created_at, updated_at)
    - audit / reviewer identifiers
    """
    sorted_tasks = []
    for task_id in sorted(graph.tasks.keys()):
        task = graph.tasks[task_id]
        obj = (task.metadata or {}).get("objective", "") if task.metadata else ""
        sorted_tasks.append({
            "id": task.id,
            "title": task.title.strip(),
            "description": task.description.strip(),
            "objective": obj.strip(),
            "priority": task.priority.value,
            "acceptance_criteria": [c.strip() for c in task.acceptance_criteria],
            "verification_commands": [cmd.strip() for cmd in task.verification_commands],
        })

    sorted_deps = []
    for dep in sorted(graph.dependencies, key=lambda d: (d.task_id, d.depends_on_task_id)):
        sorted_deps.append({
            "task_id": dep.task_id,
            "depends_on_task_id": dep.depends_on_task_id,
            "dependency_type": dep.dependency_type.value,
        })

    canonical_dict: dict[str, Any] = {
        "project_id": graph.project_id,
        "version": graph.version,
        "tasks": sorted_tasks,
        "dependencies": sorted_deps,
    }

    canonical_json = json.dumps(
        canonical_dict,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )

    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
