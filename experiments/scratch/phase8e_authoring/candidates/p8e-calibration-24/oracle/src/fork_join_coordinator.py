"""Coordinator for parallel fork-join branches."""

class ForkJoinCoordinator:
    def __init__(self):
        self.branches = {}

    def start_fork(self, fork_id: str, branch_ids: list[str]):
        self.branches[fork_id] = {b: False for b in branch_ids}

    def complete_branch(self, fork_id: str, branch_id: str):
        if fork_id in self.branches and branch_id in self.branches[fork_id]:
            self.branches[fork_id][branch_id] = True

    def is_join_ready(self, fork_id: str) -> bool:
        if fork_id in self.branches:
            # Join is ready ONLY if ALL branches completed
            return all(self.branches[fork_id].values())
        return False
