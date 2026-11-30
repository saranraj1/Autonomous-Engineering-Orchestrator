"""In-memory RPC transport simulating cluster communications."""

class InMemoryRpcTransport:
    def __init__(self):
        self.nodes = {}

    def register_node(self, node_id: str, node):
        self.nodes[node_id] = node

    def send_request_vote(self, target_id: str, term: int, candidate_id: str, last_log_index: int, last_log_term: int) -> dict:
        # Defect: Returns empty dict without contacting target node
        return {}

    def send_append_entries(self, target_id: str, term: int, leader_id: str, prev_log_index: int, prev_log_term: int, entries: list[dict], leader_commit: int) -> dict:
        # Defect: Returns empty dict without contacting target node
        return {}
