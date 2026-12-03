"""Trie node router for topic patterns."""

from src.topic_path import TopicPath

class TopicTree:
    def __init__(self):
        self.subscribers = {}

    def subscribe(self, pattern: str, sub_id: str):
        if pattern not in self.subscribers:
            self.subscribers[pattern] = []
        self.subscribers[pattern].append(sub_id)

    def find_subscribers(self, published_topic: str) -> list[str]:
        # Defect: flat exact-match dictionary lookup
        return self.subscribers.get(published_topic, [])
