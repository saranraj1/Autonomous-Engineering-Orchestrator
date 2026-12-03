"""HTTP Media Type representation with quality factors and specificity scoring."""

class MediaTypeError(Exception):
    pass

class MalformedMediaTypeError(MediaTypeError):
    pass

class MediaType:
    def __init__(self, type_str: str, subtype_str: str, q: float = 1.0):
        self.type_str = type_str.lower()
        self.subtype_str = subtype_str.lower()
        self.q = q

    @classmethod
    def parse(cls, header_entry: str) -> "MediaType":
        # Defect: ignores q parameter and returns fixed q=1.0
        parts = header_entry.split(";")
        raw = parts[0].strip()
        if "/" not in raw:
            raise MalformedMediaTypeError(f"Missing slash in mime {raw}")
        t, s = raw.split("/", 1)
        return cls(t, s, 1.0)

    @property
    def specificity(self) -> int:
        # Defect: all media types scored with equal specificity
        return 0
