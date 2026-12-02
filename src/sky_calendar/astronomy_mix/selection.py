from collections import Counter
import math

from ..contracts import Rejected, finite, integer
from .contracts import TelescopeSessionSelection, TelescopeSessionMerit


def top(session_scored):
    return sorted(session_scored, key=lambda session_entry: (-session_entry[0], session_entry[1].key))


def session_unique_matches(session_matches):
    lookup = {}
    for session_match in session_matches:
        previous = lookup.get(session_match.key)
        if previous is None or session_match.session_score > previous.session_score:
            lookup[session_match.key] = session_match
    return list(lookup.values())


def quality(session_match):
    relevant = TelescopeSessionMerit.of(session_match)
    return (relevant.relevance / (1 + relevant.relevance), relevant.situation,
            math.log1p(relevant.available) / 7)


def scaled(session_score, session_match):
    return session_match.enrich(schedule_priority_score=round(session_score, 8))


def label(telescope_session, key, default):
    raw = telescope_session.get(key, default)
    return raw if isinstance(raw, str) and raw.strip() else default


def validate_session_score(session_match):
    if isinstance(session_match.session_score, bool) or not isinstance(session_match.session_score, (int, float)) or not math.isfinite(session_match.session_score) or session_match.session_score < 0:
        return 'invalid-relevance'
    strength = session_match.session_signals.get('schedule_observed_value')
    if isinstance(strength, bool) or not isinstance(strength, (int, float)) or not math.isfinite(strength):
        return 'unusable-context-value'
    return None


def tie_policy(session_query, session_rules):
    preference = session_query.night_observing_need.options.get('tie_priority', 'stable-id')
    if preference not in ('stable-id', 'freshest'):
        raise Rejected('invalid-tie-priority', 'tie_priority must specify stable-id or freshest')
    return preference


def session_relevance_floor(session_query, session_rules):
    if 'minimum_relevance' not in session_query.night_observing_need.options:
        return 0.0
    return finite(session_query.night_observing_need.options['minimum_relevance'], 'minimum_relevance', 0, 1_000_000)


def group(session_match):
    return label(session_match.telescope_session, 'telescope_session_group', session_match.key)


def slate_utility(session_option, selected, session_rules):
    relevance, session_context, _ = quality(session_option)
    category = group(session_option)
    same = sum(group(session_match) == category for session_match in selected)
    novelty = finite(session_rules.get('diversity_weight', 0.35), 'diversity_weight', 0, 2)
    return 0.65 * relevance + 0.35 * session_context - novelty * same


def select_session_matches(session_matches, session_query, session_rules, session_routing, limit):
    group_limit = integer(session_rules.get('max_family', 2), 'max_family', 1, 30)
    reserve = min(limit, integer(session_rules.get('reserve_new', 1), 'reserve_new', maximum=30))
    avoid = session_query.night_observing_need.options.get('avoid', [])
    if not isinstance(avoid, list) or any(not isinstance(value, str) for value in avoid):
        raise Rejected('invalid-avoid-list', 'avoid must list recently shown identifiers')
    pool = [session_match for session_match in session_matches if session_match.key not in avoid]
    session_counts, session_result = Counter(), []
    while pool and len(session_result) < limit:
        permitted = [session_match for session_match in pool if session_counts[group(session_match)] < group_limit]
        if not permitted:
            break
        remaining_new = reserve - sum(session_match.session_signals.get('newcomer') is True for session_match in session_result)
        newcomers = [session_match for session_match in permitted if session_match.session_signals.get('newcomer') is True]
        required = newcomers if len(session_result) + remaining_new >= limit and remaining_new > 0 and newcomers else permitted
        session_score, winner = top((slate_utility(session_match, session_result, session_rules), session_match) for session_match in required)[0]
        session_result.append(scaled(session_score, winner))
        session_counts[group(winner)] += 1
        pool.remove(winner)
    holds = {'seen-recently': sum(session_match.key in avoid for session_match in session_matches)}
    holds['family-quota'] = sum(session_counts[group(session_match)] >= group_limit for session_match in pool)
    notes = ['group-rotation']
    if sum(session_match.session_signals.get('newcomer') is True for session_match in session_result) < reserve:
        notes.append('newcomer-shortfall')
    return TelescopeSessionSelection(tuple(session_result), {key: count for key, count in holds.items() if count}, tuple(notes), session_routing)


def plan_telescope_priority(session_match, session_query, session_rules):
    session_recorded = session_match.session_signals.get('forecast_clear_minutes')
    if session_recorded is None:
        return session_match
    preference = session_query.night_observing_need.options.get('plan_telescope_preference')
    if preference is None:
        return session_match
    wanted = finite(preference, 'plan_telescope_preference', 0, 1_000_000)
    direction = -1
    deviation = direction * (session_recorded - wanted)
    if deviation > 0:
        return session_match.enrich(session_outside_preference=True)
    relative = min(1.0, -deviation / max(1, wanted))
    return session_match.enrich(session_outside_preference=False,
                      session_relative_preference=round(relative, 4))



def session_timing_eligible(session_record, session_criteria):
    latest = session_criteria.night_observing_need.options.get('session_computed_after')
    if latest is None:
        return True
    session_threshold = integer(latest, 'session_computed_after', session_minimum=1)
    if session_threshold > session_criteria.night_observing_need.session_as_of:
        raise Rejected('future-ranking-cutoff', 'ranking freshness cutoff cannot be after the request')
    session_stamp = session_record.telescope_session.get('plan_telescope_updated_at')
    if not isinstance(session_stamp, int):
        return False
    session_observed = integer(session_stamp, 'plan_telescope_updated_at')
    return session_threshold <= session_observed <= session_criteria.night_observing_need.session_as_of


def session_readiness_threshold(options):
    value = options.get('session_minimum_clearance')
    if value is None:
        return None
    return finite(value, 'session_minimum_clearance', 0, 100_000)
