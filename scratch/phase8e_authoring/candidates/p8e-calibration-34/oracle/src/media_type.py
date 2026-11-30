"""HTTP Media Type representation with quality factors and specificity scoring."""

class MediaTypeError(Exception):
    pass

class MalformedMediaTypeError(MediaTypeError):
    pass

class MediaType:
    def __init__(self, type_str: str, subtype_str: str, q: float = 1.0, params: dict[str, str] | None = None):
        self.type_str = type_str.lower()
        self.subtype_str = subtype_str.lower()
        self.q = q
        self.params = params or {}

    @classmethod
    def parse(cls, header_entry: str) -> "MediaType":
        parts = [p.strip() for p in header_entry.split(";")]
        raw_mime = parts[0]
        if "/" not in raw_mime:
            raise MalformedMediaTypeError(f"Invalid media type syntax '{raw_mime}': missing '/'")

        t, s = raw_mime.split("/", 1)
        t = t.strip()
        s = s.strip()
        if not t or not s:
            raise MalformedMediaTypeError(f"Empty type or subtype in '{raw_mime}'")

        q_val = 1.0
        extra_params = {}

        for p in parts[1:]:
            if "=" not in p:
                continue
            k, v = p.split("=", 1)
            k = k.strip().lower()
            v = v.strip().strip('"')
            if k == "q":
                try:
                    q_val = float(v)
                    if q_val < 0.0 or q_val > 1.0:
                        raise MalformedMediaTypeError(f"Quality factor q must be between 0.0 and 1.0, got {q_val}")
                except ValueError:
                    raise MalformedMediaTypeError(f"Invalid quality factor value '{v}'")
            else:
                extra_params[k] = v

        return cls(t, s, q=q_val, params=extra_params)

    @property
    def specificity(self) -> int:
        if self.type_str == "*" and self.subtype_str == "*":
            return 0
        if self.subtype_str == "*":
            return 1
        return 2 + len(self.params)

    def matches(self, supported_mime: str) -> bool:
        if "/" not in supported_mime:
            return False
        sup_t, sup_s = supported_mime.lower().split("/", 1)
        if self.type_str != "*" and self.type_str != sup_t:
            return False
        if self.subtype_str != "*" and self.subtype_str != sup_s:
            return False
        return True
