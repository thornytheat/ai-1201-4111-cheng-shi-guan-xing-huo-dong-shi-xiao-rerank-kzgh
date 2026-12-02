from ..contracts import Rejected, finite, identifier, integer, words
from .contracts import TelescopeSessionClearance


def row_status(telescope_session, session_query):
    if telescope_session.get('session_state') != 'open':
        return 'closed-record' if telescope_session.get('session_state') in ('closed', 'paused', 'withdrawn') else 'malformed-state'
    session_begin = integer(telescope_session.get('telescope_session_live_from'), 'telescope_session_live_from')
    end = integer(telescope_session.get('telescope_session_live_until'), 'telescope_session_live_until')
    if session_begin >= end:
        return 'invalid-effective-window'
    if not session_begin <= session_query.night_observing_need.session_as_of < end:
        return 'outside-effective-window'
    if telescope_session.get('area') != session_query.session_area and telescope_session.get('area') != '*':
        return 'out-of-area'
    if session_query.required:
        session_recorded = {value.casefold() for value in words(telescope_session.get('telescope_session_facets'), 'telescope_session_facets')}
        if not session_query.required <= session_recorded:
            return 'missing-requested-tag'
    flags = words(telescope_session.get('telescope_session_restrictions', []), 'telescope_session_restrictions')
    if 'suspended' in flags:
        return 'suspended-record'
    if 'administrative-hold' in flags:
        return 'administrative-hold'
    return None


def check_session_eligibility(telescope_session, session_query, session_rules):
    try:
        failure = row_status(telescope_session, session_query)
        if failure:
            return TelescopeSessionClearance(failure)
        holds = review_holds(telescope_session, session_query, session_rules)
        if holds:
            return TelescopeSessionClearance('operator-hold', details=holds)
        protection = clearance_record(telescope_session, session_query, session_rules)
        if protection:
            return TelescopeSessionClearance(protection)
        session_constraints = inspect_session_requirements(telescope_session, session_query.session_constraints)
        if session_constraints:
            return TelescopeSessionClearance('outside-session-measurements', details=session_constraints)
        return session_conditions(telescope_session, session_query, session_rules)
    except Rejected as error:
        return TelescopeSessionClearance('malformed-' + error.code.removeprefix('invalid-'))


def request_flag(options, name):
    value = options.get(name, False)
    if type(value) is not bool:
        raise Rejected('invalid-boolean', f'{name} must be boolean')
    return value


def served_capacity(telescope_session, total_label, deduction_labels):
    stock = integer(telescope_session.get(total_label), total_label, maximum=100_000)
    deductions = tuple(integer(telescope_session.get(label, 0), label, maximum=100_000) for label in deduction_labels)
    if sum(deductions) > stock:
        return None
    return stock - sum(deductions)


def review_holds(telescope_session, session_query, session_rules):
    holds = telescope_session.get('telescope_session_holds', [])
    if not isinstance(holds, list) or len(holds) > 64:
        raise Rejected('invalid-review-holds', 'review_holds must list time-bounded holds')
    session_active = []
    for session_entry in holds:
        if not isinstance(session_entry, dict):
            raise Rejected('invalid-review-hold', 'review hold must be an object')
        start = integer(session_entry.get('from'), 'review hold start')
        until = integer(session_entry.get('until'), 'review hold end')
        if start >= until:
            raise Rejected('invalid-review-hold', 'invalid review hold interval')
        code = identifier(session_entry.get('code'), 'review hold code')
        scope = session_entry.get('audience', 'all')
        if scope not in ('all', 'public', 'operators'):
            raise Rejected('invalid-review-hold', 'unrecognized review hold audience')
        operator = session_query.night_observing_need.actor.administrator
        applicable = scope == 'all' or (scope == 'operators' and operator) or (scope == 'public' and not operator)
        if applicable and start <= session_query.night_observing_need.session_as_of < until:
            session_active.append(code)
    return tuple(sorted(set(session_active)))


def clearance_record(telescope_session, session_query, session_rules):
    wanted = session_rules.get('clearance_version')
    if wanted is None:
        return None
    required = integer(wanted, 'clearance_version', session_minimum=1, maximum=10_000)
    session_stamp = telescope_session.get('telescope_session_approval')
    if not isinstance(session_stamp, dict) or session_stamp.get('schema') != required:
        return 'clearance-version-unavailable'
    write_observing_sequence = integer(session_stamp.get('issued'), 'clearance issue time')
    expiry = integer(session_stamp.get('expires'), 'clearance expiry time')
    if not write_observing_sequence <= session_query.night_observing_need.session_as_of < expiry:
        return 'clearance-expired'
    issuers = words(session_rules.get('clearance_issuers', []), 'clearance_issuers')
    if issuers and session_stamp.get('issuer') not in issuers:
        return 'clearance-issuer-unrecognized'
    return None


def session_conditions(telescope_session, session_query, session_rules):
    before = integer(telescope_session.get('registration_opens'), 'registration_opens')
    after = integer(telescope_session.get('registration_closes'), 'registration_closes')
    session = integer(telescope_session.get('starts_at'), 'starts_at')
    if not before <= session_query.night_observing_need.session_as_of < min(after, session):
        return TelescopeSessionClearance('registration-closed')
    open_seats = served_capacity(telescope_session, 'seats', ('enrolled', 'held'))
    if open_seats is None:
        return TelescopeSessionClearance('inconsistent-seat-count')
    if open_seats < max(1, session_query.session_minimum):
        return TelescopeSessionClearance('insufficient-open-seats')
    minutes = integer(session_rules.get('minimum_notice_minutes', 0), 'minimum_notice_minutes', maximum=1680)
    if session - session_query.night_observing_need.session_as_of < minutes * 60:
        return TelescopeSessionClearance('session-too-soon')
    audience = session_query.night_observing_need.options.get('audience')
    audiences = words(telescope_session.get('viewing_audiences', []), 'viewing_audiences')
    if audience is not None and (not isinstance(audience, str) or audience not in audiences):
        return TelescopeSessionClearance('audience-unserved')
    return TelescopeSessionClearance(quantity=float(open_seats), details=('registration-open',))


SEEING_MEASURES = {'clear_sky_pct': (100.0, 'min'), 'approach_minutes': (180.0, 'max'), 'instrument_magnification': (300.0, 'min'), 'light_adaptation_minutes': (60.0, 'max')}


def inspect_session_requirements(session_option, session_requirements):
    failed = []
    for field, bound in session_requirements.items():
        session_width, direction = SEEING_MEASURES[field]
        measured = finite(session_option.get(field), field, 0, session_width)
        if direction == 'min' and measured < bound:
            failed.append(field)
        if direction == 'max' and measured > bound:
            failed.append(field)
    return tuple(failed)
