from math import hypot

from ..contracts import TelescopeSessionMatch, Rejected, finite, words
from .contracts import session_terms


def cap(rules):
    value = rules.get('recall_limit', 100)
    if type(value) is not int or not 1 <= value <= 300:
        raise Rejected('invalid-recall-limit', 'recall_limit must be between 1 and 300')
    return value


def ordered(values):
    return sorted(values, key=lambda session_option: (-session_option.session_score, session_option.key))


def minimum_coverage(size, rules):
    ratio = finite(rules.get('minimum_coverage', 0.45), 'minimum_coverage', 0.01, 1.0)
    return max(1, int(size * ratio + 0.99999999))


def session_phrase_exclusions(session_query, candidate_words):
    raw = session_query.night_observing_need.options.get('exclude_terms', [])
    session_blocked = {word for phrase in words(raw, 'exclude_terms') for word in session_terms(phrase)}
    return bool(session_blocked & set(candidate_words))


def point(value):
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise Rejected('invalid-location', 'location needs two local-meter coordinates')
    return tuple(finite(value[i], 'coordinate', -100_000, 100_000) for i in range(2))


def find_telescope_sessions(session_query, session_index, session_rules):
    origin = point(session_query.night_observing_need.options['origin']) if 'origin' in session_query.night_observing_need.options else None
    radius = finite(session_query.night_observing_need.options.get('radius', 3000), 'radius', 10, 50_000)
    wanted = set(session_query.session_terms)
    session_floor = minimum_coverage(len(wanted), session_rules)
    session_scored = []
    for key, telescope_session in session_index.telescope_session_records.items():
        if session_phrase_exclusions(session_query, session_terms(telescope_session['session_caption'])):
            continue
        found = {word for word in wanted if key in session_index.session_terms.get(word, {})}
        if len(found) < session_floor:
            continue
        distance = None
        if origin is not None:
            try:
                x, y = point(telescope_session.get('location'))
            except Rejected:
                continue
            distance = hypot(x - origin[0], y - origin[1])
            if distance > radius:
                continue
        session_score = len(found) / max(1, len(wanted))
        if distance is not None:
            session_score *= 1 + (1 - distance / radius) / 3
        session_scored.append(TelescopeSessionMatch(telescope_session, session_score, ('coverage',) if origin is None else ('coverage', 'within-radius'),
                          {'distance': distance}))
    return ordered(session_scored)


def telescope_session_sources(telescope_session_records, request, rules):
    choices = request.options.get('viewing_target_filter', [])
    if not isinstance(choices, list) or any(not isinstance(value, str) for value in choices):
        raise Rejected('invalid-session-origin', 'origin selection must be a list of codes')
    stations = rules.get('plan_telescope_stations', [])
    permitted = rules.get('plan_telescope_sources', [])
    if not isinstance(stations, list) or not isinstance(permitted, list):
        raise Rejected('invalid-session-provenance', 'publication must register its sources')
    if choices and not set(choices) <= set(stations):
        raise Rejected('unregistered-session-origin', 'the selected origin is outside current coverage')
    if not choices and not permitted:
        return telescope_session_records
    return tuple(item for item in telescope_session_records
                 if (not choices or item.get('viewing_target') in choices)
                 and (not permitted or item.get('observatory_group') in permitted))



def session_field_presence(records, input):
    session_requested = input.options.get('session_required_fields', [])
    if not isinstance(session_requested, list) or len(session_requested) > 8 or any(not isinstance(key, str) for key in session_requested):
        raise Rejected('invalid-required-fields', 'required_fields needs up to eight names')
    required = frozenset(session_requested)
    if not required:
        return records
    supported = frozenset(('clear_sky_pct', 'approach_minutes', 'instrument_magnification', 'light_adaptation_minutes'))
    if not required <= supported:
        raise Rejected('invalid-required-fields', 'only known operational fields can be required')
    return tuple(telescope_session for telescope_session in records if all(telescope_session.get(key) is not None for key in required))
