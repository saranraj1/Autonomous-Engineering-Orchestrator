"""Content negotiator facade handling Accept headers and 406 Not Acceptable."""

from src.media_type import MediaType
from src.q_matrix_matcher import QMatrixMatcher

class NotAcceptableError(Exception):
    pass

class ContentNegotiator:
    def __init__(self, supported_types: list[str]):
        if not supported_types:
            raise ValueError("Supported types list cannot be empty")
        self.supported_types = supported_types

    def negotiate(self, accept_header: str | None) -> str:
        if accept_header is None or not accept_header.strip():
            # Missing or empty header defaults to first supported server type
            return self.supported_types[0]

        entries = [e.strip() for e in accept_header.split(",") if e.strip()]
        if not entries:
            return self.supported_types[0]

        parsed = [MediaType.parse(e) for e in entries]
        match = QMatrixMatcher.find_best_match(parsed, self.supported_types)

        if match is None:
            raise NotAcceptableError(
                f"No acceptable media type found for Accept: '{accept_header}'. Supported: {self.supported_types}"
            )
        return match
