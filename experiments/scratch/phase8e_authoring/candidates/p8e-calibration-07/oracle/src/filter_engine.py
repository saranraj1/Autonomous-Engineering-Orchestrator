"""Predicate evaluation engine with attribute operators."""
class FilterEngine:
    def matches(self, event, rules: dict) -> bool:
        if not rules:
            return True
        if "topic" in rules and rules["topic"] != event.topic:
            return False
        
        attr_rules = rules.get("attributes", {})
        event_attrs = getattr(event, "attributes", {})
        
        for k, cond in attr_rules.items():
            if k not in event_attrs:
                return False
            val = event_attrs[k]
            if isinstance(cond, dict):
                if "eq" in cond and val != cond["eq"]:
                    return False
                if "in" in cond and val not in cond["in"]:
                    return False
                if "gte" in cond and val < cond["gte"]:
                    return False
            else:
                if val != cond:
                    return False
        return True
