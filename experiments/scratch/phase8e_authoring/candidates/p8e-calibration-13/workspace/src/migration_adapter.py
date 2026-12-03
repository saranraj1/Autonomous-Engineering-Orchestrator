"""Schema translation adapter."""
from src.v1_schema import UserV1
from src.v2_schema import UserV2

class MigrationAdapter:
    def v1_to_v2(self, u1: UserV1) -> UserV2:
        parts = u1.name.split(" ", 1)
        first = parts[0]
        last = parts[1] if len(parts) > 1 else ""
        return UserV2(id=u1.user_id, first_name=first, last_name=last, email=u1.email, street=u1.address_str, city="")

    def v2_to_v1(self, u2: UserV2) -> UserV1:
        # Defect: completely unimplemented
        raise NotImplementedError("v2_to_v1 is not implemented")
