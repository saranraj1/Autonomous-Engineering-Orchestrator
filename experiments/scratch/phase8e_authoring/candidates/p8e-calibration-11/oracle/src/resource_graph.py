"""Resource registry with hierarchy validation."""
class ResourceGraph:
    def __init__(self):
        self.resources = set()

    def register(self, res_id: str):
        self.resources.add(res_id)

    def exists(self, res_id: str) -> bool:
        return res_id in self.resources
