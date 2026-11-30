"""Canary trial probe coordinator for half-open recovery."""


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
