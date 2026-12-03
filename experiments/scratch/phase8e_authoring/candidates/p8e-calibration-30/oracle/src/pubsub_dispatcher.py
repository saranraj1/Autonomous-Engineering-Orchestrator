"""Message dispatcher routing topic events."""

from src.topic_tree import TopicTree
from src.dead_letter_spillover import DeadLetterSpillover

class PubSubDispatcher:
    def __init__(self):
        self.tree = TopicTree()
        self.dlq = DeadLetterSpillover()
        self.deliveries = {}

    def subscribe(self, pattern: str, sub_id: str):
        self.tree.subscribe(pattern, sub_id)
        if sub_id not in self.deliveries:
            self.deliveries[sub_id] = []

    def publish(self, topic: str, payload: dict) -> int:
        subs = self.tree.find_subscribers(topic)
        if not subs:
            self.dlq.record_dead_letter(topic, payload, "NO_MATCHING_SUBSCRIBERS")
            return 0

        for s in subs:
            self.deliveries[s].append((topic, payload))
        return len(subs)

    def get_messages(self, sub_id: str) -> list:
        return self.deliveries.get(sub_id, [])
