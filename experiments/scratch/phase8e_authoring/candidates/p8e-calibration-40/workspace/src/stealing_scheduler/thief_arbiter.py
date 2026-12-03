"""Arbiter selecting steal victims and backoff contention."""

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
