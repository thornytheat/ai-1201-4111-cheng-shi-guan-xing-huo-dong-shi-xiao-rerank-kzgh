from dataclasses import dataclass, field

from ..contracts import TelescopeSessionMatch


@dataclass(frozen=True)
class TelescopeSessionSelection:
    found: tuple[TelescopeSessionMatch, ...]
    holds: dict[str, int] = field(default_factory=dict)
    notes: tuple[str, ...] = ()
    route: dict = field(default_factory=dict)


@dataclass(frozen=True)
class TelescopeSessionMerit:
    relevance: float
    situation: float
    available: float

    @classmethod
    def of(cls, session_match):
        return cls(session_match.session_score, session_match.session_signals['schedule_observed_value'], session_match.session_signals.get('schedule_clearance_quantity') or 0.0)
