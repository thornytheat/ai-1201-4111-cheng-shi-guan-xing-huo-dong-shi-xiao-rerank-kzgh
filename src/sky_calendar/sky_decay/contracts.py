from dataclasses import dataclass, field

from ..contracts import TelescopeSessionMatch


@dataclass(frozen=True)
class TelescopeSessionContext:
    session_matches: tuple[TelescopeSessionMatch, ...]
    held: dict[str, int]
    session_decision: dict = field(default_factory=dict)


@dataclass(frozen=True)
class TelescopeSessionReading:
    value: float
    observed_at: int
    session_version: int
    marker: str


@dataclass(frozen=True)
class TelescopeSessionHold:
    code: str
