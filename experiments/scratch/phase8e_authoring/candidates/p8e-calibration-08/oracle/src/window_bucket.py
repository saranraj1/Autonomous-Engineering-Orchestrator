"""Window bucket calculating min, max, and p95 quantile."""
class WindowBucket:
    def __init__(self, window_start: float, window_end: float):
        self.window_start = window_start
        self.window_end = window_end
        self.samples = []
        self.count = 0
        self.sum_val = 0.0

    def add(self, value: float):
        self.samples.append(value)
        self.count += 1
        self.sum_val += value

    def compute_summary(self) -> tuple:
        if not self.samples:
            return 0.0, 0.0, 0.0
        sorted_samples = sorted(self.samples)
        min_v = sorted_samples[0]
        max_v = sorted_samples[-1]
        # P95 nearest-rank
        idx = int(round(0.95 * len(sorted_samples) - 0.5))
        idx = max(0, min(idx, len(sorted_samples) - 1))
        p95_v = sorted_samples[idx]
        return min_v, max_v, p95_v
