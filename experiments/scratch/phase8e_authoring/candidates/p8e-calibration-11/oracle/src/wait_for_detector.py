"""Wait-for graph detecting circular wait dependencies."""
class WaitForDetector:
    def __init__(self):
        self.wait_edges = {}  # tx_waiting -> set(tx_holding)

    def add_wait(self, tx_waiting: str, tx_holding: str):
        if tx_waiting != tx_holding:
            self.wait_edges.setdefault(tx_waiting, set()).add(tx_holding)

    def remove_tx(self, tx_id: str):
        self.wait_edges.pop(tx_id, None)
        for holdings in self.wait_edges.values():
            holdings.discard(tx_id)

    def find_cycle(self) -> list:
        visited = set()
        rec_stack = set()
        cycle = []

        def dfs(node, path):
            visited.add(node)
            rec_stack.add(node)
            path.append(node)

            for neighbor in self.wait_edges.get(node, set()):
                if neighbor not in visited:
                    if dfs(neighbor, path):
                        return True
                elif neighbor in rec_stack:
                    # Found cycle
                    idx = path.index(neighbor)
                    cycle.extend(path[idx:])
                    return True

            path.pop()
            rec_stack.remove(node)
            return False

        for node in list(self.wait_edges.keys()):
            if node not in visited:
                if dfs(node, []):
                    return cycle
        return []
