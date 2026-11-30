"""Predicate evaluation engine."""
class FilterEngine:
    def matches(self, event, rules: dict) -> bool:
        # Defect: only checks topic equality, lacks attribute operators (eq, in, gte)
        if "topic" in rules and rules["topic"] != event.topic:
            return False
        return True
