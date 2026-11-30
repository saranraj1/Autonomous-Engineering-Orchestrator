"""Quality factor resolution matrix matching accepted types against supported types."""

from src.media_type import MediaType

class QMatrixMatcher:
    @staticmethod
    def find_best_match(accepted: list[MediaType], supported: list[str]) -> str | None:
        best_type = None
        best_tuple = (-1.0, -1, -1)  # (q, specificity, -server_index)

        for s_idx, sup in enumerate(supported):
            for acc in accepted:
                if acc.q <= 0.0:
                    continue  # Explicitly rejected type
                if acc.matches(sup):
                    score = (acc.q, acc.specificity, -s_idx)
                    if score > best_tuple:
                        best_tuple = score
                        best_type = sup

        return best_type
