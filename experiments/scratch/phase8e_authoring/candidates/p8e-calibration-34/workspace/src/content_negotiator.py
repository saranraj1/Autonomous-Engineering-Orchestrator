"""Content negotiator facade handling Accept headers and 406 Not Acceptable."""

from src.media_type import MediaType
from src.q_matrix_matcher import QMatrixMatcher

class NotAcceptableError(Exception):
    pass

class ContentNegotiator:
    def __init__(self, supported_types: list[str]):
        self.supported_types = supported_types

    def negotiate(self, accept_header: str) -> str:
        # Defect: never raises NotAcceptableError on empty or incompatible headers
        if not accept_header.strip():
            return self.supported_types[0]
        entries = [e.strip() for e in accept_header.split(",") if e.strip()]
        parsed = [MediaType.parse(e) for e in entries]
        match = QMatrixMatcher.find_best_match(parsed, self.supported_types)
        return match or self.supported_types[0]
