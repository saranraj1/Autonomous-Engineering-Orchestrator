"""Single-flight call suppressor preventing cache stampedes."""

class StampedeGuard:
    def __init__(self):
        pass

    def execute_single_flight(self, key: str, fetch_fn):
        # Defect: does not suppress concurrent calls, executing fetch_fn for every caller
        return fetch_fn()
