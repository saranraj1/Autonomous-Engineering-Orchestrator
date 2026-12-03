"""Event subscription router with priority-ordered dispatch."""
from src.filter_engine import FilterEngine

class SubscriptionRouter:
    def __init__(self):
        self.subscribers = {}  # sub_id -> (priority, rules, callback)
        self.filter_engine = FilterEngine()

    def subscribe(self, sub_id: str, rules: dict, callback, priority: int = 0):
        self.subscribers[sub_id] = (priority, rules, callback)

    def unsubscribe(self, sub_id: str):
        self.subscribers.pop(sub_id, None)

    def route(self, event) -> list:
        delivered = []
        # Sort subscribers descending by priority
        sorted_subs = sorted(self.subscribers.items(), key=lambda item: item[1][0], reverse=True)
        for sub_id, (_, rules, callback) in sorted_subs:
            if self.filter_engine.matches(event, rules):
                callback(event)
                delivered.append(sub_id)
        return delivered
