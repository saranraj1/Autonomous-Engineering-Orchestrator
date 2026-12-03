"""Legacy V1 schema with validation."""
from dataclasses import dataclass

@dataclass
class UserV1:
    user_id: str
    name: str
    email: str
    address_str: str
