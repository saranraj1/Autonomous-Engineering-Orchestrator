"""Conflict detector checking version vector causality."""

from src.version_vector import VersionVector

class ConflictDetector:
    @staticmethod
    def detect_conflict(existing_vector: VersionVector, incoming_vector: VersionVector) -> bool:
        # Defect: never detects conflict
        return False
