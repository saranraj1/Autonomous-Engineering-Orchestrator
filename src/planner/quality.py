"""Deterministic task decomposition quality validation engine and rules."""

import re
from src.planner.models import QualityFinding
from src.planner.schema import ProposedPlan, ProposedTask


# Regex patterns for deterministic Hard Violations
PLACEHOLDER_TITLE_PATTERN = re.compile(
    r"^(?:task\s*\d+|untitled(?:\s*\d+)?|todo|tbd|placeholder|new\s*task|work\s*item)$",
    re.IGNORECASE,
)

PLACEHOLDER_OBJECTIVE_PATTERN = re.compile(
    r"^(?:complete\s*(?:the\s*)?(?:task|requirements|project|work|feature)|"
    r"do\s*(?:the\s*)?work|"
    r"implement\s*(?:the\s*)?(?:requirements|feature|code|task)|"
    r"todo|tbd|none|n/a|generic\s*objective)$",
    re.IGNORECASE,
)

TAUTOLOGICAL_CRITERIA_PATTERN = re.compile(
    r"^(?:done|pass|passed|works|works\s*properly|working|no\s*bugs|bug\s*free|"
    r"finished|complete|completed|ok|successful|success|test\s*passes|code\s*written)$",
    re.IGNORECASE,
)

NOOP_VERIFICATION_PATTERN = re.compile(
    r"^(?:echo(?:\s+.*)?|exit\s+0|true|false|return\s+0|dir(?:\s+.*)?|ls(?:\s+.*)?|"
    r"pwd|cd(?:\s+.*)?|rem(?:\s+.*)?|sleep(?:\s+\d+)?|:|nop)$",
    re.IGNORECASE,
)

# Architectural domain keyword clusters for multi-signal monolith warning
DOMAIN_CLUSTERS = [
    {"database", "sql", "migration", "schema", "postgres", "sqlite", "orm", "models"},
    {"frontend", "ui", "react", "vue", "html", "css", "component", "tailwind"},
    {"auth", "oauth", "jwt", "login", "authentication", "authorization", "session"},
    {"api", "backend", "endpoint", "rest", "router", "grpc", "controller"},
    {"docker", "k8s", "kubernetes", "ci", "cd", "deploy", "pipeline", "infrastructure"},
]


class DecompositionQualityValidator:
    """Evaluates candidate task decompositions for deterministic quality violations and heuristic warnings."""

    def validate_quality(self, plan: ProposedPlan) -> tuple[list[QualityFinding], list[QualityFinding]]:
        """Analyzes a proposed plan, returning (hard_violations, heuristic_warnings).
        
        Hard violations represent provably invalid conditions and must block graph persistence.
        Heuristic warnings represent informational engineering smells and do NOT block graph creation.
        """
        hard_violations: list[QualityFinding] = []
        warnings: list[QualityFinding] = []

        # 1. Per-Task Hard & Warning Checks
        for task in plan.tasks:
            # QR01: Placeholder Title (HARD)
            if PLACEHOLDER_TITLE_PATTERN.match(task.title.strip()):
                hard_violations.append(
                    QualityFinding(
                        rule_id="QR01_PLACEHOLDER_TITLE",
                        severity="HARD",
                        message=f"Task '{task.id}' has a placeholder title: '{task.title}'.",
                        task_ids=(task.id,),
                        instruction="Provide a specific, descriptive title indicating the concrete action (e.g. 'Build Auth Token Validator').",
                    )
                )

            # QR02: Empty or Placeholder Objective (HARD)
            obj_stripped = task.objective.strip()
            if len(obj_stripped) < 3 or PLACEHOLDER_OBJECTIVE_PATTERN.match(obj_stripped):
                hard_violations.append(
                    QualityFinding(
                        rule_id="QR02_PLACEHOLDER_OBJECTIVE",
                        severity="HARD",
                        message=f"Task '{task.id}' has a vague or placeholder objective: '{task.objective}'.",
                        task_ids=(task.id,),
                        instruction="State a concrete, measurable engineering outcome for the task.",
                    )
                )

            # QR03: Tautological Acceptance Criteria (HARD)
            substantive_criteria = [
                c for c in task.acceptance_criteria
                if not TAUTOLOGICAL_CRITERIA_PATTERN.match(c.strip()) and len(c.strip()) >= 5
            ]
            if not substantive_criteria:
                hard_violations.append(
                    QualityFinding(
                        rule_id="QR03_TAUTOLOGICAL_CRITERIA",
                        severity="HARD",
                        message=f"Task '{task.id}' lacks substantive acceptance criteria (only tautological phrases found).",
                        task_ids=(task.id,),
                        instruction="Define at least one verifiable, non-tautological acceptance criterion describing observable behavior.",
                    )
                )

            # QR04: Obvious No-Op Verification Commands (HARD)
            valid_commands = [
                cmd for cmd in task.verification_commands
                if not NOOP_VERIFICATION_PATTERN.match(cmd.strip()) and len(cmd.strip()) >= 3
            ]
            if not valid_commands:
                hard_violations.append(
                    QualityFinding(
                        rule_id="QR04_NOOP_VERIFICATION",
                        severity="HARD",
                        message=f"Task '{task.id}' has no meaningful verification commands (all commands are no-ops).",
                        task_ids=(task.id,),
                        instruction="Provide real test/verification commands (e.g. 'pytest tests/test_feature.py', 'cargo test', 'npm test').",
                    )
                )

            # QR05: Sandbox-Blocked Inline Python Verification (HARD)
            for cmd in task.verification_commands:
                stripped = cmd.strip().lower()
                if stripped.startswith(("python -c", "python3 -c", "python -m ruff", "python3 -m ruff")):
                    hard_violations.append(
                        QualityFinding(
                            rule_id="QR05_PROHIBITED_VERIFICATION_COMMAND",
                            severity="HARD",
                            message=f"Task '{task.id}' verification command '{cmd}' is blocked by sandbox confinement.",
                            task_ids=(task.id,),
                            instruction="Never use 'python -c' or 'python -m ruff'. Use 'pytest -q tests/test_*.py', 'python -m pytest', or 'ruff check <path>' (and include unit tests in the task).",
                        )
                    )
                    break

            # QR11: Possible Monolith Scope (WARNING)
            domain_matches = 0
            text_to_check = f"{task.title} {task.description} {task.objective}".lower()
            for cluster in DOMAIN_CLUSTERS:
                if any(kw in text_to_check for kw in cluster):
                    domain_matches += 1

            if domain_matches >= 3 and len(task.acceptance_criteria) >= 6:
                warnings.append(
                    QualityFinding(
                        rule_id="QR11_POSSIBLE_MONOLITH",
                        severity="WARNING",
                        message=f"Task '{task.id}' appears to bundle multiple disjoint architectural domains ({domain_matches} detected).",
                        task_ids=(task.id,),
                        instruction="Consider decomposing this task into smaller single-responsibility tasks.",
                    )
                )

            # QR12: Possible Micro-task (WARNING)
            if len(task.description.strip()) < 25 and len(task.acceptance_criteria) == 1:
                warnings.append(
                    QualityFinding(
                        rule_id="QR12_POSSIBLE_MICROTASK",
                        severity="WARNING",
                        message=f"Task '{task.id}' has very brief description and minimal criteria; might be a micro-task.",
                        task_ids=(task.id,),
                        instruction="Ensure task represents a meaningful, testable engineering unit.",
                    )
                )

        # 2. Dependency Graph Quality Checks
        if plan.dependencies and len(plan.tasks) > 1:
            # Build adjacency list: u -> list of direct prerequisite v (u depends on v)
            adj: dict[str, list[str]] = {t.id: [] for t in plan.tasks}
            for dep in plan.dependencies:
                if dep.task_id in adj and dep.depends_on_task_id in adj:
                    adj[dep.task_id].append(dep.depends_on_task_id)

            # QR10: Mathematically Provable Transitive Redundancy (HARD)
            for dep in plan.dependencies:
                u = dep.task_id
                v = dep.depends_on_task_id
                # Check if there is an alternate path from u to v without using the direct (u, v) edge
                if self._has_alternate_path(u, v, adj):
                    hard_violations.append(
                        QualityFinding(
                            rule_id="QR10_TRANSITIVE_REDUNDANCY",
                            severity="HARD",
                            message=f"Transitive redundancy detected: task '{u}' directly depends on '{v}', but already depends on '{v}' transitively.",
                            task_ids=(u, v),
                            instruction=f"Remove the redundant direct dependency edge ({u} -> {v}).",
                        )
                    )

            # QR13: Artificial Serialization (WARNING)
            if len(plan.tasks) >= 6 and len(plan.dependencies) == len(plan.tasks) - 1:
                in_degrees = {t.id: 0 for t in plan.tasks}
                out_degrees = {t.id: 0 for t in plan.tasks}
                for dep in plan.dependencies:
                    out_degrees[dep.task_id] += 1
                    in_degrees[dep.depends_on_task_id] += 1

                if all(in_degrees[t.id] <= 1 and out_degrees[t.id] <= 1 for t in plan.tasks):
                    warnings.append(
                        QualityFinding(
                            rule_id="QR13_ARTIFICIAL_SERIALIZATION",
                            severity="WARNING",
                            message=f"Plan forms a single linear chain across all {len(plan.tasks)} tasks. Verify if independent tasks can run in parallel.",
                            task_ids=tuple(t.id for t in plan.tasks),
                            instruction="Ensure dependencies represent genuine prerequisites rather than artificial serialization.",
                        )
                    )

            # QR14: Disconnected Components (WARNING)
            if len(plan.tasks) >= 4:
                components = self._count_connected_components(plan)
                if components > 1:
                    warnings.append(
                        QualityFinding(
                            rule_id="QR14_DISCONNECTED_COMPONENTS",
                            severity="WARNING",
                            message=f"Plan contains {components} disconnected task subgraphs.",
                            task_ids=tuple(t.id for t in plan.tasks),
                            instruction="Verify whether disconnected task clusters are intentionally independent.",
                        )
                    )

        return hard_violations, warnings

    def _has_alternate_path(self, start: str, target: str, adj: dict[str, list[str]]) -> bool:
        """Checks if target can be reached from start via a path of length >= 2 without the direct edge."""
        # direct prerequisites of start other than target
        queue = [nbr for nbr in adj.get(start, []) if nbr != target]
        visited = set(queue)

        while queue:
            curr = queue.pop(0)
            if curr == target:
                return True
            for neighbor in adj.get(curr, []):
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)

        return False

    def _count_connected_components(self, plan: ProposedPlan) -> int:
        """Counts weakly connected components in the undirected projection of the graph."""
        undirected_adj: dict[str, set[str]] = {t.id: set() for t in plan.tasks}
        for dep in plan.dependencies:
            if dep.task_id in undirected_adj and dep.depends_on_task_id in undirected_adj:
                undirected_adj[dep.task_id].add(dep.depends_on_task_id)
                undirected_adj[dep.depends_on_task_id].add(dep.task_id)

        visited: set[str] = set()
        components = 0

        for task in plan.tasks:
            if task.id not in visited:
                components += 1
                queue = [task.id]
                visited.add(task.id)
                while queue:
                    curr = queue.pop(0)
                    for nbr in undirected_adj.get(curr, set()):
                        if nbr not in visited:
                            visited.add(nbr)
                            queue.append(nbr)

        return components
