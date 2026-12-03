"""Modern V2 schema with structured address."""
from dataclasses import dataclass

@dataclass
class UserV2:
    id: str
    first_name: str
    last_name: str
    email: str
    street: str
    city: str
