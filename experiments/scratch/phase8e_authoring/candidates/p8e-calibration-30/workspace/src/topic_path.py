"""Topic path parser and segment validator."""

class TopicPath:
    @staticmethod
    def split_path(path: str) -> list[str]:
        return path.strip("/").split("/")

    @staticmethod
    def matches(pattern: str, published_topic: str) -> bool:
        # Defect: only checks exact equality, ignoring wildcards
        return pattern == published_topic
