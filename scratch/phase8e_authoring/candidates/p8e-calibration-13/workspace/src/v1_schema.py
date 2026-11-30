"""Legacy V1 schema."""
from dataclasses import dataclass

@dataclass
class UserV1:
    user_id: str
    name: str
    email: str
    address_str: str
