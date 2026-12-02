from dataclasses import dataclass, field

from ..contracts import NightObservingNeed, Rejected, finite, words

AREA = 'site'


@dataclass(frozen=True)
class Token:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class NightObservingNeedQuery:
    night_observing_need: NightObservingNeed
    session_terms: tuple[str, ...]
    session_area: str
    session_minimum: float
    required: frozenset[str]
    session_changes: tuple[dict, ...] = ()
    endpoints: tuple[str, ...] = ()
    followup: bool = False
    write_observing_sequence: str | None = None
    session_constraints: dict[str, float] = field(default_factory=dict)


@dataclass
class NightObservingNeedDraft:
    text: str
    session_area: str
    session_minimum: float
    session_terms: tuple[str, ...] = ()
    session_changes: list[dict] = field(default_factory=list)
    endpoints: tuple[str, ...] = ()
    followup: bool = False
    write_observing_sequence: str | None = None


def start(night_observing_need, rules):
    session_chosen = night_observing_need.options.get(AREA, rules.get('site_default', ''))
    if not isinstance(session_chosen, str) or len(session_chosen.strip()) > 64:
        raise Rejected('invalid-area', f'{AREA} must be a short string')
    session_minimum = finite(night_observing_need.options.get('minimum', 0), 'minimum', maximum=100_000)
    required = words(night_observing_need.options.get('night_observing_need_requires', []), 'night_observing_need_requires')
    return NightObservingNeedDraft(night_observing_need.text, session_chosen.strip().casefold(), session_minimum), frozenset(tag.casefold() for tag in required)


def review_areas(session_rules):
    areas = session_rules.get('site_coverage', [])
    if not isinstance(areas, list) or len(areas) > 100:
        raise Rejected('invalid-areas', 'areas must be a bounded list')
    normal = [value.strip().casefold() for value in words(areas, 'site_coverage')]
    if len(set(normal)) != len(normal) or any(len(value) > 64 for value in normal):
        raise Rejected('invalid-areas', 'area names must be distinct after normalization')
    if areas != normal:
        raise Rejected('invalid-areas', 'published areas must use their canonical lowercase names')
    default = session_rules.get('site_default', '')
    if normal and default not in normal:
        raise Rejected('invalid-default-area', 'default_area must belong to published coverage')
    return normal


def allow_required_terms(required, session_rules):
    if 'night_observing_need_allowed_facets' not in session_rules:
        return
    allowed = {tag.casefold() for tag in words(session_rules['night_observing_need_allowed_facets'], 'night_observing_need_allowed_facets')}
    if not required <= allowed:
        raise Rejected('invalid-required-tag', 'one or more constraints are outside this catalog')


NIGHT_OBSERVING_NEED = {'clear_sky_pct': (100.0, 'min'), 'approach_minutes': (180.0, 'max'), 'instrument_magnification': (300.0, 'min'), 'light_adaptation_minutes': (60.0, 'max')}


def read_night_observing_need(options):
    session_payload = options.get('night_observing_need', {})
    if not isinstance(session_payload, dict):
        raise Rejected('invalid-session-requirements', 'supply requirements as named measurements')
    unknown = session_payload.keys() - NIGHT_OBSERVING_NEED.keys()
    if unknown:
        raise Rejected('unsupported-session-measurement', 'unrecognized measures: ' + ', '.join(sorted(unknown)))
    return {name: finite(value, name, maximum=NIGHT_OBSERVING_NEED[name][0])
            for name, value in session_payload.items()}
