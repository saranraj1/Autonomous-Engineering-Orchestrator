"""SemVer 2.0 parser and comparison model."""


class SemVer:
    """Semantic version tuple (major, minor, patch)."""

    def __init__(self, major: int, minor: int, patch: int, prerelease: str = ""):
        self.major = int(major)
        self.minor = int(minor)
        self.patch = int(patch)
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
        try:
            return cls(int(parts[0]), int(parts[1]), int(parts[2]), prerelease)
        except ValueError as err:
            raise ValueError(f"Non-integer semver components: {version_str}") from err

    def to_tuple(self) -> tuple[int, int, int]:
        return (self.major, self.minor, self.patch)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return False
        return self.to_tuple() == other.to_tuple() and self.prerelease == other.prerelease

    def __lt__(self, other: "SemVer") -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        if self.to_tuple() != other.to_tuple():
            return self.to_tuple() < other.to_tuple()
        # SemVer 2.0: normal version has higher precedence than prerelease
        if self.prerelease and not other.prerelease:
            return True
        if not self.prerelease and other.prerelease:
            return False
        return self.prerelease < other.prerelease

    def __le__(self, other: "SemVer") -> bool:
        return self < other or self == other

    def __gt__(self, other: "SemVer") -> bool:
        return not (self <= other)

    def __ge__(self, other: "SemVer") -> bool:
        return not (self < other)

    def __str__(self) -> str:
        base = f"{self.major}.{self.minor}.{self.patch}"
        return f"{base}-{self.prerelease}" if self.prerelease else base
