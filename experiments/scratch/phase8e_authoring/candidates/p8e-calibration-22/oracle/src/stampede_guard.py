"""Single-flight call suppressor preventing cache stampedes."""

class StampedeGuard:
    def __init__(self):
        self._in_flight = {}

    def execute_single_flight(self, key: str, fetch_fn):
        if key in self._in_flight:
            return self._in_flight[key]
        
        try:
            val = fetch_fn()
            self._in_flight[key] = val
            return val
        finally:
            if key in self._in_flight:
                del self._in_flight[key]
