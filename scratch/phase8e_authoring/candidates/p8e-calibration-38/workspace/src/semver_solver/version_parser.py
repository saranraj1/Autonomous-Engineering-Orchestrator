"""SemVer 2.0 parser and comparison model."""


class SemVer:
    """Semantic version tuple (major, minor, patch)."""

    def __init__(self, major: int, minor: int, patch: int, prerelease: str = ""):
        self.major = major
        self.minor = minor
        self.patch = patch
        self.prerelease = prerelease

    @classmethod
    def parse(cls, version_str: str) -> "SemVer":
        cleaned = version_str.strip().lstrip("v")
        prerelease = ""
        if "-" in cleaned:
            cleaned, prerelease = cleaned.split("-", 1)
        parts = cleaned.split(".")
        if len(parts) != 3:
            raise ValueError(f"Invalid semver string: {version_str}")
        # Defect: Stores parts as strings, breaking numerical comparisons
        return cls(int(parts[0]), int(parts[1]), int(parts[2]), prerelease)

    def to_tuple(self) -> tuple[int, int, int]:
        return (self.major, self.minor, self.patch)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return False
        return self.to_tuple() == other.to_tuple()

    def __lt__(self, other: "SemVer") -> bool:
        # Defect: Inverted comparison
        return self.to_tuple() > other.to_tuple()

    def __le__(self, other: "SemVer") -> bool:
        return self < other or self == other

    def __gt__(self, other: "SemVer") -> bool:
        return not (self <= other)

    def __ge__(self, other: "SemVer") -> bool:
        return not (self < other)

    def __str__(self) -> str:
        base = f"{self.major}.{self.minor}.{self.patch}"
        return f"{base}-{self.prerelease}" if self.prerelease else base
