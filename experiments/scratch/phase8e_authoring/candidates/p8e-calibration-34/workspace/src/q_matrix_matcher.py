"""Quality factor resolution matrix matching accepted types against supported types."""

from src.media_type import MediaType

class QMatrixMatcher:
    @staticmethod
    def find_best_match(accepted: list[MediaType], supported: list[str]) -> str | None:
        # Defect: picks first supported type regardless of q or specificity
        if not supported or not accepted:
            return None
        return supported[0]
