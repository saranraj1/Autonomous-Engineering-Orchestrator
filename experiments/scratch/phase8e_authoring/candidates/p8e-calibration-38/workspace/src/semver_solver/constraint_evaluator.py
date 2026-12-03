"""Range constraint evaluator supporting ^, ~, >=, <=, >, <, and =."""

import re
from src.semver_solver.version_parser import SemVer


class ConstraintEvaluator:
    """Evaluates whether a SemVer satisfies range specifications."""

    def satisfies(self, version: SemVer, constraint: str) -> bool:
        cleaned = constraint.strip()
        # Defect: Caret operator allows major version upgrades
        if cleaned.startswith("^"):
            target = SemVer.parse(cleaned[1:])
            # Defect: only checks >= target, does not bound upper major
            return version >= target
        elif cleaned.startswith("~"):
            target = SemVer.parse(cleaned[1:])
            # Defect: ~1.2.3 only checks same major, allows minor bumps
            return version.major == target.major and version >= target
        elif cleaned.startswith(">="):
            target = SemVer.parse(cleaned[2:])
            return version >= target
        elif cleaned.startswith("<="):
            target = SemVer.parse(cleaned[2:])
            return version <= target
        elif cleaned.startswith("="):
            target = SemVer.parse(cleaned[1:])
            return version == target
        else:
            target = SemVer.parse(cleaned)
            return version == target
