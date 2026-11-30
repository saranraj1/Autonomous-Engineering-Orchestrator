"""Unified repository facade."""
class SchemaFacade:
    def __init__(self, dual_writer):
        self.dual_writer = dual_writer

    def get_user_v1(self, user_id: str):
        return self.dual_writer.store_v1.get(user_id)

    def get_user_v2(self, user_id: str):
        # Defect: unimplemented
        raise NotImplementedError("get_user_v2 not implemented")
