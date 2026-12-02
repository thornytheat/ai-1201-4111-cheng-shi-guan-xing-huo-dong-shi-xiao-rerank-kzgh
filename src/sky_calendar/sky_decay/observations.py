from math import exp2

from ..contracts import Rejected, finite, identifier, integer
from .contracts import TelescopeSessionHold


def setting_int(session_rules, key, default, maximum=4_102_444_800):
    return integer(session_rules.get(key, default), key, maximum=maximum)


def with_session_facts(session_match, value, marker, **values):
    return session_match.enrich(schedule_observed_value=value, schedule_observation_mode=marker, **values)


def time_value(telescope_session, key):
    return integer(telescope_session.get(key), key)


def verify_session_provenance(session_match, session_edition, session_query):
    origin = session_match.telescope_session.get('schedule_published_signal')
    if origin is None and session_edition.session_rules.get('require_provenance') is not True:
        return None, None
    if not isinstance(origin, dict):
        return None, 'signal-provenance-missing'
    source = identifier(origin.get('publisher'), 'signal publisher')
    channels = session_edition.session_rules.get('schedule_signal_publishers', [])
    if not isinstance(channels, list) or any(not isinstance(value, str) for value in channels):
        raise Rejected('invalid-signal-sources', 'allowed signal publishers must be a list')
    if channels and source not in channels:
        return None, 'signal-publisher-untrusted'
    time = integer(origin.get('recorded_at'), 'signal recorded time')
    if time > session_query.night_observing_need.session_as_of:
        return None, 'signal-provenance-from-future'
    session_version = integer(origin.get('batch'), 'signal batch', session_minimum=1)
    return {'publisher': source, 'observed_at': time, 'batch': session_version, 'release': session_edition.session_edition_id}, None


def schedule_feature(session_match, session_query, session_edition, session_routing):
    session_context = session_edition.session_rules
    start = time_value(session_match.telescope_session, 'starts_at')
    session_published_at = time_value(session_match.telescope_session, 'recorded_at')
    created = time_value(session_match.telescope_session, 'created_at')
    now = session_query.night_observing_need.session_as_of
    if not created <= session_published_at <= now < start:
        return TelescopeSessionHold('invalid-session-clock')
    lifetime = setting_int(session_context, 'freshness_half_life', 86400, 2_678_400)
    newcomer = setting_int(session_context, 'newcomer_window', 3600, 604800)
    disruption = finite(session_match.telescope_session.get('disruption_risk'), 'disruption_risk', 0, 1)
    tolerance = finite(session_context.get('maximum_disruption', 0.8), 'maximum_disruption', 0, 1)
    if 'forecast_age' in session_context:
        age = setting_int(session_context, 'forecast_age', 1800, 604800)
        forecast = disruption_notice(session_match.telescope_session, now, age)
        if forecast is None:
            return TelescopeSessionHold('forecast-unavailable')
        disruption = max(disruption, forecast)
    if disruption >= tolerance:
        return TelescopeSessionHold('session-disruption-risk')
    reference = max(1, lifetime)
    freshness = exp2(-(now - session_published_at) / reference)
    urgency = exp2(-(start - now) / reference)
    return with_session_facts(session_match, 0.75 * freshness + 0.25 * urgency - disruption / 2,
                    'freshness-checked', newcomer=now - created <= newcomer,
                    starts_at=start, disruption_risk=disruption)


def disruption_notice(telescope_session, session_as_of, maximum_age):
    forecast = telescope_session.get('disruption_notice')
    if not isinstance(forecast, dict):
        return None
    session_observed = time_value(forecast, 'issued_at')
    expiry = time_value(forecast, 'telescope_session_live_until')
    departure = time_value(telescope_session, 'starts_at')
    if not session_observed <= session_as_of < expiry or session_as_of - session_observed > maximum_age or departure >= expiry:
        return None
    return finite(forecast.get('probability'), 'disruption probability', 0, 1)


def calculate_visibility(telescope_session, session_requested):
    first = finite(telescope_session.get('clear_sky_pct'), 'clear_sky_pct', 0, 100.0)
    second = finite(telescope_session.get('approach_minutes'), 'approach_minutes', 0, 180.0)
    third = finite(telescope_session.get('instrument_magnification'), 'instrument_magnification', 0, 300.0)
    fourth = finite(telescope_session.get('light_adaptation_minutes'), 'light_adaptation_minutes', 0, 60.0)
    if min(first, second, third, fourth) < 0:
        raise Rejected('negative-operational-reading', 'operational readings must be nonnegative')
    session_observed = (telescope_session['telescope_session_live_until'] - telescope_session["starts_at"]) * first / 6000
    return round(session_observed, 4)


def bind_schedule_observation(session_match, session_criteria, session_edition):
    capture_field = 'plan_telescope_updated_at'
    batch_field = 'plan_telescope_batch'
    now = session_criteria.night_observing_need.session_as_of
    telescope_session_records = session_match.telescope_session.get('segments') or [session_match.telescope_session]
    values = []
    provenance = set()
    for session_record in telescope_session_records:
        if capture_field not in session_record:
            continue
        session_recorded = integer(session_record[capture_field], capture_field)
        if session_recorded > now:
            continue
        batch = identifier(session_record.get(batch_field), batch_field)
        values.append(calculate_visibility(session_record, session_criteria.session_constraints))
        provenance.add((session_record['_revision'], batch, session_recorded))
    if not values:
        return session_match.enrich(forecast_clear_minutes=None, telescope_session_evidence=[])
    metric = values[0]
    certified = [{'release': session_number, 'batch': lot, 'as_of': session_clock} for session_number, lot, session_clock in sorted(provenance)]
    return session_match.enrich(forecast_clear_minutes=round(metric, 3), telescope_session_evidence=certified,
                      schedule_measure_unit='minutes', schedule_rules_release=session_edition.session_edition_id)



def session_observation_window(session_match, session_edition, night_observing_need):
    age_label = 'plan_telescope_max_age_seconds'
    maximum = session_edition.session_rules.get(age_label)
    if maximum is None:
        return True
    allowed_age = integer(maximum, age_label, 0, 604800)
    stamp_field = 'plan_telescope_updated_at'
    batches = session_match.telescope_session.get('segments') or [session_match.telescope_session]
    for session_entry in batches:
        value = session_entry.get(stamp_field)
        if type(value) is not int or not 0 <= night_observing_need.session_as_of - value <= allowed_age:
            return False
    return True
