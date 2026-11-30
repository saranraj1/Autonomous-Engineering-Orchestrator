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
        candidates = [i for i in range(total_workers) if i != thief_id]
        return self._rng.choice(candidates)

    def backoff(self) -> None:
        time.sleep(0.005)
