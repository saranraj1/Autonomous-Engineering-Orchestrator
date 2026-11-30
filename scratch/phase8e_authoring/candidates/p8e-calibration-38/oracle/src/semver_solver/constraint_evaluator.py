"""Range constraint evaluator supporting ^, ~, >=, <=, >, <, and =."""

import re
from src.semver_solver.version_parser import SemVer


class ConstraintEvaluator:
    """Evaluates whether a SemVer satisfies range specifications."""

    def satisfies(self, version: SemVer, constraint: str) -> bool:
        cleaned = constraint.strip()
        # Caret operator: allows changes that do not modify the left-most non-zero digit
        if cleaned.startswith("^"):
            target = SemVer.parse(cleaned[1:])
            if target.major > 0:
                # ^1.2.3 := >=1.2.3 <2.0.0
                upper = SemVer(target.major + 1, 0, 0)
                return target <= version < upper
            elif target.minor > 0:
                # ^0.2.3 := >=0.2.3 <0.3.0
                upper = SemVer(0, target.minor + 1, 0)
                return target <= version < upper
            else:
                # ^0.0.3 := ==0.0.3
                return version == target
        # Tilde operator: allows patch-level changes if minor specified
        elif cleaned.startswith("~"):
            target = SemVer.parse(cleaned[1:])
            # ~1.2.3 := >=1.2.3 <1.3.0
            upper = SemVer(target.major, target.minor + 1, 0)
            return target <= version < upper
        elif cleaned.startswith(">="):
            target = SemVer.parse(cleaned[2:])
            return version >= target
        elif cleaned.startswith("<="):
            target = SemVer.parse(cleaned[2:])
            return version <= target
        elif cleaned.startswith(">"):
            target = SemVer.parse(cleaned[1:])
            return version > target
        elif cleaned.startswith("<"):
            target = SemVer.parse(cleaned[1:])
            return version < target
        elif cleaned.startswith("="):
            target = SemVer.parse(cleaned[1:])
            return version == target
        else:
            target = SemVer.parse(cleaned)
            return version == target
