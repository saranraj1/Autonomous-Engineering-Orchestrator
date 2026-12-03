"""In-memory RPC transport simulating cluster communications."""

class InMemoryRpcTransport:
    def __init__(self):
        self.nodes = {}
        self.partitioned = set()

    def register_node(self, node_id: str, node):
        self.nodes[node_id] = node

    def partition(self, node_id: str):
        self.partitioned.add(node_id)

    def heal(self, node_id: str):
        self.partitioned.discard(node_id)

    def send_request_vote(self, target_id: str, term: int, candidate_id: str, last_log_index: int, last_log_term: int) -> dict:
        if target_id in self.partitioned or target_id not in self.nodes:
            return {"term": term, "vote_granted": False}
        node = self.nodes[target_id]
        return node.handle_request_vote(term, candidate_id, last_log_index, last_log_term)

    def send_append_entries(self, target_id: str, term: int, leader_id: str, prev_log_index: int, prev_log_term: int, entries: list[dict], leader_commit: int) -> dict:
        if target_id in self.partitioned or target_id not in self.nodes:
            return {"term": term, "success": False, "match_index": 0}
        node = self.nodes[target_id]
        return node.handle_append_entries(term, leader_id, prev_log_index, prev_log_term, entries, leader_commit)
