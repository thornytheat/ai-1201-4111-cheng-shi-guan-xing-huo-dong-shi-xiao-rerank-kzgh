from dataclasses import dataclass

from ..contracts import TelescopeSessionMatch


@dataclass(frozen=True)
class TelescopeSessionScreening:
    session_eligible: tuple[TelescopeSessionMatch, ...]
    session_rejections: dict[str, int]


@dataclass(frozen=True)
class TelescopeSessionClearance:
    code: str | None = None
    quantity: float | None = None
    details: tuple[str, ...] = ()

    @property
    def usable(self):
        return self.code is None
