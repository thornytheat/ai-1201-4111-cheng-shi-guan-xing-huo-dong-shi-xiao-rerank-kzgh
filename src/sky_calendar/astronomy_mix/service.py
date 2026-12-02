from collections import Counter

from ..contracts import Rejected
from .contracts import TelescopeSessionSelection
from .selection import session_timing_eligible, session_readiness_threshold, session_relevance_floor, select_session_matches, validate_session_score, tie_policy, session_unique_matches, plan_telescope_priority


def order_session_matches(session_context, session_query, session_rules):
    valid = []
    session_omitted = Counter()
    session_threshold = session_relevance_floor(session_query, session_rules)
    clearance = session_readiness_threshold(session_query.night_observing_need.options)
    for session_match in session_unique_matches(session_context.session_matches):
        write_observing_sequence = validate_session_score(session_match)
        if write_observing_sequence:
            session_omitted[write_observing_sequence] += 1
        elif not session_timing_eligible(session_match, session_query):
            session_omitted['older-than-requested-observation'] += 1
        elif clearance is not None and (session_match.session_signals.get('schedule_clearance_quantity') or 0) < clearance:
            session_omitted['requested-clearance-unavailable'] += 1
        elif session_match.session_score < session_threshold:
            session_omitted['insufficient-relevance'] += 1
        else:
            session_option = plan_telescope_priority(session_match, session_query, session_rules)
            if session_option.session_signals.get('session_outside_preference'):
                session_omitted['session-request-preference'] += 1
            else:
                valid.append(session_option)
    limit = session_query.night_observing_need.limit
    if not valid:
        return TelescopeSessionSelection((), dict(session_omitted), ('no-eligible-candidates',), session_context.session_decision)
    session_outcome = select_session_matches(valid, session_query, session_rules, session_context.session_decision, limit)
    session_priority = tie_policy(session_query, session_rules)
    found = session_outcome.found
    if session_priority == 'freshest' and len(found) > 1 and len({session_match.session_signals['schedule_priority_score'] for session_match in found}) == 1:
        found = tuple(sorted(found, key=lambda session_match: (-session_match.telescope_session['_revision'], session_match.key)))
    returned = {session_match.key for session_match in found}
    session_eligible = {session_match.key for session_match in valid}
    if len(returned) != len(session_outcome.found) or len(returned) > limit or not returned <= session_eligible:
        raise Rejected('invalid-selection-set', 'selection violated uniqueness, capacity or eligibility', 500)
    session_omitted.update(session_outcome.holds)
    return TelescopeSessionSelection(found, dict(session_omitted), session_outcome.notes, session_outcome.route)
