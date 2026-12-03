"""Event subscription router."""
from src.filter_engine import FilterEngine

class SubscriptionRouter:
    def __init__(self):
        self.subscribers = {}  # sub_id -> (rules, callback)
        self.filter_engine = FilterEngine()

    def subscribe(self, sub_id: str, rules: dict, callback, priority: int = 0):
        # Defect: ignores priority parameter in registration
        self.subscribers[sub_id] = (rules, callback)

    def unsubscribe(self, sub_id: str):
        self.subscribers.pop(sub_id, None)

    def route(self, event) -> list:
        delivered = []
        for sub_id, (rules, callback) in self.subscribers.items():
            if self.filter_engine.matches(event, rules):
                callback(event)
                delivered.append(sub_id)
        return delivered
