from collections import Counter

from .contracts import TelescopeSessionScreening
from .conditions import check_session_eligibility 


def visible_telescope_sessions(session_edition, session_query):
    return session_edition.telescope_session_records, {}


def review_session_match(session_match, session_query, session_rules):
    return check_session_eligibility(session_match.telescope_session, session_query, session_rules)


def screen_telescope_sessions(session_matches, session_query, session_rules):
    session_rejections = Counter()
    session_eligible_pool = []
    for session_match in session_matches:
        session_verdict = review_session_match(session_match, session_query, session_rules)
        if session_verdict.usable:
            session_eligible_pool.append(session_match.enrich(schedule_clearance_quantity=session_verdict.quantity, checks=session_verdict.details))
        else:
            session_rejections[session_verdict.code] += 1
    return TelescopeSessionScreening(tuple(session_eligible_pool), dict(session_rejections))


def session_eligibility_summary(session_result):
    return {'eligible': len(session_result.session_eligible), 'excluded': sum(session_result.session_rejections.values()),
            'reason_codes': tuple(sorted(session_result.session_rejections))}
