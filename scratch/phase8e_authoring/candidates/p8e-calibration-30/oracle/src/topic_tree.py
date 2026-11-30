"""Trie node router for topic patterns."""

from src.topic_path import TopicPath

class TopicTree:
    def __init__(self):
        self.patterns = {}

    def subscribe(self, pattern: str, sub_id: str):
        if pattern not in self.patterns:
            self.patterns[pattern] = []
        if sub_id not in self.patterns[pattern]:
            self.patterns[pattern].append(sub_id)

    def find_subscribers(self, published_topic: str) -> list[str]:
        matched = []
        for pattern, subs in self.patterns.items():
            if TopicPath.matches(pattern, published_topic):
                for s in subs:
                    if s not in matched:
                        matched.append(s)
        return matched
