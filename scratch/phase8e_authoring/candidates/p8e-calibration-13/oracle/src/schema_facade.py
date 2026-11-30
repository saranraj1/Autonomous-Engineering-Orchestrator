"""Unified repository facade providing cross-version query capabilities."""
from src.v1_schema import UserV1
from src.v2_schema import UserV2

class SchemaFacade:
    def __init__(self, dual_writer):
        self.dual_writer = dual_writer
        self.adapter = dual_writer.adapter

    def save_v1(self, u1: UserV1):
        self.dual_writer.write_v1(u1)

    def save_v2(self, u2: UserV2):
        self.dual_writer.write_v2(u2)

    def get_user_v1(self, user_id: str) -> UserV1 | None:
        if user_id in self.dual_writer.store_v1:
            return self.dual_writer.store_v1[user_id]
        if user_id in self.dual_writer.store_v2:
            u2 = self.dual_writer.store_v2[user_id]
            return self.adapter.v2_to_v1(u2)
        return None

    def get_user_v2(self, user_id: str) -> UserV2 | None:
        if user_id in self.dual_writer.store_v2:
            return self.dual_writer.store_v2[user_id]
        if user_id in self.dual_writer.store_v1:
            u1 = self.dual_writer.store_v1[user_id]
            return self.adapter.v1_to_v2(u1)
        return None
