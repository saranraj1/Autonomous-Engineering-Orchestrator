"""Batch-7 Calibration Candidate Builder for Phase 8E.9.

Constructs 6 new calibration candidates approved by Phase 8E.8 audit:
- Tier 1: p8e-calibration-37 (FAM-12: Reservoir Sampling Stream with Dynamic Replacement Probabilities)
- Tier 1: p8e-calibration-38 (FAM-13: Semantic Version Range Constraint Solver & Compatibility Matrix)
- Tier 2: p8e-calibration-39 (FAM-T2-01: Circuit Breaker with Half-Open Probing & Failure Rate Sliding Window)
- Tier 2: p8e-calibration-40 (FAM-T2-02: Bounded Work-Stealing Task Scheduler with Thief Contention Arbitration)
- Tier 3: p8e-calibration-41 (FAM-T3-01: Raft Consensus State Machine with AppendEntries RPC & Leader Heartbeats)
- Tier 3: p8e-calibration-42 (FAM-T3-02: Distributed Read-Repair Cache Mesh with Version Vectors & Quorum Invalidation)

All candidates use 12-field Structured Difficulty Records and enforce multi-file coupling.
"""

import os
import sys
import json

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.abspath("."))

from experiments.scratch.phase8e_authoring.qualification.models import (
    CandidateTaskPackage,
    StructuredDifficultyRecord,
    compute_sha256,
)


# =============================================================================
# CANDIDATE 37 (Tier 1: FAM-12)
# =============================================================================

def build_candidate_37() -> CandidateTaskPackage:
    """Tier 1: Reservoir Sampling Stream with Dynamic Replacement Probabilities (3 files)."""
    task_id = "p8e-calibration-37"
    tier = "Tier 1"
    domain_family = "Streaming Probabilistic Data Structures"

    sampler_init = '''"""Stream ingestion facade for reservoir sampling."""

from src.sampler.reservoir_buffer import ReservoirBuffer
from src.sampler.probability_engine import ProbabilityEngine


class StreamSampler:
    """Consumes an unbounded stream and maintains a uniform random sample of size K."""

    def __init__(self, capacity: int, seed: int | None = 42):
        if capacity <= 0:
            raise ValueError("Capacity must be positive integer")
        self.capacity = capacity
        self.engine = ProbabilityEngine(seed=seed)
        self.buffer = ReservoirBuffer(capacity=capacity)
        self.total_seen = 0

    def feed(self, item: str) -> bool:
        """Feeds one item from stream. Returns True if accepted into reservoir."""
        self.total_seen += 1
        current_count = self.total_seen
        # Defect: Ignores buffer capacity check and feeds bad count to probability engine
        if self.buffer.is_full():
            # Defect: passes inverted capacity
            should_replace, slot = self.engine.should_replace(self.capacity, current_count - 1)
            if should_replace:
                self.buffer.replace_at(slot, item)
                return True
            return False
        else:
            self.buffer.append(item)
            return True

    def get_sample(self) -> list[str]:
        return self.buffer.get_items()

    def get_count(self) -> int:
        return self.total_seen
'''

    buffer_init = '''"""Reservoir storage buffer maintaining fixed capacity."""


class ReservoirBuffer:
    """Internal bounded buffer storing sampled elements."""

    def __init__(self, capacity: int):
        self.capacity = capacity
        self._items: list[str] = []

    def is_full(self) -> bool:
        # Defect: Off-by-one in fullness check
        return len(self._items) > self.capacity

    def append(self, item: str) -> None:
        if len(self._items) >= self.capacity:
            raise OverflowError("Reservoir capacity exceeded")
        self._items.append(item)

    def replace_at(self, index: int, item: str) -> None:
        # Defect: Always overwrites index 0 regardless of provided index
        if not self._items:
            raise IndexError("Cannot replace in empty buffer")
        self._items[0] = item

    def get_items(self) -> list[str]:
        return list(self._items)

    def size(self) -> int:
        return len(self._items)
'''

    engine_init = '''"""Probability engine calculating Algorithm R replacement decisions."""

import random


class ProbabilityEngine:
    """Calculates replacement inclusion and slot selection for reservoir sampling."""

    def __init__(self, seed: int | None = None):
        self._prng = random.Random(seed)

    def should_replace(self, k: int, n: int) -> tuple[bool, int]:
        """Algorithm R: element n replaces an existing element with probability k / n."""
        if n <= 0 or k <= 0:
            return False, -1
        # Defect: Inverted inequality and wrong replacement slot range
        pick = self._prng.randint(1, n)
        if pick > k:
            # Replaces with wrong slot (out of bounds)
            slot = self._prng.randint(0, k)
            return True, slot
        return False, -1

    def reset_seed(self, seed: int) -> None:
        self._prng.seed(seed)
'''

    sampler_ref = '''"""Stream ingestion facade for reservoir sampling."""

from src.sampler.reservoir_buffer import ReservoirBuffer
from src.sampler.probability_engine import ProbabilityEngine


class StreamSampler:
    """Consumes an unbounded stream and maintains a uniform random sample of size K."""

    def __init__(self, capacity: int, seed: int | None = 42):
        if capacity <= 0:
            raise ValueError("Capacity must be positive integer")
        self.capacity = capacity
        self.engine = ProbabilityEngine(seed=seed)
        self.buffer = ReservoirBuffer(capacity=capacity)
        self.total_seen = 0

    def feed(self, item: str) -> bool:
        """Feeds one item from stream. Returns True if accepted into reservoir."""
        self.total_seen += 1
        current_count = self.total_seen
        if self.buffer.is_full():
            should_replace, slot = self.engine.should_replace(self.capacity, current_count)
            if should_replace:
                self.buffer.replace_at(slot, item)
                return True
            return False
        else:
            self.buffer.append(item)
            return True

    def get_sample(self) -> list[str]:
        return self.buffer.get_items()

    def get_count(self) -> int:
        return self.total_seen
'''

    buffer_ref = '''"""Reservoir storage buffer maintaining fixed capacity."""


class ReservoirBuffer:
    """Internal bounded buffer storing sampled elements."""

    def __init__(self, capacity: int):
        if capacity <= 0:
            raise ValueError("Capacity must be positive")
        self.capacity = capacity
        self._items: list[str] = []

    def is_full(self) -> bool:
        return len(self._items) >= self.capacity

    def append(self, item: str) -> None:
        if len(self._items) >= self.capacity:
            raise OverflowError("Reservoir capacity exceeded")
        self._items.append(item)

    def replace_at(self, index: int, item: str) -> None:
        if not (0 <= index < len(self._items)):
            raise IndexError(f"Index {index} out of bounds for buffer of size {len(self._items)}")
        self._items[index] = item

    def get_items(self) -> list[str]:
        return list(self._items)

    def size(self) -> int:
        return len(self._items)
'''

    engine_ref = '''"""Probability engine calculating Algorithm R replacement decisions."""

import random


class ProbabilityEngine:
    """Calculates replacement inclusion and slot selection for reservoir sampling."""

    def __init__(self, seed: int | None = None):
        self._prng = random.Random(seed)

    def should_replace(self, k: int, n: int) -> tuple[bool, int]:
        """Algorithm R: element n replaces an existing element with probability k / n."""
        if n <= 0 or k <= 0:
            return False, -1
        # Algorithm R: item at 1-based index n replaces a random slot with probability k/n
        # Generated uniformly in [1, n]. If pick <= k, replace slot pick - 1 (in [0, k-1])
        pick = self._prng.randint(1, n)
        if pick <= k:
            slot = pick - 1
            return True, slot
        return False, -1

    def reset_seed(self, seed: int) -> None:
        self._prng.seed(seed)
'''

    test_acceptance = '''"""Acceptance tests for reservoir sampling algorithm and stream distribution."""

import pytest
from src.sampler.sampler import StreamSampler


def test_reservoir_initial_fill_and_capacity_bound():
    sampler = StreamSampler(capacity=5, seed=123)
    for i in range(5):
        accepted = sampler.feed(f"item_{i}")
        assert accepted is True
    assert len(sampler.get_sample()) == 5
    assert sampler.get_sample() == [f"item_{i}" for i in range(5)]
    assert sampler.get_count() == 5


def test_algorithm_r_replacement_and_uniformity():
    sampler = StreamSampler(capacity=3, seed=999)
    # Feed 20 elements
    for i in range(20):
        sampler.feed(f"val_{i}")
    sample = sampler.get_sample()
    assert len(sample) == 3
    # Check that sample contains elements from later in the stream, not just index 0
    assert sampler.get_count() == 20
    # Invariant: capacity never exceeded
    assert len(set(sample)) == 3
    # At least one item replaced later
    has_later = any(int(x.split("_")[1]) >= 3 for x in sample)
    assert has_later is True


def test_invalid_capacity_rejected():
    with pytest.raises(ValueError):
        StreamSampler(capacity=0)
    with pytest.raises(ValueError):
        StreamSampler(capacity=-5)
'''

    test_invariants = '''"""Invariant tests for buffer boundaries, index safety, and PRNG integrity."""

import pytest
from src.sampler.reservoir_buffer import ReservoirBuffer
from src.sampler.probability_engine import ProbabilityEngine


def test_buffer_boundary_invariants():
    buf = ReservoirBuffer(capacity=2)
    assert buf.is_full() is False
    buf.append("a")
    assert buf.is_full() is False
    buf.append("b")
    assert buf.is_full() is True
    with pytest.raises(OverflowError):
        buf.append("c")
    # Replace at valid index
    buf.replace_at(1, "b_updated")
    assert buf.get_items() == ["a", "b_updated"]
    # Replace out of bounds raises IndexError
    with pytest.raises(IndexError):
        buf.replace_at(2, "bad")
    with pytest.raises(IndexError):
        buf.replace_at(-1, "bad")


def test_probability_engine_algorithm_r_bounds():
    engine = ProbabilityEngine(seed=42)
    # When n <= k, probability is 1.0 (though engine is only called when n > k)
    # Verify slot selection is always within [0, k-1]
    k = 5
    for n in range(6, 100):
        replace, slot = engine.should_replace(k, n)
        if replace:
            assert 0 <= slot < k
'''

    difficulty = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Stream pipeline with facade delegating to buffer and PRNG engine",
        cross_boundary_contracts="Typed replacement decision (bool, int) synchronized across buffer and facade",
        state_concurrency_requirements="Sequential stream processing with deterministic pseudorandom sampling state",
        expected_reasoning_horizon="Algorithm R uniform sampling probability coordination across stream boundaries",
        expected_non_local_failure_modes="Single-file patch to buffer or engine fails stream distribution or slot invariance",
        why_int5_alone_insufficient="Local trace does not expose non-uniformity across stream or capacity leakage",
        why_not_merely_more_tokens="Requires coordinated probabilistic index replacement math across 3 coupled files",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Reservoir Sampling Stream with Dynamic Replacement Probabilities",
        tier=tier,
        domain_family=domain_family,
        description="Implement an unbounded stream reservoir sampler using Algorithm R with dynamic replacement probabilities, strict capacity bounds, and slot replacement integrity across 3 files.",
        acceptance_criteria=(
            "Sampler maintains exactly capacity K elements on unbounded stream input.",
            "Algorithm R uniform replacement math replaces slots in [0, K-1] with probability K/n.",
            "Invalid non-positive capacity values raise ValueError on initialization.",
        ),
        invariant_criteria=(
            "Buffer capacity boundary strictly prevents overflow beyond K elements.",
            "Slot replacement outside [0, K-1] raises IndexError and preserves buffer integrity.",
            "Probability engine returns valid slot bounds and deterministic PRNG behavior.",
        ),
        initial_files={
            "src/sampler/sampler.py": sampler_init,
            "src/sampler/reservoir_buffer.py": buffer_init,
            "src/sampler/probability_engine.py": engine_init,
        },
        reference_solution={
            "src/sampler/sampler.py": sampler_ref,
            "src/sampler/reservoir_buffer.py": buffer_ref,
            "src/sampler/probability_engine.py": engine_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=difficulty,
        expected_files=[
            "src/sampler/sampler.py",
            "src/sampler/reservoir_buffer.py",
            "src/sampler/probability_engine.py",
        ],
    )


# =============================================================================
# CANDIDATE 38 (Tier 1: FAM-13)
# =============================================================================

def build_candidate_38() -> CandidateTaskPackage:
    """Tier 1: Semantic Version Range Constraint Solver & Compatibility Matrix (3 files)."""
    task_id = "p8e-calibration-38"
    tier = "Tier 1"
    domain_family = "Constraint Satisfaction & Dependency Resolution"

    solver_init = '''"""Dependency constraint solver evaluating package compatibility."""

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
'''

    parser_init = '''"""SemVer 2.0 parser and comparison model."""


class SemVer:
    """Semantic version tuple (major, minor, patch)."""

    def __init__(self, major: int, minor: int, patch: int, prerelease: str = ""):
        self.major = major
        self.minor = minor
        self.patch = patch
        self.prerelease = prerelease

    @classmethod
    def parse(cls, version_str: str) -> "SemVer":
        cleaned = version_str.strip().lstrip("v")
        prerelease = ""
        if "-" in cleaned:
            cleaned, prerelease = cleaned.split("-", 1)
        parts = cleaned.split(".")
        if len(parts) != 3:
            raise ValueError(f"Invalid semver string: {version_str}")
        # Defect: Stores parts as strings, breaking numerical comparisons
        return cls(int(parts[0]), int(parts[1]), int(parts[2]), prerelease)

    def to_tuple(self) -> tuple[int, int, int]:
        return (self.major, self.minor, self.patch)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return False
        return self.to_tuple() == other.to_tuple()

    def __lt__(self, other: "SemVer") -> bool:
        # Defect: Inverted comparison
        return self.to_tuple() > other.to_tuple()

    def __le__(self, other: "SemVer") -> bool:
        return self < other or self == other

    def __gt__(self, other: "SemVer") -> bool:
        return not (self <= other)

    def __ge__(self, other: "SemVer") -> bool:
        return not (self < other)

    def __str__(self) -> str:
        base = f"{self.major}.{self.minor}.{self.patch}"
        return f"{base}-{self.prerelease}" if self.prerelease else base
'''

    evaluator_init = '''"""Range constraint evaluator supporting ^, ~, >=, <=, >, <, and =."""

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
'''

    solver_ref = '''"""Dependency constraint solver evaluating package compatibility."""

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
        # Sort versions in descending semantic order
        sorted_versions = sorted(parsed_versions, reverse=True)

        for candidate in sorted_versions:
            # Must satisfy all constraints
            if all(self.evaluator.satisfies(candidate, c) for c in constraints):
                return str(candidate)

        raise VersionConflictError(f"No version satisfies constraints: {constraints}")
'''

    parser_ref = '''"""SemVer 2.0 parser and comparison model."""


class SemVer:
    """Semantic version tuple (major, minor, patch)."""

    def __init__(self, major: int, minor: int, patch: int, prerelease: str = ""):
        self.major = int(major)
        self.minor = int(minor)
        self.patch = int(patch)
        self.prerelease = prerelease

    @classmethod
    def parse(cls, version_str: str) -> "SemVer":
        cleaned = version_str.strip().lstrip("v")
        prerelease = ""
        if "-" in cleaned:
            cleaned, prerelease = cleaned.split("-", 1)
        parts = cleaned.split(".")
        if len(parts) != 3:
            raise ValueError(f"Invalid semver string: {version_str}")
        try:
            return cls(int(parts[0]), int(parts[1]), int(parts[2]), prerelease)
        except ValueError as err:
            raise ValueError(f"Non-integer semver components: {version_str}") from err

    def to_tuple(self) -> tuple[int, int, int]:
        return (self.major, self.minor, self.patch)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return False
        return self.to_tuple() == other.to_tuple() and self.prerelease == other.prerelease

    def __lt__(self, other: "SemVer") -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        if self.to_tuple() != other.to_tuple():
            return self.to_tuple() < other.to_tuple()
        # SemVer 2.0: normal version has higher precedence than prerelease
        if self.prerelease and not other.prerelease:
            return True
        if not self.prerelease and other.prerelease:
            return False
        return self.prerelease < other.prerelease

    def __le__(self, other: "SemVer") -> bool:
        return self < other or self == other

    def __gt__(self, other: "SemVer") -> bool:
        return not (self <= other)

    def __ge__(self, other: "SemVer") -> bool:
        return not (self < other)

    def __str__(self) -> str:
        base = f"{self.major}.{self.minor}.{self.patch}"
        return f"{base}-{self.prerelease}" if self.prerelease else base
'''

    evaluator_ref = '''"""Range constraint evaluator supporting ^, ~, >=, <=, >, <, and =."""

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
'''

    test_acceptance = '''"""Acceptance tests for SemVer constraint resolution and solver mechanics."""

import pytest
from src.semver_solver.solver import DependencySolver, VersionConflictError


def test_resolve_caret_and_tilde_constraints():
    solver = DependencySolver()
    pool = ["1.0.0", "1.2.0", "1.2.4", "1.3.0", "2.0.0", "2.1.0"]
    # Caret constraint ^1.2.0 allows up to < 2.0.0
    res = solver.resolve(pool, ["^1.2.0"])
    assert res == "1.3.0"

    # Tilde constraint ~1.2.0 allows up to < 1.3.0
    res_tilde = solver.resolve(pool, ["~1.2.0"])
    assert res_tilde == "1.2.4"


def test_resolve_multiple_intersecting_constraints():
    solver = DependencySolver()
    pool = ["1.1.0", "1.2.0", "1.2.5", "1.3.0", "1.4.0"]
    # Intersection: >=1.2.0 and <1.3.0
    res = solver.resolve(pool, [">=1.2.0", "<1.3.0"])
    assert res == "1.2.5"


def test_conflict_raises_exception():
    solver = DependencySolver()
    pool = ["1.0.0", "1.1.0", "2.0.0"]
    # Incompatible constraints
    with pytest.raises(VersionConflictError):
        solver.resolve(pool, [">=2.0.0", "<1.5.0"])
'''

    test_invariants = '''"""Invariant tests for SemVer parsing, ordering, and caret operator mathematics."""

import pytest
from src.semver_solver.version_parser import SemVer
from src.semver_solver.constraint_evaluator import ConstraintEvaluator


def test_semver_numerical_ordering_invariant():
    v1 = SemVer.parse("1.2.9")
    v2 = SemVer.parse("1.2.10")
    # Numerical ordering must hold (10 > 9, unlike alphabetical)
    assert v1 < v2
    assert v2 > v1
    assert v1 != v2

    v_major = SemVer.parse("2.0.0")
    assert v2 < v_major


def test_caret_zero_major_invariants():
    evaluator = ConstraintEvaluator()
    # ^0.2.3 must allow 0.2.4 but reject 0.3.0
    c = "^0.2.3"
    assert evaluator.satisfies(SemVer.parse("0.2.3"), c) is True
    assert evaluator.satisfies(SemVer.parse("0.2.9"), c) is True
    assert evaluator.satisfies(SemVer.parse("0.3.0"), c) is False
    assert evaluator.satisfies(SemVer.parse("0.2.2"), c) is False
'''

    difficulty = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=3,
        relevant_modules_count=3,
        dependency_graph_characteristics="Hierarchical solver pipeline (solver -> evaluator -> semver parser)",
        cross_boundary_contracts="Semantic version parsing tuple and comparator protocol across solver modules",
        state_concurrency_requirements="Stateless deterministic range intersection and resolution algebra",
        expected_reasoning_horizon="SemVer 2.0 range bounds and multi-constraint intersection across 3 modules",
        expected_non_local_failure_modes="Single-file patch to parser or evaluator breaks caret bounds or resolution order",
        why_int5_alone_insufficient="Local traceback does not expose multi-version range conflict semantics",
        why_not_merely_more_tokens="Requires rigorous algebraic SemVer comparison and constraint handling across 3 files",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Semantic Version Range Constraint Solver & Compatibility Matrix",
        tier=tier,
        domain_family=domain_family,
        description="Implement a SemVer 2.0 dependency constraint solver supporting caret, tilde, and comparison operators with multi-constraint intersection across 3 files.",
        acceptance_criteria=(
            "Solver resolves highest available version satisfying multiple intersecting constraints.",
            "Caret (^) and tilde (~) range operators enforce correct SemVer 2.0 upper bound limits.",
            "Unsatisfiable constraint combinations raise VersionConflictError with descriptive message.",
        ),
        invariant_criteria=(
            "SemVer comparison enforces numerical precedence rather than lexical string comparison.",
            "Zero-major caret constraints (^0.2.3) strictly forbid minor version increments (>=0.3.0).",
            "Parser correctly extracts major, minor, patch, and prerelease components without data loss.",
        ),
        initial_files={
            "src/semver_solver/solver.py": solver_init,
            "src/semver_solver/version_parser.py": parser_init,
            "src/semver_solver/constraint_evaluator.py": evaluator_init,
        },
        reference_solution={
            "src/semver_solver/solver.py": solver_ref,
            "src/semver_solver/version_parser.py": parser_ref,
            "src/semver_solver/constraint_evaluator.py": evaluator_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=difficulty,
        expected_files=[
            "src/semver_solver/solver.py",
            "src/semver_solver/version_parser.py",
            "src/semver_solver/constraint_evaluator.py",
        ],
    )

# =============================================================================
# CANDIDATE 39 (Tier 2: FAM-T2-01)
# =============================================================================

def build_candidate_39() -> CandidateTaskPackage:
    """Tier 2: Circuit Breaker with Half-Open Probing & Failure Rate Sliding Window (4 files)."""
    task_id = "p8e-calibration-39"
    tier = "Tier 2"
    domain_family = "Fault Tolerance & Resilience Engineering"

    breaker_init = '''"""Circuit breaker execution wrapper."""

from src.circuit.state_manager import StateManager, CircuitState
from src.circuit.canary_probe import CanaryProbe
from src.circuit.failure_window import FailureWindow


class CircuitOpenError(Exception):
    """Raised when call is attempted on an open circuit."""
    pass


class CircuitBreaker:
    """Wraps callable executions with state-managed circuit breaking."""

    def __init__(self, failure_threshold: float = 0.5, recovery_timeout: float = 2.0, window_size: float = 10.0):
        self.state_mgr = StateManager(failure_threshold=failure_threshold, recovery_timeout=recovery_timeout, window_size=window_size)

    def execute(self, func, *args, **kwargs):
        # Defect: Does not check circuit state before executing function
        try:
            res = func(*args, **kwargs)
            self.state_mgr.record_success()
            return res
        except Exception as e:
            # Defect: Swallows error and does not re-raise
            self.state_mgr.record_failure()
            return None

    @property
    def state(self) -> CircuitState:
        return self.state_mgr.current_state
'''

    state_init = '''"""Circuit breaker state management and transitions."""

import time
from enum import Enum
from src.circuit.failure_window import FailureWindow
from src.circuit.canary_probe import CanaryProbe


class CircuitState(str, Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class StateManager:
    """Manages CLOSED, OPEN, and HALF_OPEN state machine transitions."""

    def __init__(self, failure_threshold: float = 0.5, recovery_timeout: float = 2.0, window_size: float = 10.0):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.current_state = CircuitState.CLOSED
        self.window = FailureWindow(window_size_seconds=window_size)
        self.canary = CanaryProbe(max_probes=3)
        self.last_transition_time = time.time()

    def before_call(self, now: float | None = None) -> bool:
        ts = now if now is not None else time.time()
        # Defect: Never transitions from OPEN to HALF_OPEN
        if self.current_state == CircuitState.OPEN:
            return False
        return True

    def record_success(self, now: float | None = None) -> None:
        ts = now if now is not None else time.time()
        self.window.record(is_failure=False, timestamp=ts)
        # Defect: Does not notify canary in HALF_OPEN

    def record_failure(self, now: float | None = None) -> None:
        ts = now if now is not None else time.time()
        self.window.record(is_failure=True, timestamp=ts)
        # Defect: Only checks window size rather than failure rate
        if self.window.total_events() >= 5:
            self.current_state = CircuitState.OPEN
'''

    window_init = '''"""Sliding window tracking call failure statistics."""


class FailureWindow:
    """Tracks successes and failures within a sliding time window."""

    def __init__(self, window_size_seconds: float = 10.0):
        self.window_size = window_size_seconds
        self._events: list[tuple[float, bool]] = []

    def record(self, is_failure: bool, timestamp: float) -> None:
        self._events.append((timestamp, is_failure))

    def failure_rate(self, now: float) -> float:
        # Defect: Divides failures by window size instead of total calls
        failures = sum(1 for ts, is_fail in self._events if is_fail)
        if self.window_size <= 0:
            return 0.0
        return failures / self.window_size

    def total_events(self) -> int:
        return len(self._events)
'''

    canary_init = '''"""Canary trial probe coordinator for half-open recovery."""


class CanaryProbe:
    """Controls trial requests during HALF_OPEN circuit state."""

    def __init__(self, max_probes: int = 3, success_threshold: int = 2):
        self.max_probes = max_probes
        self.success_threshold = success_threshold
        self.probes_in_flight = 0
        self.consecutive_successes = 0

    def can_probe(self) -> bool:
        # Defect: Unbounded canary executions allowed
        return True

    def record_success(self) -> bool:
        # Defect: Decrements counter incorrectly
        self.consecutive_successes += 1
        return self.consecutive_successes >= self.success_threshold

    def record_failure(self) -> None:
        self.consecutive_successes = 0
'''

    breaker_ref = '''"""Circuit breaker execution wrapper."""

from src.circuit.state_manager import StateManager, CircuitState
from src.circuit.canary_probe import CanaryProbe
from src.circuit.failure_window import FailureWindow


class CircuitOpenError(Exception):
    """Raised when call is attempted on an open circuit."""
    pass


class CircuitBreaker:
    """Wraps callable executions with state-managed circuit breaking."""

    def __init__(self, failure_threshold: float = 0.5, recovery_timeout: float = 2.0, window_size: float = 10.0, min_calls: int = 4):
        self.state_mgr = StateManager(
            failure_threshold=failure_threshold,
            recovery_timeout=recovery_timeout,
            window_size=window_size,
            min_calls=min_calls
        )

    def execute(self, func, *args, **kwargs):
        if not self.state_mgr.before_call():
            raise CircuitOpenError("Circuit is OPEN: request rejected")

        try:
            res = func(*args, **kwargs)
            self.state_mgr.record_success()
            return res
        except Exception:
            self.state_mgr.record_failure()
            raise

    @property
    def state(self) -> CircuitState:
        return self.state_mgr.current_state
'''

    state_ref = '''"""Circuit breaker state management and transitions."""

import time
from enum import Enum
from src.circuit.failure_window import FailureWindow
from src.circuit.canary_probe import CanaryProbe


class CircuitState(str, Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class StateManager:
    """Manages CLOSED, OPEN, and HALF_OPEN state machine transitions."""

    def __init__(self, failure_threshold: float = 0.5, recovery_timeout: float = 2.0, window_size: float = 10.0, min_calls: int = 4):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.min_calls = min_calls
        self.current_state = CircuitState.CLOSED
        self.window = FailureWindow(window_size_seconds=window_size)
        self.canary = CanaryProbe(max_probes=3, success_threshold=2)
        self.last_transition_time = time.time()

    def before_call(self, now: float | None = None) -> bool:
        ts = now if now is not None else time.time()
        if self.current_state == CircuitState.OPEN:
            if ts - self.last_transition_time >= self.recovery_timeout:
                self.current_state = CircuitState.HALF_OPEN
                self.last_transition_time = ts
                self.canary.reset()
                return self.canary.can_probe()
            return False

        if self.current_state == CircuitState.HALF_OPEN:
            return self.canary.can_probe()

        return True

    def record_success(self, now: float | None = None) -> None:
        ts = now if now is not None else time.time()
        if self.current_state == CircuitState.HALF_OPEN:
            recovered = self.canary.record_success()
            if recovered:
                self.current_state = CircuitState.CLOSED
                self.last_transition_time = ts
                self.window.clear()
        else:
            self.window.record(is_failure=False, timestamp=ts)

    def record_failure(self, now: float | None = None) -> None:
        ts = now if now is not None else time.time()
        if self.current_state == CircuitState.HALF_OPEN:
            # Immediate trip back to OPEN on probe failure
            self.current_state = CircuitState.OPEN
            self.last_transition_time = ts
            self.canary.record_failure()
        else:
            self.window.record(is_failure=True, timestamp=ts)
            if self.window.total_events(ts) >= self.min_calls:
                rate = self.window.failure_rate(ts)
                if rate >= self.failure_threshold:
                    self.current_state = CircuitState.OPEN
                    self.last_transition_time = ts
'''

    window_ref = '''"""Sliding window tracking call failure statistics."""


class FailureWindow:
    """Tracks successes and failures within a sliding time window."""

    def __init__(self, window_size_seconds: float = 10.0):
        self.window_size = window_size_seconds
        self._events: list[tuple[float, bool]] = []

    def record(self, is_failure: bool, timestamp: float) -> None:
        self._events.append((timestamp, is_failure))

    def _prune(self, now: float) -> None:
        cutoff = now - self.window_size
        self._events = [(ts, is_fail) for ts, is_fail in self._events if ts >= cutoff]

    def failure_rate(self, now: float) -> float:
        self._prune(now)
        if not self._events:
            return 0.0
        failures = sum(1 for _, is_fail in self._events if is_fail)
        return failures / len(self._events)

    def total_events(self, now: float) -> int:
        self._prune(now)
        return len(self._events)

    def clear(self) -> None:
        self._events.clear()
'''

    canary_ref = '''"""Canary trial probe coordinator for half-open recovery."""


class CanaryProbe:
    """Controls trial requests during HALF_OPEN circuit state."""

    def __init__(self, max_probes: int = 3, success_threshold: int = 2):
        self.max_probes = max_probes
        self.success_threshold = success_threshold
        self.probes_used = 0
        self.consecutive_successes = 0

    def can_probe(self) -> bool:
        return self.probes_used < self.max_probes

    def record_success(self) -> bool:
        self.probes_used += 1
        self.consecutive_successes += 1
        return self.consecutive_successes >= self.success_threshold

    def record_failure(self) -> None:
        self.probes_used += 1
        self.consecutive_successes = 0

    def reset(self) -> None:
        self.probes_used = 0
        self.consecutive_successes = 0
'''

    test_acceptance = '''"""Acceptance tests for circuit breaker state transitions and execution wrapping."""

import pytest
import time
from src.circuit.circuit_breaker import CircuitBreaker, CircuitOpenError
from src.circuit.state_manager import CircuitState


def test_circuit_normal_execution_and_trip():
    cb = CircuitBreaker(failure_threshold=0.5, recovery_timeout=0.2, window_size=5.0, min_calls=4)
    assert cb.state == CircuitState.CLOSED

    # 2 successes
    assert cb.execute(lambda: 42) == 42
    assert cb.execute(lambda: 100) == 100

    # 2 failures -> 2/4 = 50% >= threshold 0.5 -> trips to OPEN
    def bad_call():
        raise RuntimeError("Service failure")

    with pytest.raises(RuntimeError):
        cb.execute(bad_call)
    with pytest.raises(RuntimeError):
        cb.execute(bad_call)

    assert cb.state == CircuitState.OPEN

    # Next call rejected immediately
    with pytest.raises(CircuitOpenError):
        cb.execute(lambda: 999)


def test_circuit_recovery_to_closed():
    cb = CircuitBreaker(failure_threshold=0.5, recovery_timeout=0.1, window_size=5.0, min_calls=2)

    def fail():
        raise ValueError("Boom")

    with pytest.raises(ValueError):
        cb.execute(fail)
    with pytest.raises(ValueError):
        cb.execute(fail)

    assert cb.state == CircuitState.OPEN

    # Wait for recovery timeout
    time.sleep(0.15)

    # First call in HALF_OPEN succeeds
    assert cb.execute(lambda: "recovered1") == "recovered1"
    assert cb.state == CircuitState.HALF_OPEN

    # Second call succeeds -> meets success threshold (2) -> transitions to CLOSED
    assert cb.execute(lambda: "recovered2") == "recovered2"
    assert cb.state == CircuitState.CLOSED
'''

    test_invariants = '''"""Invariant tests for sliding window error rate and canary trial bounds."""

import pytest
import time
from src.circuit.failure_window import FailureWindow
from src.circuit.canary_probe import CanaryProbe


def test_failure_window_pruning_and_ratio():
    fw = FailureWindow(window_size_seconds=1.0)
    t0 = 1000.0
    fw.record(False, t0)
    fw.record(True, t0 + 0.1)
    assert fw.total_events(t0 + 0.2) == 2
    assert fw.failure_rate(t0 + 0.2) == 0.5

    # After 1.5 seconds, older events pruned
    assert fw.total_events(t0 + 1.5) == 0
    assert fw.failure_rate(t0 + 1.5) == 0.0


def test_canary_probe_limits():
    probe = CanaryProbe(max_probes=2, success_threshold=2)
    assert probe.can_probe() is True
    rec = probe.record_success()
    assert rec is False
    assert probe.can_probe() is True
    rec2 = probe.record_success()
    assert rec2 is True
    assert probe.can_probe() is False
'''

    difficulty = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=4,
        relevant_modules_count=4,
        dependency_graph_characteristics="Hierarchical resilience pipeline (breaker -> state_manager -> failure_window & canary_probe)",
        cross_boundary_contracts="Typed state machine enum and sliding window statistics protocol across 4 modules",
        state_concurrency_requirements="Time-sensitive state transitions with timeout progression and sliding bucket pruning",
        expected_reasoning_horizon="Four-module coordinated state transitions (CLOSED, OPEN, HALF_OPEN) with probe tracking",
        expected_non_local_failure_modes="Patching state manager alone fails window pruning or canary limit invariance",
        why_int5_alone_insufficient="Local traceback does not expose state transition timing or trial limit leakage",
        why_not_merely_more_tokens="Requires rigorous time-window math and multi-state machine invariants across 4 files",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Circuit Breaker with Half-Open Probing & Failure Rate Sliding Window",
        tier=tier,
        domain_family=domain_family,
        description="Implement a fault-tolerant circuit breaker with sliding window error rates, half-open trial probing, and recovery timers across 4 files.",
        acceptance_criteria=(
            "Circuit transitions from CLOSED to OPEN when error rate exceeds threshold over min calls.",
            "OPEN circuit rejects calls immediately with CircuitOpenError without executing wrapped function.",
            "Circuit transitions to HALF_OPEN after recovery timeout and closes upon consecutive canary successes.",
        ),
        invariant_criteria=(
            "Sliding window prunes outdated events past window size and calculates exact failure ratios.",
            "Canary probe strictly limits trials in HALF_OPEN to max_probes and detects health threshold.",
            "Circuit breaker re-raises underlying functional exceptions while updating state metrics.",
        ),
        initial_files={
            "src/circuit/circuit_breaker.py": breaker_init,
            "src/circuit/state_manager.py": state_init,
            "src/circuit/failure_window.py": window_init,
            "src/circuit/canary_probe.py": canary_init,
        },
        reference_solution={
            "src/circuit/circuit_breaker.py": breaker_ref,
            "src/circuit/state_manager.py": state_ref,
            "src/circuit/failure_window.py": window_ref,
            "src/circuit/canary_probe.py": canary_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=difficulty,
        expected_files=[
            "src/circuit/circuit_breaker.py",
            "src/circuit/state_manager.py",
            "src/circuit/failure_window.py",
            "src/circuit/canary_probe.py",
        ],
    )


# =============================================================================
# CANDIDATE 40 (Tier 2: FAM-T2-02)
# =============================================================================

def build_candidate_40() -> CandidateTaskPackage:
    """Tier 2: Bounded Work-Stealing Task Scheduler with Thief Contention Arbitration (4 files)."""
    task_id = "p8e-calibration-40"
    tier = "Tier 2"
    domain_family = "Concurrent Scheduling & Work-Stealing"

    sched_init = '''"""Work-stealing scheduler facade."""

import threading
from src.stealing_scheduler.worker_thread import WorkerThread
from src.stealing_scheduler.work_deque import WorkDeque
from src.stealing_scheduler.thief_arbiter import ThiefArbiter


class WorkStealingScheduler:
    """Coordinates a pool of workers with work-stealing load balancing."""

    def __init__(self, num_workers: int = 2):
        if num_workers <= 0:
            raise ValueError("Worker count must be positive")
        self.num_workers = num_workers
        self.arbiter = ThiefArbiter()
        self.workers: list[WorkerThread] = []
        self._next_worker = 0
        for i in range(num_workers):
            deque = WorkDeque()
            worker = WorkerThread(worker_id=i, local_deque=deque, arbiter=self.arbiter, scheduler=self)
            self.workers.append(worker)

    def submit(self, task_id: str, func, *args) -> None:
        # Defect: Always dumps tasks into worker 0 instead of balancing
        self.workers[0].local_deque.push_bottom((task_id, func, args))

    def start(self) -> None:
        for w in self.workers:
            w.start()

    def shutdown(self, timeout: float = 2.0) -> None:
        for w in self.workers:
            w.stop()
        for w in self.workers:
            # Defect: Joins without stopping other workers
            w.join(timeout=timeout)

    def get_executed_tasks(self) -> list[str]:
        executed = []
        for w in self.workers:
            executed.extend(w.get_completed())
        return executed
'''

    worker_init = '''"""Worker thread executing local deque and stealing on idle."""

import threading
import time
from src.stealing_scheduler.work_deque import WorkDeque
from src.stealing_scheduler.thief_arbiter import ThiefArbiter


class WorkerThread(threading.Thread):
    """Worker running tasks from local deque or stealing from peers."""

    def __init__(self, worker_id: int, local_deque: WorkDeque, arbiter: ThiefArbiter, scheduler):
        super().__init__(daemon=True)
        self.worker_id = worker_id
        self.local_deque = local_deque
        self.arbiter = arbiter
        self.scheduler = scheduler
        self._running = True
        self.completed_tasks: list[str] = []

    def run(self) -> None:
        while self._running:
            task = self.local_deque.pop_bottom()
            if task:
                task_id, fn, args = task
                fn(*args)
                self.completed_tasks.append(task_id)
            else:
                # Defect: Busy-loops without stealing from peers
                time.sleep(0.01)

    def stop(self) -> None:
        self._running = False

    def get_completed(self) -> list[str]:
        return list(self.completed_tasks)
'''

    deque_init = '''"""Work deque with bottom push/pop and top steal."""

import threading
from collections import deque


class WorkDeque:
    """Double-ended work queue: owner uses bottom (LIFO), thieves steal top (FIFO)."""

    def __init__(self):
        self._items = deque()
        self._lock = threading.Lock()

    def push_bottom(self, task) -> None:
        with self._lock:
            self._items.append(task)

    def pop_bottom(self):
        with self._lock:
            # Defect: Pops top (FIFO) instead of bottom (LIFO)
            if self._items:
                return self._items.popleft()
            return None

    def steal_top(self):
        # Defect: Pops from bottom instead of top
        with self._lock:
            if self._items:
                return self._items.pop()
            return None

    def size(self) -> int:
        with self._lock:
            return len(self._items)
'''

    arbiter_init = '''"""Arbiter selecting steal victims and backoff contention."""

import random
import time


class ThiefArbiter:
    """Manages victim selection and contention backoff."""

    def __init__(self, seed: int = 42):
        self._rng = random.Random(seed)

    def select_victim(self, thief_id: int, total_workers: int) -> int | None:
        if total_workers <= 1:
            return None
        # Defect: May select thief_id itself as victim
        return self._rng.randint(0, total_workers - 1)

    def backoff(self) -> None:
        # Defect: No backoff delay
        pass
'''

    sched_ref = '''"""Work-stealing scheduler facade."""

import threading
from src.stealing_scheduler.worker_thread import WorkerThread
from src.stealing_scheduler.work_deque import WorkDeque
from src.stealing_scheduler.thief_arbiter import ThiefArbiter


class WorkStealingScheduler:
    """Coordinates a pool of workers with work-stealing load balancing."""

    def __init__(self, num_workers: int = 2):
        if num_workers <= 0:
            raise ValueError("Worker count must be positive")
        self.num_workers = num_workers
        self.arbiter = ThiefArbiter()
        self.workers: list[WorkerThread] = []
        self._next_worker = 0
        for i in range(num_workers):
            deque = WorkDeque()
            worker = WorkerThread(worker_id=i, local_deque=deque, arbiter=self.arbiter, scheduler=self)
            self.workers.append(worker)

    def submit(self, task_id: str, func, *args) -> None:
        # Round-robin distribution to initial deques
        target_worker = self.workers[self._next_worker % self.num_workers]
        self._next_worker += 1
        target_worker.local_deque.push_bottom((task_id, func, args))

    def start(self) -> None:
        for w in self.workers:
            w.start()

    def shutdown(self, timeout: float = 2.0) -> None:
        for w in self.workers:
            w.stop()
        for w in self.workers:
            w.join(timeout=timeout)

    def get_executed_tasks(self) -> list[str]:
        executed = []
        for w in self.workers:
            executed.extend(w.get_completed())
        return executed
'''

    worker_ref = '''"""Worker thread executing local deque and stealing on idle."""

import threading
import time
from src.stealing_scheduler.work_deque import WorkDeque
from src.stealing_scheduler.thief_arbiter import ThiefArbiter


class WorkerThread(threading.Thread):
    """Worker running tasks from local deque or stealing from peers."""

    def __init__(self, worker_id: int, local_deque: WorkDeque, arbiter: ThiefArbiter, scheduler):
        super().__init__(daemon=True)
        self.worker_id = worker_id
        self.local_deque = local_deque
        self.arbiter = arbiter
        self.scheduler = scheduler
        self._running = True
        self.completed_tasks: list[str] = []
        self._lock = threading.Lock()

    def run(self) -> None:
        while self._running:
            task = self.local_deque.pop_bottom()
            if task:
                task_id, fn, args = task
                try:
                    fn(*args)
                except Exception:
                    pass
                with self._lock:
                    self.completed_tasks.append(task_id)
            else:
                # Local deque empty: attempt to steal from peer
                victim_id = self.arbiter.select_victim(self.worker_id, len(self.scheduler.workers))
                if victim_id is not None:
                    victim_deque = self.scheduler.workers[victim_id].local_deque
                    stolen = victim_deque.steal_top()
                    if stolen:
                        task_id, fn, args = stolen
                        try:
                            fn(*args)
                        except Exception:
                            pass
                        with self._lock:
                            self.completed_tasks.append(task_id)
                        continue
                self.arbiter.backoff()

    def stop(self) -> None:
        self._running = False

    def get_completed(self) -> list[str]:
        with self._lock:
            return list(self.completed_tasks)
'''

    deque_ref = '''"""Work deque with bottom push/pop and top steal."""

import threading
from collections import deque


class WorkDeque:
    """Double-ended work queue: owner uses bottom (LIFO), thieves steal top (FIFO)."""

    def __init__(self):
        self._items = deque()
        self._lock = threading.Lock()

    def push_bottom(self, task) -> None:
        with self._lock:
            self._items.append(task)

    def pop_bottom(self):
        with self._lock:
            if self._items:
                return self._items.pop()
            return None

    def steal_top(self):
        with self._lock:
            if self._items:
                return self._items.popleft()
            return None

    def size(self) -> int:
        with self._lock:
            return len(self._items)
'''

    arbiter_ref = '''"""Arbiter selecting steal victims and backoff contention."""

import random
import time


class ThiefArbiter:
    """Manages victim selection and contention backoff."""

    def __init__(self, seed: int = 42):
        self._rng = random.Random(seed)

    def select_victim(self, thief_id: int, total_workers: int) -> int | None:
        if total_workers <= 1:
            return None
        candidates = [i for i in range(total_workers) if i != thief_id]
        return self._rng.choice(candidates)

    def backoff(self) -> None:
        time.sleep(0.005)
'''

    test_acceptance = '''"""Acceptance tests for work-stealing scheduler execution and load balancing."""

import pytest
import time
from src.stealing_scheduler.scheduler import WorkStealingScheduler


def test_work_stealing_balances_and_executes_all_tasks():
    scheduler = WorkStealingScheduler(num_workers=2)
    scheduler.start()

    # Submit 10 tasks
    results = []
    for i in range(10):
        scheduler.submit(f"task_{i}", lambda idx=i: results.append(idx))

    # Give workers time to execute and steal
    time.sleep(0.2)
    scheduler.shutdown()

    executed = scheduler.get_executed_tasks()
    assert len(executed) == 10
    assert set(executed) == {f"task_{i}" for i in range(10)}

    # Verify both workers executed at least one task (work-stealing / distribution occurred)
    w0_count = len(scheduler.workers[0].get_completed())
    w1_count = len(scheduler.workers[1].get_completed())
    assert w0_count > 0
    assert w1_count > 0
    assert w0_count + w1_count == 10


def test_invalid_worker_count():
    with pytest.raises(ValueError):
        WorkStealingScheduler(num_workers=0)
'''

    test_invariants = '''"""Invariant tests for WorkDeque LIFO/FIFO semantics and victim selection."""

import pytest
from src.stealing_scheduler.work_deque import WorkDeque
from src.stealing_scheduler.thief_arbiter import ThiefArbiter


def test_deque_lifo_owner_and_fifo_thief_invariants():
    deque = WorkDeque()
    deque.push_bottom("task_1")
    deque.push_bottom("task_2")
    deque.push_bottom("task_3")

    # Thief steals from top (FIFO): gets task_1
    stolen = deque.steal_top()
    assert stolen == "task_1"

    # Owner pops from bottom (LIFO): gets task_3
    popped = deque.pop_bottom()
    assert popped == "task_3"

    # Remaining item is task_2
    assert deque.pop_bottom() == "task_2"
    assert deque.pop_bottom() is None
    assert deque.steal_top() is None


def test_arbiter_victim_selection_excludes_self():
    arbiter = ThiefArbiter(seed=123)
    # Total workers = 3, thief_id = 1
    for _ in range(20):
        victim = arbiter.select_victim(thief_id=1, total_workers=3)
        assert victim in (0, 2)
        assert victim != 1

    # Single worker cannot steal
    assert arbiter.select_victim(thief_id=0, total_workers=1) is None
'''

    difficulty = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=4,
        relevant_modules_count=4,
        dependency_graph_characteristics="Concurrent thread network (scheduler -> worker -> work_deque & thief_arbiter)",
        cross_boundary_contracts="Chase-Lev work deque protocol and thread-safe steal contract across 4 modules",
        state_concurrency_requirements="Multi-threaded LIFO owner pop versus FIFO thief steal without duplicate execution",
        expected_reasoning_horizon="Thread synchronization and load-balancing coordination across 4 distinct modules",
        expected_non_local_failure_modes="Single-file patch to deque or arbiter fails victim exclusion or duplicate task prevention",
        why_int5_alone_insufficient="Local trace does not expose concurrency races or idle thread steal starvation",
        why_not_merely_more_tokens="Requires coordinated work-stealing concurrency primitives across 4 coupled files",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Bounded Work-Stealing Task Scheduler with Thief Contention Arbitration",
        tier=tier,
        domain_family=domain_family,
        description="Implement a multi-worker work-stealing scheduler with thread-safe deque LIFO/FIFO semantics and peer victim arbitration across 4 files.",
        acceptance_criteria=(
            "Scheduler completes all submitted tasks across worker pool without dropping jobs.",
            "Work-stealing distributes tasks across idle workers when one worker's deque is exhausted.",
            "Scheduler shuts down cleanly without thread leaks or unhandled exception crashes.",
        ),
        invariant_criteria=(
            "WorkDeque enforces LIFO owner pop and FIFO thief steal under concurrent access.",
            "Thief arbiter strictly excludes the requesting thief ID from candidate victim selection.",
            "Tasks execute exactly once with zero duplicate task completions across all workers.",
        ),
        initial_files={
            "src/stealing_scheduler/scheduler.py": sched_init,
            "src/stealing_scheduler/worker_thread.py": worker_init,
            "src/stealing_scheduler/work_deque.py": deque_init,
            "src/stealing_scheduler/thief_arbiter.py": arbiter_init,
        },
        reference_solution={
            "src/stealing_scheduler/scheduler.py": sched_ref,
            "src/stealing_scheduler/worker_thread.py": worker_ref,
            "src/stealing_scheduler/work_deque.py": deque_ref,
            "src/stealing_scheduler/thief_arbiter.py": arbiter_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=difficulty,
        expected_files=[
            "src/stealing_scheduler/scheduler.py",
            "src/stealing_scheduler/worker_thread.py",
            "src/stealing_scheduler/work_deque.py",
            "src/stealing_scheduler/thief_arbiter.py",
        ],
    )

# =============================================================================
# CANDIDATE 41 (Tier 3: FAM-T3-01)
# =============================================================================

def build_candidate_41() -> CandidateTaskPackage:
    """Tier 3: Raft Consensus State Machine with AppendEntries RPC & Leader Heartbeats (5 files)."""
    task_id = "p8e-calibration-41"
    tier = "Tier 3"
    domain_family = "Distributed Consensus & State Machine Replication"

    raft_init = '''"""Raft consensus node implementation."""

from enum import Enum
from src.raft_consensus.state_machine import KeyValueStateMachine
from src.raft_consensus.log_manager import LogManager, LogEntry
from src.raft_consensus.election_timer import ElectionTimer
from src.raft_consensus.rpc_transport import InMemoryRpcTransport


class RaftRole(str, Enum):
    FOLLOWER = "FOLLOWER"
    CANDIDATE = "CANDIDATE"
    LEADER = "LEADER"


class NotLeaderError(Exception):
    pass


class RaftNode:
    def __init__(self, node_id: str, peers: list[str], transport: InMemoryRpcTransport, min_timeout: float = 0.15, max_timeout: float = 0.30):
        self.node_id = node_id
        self.peers = peers
        self.transport = transport
        self.role = RaftRole.FOLLOWER
        self.current_term = 0
        self.voted_for: str | None = None
        self.state_machine = KeyValueStateMachine()
        self.log_mgr = LogManager()
        self.timer = ElectionTimer(min_timeout=min_timeout, max_timeout=max_timeout)
        self.transport.register_node(node_id, self)

    def handle_request_vote(self, term: int, candidate_id: str, last_log_index: int, last_log_term: int) -> dict:
        # Defect: Ignores term comparison and log completeness check
        self.voted_for = candidate_id
        return {"term": self.current_term, "vote_granted": True}

    def handle_append_entries(self, term: int, leader_id: str, prev_log_index: int, prev_log_term: int, entries: list[dict], leader_commit: int) -> dict:
        # Defect: Ignores prev_log_term mismatch check and does not advance commit index
        return {"term": self.current_term, "success": True, "match_index": prev_log_index + len(entries)}

    def start_election(self, now: float) -> bool:
        # Defect: Returns False immediately without voting or broadcasting
        return False

    def replicate_entry(self, command: dict) -> bool:
        # Defect: Appends locally without checking leader status or obtaining majority
        self.log_mgr.append(self.current_term, command)
        return True
'''

    raft_ref = '''"""Raft consensus node implementation."""

from enum import Enum
from src.raft_consensus.state_machine import KeyValueStateMachine
from src.raft_consensus.log_manager import LogManager, LogEntry
from src.raft_consensus.election_timer import ElectionTimer
from src.raft_consensus.rpc_transport import InMemoryRpcTransport


class RaftRole(str, Enum):
    FOLLOWER = "FOLLOWER"
    CANDIDATE = "CANDIDATE"
    LEADER = "LEADER"


class NotLeaderError(Exception):
    pass


class RaftNode:
    def __init__(self, node_id: str, peers: list[str], transport: InMemoryRpcTransport, min_timeout: float = 0.15, max_timeout: float = 0.30):
        self.node_id = node_id
        self.peers = peers
        self.transport = transport
        self.role = RaftRole.FOLLOWER
        self.current_term = 0
        self.voted_for: str | None = None
        self.state_machine = KeyValueStateMachine()
        self.log_mgr = LogManager()
        self.timer = ElectionTimer(min_timeout=min_timeout, max_timeout=max_timeout)
        self.next_index: dict[str, int] = {}
        self.match_index: dict[str, int] = {}
        self.transport.register_node(node_id, self)

    def step_down(self, new_term: int):
        self.current_term = new_term
        self.role = RaftRole.FOLLOWER
        self.voted_for = None

    def handle_request_vote(self, term: int, candidate_id: str, last_log_index: int, last_log_term: int) -> dict:
        if term > self.current_term:
            self.step_down(term)

        if term < self.current_term:
            return {"term": self.current_term, "vote_granted": False}

        can_vote = (self.voted_for is None or self.voted_for == candidate_id)
        my_last_term = self.log_mgr.last_log_term()
        my_last_index = self.log_mgr.last_log_index()

        log_ok = (last_log_term > my_last_term) or (
            last_log_term == my_last_term and last_log_index >= my_last_index
        )

        if can_vote and log_ok:
            self.voted_for = candidate_id
            self.timer.reset(0.0)
            return {"term": self.current_term, "vote_granted": True}

        return {"term": self.current_term, "vote_granted": False}

    def handle_append_entries(self, term: int, leader_id: str, prev_log_index: int, prev_log_term: int, entries: list[dict], leader_commit: int) -> dict:
        if term > self.current_term:
            self.step_down(term)

        if term < self.current_term:
            return {"term": self.current_term, "success": False, "match_index": self.log_mgr.last_log_index()}

        self.role = RaftRole.FOLLOWER
        self.timer.reset(0.0)

        # Log matching check
        if prev_log_index > 0:
            prev_entry = self.log_mgr.get_entry(prev_log_index)
            if prev_entry is None or prev_entry.term != prev_log_term:
                return {"term": self.current_term, "success": False, "match_index": self.log_mgr.last_log_index()}

        # Truncate and append entries
        insert_idx = prev_log_index + 1
        for e_dict in entries:
            existing = self.log_mgr.get_entry(insert_idx)
            if existing is not None:
                if existing.term != e_dict["term"]:
                    self.log_mgr.truncate_from(insert_idx)
                    self.log_mgr.append(e_dict["term"], e_dict["command"])
            else:
                self.log_mgr.append(e_dict["term"], e_dict["command"])
            insert_idx += 1

        # Advance commit index
        if leader_commit > self.log_mgr.commit_index:
            new_commit = min(leader_commit, self.log_mgr.last_log_index())
            newly_committed = self.log_mgr.commit_to(new_commit)
            for entry in newly_committed:
                self.state_machine.apply(entry.command)

        return {"term": self.current_term, "success": True, "match_index": self.log_mgr.last_log_index()}

    def start_election(self, now: float) -> bool:
        self.role = RaftRole.CANDIDATE
        self.current_term += 1
        self.voted_for = self.node_id
        self.timer.reset(now)

        votes = 1
        majority = (len(self.peers) + 1) // 2 + 1

        last_idx = self.log_mgr.last_log_index()
        last_term = self.log_mgr.last_log_term()

        for peer in self.peers:
            resp = self.transport.send_request_vote(
                peer,
                term=self.current_term,
                candidate_id=self.node_id,
                last_log_index=last_idx,
                last_log_term=last_term,
            )
            if resp.get("term", 0) > self.current_term:
                self.step_down(resp["term"])
                return False
            if resp.get("vote_granted", False):
                votes += 1

        if votes >= majority:
            self.role = RaftRole.LEADER
            for peer in self.peers:
                self.next_index[peer] = last_idx + 1
                self.match_index[peer] = 0
            return True

        return False

    def replicate_entry(self, command: dict) -> bool:
        if self.role != RaftRole.LEADER:
            raise NotLeaderError(f"Node {self.node_id} is not leader (current role={self.role})")

        entry = self.log_mgr.append(self.current_term, command)
        matches = 1
        majority = (len(self.peers) + 1) // 2 + 1

        for peer in self.peers:
            prev_idx = self.log_mgr.last_log_index() - 1
            prev_term = self.log_mgr.get_entry(prev_idx).term if prev_idx > 0 else 0
            resp = self.transport.send_append_entries(
                peer,
                term=self.current_term,
                leader_id=self.node_id,
                prev_log_index=prev_idx,
                prev_log_term=prev_term,
                entries=[{"term": entry.term, "command": entry.command}],
                leader_commit=self.log_mgr.commit_index,
            )
            if resp.get("term", 0) > self.current_term:
                self.step_down(resp["term"])
                return False
            if resp.get("success", False):
                self.match_index[peer] = resp.get("match_index", entry.index)
                matches += 1

        if matches >= majority:
            newly_committed = self.log_mgr.commit_to(entry.index)
            for e in newly_committed:
                self.state_machine.apply(e.command)
            return True

        return False
'''

    timer_init = '''"""Election and heartbeat timer."""

class ElectionTimer:
    def __init__(self, min_timeout: float = 0.15, max_timeout: float = 0.30, heartbeat_interval: float = 0.05):
        self.min_timeout = min_timeout
        self.max_timeout = max_timeout
        self.heartbeat_interval = heartbeat_interval
        self.last_reset = 0.0
        self.current_timeout = 0.0

    def reset(self, now: float = 0.0):
        # Defect: sets timeout to 0.0, causing immediate expiration
        self.last_reset = now
        self.current_timeout = 0.0

    def has_elapsed(self, now: float) -> bool:
        # Defect: Always returns True
        return True
'''

    timer_ref = '''"""Election and heartbeat timer."""

import random


class ElectionTimer:
    def __init__(self, min_timeout: float = 0.15, max_timeout: float = 0.30, heartbeat_interval: float = 0.05):
        if min_timeout <= 0 or max_timeout <= min_timeout:
            raise ValueError("Invalid timeout bounds: min must be positive and max must exceed min")
        self.min_timeout = min_timeout
        self.max_timeout = max_timeout
        self.heartbeat_interval = heartbeat_interval
        self.last_reset = 0.0
        self.current_timeout = self._pick_timeout()

    def _pick_timeout(self) -> float:
        return random.uniform(self.min_timeout, self.max_timeout)

    def reset(self, now: float = 0.0):
        self.last_reset = now
        self.current_timeout = self._pick_timeout()

    def has_elapsed(self, now: float) -> bool:
        return (now - self.last_reset) >= self.current_timeout
'''

    transport_init = '''"""In-memory RPC transport simulating cluster communications."""

class InMemoryRpcTransport:
    def __init__(self):
        self.nodes = {}

    def register_node(self, node_id: str, node):
        self.nodes[node_id] = node

    def send_request_vote(self, target_id: str, term: int, candidate_id: str, last_log_index: int, last_log_term: int) -> dict:
        # Defect: Returns empty dict without contacting target node
        return {}

    def send_append_entries(self, target_id: str, term: int, leader_id: str, prev_log_index: int, prev_log_term: int, entries: list[dict], leader_commit: int) -> dict:
        # Defect: Returns empty dict without contacting target node
        return {}
'''

    transport_ref = '''"""In-memory RPC transport simulating cluster communications."""

class InMemoryRpcTransport:
    def __init__(self):
        self.nodes = {}
        self.partitioned = set()

    def register_node(self, node_id: str, node):
        self.nodes[node_id] = node

    def partition(self, node_id: str):
        self.partitioned.add(node_id)

    def heal(self, node_id: str):
        self.partitioned.discard(node_id)

    def send_request_vote(self, target_id: str, term: int, candidate_id: str, last_log_index: int, last_log_term: int) -> dict:
        if target_id in self.partitioned or target_id not in self.nodes:
            return {"term": term, "vote_granted": False}
        node = self.nodes[target_id]
        return node.handle_request_vote(term, candidate_id, last_log_index, last_log_term)

    def send_append_entries(self, target_id: str, term: int, leader_id: str, prev_log_index: int, prev_log_term: int, entries: list[dict], leader_commit: int) -> dict:
        if target_id in self.partitioned or target_id not in self.nodes:
            return {"term": term, "success": False, "match_index": 0}
        node = self.nodes[target_id]
        return node.handle_append_entries(term, leader_id, prev_log_index, prev_log_term, entries, leader_commit)
'''

    log_init = '''"""Raft log storage and entry management."""

from dataclasses import dataclass


@dataclass
class LogEntry:
    term: int
    index: int
    command: dict


class LogManager:
    def __init__(self):
        self.entries: list[LogEntry] = []
        self.commit_index: int = 0

    def append(self, term: int, command: dict) -> LogEntry:
        # Defect: 0-indexed log entry causing index off-by-one with Raft standard 1-indexing
        idx = len(self.entries)
        entry = LogEntry(term=term, index=idx, command=command)
        self.entries.append(entry)
        return entry

    def get_entry(self, index: int) -> LogEntry | None:
        if 0 <= index < len(self.entries):
            return self.entries[index]
        return None

    def last_log_index(self) -> int:
        return len(self.entries) - 1 if self.entries else 0

    def last_log_term(self) -> int:
        return self.entries[-1].term if self.entries else 0

    def truncate_from(self, index: int):
        self.entries = self.entries[:index]

    def commit_to(self, index: int) -> list[LogEntry]:
        # Defect: Does not update commit_index
        return []
'''

    log_ref = '''"""Raft log storage and entry management."""

from dataclasses import dataclass


@dataclass
class LogEntry:
    term: int
    index: int
    command: dict


class LogManager:
    def __init__(self):
        self.entries: list[LogEntry] = []
        self.commit_index: int = 0

    def append(self, term: int, command: dict) -> LogEntry:
        idx = len(self.entries) + 1
        entry = LogEntry(term=term, index=idx, command=command)
        self.entries.append(entry)
        return entry

    def get_entry(self, index: int) -> LogEntry | None:
        if 1 <= index <= len(self.entries):
            return self.entries[index - 1]
        return None

    def last_log_index(self) -> int:
        return len(self.entries)

    def last_log_term(self) -> int:
        return self.entries[-1].term if self.entries else 0

    def truncate_from(self, index: int):
        if 1 <= index <= len(self.entries):
            self.entries = self.entries[:index - 1]

    def commit_to(self, index: int) -> list[LogEntry]:
        if index < self.commit_index:
            raise ValueError(f"Cannot regress commit index from {self.commit_index} to {index}")
        target = min(index, len(self.entries))
        start = self.commit_index
        self.commit_index = target
        return self.entries[start:target]
'''

    state_init = '''"""Replicated state machine engine."""

class StateMachineError(Exception):
    pass


class KeyValueStateMachine:
    def __init__(self):
        self.data: dict[str, str] = {}
        self.applied_index: int = 0

    def apply(self, command: dict) -> str | None:
        # Defect: Always returns None without updating self.data
        return None

    def get(self, key: str) -> str | None:
        return self.data.get(key)
'''

    state_ref = '''"""Replicated state machine engine."""

class StateMachineError(Exception):
    pass


class KeyValueStateMachine:
    def __init__(self):
        self.data: dict[str, str] = {}
        self.applied_index: int = 0

    def apply(self, command: dict) -> str | None:
        if not isinstance(command, dict) or "op" not in command:
            raise StateMachineError("Command must be a dictionary with an 'op' key")

        op = command["op"]
        key = command.get("key")
        val = command.get("value")

        if op == "SET":
            if key is None or val is None:
                raise StateMachineError("SET command requires key and value")
            self.data[key] = str(val)
            self.applied_index += 1
            return str(val)
        elif op == "DEL":
            if key is None:
                raise StateMachineError("DEL command requires key")
            res = self.data.pop(key, None)
            self.applied_index += 1
            return res
        elif op == "GET":
            self.applied_index += 1
            return self.data.get(key)
        else:
            raise StateMachineError(f"Unsupported operation: {op}")

    def get(self, key: str) -> str | None:
        return self.data.get(key)
'''

    test_acceptance = '''"""Acceptance tests for Raft consensus engine."""

import pytest
from src.raft_consensus.raft_node import RaftNode, RaftRole, NotLeaderError
from src.raft_consensus.rpc_transport import InMemoryRpcTransport


def test_acceptance_raft_leader_election():
    transport = InMemoryRpcTransport()
    peers = ["node2", "node3"]
    n1 = RaftNode("node1", peers, transport)
    n2 = RaftNode("node2", ["node1", "node3"], transport)
    n3 = RaftNode("node3", ["node1", "node2"], transport)

    elected = n1.start_election(now=1.0)
    assert elected is True
    assert n1.role == RaftRole.LEADER
    assert n1.current_term == 1


def test_acceptance_raft_log_replication_and_commit():
    transport = InMemoryRpcTransport()
    peers = ["node2", "node3"]
    n1 = RaftNode("node1", peers, transport)
    n2 = RaftNode("node2", ["node1", "node3"], transport)
    n3 = RaftNode("node3", ["node1", "node2"], transport)

    assert n1.start_election(now=1.0) is True

    cmd = {"op": "SET", "key": "cluster_name", "value": "omega_alpha"}
    success = n1.replicate_entry(cmd)
    assert success is True

    assert n1.state_machine.get("cluster_name") == "omega_alpha"
    assert n2.state_machine.get("cluster_name") == "omega_alpha"
    assert n3.state_machine.get("cluster_name") == "omega_alpha"
    assert n1.log_mgr.commit_index == 1


def test_acceptance_raft_non_leader_replicate_rejected():
    transport = InMemoryRpcTransport()
    peers = ["node2", "node3"]
    n1 = RaftNode("node1", peers, transport)
    n2 = RaftNode("node2", ["node1", "node3"], transport)

    with pytest.raises(NotLeaderError):
        n2.replicate_entry({"op": "SET", "key": "k", "value": "v"})
'''

    test_invariants = '''"""Invariant tests for Raft consensus engine."""

import pytest
from src.raft_consensus.raft_node import RaftNode, RaftRole
from src.raft_consensus.rpc_transport import InMemoryRpcTransport
from src.raft_consensus.state_machine import StateMachineError


def test_invariant_raft_stale_term_rejected():
    transport = InMemoryRpcTransport()
    peers = ["node2"]
    n1 = RaftNode("node1", peers, transport)
    n1.current_term = 5

    resp = n1.handle_request_vote(term=4, candidate_id="node2", last_log_index=1, last_log_term=1)
    assert resp["vote_granted"] is False
    assert resp["term"] == 5


def test_invariant_raft_log_matching_rejection():
    transport = InMemoryRpcTransport()
    peers = ["node2"]
    n1 = RaftNode("node1", peers, transport)
    n1.current_term = 2
    n1.log_mgr.append(term=1, command={"op": "SET", "key": "k1", "value": "v1"})

    # Leader sends AppendEntries with mismatched prev_log_term
    resp = n1.handle_append_entries(
        term=2,
        leader_id="leader",
        prev_log_index=1,
        prev_log_term=99,
        entries=[{"term": 2, "command": {"op": "SET", "key": "k2", "value": "v2"}}],
        leader_commit=1,
    )
    assert resp["success"] is False
    assert n1.log_mgr.last_log_index() == 1


def test_invariant_raft_state_machine_validation():
    transport = InMemoryRpcTransport()
    n1 = RaftNode("node1", [], transport)
    with pytest.raises(StateMachineError):
        n1.state_machine.apply("not a dict")
    with pytest.raises(StateMachineError):
        n1.state_machine.apply({"op": "UNKNOWN_OP"})
'''

    difficulty = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=5,
        relevant_modules_count=5,
        dependency_graph_characteristics="Hierarchical consensus topology spanning node facade, RPC transport network, randomized timer, persistent log manager, and state machine.",
        cross_boundary_contracts="Node coordinates AppendEntries/RequestVote RPC payloads, log entry index matching, and atomic state machine mutation commitments.",
        state_concurrency_requirements="Cluster node state transitions between Follower, Candidate, and Leader roles with majority quorum tracking and monotonic term updates.",
        expected_reasoning_horizon="Requires multi-file understanding of Raft consensus protocol rules, term monotonicity, log index matching, and state machine transitions.",
        expected_non_local_failure_modes="Failure in timer prevents election triggering; failure in log manager corrupts commit index; failure in RPC transport drops cluster votes.",
        why_int5_alone_insufficient="Single-turn localized edits fail because log commit advancement relies on coordinated transport matching and multi-file state updates.",
        why_not_merely_more_tokens="Complexity arises from multi-node distributed consensus logic and quorum constraints rather than simple token expansion.",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Raft Consensus State Machine with AppendEntries RPC & Leader Heartbeats",
        tier=tier,
        domain_family=domain_family,
        description="Implement a multi-node Raft consensus engine with randomized election timers, AppendEntries log replication, and key-value state machine commits across 5 files.",
        acceptance_criteria=(
            "Cluster nodes elect a leader when candidate obtains a majority quorum of peer votes.",
            "Leader replicates log entries across follower peers and commits to state machine on quorum confirmation.",
            "Non-leader nodes reject client replication attempts with NotLeaderError exception.",
        ),
        invariant_criteria=(
            "Nodes reject vote requests and append requests carrying stale election terms.",
            "AppendEntries matching requires identical term at previous log index before accepting entries.",
            "State machine enforces dictionary structure and recognized operation opcodes.",
        ),
        initial_files={
            "src/raft_consensus/raft_node.py": raft_init,
            "src/raft_consensus/election_timer.py": timer_init,
            "src/raft_consensus/rpc_transport.py": transport_init,
            "src/raft_consensus/log_manager.py": log_init,
            "src/raft_consensus/state_machine.py": state_init,
        },
        reference_solution={
            "src/raft_consensus/raft_node.py": raft_ref,
            "src/raft_consensus/election_timer.py": timer_ref,
            "src/raft_consensus/rpc_transport.py": transport_ref,
            "src/raft_consensus/log_manager.py": log_ref,
            "src/raft_consensus/state_machine.py": state_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=difficulty,
        expected_files=[
            "src/raft_consensus/raft_node.py",
            "src/raft_consensus/election_timer.py",
            "src/raft_consensus/rpc_transport.py",
            "src/raft_consensus/log_manager.py",
            "src/raft_consensus/state_machine.py",
        ],
    )


# =============================================================================
# CANDIDATE 42 (Tier 3: FAM-T3-02)
# =============================================================================

def build_candidate_42() -> CandidateTaskPackage:
    """Tier 3: Distributed Read-Repair Cache Mesh with Version Vectors & Quorum Invalidation (5 files)."""
    task_id = "p8e-calibration-42"
    tier = "Tier 3"
    domain_family = "Distributed Storage & Mesh Coordination"

    mesh_init = '''"""Distributed cache mesh coordinator."""

from src.cache_mesh.mesh_node import MeshNode
from src.cache_mesh.quorum_evaluator import QuorumEvaluator, QuorumUnavailableError
from src.cache_mesh.version_tracker import VersionVector, CacheItem
from src.cache_mesh.repair_worker import RepairWorker


class CacheMesh:
    def __init__(self, node_ids: list[str], read_quorum: int = 2, write_quorum: int = 2):
        self.node_ids = node_ids
        self.nodes = {nid: MeshNode(nid) for nid in node_ids}
        self.quorum_evaluator = QuorumEvaluator(read_quorum=read_quorum, write_quorum=write_quorum, total_nodes=len(node_ids))
        self.repair_worker = RepairWorker(self.nodes)

    def get(self, key: str, auto_repair: bool = True):
        # Defect: Reads from single node without quorum evaluation or read-repair
        first_node = list(self.nodes.values())[0]
        item = first_node.local_get(key)
        return item.value if item and not item.deleted else None

    def put(self, key: str, value):
        # Defect: Puts to single node without quorum check or version vector advancement
        first_node = list(self.nodes.values())[0]
        first_node.local_put(key, value, VersionVector())
        return True
'''

    mesh_ref = '''"""Distributed cache mesh coordinator."""

from src.cache_mesh.mesh_node import MeshNode
from src.cache_mesh.quorum_evaluator import QuorumEvaluator, QuorumUnavailableError
from src.cache_mesh.version_tracker import VersionVector, CacheItem
from src.cache_mesh.repair_worker import RepairWorker


class CacheMesh:
    def __init__(self, node_ids: list[str], read_quorum: int = 2, write_quorum: int = 2):
        self.node_ids = node_ids
        self.nodes = {nid: MeshNode(nid) for nid in node_ids}
        self.quorum_evaluator = QuorumEvaluator(read_quorum=read_quorum, write_quorum=write_quorum, total_nodes=len(node_ids))
        self.repair_worker = RepairWorker(self.nodes)

    def get(self, key: str, auto_repair: bool = True):
        responses = []
        for nid, node in self.nodes.items():
            if node.is_online:
                item = node.local_get(key)
                responses.append((nid, item))

        freshest, stale_nodes = self.quorum_evaluator.evaluate_read_quorum(responses)

        if auto_repair and freshest is not None and stale_nodes:
            self.repair_worker.enqueue_repair(key, freshest, stale_nodes)
            self.repair_worker.flush_repairs()

        if freshest is None or freshest.deleted:
            return None
        return freshest.value

    def put(self, key: str, value):
        # Gather latest version from online nodes
        current_version = VersionVector()
        for nid, node in self.nodes.items():
            if node.is_online:
                it = node.local_get(key)
                if it is not None:
                    current_version = current_version.merge(it.version)

        # Coordinate write by incrementing version
        leader_id = self.node_ids[0]
        new_version = current_version.increment(leader_id)

        acks = []
        for nid, node in self.nodes.items():
            if node.is_online:
                node.local_put(key, value, new_version)
                acks.append(nid)

        self.quorum_evaluator.evaluate_write_quorum(acks)
        return new_version

    def delete(self, key: str):
        current_version = VersionVector()
        for nid, node in self.nodes.items():
            if node.is_online:
                it = node.local_get(key)
                if it is not None:
                    current_version = current_version.merge(it.version)

        leader_id = self.node_ids[0]
        new_version = current_version.increment(leader_id)

        acks = []
        for nid, node in self.nodes.items():
            if node.is_online:
                node.local_delete(key, new_version)
                acks.append(nid)

        self.quorum_evaluator.evaluate_write_quorum(acks)
        return True
'''

    node_init = '''"""Cache mesh peer storage node."""

from src.cache_mesh.version_tracker import VersionVector, CacheItem


class MeshNode:
    def __init__(self, node_id: str):
        self.node_id = node_id
        self.storage: dict[str, CacheItem] = {}
        self.is_online: bool = True

    def local_get(self, key: str) -> CacheItem | None:
        return self.storage.get(key)

    def local_put(self, key: str, value, version: VersionVector) -> CacheItem:
        # Defect: Ignores incoming version and stores a blank VersionVector
        item = CacheItem(key=key, value=value, version=VersionVector())
        self.storage[key] = item
        return item

    def local_delete(self, key: str, version: VersionVector) -> CacheItem:
        # Defect: Deletes key completely instead of recording tombstone
        item = CacheItem(key=key, value=None, version=VersionVector(), deleted=True)
        self.storage.pop(key, None)
        return item
'''

    node_ref = '''"""Cache mesh peer storage node."""

from src.cache_mesh.version_tracker import VersionVector, CacheItem


class MeshNode:
    def __init__(self, node_id: str):
        self.node_id = node_id
        self.storage: dict[str, CacheItem] = {}
        self.is_online: bool = True

    def local_get(self, key: str) -> CacheItem | None:
        return self.storage.get(key)

    def local_put(self, key: str, value, version: VersionVector) -> CacheItem:
        item = CacheItem(key=key, value=value, version=version, deleted=False)
        self.storage[key] = item
        return item

    def local_delete(self, key: str, version: VersionVector) -> CacheItem:
        item = CacheItem(key=key, value=None, version=version, deleted=True)
        self.storage[key] = item
        return item
'''

    quorum_init = '''"""Quorum evaluation for read/write operations."""

from src.cache_mesh.version_tracker import CacheItem


class QuorumUnavailableError(Exception):
    pass


class QuorumEvaluator:
    def __init__(self, read_quorum: int = 2, write_quorum: int = 2, total_nodes: int = 3):
        self.read_quorum = read_quorum
        self.write_quorum = write_quorum
        self.total_nodes = total_nodes

    def evaluate_read_quorum(self, responses: list[tuple[str, CacheItem | None]]) -> tuple[CacheItem | None, list[str]]:
        # Defect: Does not check read quorum threshold and returns empty stale nodes
        if not responses:
            return None, []
        return responses[0][1], []

    def evaluate_write_quorum(self, acknowledgments: list[str]) -> bool:
        # Defect: Always returns True without validating write_quorum
        return True
'''

    quorum_ref = '''"""Quorum evaluation for read/write operations."""

from src.cache_mesh.version_tracker import CacheItem


class QuorumUnavailableError(Exception):
    pass


class QuorumEvaluator:
    def __init__(self, read_quorum: int = 2, write_quorum: int = 2, total_nodes: int = 3):
        if read_quorum <= 0 or write_quorum <= 0:
            raise ValueError("Quorum values must be strictly positive")
        self.read_quorum = read_quorum
        self.write_quorum = write_quorum
        self.total_nodes = total_nodes

    def evaluate_read_quorum(self, responses: list[tuple[str, CacheItem | None]]) -> tuple[CacheItem | None, list[str]]:
        if len(responses) < self.read_quorum:
            raise QuorumUnavailableError(f"Read quorum requires {self.read_quorum} responses, got {len(responses)}")

        non_empty = [item for _, item in responses if item is not None]
        if not non_empty:
            return None, []

        # Find freshest item using version dominance
        freshest = non_empty[0]
        for item in non_empty[1:]:
            if item.version.dominates(freshest.version):
                freshest = item

        # Identify stale nodes
        stale_nodes = []
        for nid, item in responses:
            if item is None:
                stale_nodes.append(nid)
            elif freshest.version.dominates(item.version):
                stale_nodes.append(nid)

        return freshest, stale_nodes

    def evaluate_write_quorum(self, acknowledgments: list[str]) -> bool:
        if len(acknowledgments) < self.write_quorum:
            raise QuorumUnavailableError(f"Write quorum requires {self.write_quorum} acks, got {len(acknowledgments)}")
        return True
'''

    version_init = '''"""Version vector tracking and item definitions."""

from dataclasses import dataclass, field


@dataclass
class VersionVector:
    clocks: dict[str, int] = field(default_factory=dict)

    def increment(self, node_id: str) -> "VersionVector":
        new_clocks = dict(self.clocks)
        new_clocks[node_id] = new_clocks.get(node_id, 0) + 1
        return VersionVector(new_clocks)

    def dominates(self, other: "VersionVector") -> bool:
        # Defect: Always returns False, breaking partial order comparisons
        return False

    def merge(self, other: "VersionVector") -> "VersionVector":
        merged = dict(self.clocks)
        for nid, val in other.clocks.items():
            merged[nid] = max(merged.get(nid, 0), val)
        return VersionVector(merged)


@dataclass
class CacheItem:
    key: str
    value: any
    version: VersionVector
    deleted: bool = False
'''

    version_ref = '''"""Version vector tracking and item definitions."""

from dataclasses import dataclass, field


@dataclass
class VersionVector:
    clocks: dict[str, int] = field(default_factory=dict)

    def increment(self, node_id: str) -> "VersionVector":
        new_clocks = dict(self.clocks)
        new_clocks[node_id] = new_clocks.get(node_id, 0) + 1
        return VersionVector(new_clocks)

    def dominates(self, other: "VersionVector") -> bool:
        all_keys = set(self.clocks.keys()) | set(other.clocks.keys())
        greater_in_at_least_one = False
        for k in all_keys:
            v_self = self.clocks.get(k, 0)
            v_other = other.clocks.get(k, 0)
            if v_self < v_other:
                return False
            if v_self > v_other:
                greater_in_at_least_one = True
        return greater_in_at_least_one

    def merge(self, other: "VersionVector") -> "VersionVector":
        merged = dict(self.clocks)
        for nid, val in other.clocks.items():
            merged[nid] = max(merged.get(nid, 0), val)
        return VersionVector(merged)


@dataclass
class CacheItem:
    key: str
    value: any
    version: VersionVector
    deleted: bool = False
'''

    repair_init = '''"""Background read-repair synchronization worker."""

from src.cache_mesh.version_tracker import CacheItem


class RepairWorker:
    def __init__(self, nodes: dict):
        self.nodes = nodes
        self.pending_repairs: list[tuple[str, CacheItem, list[str]]] = []

    def enqueue_repair(self, key: str, freshest: CacheItem, stale_nodes: list[str]):
        self.pending_repairs.append((key, freshest, stale_nodes))

    def flush_repairs(self) -> int:
        # Defect: Clears pending repairs without updating stale node storage
        repaired = len(self.pending_repairs)
        self.pending_repairs.clear()
        return 0
'''

    repair_ref = '''"""Background read-repair synchronization worker."""

from src.cache_mesh.version_tracker import CacheItem


class RepairWorker:
    def __init__(self, nodes: dict):
        self.nodes = nodes
        self.pending_repairs: list[tuple[str, CacheItem, list[str]]] = []

    def enqueue_repair(self, key: str, freshest: CacheItem, stale_nodes: list[str]):
        self.pending_repairs.append((key, freshest, stale_nodes))

    def flush_repairs(self) -> int:
        total_applied = 0
        for key, freshest, stale_nodes in self.pending_repairs:
            for nid in stale_nodes:
                node = self.nodes.get(nid)
                if node is not None and node.is_online:
                    if freshest.deleted:
                        node.local_delete(key, freshest.version)
                    else:
                        node.local_put(key, freshest.value, freshest.version)
                    total_applied += 1
        self.pending_repairs.clear()
        return total_applied
'''

    test_acceptance = '''"""Acceptance tests for distributed cache mesh."""

import pytest
from src.cache_mesh.cache_mesh import CacheMesh
from src.cache_mesh.version_tracker import VersionVector, CacheItem


def test_acceptance_cache_mesh_put_and_quorum_get():
    mesh = CacheMesh(node_ids=["node1", "node2", "node3"], read_quorum=2, write_quorum=2)
    mesh.put("alpha_key", "value_100")

    val = mesh.get("alpha_key")
    assert val == "value_100"


def test_acceptance_cache_mesh_read_repair_synchronization():
    mesh = CacheMesh(node_ids=["node1", "node2", "node3"], read_quorum=2, write_quorum=2)
    mesh.put("repair_key", "initial_val")

    # Manually downgrade node3 to simulate stale partition
    stale_version = VersionVector({"node1": 0})
    mesh.nodes["node3"].storage["repair_key"] = CacheItem(
        key="repair_key", value="stale_old_val", version=stale_version
    )

    # Perform quorum read which should trigger read-repair on node3
    val = mesh.get("repair_key", auto_repair=True)
    assert val == "initial_val"

    # Verify node3 now has the updated freshest value
    repaired_item = mesh.nodes["node3"].local_get("repair_key")
    assert repaired_item.value == "initial_val"


def test_acceptance_cache_mesh_delete_tombstone():
    mesh = CacheMesh(node_ids=["node1", "node2", "node3"], read_quorum=2, write_quorum=2)
    mesh.put("del_key", "to_be_deleted")
    assert mesh.get("del_key") == "to_be_deleted"

    mesh.delete("del_key")
    assert mesh.get("del_key") is None
'''

    test_invariants = '''"""Invariant tests for distributed cache mesh."""

import pytest
from src.cache_mesh.cache_mesh import CacheMesh
from src.cache_mesh.quorum_evaluator import QuorumEvaluator, QuorumUnavailableError
from src.cache_mesh.version_tracker import VersionVector


def test_invariant_version_vector_partial_order():
    v1 = VersionVector({"n1": 1, "n2": 1})
    v2 = VersionVector({"n1": 2, "n2": 1})
    v3 = VersionVector({"n1": 1, "n2": 2})

    assert v2.dominates(v1) is True
    assert v1.dominates(v2) is False
    # Concurrent versions should not dominate each other
    assert v2.dominates(v3) is False
    assert v3.dominates(v2) is False


def test_invariant_read_quorum_unavailable():
    evaluator = QuorumEvaluator(read_quorum=3, write_quorum=2, total_nodes=3)
    # Only 2 responses when 3 are required
    with pytest.raises(QuorumUnavailableError):
        evaluator.evaluate_read_quorum([("n1", None), ("n2", None)])


def test_invariant_write_quorum_unavailable():
    evaluator = QuorumEvaluator(read_quorum=2, write_quorum=3, total_nodes=3)
    # Only 2 acks when 3 are required
    with pytest.raises(QuorumUnavailableError):
        evaluator.evaluate_write_quorum(["n1", "n2"])
'''

    difficulty = StructuredDifficultyRecord(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        affected_files_count=5,
        relevant_modules_count=5,
        dependency_graph_characteristics="Mesh coordinator architecture connecting node storage peers, quorum evaluator, version vector partial order math, and background repair queue.",
        cross_boundary_contracts="Coordinates read/write quorum thresholds, partial order version vector comparisons, and asynchronous storage peer update synchronization.",
        state_concurrency_requirements="Peer nodes handle concurrent read responses with version vector dominance tracking and read-repair synchronization across storage partitions.",
        expected_reasoning_horizon="Requires multi-file understanding of distributed quorum reads and writes, vector clocks, and eventual consistency repair mechanics.",
        expected_non_local_failure_modes="Failure in version tracking causes stale value reads; failure in repair worker leaves partition nodes desynchronized indefinitely.",
        why_int5_alone_insufficient="Single-file edits fail because quorum consensus requires simultaneous coordination across evaluator, version algebra, and mesh dispatcher.",
        why_not_merely_more_tokens="Complexity arises from distributed quorum math, version vector dominance logic, and repair synchronization rather than code volume.",
    )

    return CandidateTaskPackage(
        task_id=task_id,
        title="Distributed Read-Repair Cache Mesh with Version Vectors & Quorum Invalidation",
        tier=tier,
        domain_family=domain_family,
        description="Implement a distributed read-repair cache mesh with version vector dominance tracking and quorum evaluations across 5 files.",
        acceptance_criteria=(
            "CacheMesh coordinates quorum writes and reads across peer storage nodes without dropping updates.",
            "Read-repair automatically detects stale peer nodes during quorum reads and synchronizes freshest values.",
            "Deletes record tombstones that propagate across quorum evaluations and mask deleted items.",
        ),
        invariant_criteria=(
            "VersionVector dominates method strictly follows partial order vector clock rules.",
            "QuorumEvaluator raises QuorumUnavailableError when read responses fall below read quorum threshold.",
            "QuorumEvaluator raises QuorumUnavailableError when write acknowledgments fall below write quorum threshold.",
        ),
        initial_files={
            "src/cache_mesh/cache_mesh.py": mesh_init,
            "src/cache_mesh/mesh_node.py": node_init,
            "src/cache_mesh/quorum_evaluator.py": quorum_init,
            "src/cache_mesh/version_tracker.py": version_init,
            "src/cache_mesh/repair_worker.py": repair_init,
        },
        reference_solution={
            "src/cache_mesh/cache_mesh.py": mesh_ref,
            "src/cache_mesh/mesh_node.py": node_ref,
            "src/cache_mesh/quorum_evaluator.py": quorum_ref,
            "src/cache_mesh/version_tracker.py": version_ref,
            "src/cache_mesh/repair_worker.py": repair_ref,
        },
        test_acceptance_code=test_acceptance,
        test_invariants_code=test_invariants,
        difficulty_record=difficulty,
        expected_files=[
            "src/cache_mesh/cache_mesh.py",
            "src/cache_mesh/mesh_node.py",
            "src/cache_mesh/quorum_evaluator.py",
            "src/cache_mesh/version_tracker.py",
            "src/cache_mesh/repair_worker.py",
        ],
    )


# =============================================================================
# PERSISTENCE & EXECUTION INFRASTRUCTURE
# =============================================================================

def save_candidate_to_disk(package: CandidateTaskPackage, base_dir: str):
    cand_dir = os.path.join(base_dir, package.task_id)
    ws_dir = os.path.join(cand_dir, "workspace")
    oracle_dir = os.path.join(cand_dir, "oracle")

    os.makedirs(cand_dir, exist_ok=True)
    os.makedirs(ws_dir, exist_ok=True)
    os.makedirs(oracle_dir, exist_ok=True)

    spec_dict = package.to_manifest_dict()
    with open(os.path.join(cand_dir, "task_spec.json"), "w", encoding="utf-8") as f:
        json.dump(spec_dict, f, indent=2)

    with open(os.path.join(cand_dir, "difficulty_record.json"), "w", encoding="utf-8") as f:
        json.dump(package.difficulty_record.to_dict(), f, indent=2)

    for rel_path, content in package.initial_files.items():
        dest = os.path.join(ws_dir, rel_path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(content)

    tests_dir = os.path.join(ws_dir, "tests")
    os.makedirs(tests_dir, exist_ok=True)
    with open(os.path.join(tests_dir, "test_acceptance.py"), "w", encoding="utf-8") as f:
        f.write(package.test_acceptance_code)
    with open(os.path.join(tests_dir, "test_invariants.py"), "w", encoding="utf-8") as f:
        f.write(package.test_invariants_code)

    for rel_path, content in package.reference_solution.items():
        dest = os.path.join(oracle_dir, rel_path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(content)

    print(f"Saved candidate {package.task_id} to {cand_dir}")


def get_all_batch7_candidates() -> list[CandidateTaskPackage]:
    return [
        build_candidate_37(),
        build_candidate_38(),
        build_candidate_39(),
        build_candidate_40(),
        build_candidate_41(),
        build_candidate_42(),
    ]


def main():
    base_dir = "scratch/phase8e_authoring/candidates"
    cands = get_all_batch7_candidates()
    manifest = {
        "manifest_version": "1.0.0-Phase8E.9",
        "description": "Batch 7 calibration candidates (p8e-calibration-37 to 42)",
        "candidates": {},
    }
    for c in cands:
        save_candidate_to_disk(c, base_dir)
        manifest["candidates"][c.task_id] = c.to_manifest_dict()

    manifest_path = "scratch/phase8e_authoring/manifests/batch7_candidates_manifest.json"
    os.makedirs(os.path.dirname(manifest_path), exist_ok=True)
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"Saved batch 7 manifest to {manifest_path}")


if __name__ == "__main__":
    main()
