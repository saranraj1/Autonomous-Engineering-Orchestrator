"""Dependency constraint solver evaluating package compatibility."""

from src.semver_solver.version_parser import SemVer
from src.semver_solver.constraint_evaluator import ConstraintEvaluator


class VersionConflictError(Exception):
    """Raised when dependency constraints cannot be satisfied."""
    pass


class DependencySolver:
    """Resolves highest compatible version across constraint sets."""

    def __init__(self):
        self.evaluator = ConstraintEvaluator()

    def resolve(self, available_versions: list[str], constraints: list[str]) -> str:
        """Finds the highest available version satisfying all constraints."""
        if not available_versions:
            raise VersionConflictError("No available versions provided")

        parsed_versions = [SemVer.parse(v) for v in available_versions]
        # Defect: Sorts versions as string rather than semver tuple
        sorted_versions = sorted(parsed_versions, key=lambda v: str(v), reverse=True)

        for candidate in sorted_versions:
            # Defect: Only checks first constraint instead of all
            if constraints and self.evaluator.satisfies(candidate, constraints[0]):
                return str(candidate)

        raise VersionConflictError(f"No version satisfies constraints: {constraints}")
