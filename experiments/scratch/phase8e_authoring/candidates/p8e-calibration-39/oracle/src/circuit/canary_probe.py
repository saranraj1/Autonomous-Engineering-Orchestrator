"""Canary trial probe coordinator for half-open recovery."""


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
