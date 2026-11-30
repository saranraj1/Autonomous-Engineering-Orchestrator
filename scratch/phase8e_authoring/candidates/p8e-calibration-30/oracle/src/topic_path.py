"""Topic path parser and segment validator."""

class TopicPath:
    @staticmethod
    def split_path(path: str) -> list[str]:
        return [s for s in path.strip("/").split("/") if s]

    @classmethod
    def matches(cls, pattern: str, published_topic: str) -> bool:
        pat_parts = cls.split_path(pattern)
        top_parts = cls.split_path(published_topic)

        p_idx = 0
        t_idx = 0
        p_len = len(pat_parts)
        t_len = len(top_parts)

        while p_idx < p_len and t_idx < t_len:
            curr_p = pat_parts[p_idx]
            if curr_p == "#":
                # Multi-level wildcard matches everything to end
                return True
            if curr_p == "+" or curr_p == top_parts[t_idx]:
                p_idx += 1
                t_idx += 1
            else:
                return False

        if p_idx < p_len and pat_parts[p_idx] == "#":
            return True

        return p_idx == p_len and t_idx == t_len
