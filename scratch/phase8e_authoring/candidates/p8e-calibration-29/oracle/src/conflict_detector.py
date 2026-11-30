"""Conflict detector checking version vector causality."""

from src.version_vector import VersionVector

class ConflictDetector:
    @staticmethod
    def detect_conflict(existing_vector: VersionVector | None, incoming_vector: VersionVector) -> bool:
        if existing_vector is None:
            return False
        # Conflict exists if existing does not dominate incoming AND incoming does not dominate existing
        return existing_vector.concurrent_with(incoming_vector) or existing_vector.dominates(incoming_vector)
