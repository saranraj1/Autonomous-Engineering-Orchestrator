"""Resource registry."""
class ResourceGraph:
    def __init__(self):
        self.resources = set()

    def register(self, res_id: str):
        self.resources.add(res_id)
