"""Probability engine calculating Algorithm R replacement decisions."""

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
