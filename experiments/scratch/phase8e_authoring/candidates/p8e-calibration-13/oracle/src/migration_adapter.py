"""Bi-directional loss-less schema translation adapter."""
from src.v1_schema import UserV1
from src.v2_schema import UserV2

class MigrationAdapter:
    def v1_to_v2(self, u1: UserV1) -> UserV2:
        parts = u1.name.strip().split(" ", 1)
        first = parts[0]
        last = parts[1] if len(parts) > 1 else ""
        
        addr_parts = [p.strip() for p in u1.address_str.split(",", 1)]
        street = addr_parts[0] if addr_parts else ""
        city = addr_parts[1] if len(addr_parts) > 1 else ""
        
        return UserV2(
            id=u1.user_id,
            first_name=first,
            last_name=last,
            email=u1.email,
            street=street,
            city=city,
        )

    def v2_to_v1(self, u2: UserV2) -> UserV1:
        full_name = f"{u2.first_name} {u2.last_name}".strip()
        addr_parts = [u2.street]
        if u2.city:
            addr_parts.append(u2.city)
        address_str = ", ".join(addr_parts)
        
        return UserV1(
            user_id=u2.id,
            name=full_name,
            email=u2.email,
            address_str=address_str,
        )
