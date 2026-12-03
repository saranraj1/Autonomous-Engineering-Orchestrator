"""Window bucket storing running stats."""
class WindowBucket:
    def __init__(self, window_start: float, window_end: float):
        self.window_start = window_start
        self.window_end = window_end
        self.count = 0
        self.sum_val = 0.0

    def add(self, value: float):
        self.count += 1
        self.sum_val += value
        # Defect: does not store values for quantile/p95, does not compute min/max
